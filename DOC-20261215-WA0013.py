"""
Cavity modeli - Flow Simulator .flo + .cav.out okuma, eslestirme, eksenel kuvvet,
cavity kaydirma ve .flo'ya geri yazma.

Neyi nereden okur
-----------------
.flo  (ELEMENT DATA)   : VORTEX elemanlari -> SWIRL_CHAMBERS + RADII
                         (segment i, SWIRL_CHAMBERS[i] cavity'sinde RADII[i] -> RADII[i+1])
                         ORIFICE/SEAL -> RAD,  CDCOMP_ORIFICE -> RIN (giris) / REX (cikis)
.flo  (NAMELIST)       : $CAV     NCHAMB (cavity = chamber no), TITLE
                         $SURF    IXN (0 = stator, >0 = rotor), X, R noktalari, RB (civata)
                         $FLOWCAV RIN1/ROUT1 = giris/cikis yaricaplari, WIN/WOUT = eleman no
.cav.out               : her cavity icin XK, REF RPM, chamber yaricapi, sicaklik, basinc,
                         windage ve ELEMENT SUMMARY (IN/OUT eleman, yaricap [m])

Birimler
--------
.flo icindeki uzunluklar dosyanin kendi biriminde (Flow Simulator genelde ENG = inch saklar;
<Units> blogu sadece ekran birimidir). Birim "Otomatik" ise $FLOWCAV yaricaplari
cav.out'taki [m] yaricaplarla karsilastirilarak in / m / mm bulunur. Yazilan her deger
dosyanin kendi biriminde yazilir (inch dosyaya inch, SI dosyaya SI).

Eksenel kuvvet (varsayilan: Childs)
-----------------------------------
Disk yuzu (ic yaricap a, dis yaricap b) uzerindeki eksenel kuvvet:
    F = pi*Ps*(b^2-a^2) - pi*rho*beta^2*omega^2*b^2*(b^2-a^2)/2 + pi*rho*beta^2*omega^2*(b^4-a^4)/4
      beta  = cavity XK (cav.out),  omega = 2*pi*n/60 [rad/s],
      rho   = Pch/(R*T): Pch ve T her chamber'in kendi cav.out degerleri, R = 287.05 J/(kg K) sabit
      Ps    = b'deki statik basinc = Pch + rho*beta^2*omega^2*(b^2 - rch^2)/2
              (cav.out basinci Pch, chamber yaricapi rch'de verilir)
Egik/kirik yuzeylerde her parca (r1 -> r2) icin a = min, b = max alinir. Isaret: yuzey normali
cavity icinden (noktalarin agirlik merkezinden) duvara dogru; Fx > 0 : +X yonu.
Alternatif "izotermal": p(r) = Pch*exp(beta^2 omega^2 (r^2-rch^2)/(2RT)) ile ayni integral
(bu modelde Childs ile farki binde birin altinda).
Mutlak basinc kullanilir; anlamli olan rotor yuzeylerindeki DEGISIMdir.

Kaydirma sonrasi tahmin: cavity basinci, XK ve T sabit kabul edilir, basinc alani cavity ile
birlikte tasinir (rch -> phi(rch)). Bu bir "degmeye deger mi" on tahminidir; kesin sonuc icin
Flow Simulator tekrar kosulur ve iki sonuc "Karsilastir" ile kiyaslanir.

Komut satiri:
    py cavity_model.py model.flo [model.cav.out] [--birim in|m|mm] [--yontem childs|izotermal] [--detay]
"""

import math
import re
from dataclasses import dataclass, field

R_HAVA = 287.05
UZUNLUK_M = {"in": 0.0254, "m": 1.0, "mm": 0.001}
SAYI = r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?"
SAYI_RE = re.compile(SAYI)
TANIMSIZ = -998.0                 # .flo'da -999 = tanimsiz
ESLESME_TOL_M = 6.0e-4            # cav.out yaricaplari 3 haneli [m] yazilir
NOKTA_TOL_M = 2.54e-5             # iki yuzey noktasi bu kadar yakinsa "ortak kose" (~0.001 in)


# ============================================================================
# Ortak yapilar
# ============================================================================
@dataclass
class Tok:
    """Dosyadaki bir sayi: deger + metin icindeki konumu."""
    deger: float
    bas: int
    son: int
    sabit: bool = False           # True: sabit kolonlu bolge (eleman verisi), hizayi koru


def _toklar(metin, ofset, sabit=False):
    return [Tok(float(m.group()), ofset + m.start(), ofset + m.end(), sabit)
            for m in SAYI_RE.finditer(metin)]


def _satirlar_ofsetli(metin):
    """[(ofset, satir)]  (satir sonu karakterleri dahil)."""
    sonuc, o = [], 0
    for s in metin.splitlines(keepends=True):
        sonuc.append((o, s))
        o += len(s)
    return sonuc


def _tanimli(v):
    return v is not None and v > TANIMSIZ


# ============================================================================
# .flo : eleman verisi
# ============================================================================
LISTE_BASLIKLARI = {"PS_CHAMBERS", "SWIRL_CHAMBERS", "RADII", "CL_VALUES",
                    "SWIRLCO_VALUES", "POCKET_VORTEX_CHMBR"}
GIRIS_YARICAP = ("RIN", "RAD_IN", "RAD")     # eleman girisindeki yaricap
CIKIS_YARICAP = ("REX", "RAD_EX", "RAD")     # eleman cikisindaki yaricap


@dataclass
class Eleman:
    no: int
    tip: str
    aciklama: str
    alan: dict = field(default_factory=dict)      # ad -> Tok
    liste: dict = field(default_factory=dict)     # ad -> [Tok]

    def deger(self, ad):
        t = self.alan.get(ad)
        return None if t is None else t.deger

    @property
    def up(self):
        v = self.deger("CHNUMUP")
        return None if v is None else int(round(v))

    @property
    def dwn(self):
        v = self.deger("CHNUMDWN")
        return None if v is None else int(round(v))

    @property
    def vortex(self):
        return "RADII" in self.liste and "SWIRL_CHAMBERS" in self.liste

    def vortex_verisi(self):
        """(radii toklari, swirl chamber listesi) - segment sayisina gore kirpilmis."""
        seg = self.deger("SEGMENTS")
        radii = self.liste.get("RADII", [])
        sw = [int(round(t.deger)) for t in self.liste.get("SWIRL_CHAMBERS", [])]
        n = int(round(seg)) if seg else max(0, len([r for r in radii if r.deger > 0]) - 1)
        return radii[:n + 1], sw[:n]


def _alfa_basliklar(satir):
    return [t for t in satir.split() if re.search(r"[A-Za-z]", t) and not SAYI_RE.fullmatch(t)]


def _ayirici(satir):
    t = satir.strip()
    return bool(t) and set(t) <= set("-*")


def elemanlari_oku(metin):
    satirlar = _satirlar_ofsetli(metin)
    bitis = len(satirlar)
    for i, (_, s) in enumerate(satirlar):
        if "GRAPHIC DATA AREA" in s or s.lstrip().startswith("MISSION_NUMBER:"):
            bitis = i
            break
    baslar = [i for i in range(bitis) if satirlar[i][1].lstrip().startswith("ELEMENT_NUMBER:")]
    elemanlar = {}
    for k, b in enumerate(baslar):
        son = baslar[k + 1] if k + 1 < len(baslar) else bitis
        m = re.match(r"\s*ELEMENT_NUMBER:\s*(\d+)\.?\s+(\S+)", satirlar[b][1])
        if not m:
            continue
        el = Eleman(int(m.group(1)), m.group(2), "")
        for j in range(b + 1, min(b + 6, son)):
            t = satirlar[j][1].strip()
            if t and not _ayirici(t):
                el.aciklama = t
                break
        j = b + 1
        while j < son:
            o, s = satirlar[j]
            parca = s.split()
            if len(parca) == 1 and parca[0] in LISTE_BASLIKLARI:
                toklar, j2 = [], j + 1
                while j2 < son:
                    o2, s2 = satirlar[j2]
                    if _ayirici(s2) or re.search(r"[A-Za-z]", s2):
                        break
                    toklar += _toklar(s2, o2, sabit=True)
                    j2 += 1
                el.liste[parca[0]] = toklar
                j = j2
                continue
            bas = _alfa_basliklar(s)
            if bas and len(bas) == len(parca) and j + 1 < son:
                o2, s2 = satirlar[j + 1]
                if not re.search(r"[A-Za-z]", s2):
                    sayilar = _toklar(s2, o2, sabit=True)
                    if len(sayilar) >= len(bas):
                        for ad, tok in zip(bas, sayilar):
                            el.alan.setdefault(ad, tok)
                        j += 2
                        continue
            j += 1
        elemanlar[el.no] = el
    return elemanlar


# ============================================================================
# .flo : NAMELIST (cavity geometrisi)
# ============================================================================
@dataclass
class Yuzey:
    no: int                         # 1'den baslar (cav.out SURFACE no)
    ixn: int                        # 0 stator, >0 rotor (RPM indeksi)
    x: list
    r: list
    rb: list = field(default_factory=list)

    @property
    def rotor(self):
        return self.ixn > 0


@dataclass
class Cavity:
    nchamb: int
    ad: str
    aktif: bool = True
    yuzeyler: list = field(default_factory=list)
    rin: list = field(default_factory=list)       # [Tok]
    rout: list = field(default_factory=list)
    win: list = field(default_factory=list)       # [int]
    wout: list = field(default_factory=list)

    def akislar(self):
        """[(yon, eleman, Tok)]  yon: IN = cavity'ye giris, OUT = cikis."""
        a = [("IN", e, t) for e, t in zip(self.win, self.rin)]
        a += [("OUT", e, t) for e, t in zip(self.wout, self.rout)]
        return a

    def r_aralik(self, deger=lambda t: t.deger):
        rs = [deger(t) for y in self.yuzeyler for t in y.r]
        rs += [deger(t) for t in self.rin + self.rout]
        return (min(rs), max(rs)) if rs else (0.0, 0.0)


def _namelist_gruplari(metin):
    bas = metin.find("\nNAMELIST")
    if bas < 0:
        return []
    desen = re.compile(r"^[ \t]*\$(\w+)[ \t]*\r?\n(.*?)^[ \t]*\$[ \t]*\r?$", re.M | re.S)
    gruplar = []
    for m in desen.finditer(metin, bas):
        ad, govde, o = m.group(1).upper(), m.group(2), m.start(2)
        anahtarlar = list(re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*=", govde))
        degerler = {}
        for k, a in enumerate(anahtarlar):
            son = anahtarlar[k + 1].start() if k + 1 < len(anahtarlar) else len(govde)
            bolge = govde[a.end():son]
            if "'" in bolge or '"' in bolge:
                degerler[a.group(1).upper()] = bolge.strip().strip(",").strip().strip("'\"")
            else:
                degerler[a.group(1).upper()] = _toklar(bolge, o + a.end())
        gruplar.append((ad, degerler))
    return gruplar


def cavityleri_oku(metin):
    cavler, cav = [], None
    for ad, d in _namelist_gruplari(metin):
        if ad == "CAV":
            nch = d.get("NCHAMB") or []
            if not nch:
                cav = None
                continue
            akt = d.get("ACTIVE_CAV") or []
            cav = Cavity(int(nch[0].deger), d.get("TITLE", "") if isinstance(d.get("TITLE"), str) else "",
                         aktif=(not akt or akt[0].deger != 0))
            cavler.append(cav)
        elif ad == "SURF" and cav is not None:
            ixn = d.get("IXN") or []
            cav.yuzeyler.append(Yuzey(len(cav.yuzeyler) + 1,
                                      int(ixn[0].deger) if ixn else 0,
                                      d.get("X") or [], d.get("R") or [], d.get("RB") or []))
        elif ad == "FLOWCAV" and cav is not None:
            cav.rin, cav.rout = d.get("RIN1") or [], d.get("ROUT1") or []
            cav.win = [int(t.deger) for t in d.get("WIN") or []]
            cav.wout = [int(t.deger) for t in d.get("WOUT") or []]
    return cavler


# ============================================================================
# Model
# ============================================================================
class Model:
    def __init__(self, metin, yol=""):
        self.metin = metin
        self.yol = yol
        self.elemanlar = elemanlari_oku(metin)
        self.cavler = cavityleri_oku(metin)
        self.cav = {c.nchamb: c for c in self.cavler}

    @classmethod
    def oku(cls, yol):
        with open(yol, "r", encoding="latin-1", newline="") as f:
            return cls(f.read(), yol)

    # ---------------------------------------------------------------- eleman
    def eleman_yaricapi(self, e, ch, yon):
        """
        Elemanin cavity 'ch' tarafindaki yaricapi -> (deger, kaynak_adi) ya da (None, sebep).
        yon = 'IN' : eleman cavity'ye girer (eleman cikisi);  'OUT' : cavity'den cikar.
        """
        el = self.elemanlar.get(e)
        if el is None:
            return None, "eleman .flo dosyasında yok"
        if el.vortex:
            radii, sw = el.vortex_verisi()
            for i, c in enumerate(sw):
                if c == ch and i + 1 < len(radii):
                    k = i if yon == "IN" else i + 1
                    return radii[k].deger, f"RADII[{k + 1}]"
            if yon == "IN" and el.dwn == ch and radii:
                return radii[-1].deger, f"RADII[{len(radii)}]"
            if yon == "OUT" and el.up == ch and radii:
                return radii[0].deger, "RADII[1]"
            return None, "vortex elemanının bu cavity'de segmenti yok"
        for ad in (CIKIS_YARICAP if yon == "IN" else GIRIS_YARICAP):
            v = el.deger(ad)
            if _tanimli(v) and v > 0:
                return v, ad
        return None, "elemanda yarıçap tanımlı değil (0 / dönmeyen eleman)"

    def eleman_yaricap_toklari(self, e, chler):
        """chler kumesindeki cavity'lerle birlikte tasinmasi gereken eleman yaricap toklari."""
        el = self.elemanlar.get(e)
        if el is None:
            return []
        out = []
        if el.vortex:
            radii, sw = el.vortex_verisi()
            for i, c in enumerate(sw):
                if c in chler and i + 1 < len(radii):
                    out += [(f"RADII[{i + 1}]", radii[i]), (f"RADII[{i + 2}]", radii[i + 1])]
            if not out and radii:
                if el.up in chler:
                    out.append(("RADII[1]", radii[0]))
                if el.dwn in chler:
                    out.append((f"RADII[{len(radii)}]", radii[-1]))
        else:
            adlar = []
            if el.up in chler:
                adlar += GIRIS_YARICAP
            if el.dwn in chler:
                adlar += CIKIS_YARICAP
            for ad in dict.fromkeys(adlar):
                t = el.alan.get(ad)
                if t is not None and _tanimli(t.deger) and t.deger > 0:
                    out.append((ad, t))
        tekil = {}
        for ad, t in out:
            tekil.setdefault(t.bas, (ad, t))
        return list(tekil.values())

    def bagli_elemanlar(self, chler):
        es = set()
        for ch in chler:
            c = self.cav.get(ch)
            if c:
                es.update(c.win + c.wout)
        for no, el in self.elemanlar.items():
            if el.up in chler or el.dwn in chler:
                es.add(no)
        return sorted(es)

    # ---------------------------------------------------------------- adres
    def adres_tok(self, adres):
        """Yapisal adresten Tok (yazma sonrasi dogrulama icin)."""
        tur = adres[0]
        if tur == "SURF":
            _, ch, sno, ad, i = adres
            y = self.cav[ch].yuzeyler[sno - 1]
            return {"X": y.x, "R": y.r, "RB": y.rb}[ad][i]
        if tur == "FLOWCAV":
            _, ch, ad, i = adres
            return (self.cav[ch].rin if ad == "RIN1" else self.cav[ch].rout)[i]
        if tur == "EL":
            _, e, ad = adres
            el = self.elemanlar[e]
            m = re.fullmatch(r"(\w+)\[(\d+)\]", ad)
            if m:
                return el.liste[m.group(1)][int(m.group(2)) - 1]
            return el.alan[ad]
        raise KeyError(adres)


# ============================================================================
# .cav.out
# ============================================================================
@dataclass
class CavSonuc:
    nchamb: int
    xk: float = 0.0
    rpm: float = 0.0
    r_ch_m: float = 0.0
    t_k: float = 0.0
    p_pa: float = 0.0
    windage: float = 0.0
    rotor_windage: float = 0.0
    stator_windage: float = 0.0
    pumping: float = 0.0
    dt: float = 0.0
    yakinsadi: bool = True
    sistem: str = "SI"             # cav.out birim sistemi: "SI" ya da "ENG"
    yuzeyler: list = field(default_factory=list)   # [(no, rpm, tork)]
    elemanlar: list = field(default_factory=list)  # [dict]


def _sicaklik_k(v, birim):
    b = birim.upper()
    if b == "K":
        return v
    if b == "R":
        return v / 1.8
    if b == "F":
        return (v + 459.67) / 1.8
    if b == "C":
        return v + 273.15
    return v


_P_PA = {"MPA": 1e6, "KPA": 1e3, "PA": 1.0, "BAR": 1e5, "PSIA": 6894.757293168,
         "PSI": 6894.757293168}


def birim_sistemi(metin):
    """
    cav.out birim sistemi: dosyanin basinda ENG ya da SI yaziyorsa o kullanilir.
    Yazmiyorsa basinc biriminden (PSI/PSIA -> ENG) karar verilir; o da yoksa SI.
    """
    bas = metin[:20000]
    m = re.search(r"\b(ENG|ENGLISH|SI)\b", bas)
    if m:
        return "SI" if m.group(1) == "SI" else "ENG"
    mp = re.search(r"PRESSURE\((\w+)\)", bas)
    if mp and mp.group(1).upper().startswith("PSI"):
        return "ENG"
    return "SI"


def cavout_oku(yol):
    with open(yol, "r", encoding="latin-1") as f:
        metin = f.read()
    return cavout_coz(metin)


def cavout_coz(metin):
    sonuc = {}
    # birimler
    mt = re.search(r"TEMPERATURE\((\w+)\)", metin)
    t_birim = mt.group(1) if mt else "K"
    mp = re.search(r"PRESSURE\((\w+)\)", metin)
    p_kat = _P_PA.get(mp.group(1).upper(), 1e6) if mp else 1e6
    mr = re.search(r"\|\s*RADIUS.*\n.*?\|\s*\((\w+)\)", metin)
    r_birim = mr.group(1).lower() if mr else "m"
    r_kat = UZUNLUK_M.get(r_birim, 1.0)
    sistem = birim_sistemi(metin)

    # ozet tablo (hassas basinc)
    ozet = {}
    m = re.search(r"^\s*NCHAMB\s+XK.*$", metin, re.M)
    if m:
        for s in metin[m.end():].splitlines()[1:]:
            p = s.split()
            if not p:
                break
            if not all(SAYI_RE.fullmatch(x) for x in p) or len(p) < 6:
                break
            ozet[int(p[0])] = [float(x) for x in p]

    def num(ad, blok):
        mm = re.search(re.escape(ad) + r"\s*=\s*(" + SAYI + ")", blok)
        return float(mm.group(1)) if mm else None

    parcalar = re.split(r"(?=^\s*CAVITY CHAMBER\s+=\s+\d+)", metin, flags=re.M)
    for blok in parcalar:
        mm = re.match(r"\s*CAVITY CHAMBER\s+=\s+(\d+)", blok)
        if not mm:
            continue
        ch = int(mm.group(1))
        s = CavSonuc(ch)
        s.sistem = sistem
        s.yakinsadi = "SUCCESSFULLY CONVERGED" in blok.splitlines()[0]
        s.xk = num("CAVITY XK", blok) or 0.0
        s.rpm = num("REF RPM", blok) or 0.0
        s.r_ch_m = (num("CAVITY CHAMBER RADIUS", blok) or 0.0) * r_kat
        s.t_k = _sicaklik_k(num("CHAMBER TEMPERATURE", blok) or 0.0, t_birim)
        s.p_pa = (num("CHAMBER PRESSURE", blok) or 0.0) * p_kat
        s.windage = num("TOTAL WINDAGE", blok) or 0.0
        s.rotor_windage = num("ROTOR WINDAGE", blok) or 0.0
        s.stator_windage = num("STATOR WINDAGE", blok) or 0.0
        s.pumping = num("PUMPING Q", blok) or 0.0
        s.dt = num("CAVITY T CHANGE", blok) or 0.0
        if ch in ozet:
            z = ozet[ch]
            # ozet tablo: XK (4 hane), windage ve basinc (10 hane) daha hassas;
            # sicaklik ise detay blogunda daha hassas (701.131 > 701.1) -> yalnizca yoksa ozetten
            s.xk, s.windage = z[1], z[2]
            if not s.t_k:
                s.t_k = _sicaklik_k(z[4], t_birim)
            s.p_pa = z[5] * p_kat
            if len(z) >= 9:
                s.rpm = z[8]
        # yuzeyler
        ms = re.search(r"^\s*SURFACE\s+RPM\s+TORQUE.*$", blok, re.M)
        if ms:
            for sat in blok[ms.end():].splitlines():
                if sat.strip().startswith("SUM"):
                    break
                ms2 = re.match(r"\s*(\d+)\s+(" + SAYI + r")\s+(" + SAYI + r")\s", sat)
                if ms2:
                    s.yuzeyler.append((int(ms2.group(1)), float(ms2.group(2)), float(ms2.group(3))))
        # eleman ozeti
        for me in re.finditer(r"^\s*(IN|OUT)\s+(\d+)\s+(" + SAYI + r")\s+(" + SAYI + r")\s+(" + SAYI +
                              r")(?:\s+(CH|EL)\s+(\d+)\s+(" + SAYI + r")\s+(" + SAYI + r"))?", blok, re.M):
            s.elemanlar.append({
                "yon": me.group(1), "eleman": int(me.group(2)), "ang_mom": float(me.group(3)),
                "akis_wref": float(me.group(4)), "r_m": float(me.group(5)) * r_kat,
                "xk_kaynak": (f"{me.group(6)} {me.group(7)}" if me.group(6) else ""),
                "xkin": float(me.group(8)) if me.group(8) else None})
        sonuc[ch] = s
    return sonuc


# ============================================================================
# Birim tespiti, eslestirme, tutarlilik kontrolu
# ============================================================================
def akis_eslestir(cav, cs):
    """FLOWCAV akislarini cav.out ELEMENT SUMMARY satirlariyla eslestirir."""
    havuz = {"IN": [], "OUT": []}
    if cs:
        for e in cs.elemanlar:
            havuz[e["yon"]].append(e)
    out = []
    for yon, e, tok in cav.akislar():
        bulunan = None
        for k, row in enumerate(havuz[yon]):
            if row["eleman"] == e:
                bulunan = havuz[yon].pop(k)
                break
        out.append((yon, e, tok, bulunan))
    return out


def birim_tespit(model, sonuclar):
    """FLOWCAV yaricaplarini cav.out [m] ile karsilastirarak (birim, aciklama) dondurur."""
    oranlar = []
    for c in model.cavler:
        for _, _, tok, row in akis_eslestir(c, sonuclar.get(c.nchamb)):
            if row and tok.deger > 0 and row["r_m"] > 0:
                oranlar.append(row["r_m"] / tok.deger)
    if not oranlar:
        return "in", "cav.out ile karşılaştırılamadı; varsayılan: inç (Flow Simulator .flo'yu ENG saklar)"
    oranlar.sort()
    med = oranlar[len(oranlar) // 2]
    birim = min(UZUNLUK_M, key=lambda b: abs(math.log(med / UZUNLUK_M[b])))
    sapma = max(abs(o / UZUNLUK_M[birim] - 1) for o in oranlar)
    ad = {"in": "inç", "m": "metre", "mm": "milimetre"}[birim]
    return birim, (f".flo uzunluk birimi: {ad} ({birim})  -  {len(oranlar)} yarıçap cav.out ile "
                   f"karşılaştırıldı (oran {med:.5f}, en büyük sapma %{sapma * 100:.1f})")


def _ayni(a, b, tol):
    return abs(a - b) <= tol


def _birim_ipucu(a, b):
    if not a or not b:
        return ""
    o = a / b
    for oran, ad in ((25.4, "mm/in"), (1 / 25.4, "in/mm"), (39.37, "in/m"), (1 / 39.37, "m/in"),
                     (1000.0, "mm/m"), (0.001, "m/mm")):
        if abs(o / oran - 1) < 0.02:
            return f"  (oran {o:.4g} ≈ {ad}: BİRİM KARIŞIKLIĞI olabilir!)"
    return ""


def kontrol(model, sonuclar, birim):
    """
    Her cavity akisi icin satir: FLOWCAV yaricapi, cav.out yaricapi, eleman yaricapi + durum.
    Donus: (satirlar, uyarilar)
    """
    L = UZUNLUK_M[birim]
    tol = ESLESME_TOL_M / L
    tol_el = 1e-3 * 0.0254 / L        # .flo icindeki iki deger: ~0.001 in
    satirlar, uyarilar = [], []
    for c in model.cavler:
        cs = sonuclar.get(c.nchamb)
        if not c.aktif:
            uyarilar.append(f"CH{c.nchamb} ({c.ad}): cavity pasif (ACTIVE_CAV = 0), Flow Simulator hesaba katmıyor.")
        if sonuclar and cs is None:
            uyarilar.append(f"CH{c.nchamb} ({c.ad}): cav.out dosyasında bu cavity'nin sonucu yok, kuvvet hesaplanamaz.")
        if len(c.rin) != len(c.win) or len(c.rout) != len(c.wout):
            uyarilar.append(f"CH{c.nchamb}: $FLOWCAV içinde RIN1/WIN ya da ROUT1/WOUT değer sayıları birbirini tutmuyor.")
        if cs and len(cs.yuzeyler) and len(cs.yuzeyler) != len(c.yuzeyler):
            uyarilar.append(f"CH{c.nchamb}: .flo'da {len(c.yuzeyler)} yüzey var, cav.out'ta {len(cs.yuzeyler)} yüzey var.")
        rs = [t.deger for y in c.yuzeyler for t in y.r]
        for yon, e, tok, row in akis_eslestir(c, cs):
            el = model.elemanlar.get(e)
            r_el, kaynak = model.eleman_yaricapi(e, c.nchamb, yon)
            r_co = row["r_m"] / L if row else None
            durum = []
            if row is None and cs is not None:
                durum.append("cav.out'ta bu eleman yok")
            elif r_co is not None and not _ayni(tok.deger, r_co, tol):
                durum.append(f"cav.out yarıçapı farklı ({r_co - tok.deger:+.4f})" + _birim_ipucu(tok.deger, r_co))
            if r_el is not None and not _ayni(tok.deger, r_el, tol_el):
                durum.append(f"eleman {kaynak} farklı ({r_el - tok.deger:+.4f})"
                             + _birim_ipucu(tok.deger, r_el))
            if el is not None:
                beklenen = el.dwn if yon == "IN" else el.up
                if beklenen != c.nchamb and not el.vortex:
                    durum.append(f"elemanın {'CHNUMDWN' if yon == 'IN' else 'CHNUMUP'} değeri {beklenen}"
                                 f" (bu cavity {c.nchamb} olmalı)")
            if rs and not (min(rs) - tol <= tok.deger <= max(rs) + tol):
                durum.append(f"cavity yüzeylerinin R aralığı dışında [{min(rs):.3f} - {max(rs):.3f}]")
            satirlar.append({
                "ch": c.nchamb, "yon": yon, "eleman": e, "tip": el.tip if el else "?",
                "r_flowcav": tok.deger, "r_cavout": r_co, "r_eleman": r_el, "kaynak": kaynak,
                "xk_kaynak": row["xk_kaynak"] if row else "", "akis": row["akis_wref"] if row else None,
                "durum": "; ".join(durum) or "OK"})
            if durum:
                uyarilar.append(f"CH{c.nchamb} {'giriş' if yon == 'IN' else 'çıkış'} el{e} (r = {tok.deger:g}): " + "; ".join(durum))
    return satirlar, uyarilar


# ============================================================================
# Geometri ve eksenel kuvvet
# ============================================================================
def geometri(model, yeni=None, dx=None):
    """
    Cavity geometrileri (dosya biriminde). yeni: {tok.bas: yeni deger} (onizleme),
    dx: {nchamb: dX}. Donus: {nchamb: {"yuzeyler": [(no, ixn, xs, rs)], "akis": [(yon, e, r)]}}
    """
    yeni = yeni or {}
    dx = dx or {}

    def v(t):
        return yeni.get(t.bas, t.deger)

    g = {}
    for c in model.cavler:
        yuz = [(y.no, y.ixn, [v(t) for t in y.x], [v(t) for t in y.r]) for y in c.yuzeyler]
        g[c.nchamb] = {"ad": c.ad, "yuzeyler": yuz,
                       "akis": [(yon, e, v(t)) for yon, e, t in c.akislar()]}
    return g


def _halka(p, a, rc, r1, r2):
    """Integral p(r) 2 pi r dr, r1 -> r2 (isaretli)."""
    if abs(a) < 1e-14:
        return math.pi * p * (r2 * r2 - r1 * r1)
    return math.pi * p / a * math.exp(a * (r1 * r1 - rc * rc)) * math.expm1(a * (r2 * r2 - r1 * r1))


# Kuvvet formulu: "childs" (varsayilan) ya da "izotermal"
KUVVET_YONTEMI = "childs"
YONTEMLER = {"childs": "Childs (Denk. 5.162, ρ = P/(R·T))", "izotermal": "İzotermal (sıkıştırılabilir)"}


def yogunluk(cs, R=R_HAVA):
    """Chamber yogunlugu rho = P/(R*T) [kg/m3]: P ve T her chamber'in cav.out degerleri, R sabit."""
    if cs is None or cs.p_pa <= 0 or cs.t_k <= 0:
        return None
    return cs.p_pa / (R * cs.t_k)

# a, b (iç / dış yarıçap) nereden alınsın:
#   "akis"  : cavity giriş/çıkış yarıçapları ($FLOWCAV RIN1/ROUT1 = cav.out ELEMENT SUMMARY IN/OUT RADIUS)
#             a = en küçüğü, b = en büyüğü; rotor ve stator için birer disk yüzü (Childs disk modeli)
#   "yuzey" : her $SURF yüzeyinin kendi başlangıç / bitiş yarıçapı
AB_KAYNAGI = "akis"
AB_KAYNAKLARI = {"akis": "Cavity giriş/çıkış yarıçapı (IN / OUT)", "yuzey": "Yüzeyin başlangıç/bitiş yarıçapı"}


def childs_kuvveti(ps_b, rho, beta, omega, a, b):
    """
    Childs - disk yuzune etkiyen eksenel kuvvet (a = ic, b = dis yaricap [m]):
        F = pi*Ps*(b^2-a^2) - pi*rho*beta^2*omega^2*b^2*(b^2-a^2)/2
            + pi*rho*beta^2*omega^2*(b^4-a^4)/4
    Ps = b yaricapindaki statik basinc [Pa], beta = XK, omega = 2*pi*n/60 [rad/s].
    """
    k = rho * beta ** 2 * omega ** 2
    return (math.pi * ps_b * (b * b - a * a)
            - math.pi * k * b * b * (b * b - a * a) / 2
            + math.pi * k * (b ** 4 - a ** 4) / 4)


def akiskan_taraflari(yuzeyler):
    """
    Her yuzey icin s (+1 / -1): s = +1 ise yuzeyin sag-el normali n1 = (dr, -dx) akiskandan
    duvara bakar (akiskan, yuzeyin yonune gore SOL tarafta).
    Yontem: yuzeyler uc uca eklenerek (giris/cikis bosluklari kapatilarak) kapali bir cokgen
    kurulur; sira ve yonler, bosluk uzunluklari toplami en kucuk olacak sekilde secilir.
    Akiskan cokgenin icindedir: cokgen saat yonunun tersine (alan > 0) donuyorsa ic taraf soldadir.
    yuzeyler: [(no, ixn, xs, rs)]  ->  {no: s}
    """
    import itertools
    gecerli = [(no, list(zip(xs, rs))) for no, _, xs, rs in yuzeyler if len(xs) >= 2]
    if not gecerli:
        return {}

    def d(p, q):
        return math.hypot(p[0] - q[0], p[1] - q[1])

    ilk, digerleri = gecerli[0], gecerli[1:]
    en_iyi = None
    if len(digerleri) <= 6:
        for sira in itertools.permutations(range(len(digerleri))):
            for ters in itertools.product((False, True), repeat=len(digerleri)):
                zincir = [(ilk[0], ilk[1], False)]
                for k, tr in zip(sira, ters):
                    no, pts = digerleri[k]
                    zincir.append((no, pts[::-1] if tr else pts, tr))
                bosluk = sum(d(zincir[i][1][-1], zincir[i + 1][1][0]) for i in range(len(zincir) - 1))
                bosluk += d(zincir[-1][1][-1], zincir[0][1][0])
                if en_iyi is None or bosluk < en_iyi[0] - 1e-12:
                    en_iyi = (bosluk, zincir)
        zincir = en_iyi[1]
    else:                                             # cok yuzey: en yakin komsu ile zincir
        zincir, kalan = [(ilk[0], ilk[1], False)], list(digerleri)
        while kalan:
            son = zincir[-1][1][-1]
            k, tr = min(((k, tr) for k in range(len(kalan)) for tr in (False, True)),
                        key=lambda kt: d(son, (kalan[kt[0]][1][::-1] if kt[1] else kalan[kt[0]][1])[0]))
            no, pts = kalan.pop(k)
            zincir.append((no, pts[::-1] if tr else pts, tr))
    cokgen = [p for _, pts, _ in zincir for p in pts]
    alan = sum(cokgen[i][0] * cokgen[(i + 1) % len(cokgen)][1] - cokgen[(i + 1) % len(cokgen)][0] * cokgen[i][1]
               for i in range(len(cokgen)))
    ccw = alan > 0
    # ccw: ic taraf (akiskan) zincirin gidis yonune gore solda -> orijinal yonde solda ise s = +1
    return {no: (1.0 if ccw != tr else -1.0) for no, _, tr in zincir}


def cavity_kuvveti(geo, cs, L, r_ch_m=None, R=R_HAVA, yontem=None, ab=None):
    """
    Bir cavity'nin yuzey eksenel kuvvetleri [N]. Donus:
    {"yuzey": [(no, ixn, Fx)], "rotor": Fx, "stator": Fx, "rotor_alan": m^2,
     "detay": [dict(yuzey, ixn, r_bas, r_bit, a, b, ps_b, isaret, F)], "rho", "beta", "omega"}

    Her yuzey icin kuvvet, yuzeyin BASLANGIC ve BITIS yaricapindan hesaplanir
    (cavity'nin r min / r max degerleri kullanilmaz):
        a = min(r_bas, r_bit),  b = max(r_bas, r_bit)
        F = isaret * Childs(a, b)        (Denk. 5.162)
        p2 = Ps(b) = Pch + rho*beta^2*Omega^2*(b^2 - rch^2)/2,   rho = Pch / (R*T)
    Basinc yalnizca r'ye bagli oldugu icin kirik/geri donen bir yuzeyde parca parca toplam,
    bas-son yaricaplariyla yapilan hesapla birebir aynidir.
    Isaret: akiskanin duvarin hangi tarafinda oldugu (akiskan_taraflari: yuzeylerden kurulan
    kapali cokgenin ici) ve r_bas -> r_bit yonu.

    ab = "akis" (varsayilan, AB_KAYNAGI): a ve b cavity'nin giris/cikis yaricaplarindan alinir
    (FLOWCAV RIN1/ROUT1, cav.out ELEMENT SUMMARY IN/OUT RADIUS ile ayni). Rotor icin TEK bir disk
    yuzu (a -> b) hesaplanir; yonu (+X / -X) rotor yuzeylerinin net yonunden gelir. Stator ayni sekilde.
    """
    if cs is None or cs.p_pa <= 0 or cs.t_k <= 0:
        return None
    yontem = yontem or KUVVET_YONTEMI
    ab = ab or AB_KAYNAGI
    w = cs.rpm * 2 * math.pi / 60.0
    a_iz = (cs.xk * w) ** 2 / (2 * R * cs.t_k)
    rho = yogunluk(cs, R)          # her chamber'in kendi P ve T degerinden
    kk = rho * cs.xk ** 2 * w ** 2
    rc = cs.r_ch_m if r_ch_m is None else r_ch_m
    noktalar = [(x, r) for _, _, xs, rs in geo["yuzeyler"] for x, r in zip(xs, rs)]
    if not noktalar:
        return None
    taraf = akiskan_taraflari(geo["yuzeyler"])
    sonuc = {"yuzey": [], "rotor": 0.0, "stator": 0.0, "rotor_alan": 0.0, "detay": [],
             "rho": rho, "beta": cs.xk, "omega": w, "p_ch": cs.p_pa, "r_ch": rc, "yontem": yontem}
    for no, ixn, xs, rs in geo["yuzeyler"]:
        if len(rs) < 2:
            sonuc["yuzey"].append((no, ixn, 0.0))
            continue
        s = taraf.get(no, 1.0)
        r_bas, r_bit = rs[0] * L, rs[-1] * L
        ra, rb = min(r_bas, r_bit), max(r_bas, r_bit)
        yon = 1.0 if r_bit > r_bas else -1.0
        if abs(r_bit - r_bas) < 1e-12:
            f, ps_b = 0.0, cs.p_pa + kk * (rb * rb - rc * rc) / 2
        elif yontem == "childs":
            ps_b = cs.p_pa + kk * (rb * rb - rc * rc) / 2
            f = s * yon * childs_kuvveti(ps_b, rho, cs.xk, w, ra, rb)
        else:
            ps_b = cs.p_pa * math.exp(a_iz * (rb * rb - rc * rc))
            f = s * _halka(cs.p_pa, a_iz, rc, r_bas, r_bit)
        alan = s * math.pi * (r_bit ** 2 - r_bas ** 2)
        sonuc["detay"].append({"yuzey": no, "ixn": ixn, "r_bas": r_bas, "r_bit": r_bit, "a": ra, "b": rb,
                               "ps_b": ps_b, "F": f, "isaret": s * yon})
        sonuc["yuzey"].append((no, ixn, f))
        if ixn > 0:
            sonuc["rotor"] += f
            sonuc["rotor_alan"] += alan
        else:
            sonuc["stator"] += f
    sonuc["ab"] = "yuzey"
    io = [r * L for _, _, r in geo.get("akis", []) if r > 0]
    if ab != "akis" or len(io) < 2 or max(io) - min(io) < 1e-12:
        if ab == "akis":
            sonuc["ab_not"] = "giriş/çıkış yarıçapı tek / eşit -> yüzey yöntemi kullanıldı"
        return sonuc
    # ---- giris/cikis yaricaplari (IN / OUT) ile Childs disk modeli
    ra, rb = min(io), max(io)
    ps_b = cs.p_pa + kk * (rb * rb - rc * rc) / 2
    if yontem == "childs":
        f_disk = childs_kuvveti(ps_b, rho, cs.xk, w, ra, rb)
    else:
        ps_b = cs.p_pa * math.exp(a_iz * (rb * rb - rc * rc))
        f_disk = _halka(cs.p_pa, a_iz, rc, ra, rb)
    yuzey_detay = sonuc["detay"]
    sonuc.update({"ab": "akis", "detay": [], "rotor": 0.0, "stator": 0.0, "rotor_alan": 0.0,
                  "yuzey_detay": yuzey_detay})
    for rotor in (True, False):
        grup = [d for d in yuzey_detay if (d["ixn"] > 0) == rotor]
        if not grup:
            continue
        # tarafin yonu: yuzeylerin net (isaretli) izdusum alanindan
        net = sum(d["isaret"] * (d["b"] ** 2 - d["a"] ** 2) for d in grup)
        yon = 1.0 if net >= 0 else -1.0
        f = yon * f_disk
        sonuc["detay"].append({"yuzey": ",".join(str(d["yuzey"]) for d in grup), "ixn": 1 if rotor else 0,
                               "r_bas": ra, "r_bit": rb, "a": ra, "b": rb, "ps_b": ps_b, "F": f,
                               "isaret": yon})
        if rotor:
            sonuc["rotor"] = f
            sonuc["rotor_alan"] = yon * math.pi * (rb * rb - ra * ra)
        else:
            sonuc["stator"] = f
    return sonuc


def kuvvet_ozeti(model, sonuclar, birim, yeni=None, r_ch=None):
    """{nchamb: cavity_kuvveti(...)} + toplam. r_ch: {nchamb: yeni rch [m]}"""
    L = UZUNLUK_M[birim]
    geo = geometri(model, yeni)
    out, top_r, top_s = {}, 0.0, 0.0
    for c in model.cavler:
        k = cavity_kuvveti(geo[c.nchamb], sonuclar.get(c.nchamb), L,
                           (r_ch or {}).get(c.nchamb))
        out[c.nchamb] = k
        if k:
            top_r += k["rotor"]
            top_s += k["stator"]
    return out, top_r, top_s


# ============================================================================
# Kaydirma
# ============================================================================
@dataclass
class Degisiklik:
    adres: tuple
    konum: str
    tok: Tok
    eski: float
    yeni: float
    tur: str = "cavity"         # cavity / eleman / komsu


class Kaydirma:
    """
    chler : tasinan cavity'ler (NCHAMB kumesi)
    phi   : r -> r' (dosya biriminde)
    dx    : eksenel oteleme (dosya biriminde)
    """

    def __init__(self, chler, phi, dx=0.0, aciklama="", akis_filtresi=None):
        self.chler = set(chler)
        self.phi = phi
        self.dx = dx
        self.aciklama = aciklama
        # yuzeyler: None = secili cavity'lerin tum yuzeyleri; yoksa {(nchamb, yuzey_no)}
        self.yuzeyler = None
        # akis_tasi: cavity giris/cikis yaricaplari (RIN/ROUT), bagli eleman ve komsu degerleri tasinsin mi
        self.akis_tasi = True
        # akis_filtresi(r) -> True ise akis/eleman yaricapi tasinir (None: hepsi)
        self.akis_filtresi = akis_filtresi
        # nokta duzenleme: {tok.bas: yeni deger} (SURF X/R), hedef: noktasi elle tasinan cavity'ler
        self.nokta = None
        self.hedef = set()
        self.bagli = 0

    def akis_phi(self, r):
        if self.akis_filtresi is None or self.akis_filtresi(r):
            return self.phi(r)
        return r

    @classmethod
    def oteleme(cls, chler, dx=0.0, dr=0.0):
        return cls(chler, lambda r: r + dr, dx, f"Cavity kaydırma: ΔX = {dx:g}, ΔR = {dr:g}")

    @classmethod
    def noktalar(cls, model, hareketler, bagla=True, tol=1e-3, tol_akis=0.024):
        """
        Nokta duzenleme. hareketler: {(nchamb, yuzey_no, nokta_indeksi): (x, r)} (dosya biriminde).
        bagla: eski konumu ayni olan diger yuzey noktalari (ortak koseler, komsu cavity dahil) birlikte tasinir.
        Bir yuzeyin UC noktasinin yaricapi degisirse, o yaricaptaki akis sinirlari (RIN1/ROUT1, bagli
        eleman, komsu cavity) da ayni miktarda kayar (kapsam ayarina gore).
        """
        harita, bagli, uclar, chler = nokta_haritasi(model, hareketler, bagla, tol)
        kaymalar = []
        for r0, rn in uclar:
            if not any(abs(r0 - a) <= 1e-12 for a, _ in kaymalar):
                kaymalar.append((r0, rn))

        def phi(r):
            for r0, rn in kaymalar:
                if abs(r - r0) <= tol_akis:
                    return r + (rn - r0)
            return r

        n = len(hareketler)
        acik = f"Nokta düzenleme: {n} nokta taşındı" + (f" (+{bagli} ortak köşe)" if bagli else "")
        k = cls(chler, phi, 0.0, aciklama=acik)
        k.nokta = harita
        k.hedef = {ch for ch, _, _ in hareketler}
        k.bagli = bagli
        return k

    @classmethod
    def sinir(cls, model, chler, b_eski, b_yeni, tol=0.024, yontem="sinir"):
        """
        b_eski sinir yaricapini b_yeni'ye tasir. Akis/eleman yaricaplarindan yalnizca sinirdakiler
        (|r - b_eski| <= tol) tasinir; orifis, seal vb. yaricaplar yerinde kalir.

        yontem = "sinir"  (varsayilan): yuzeylerde de YALNIZCA sinirdaki noktalar (|r - b_eski| <= tol)
                 ayni miktarda tasinir; diger noktalar yerinde kalir. Yeni sinirin gectigi bant icinde
                 kalan noktalar (sinirin yeni yerini asacak olanlar) yeni sinira itilir (k.itilen).
        yontem = "esnet"  : secili cavity'lerin yuzeyleri dogrusal esnetilir; cavity'lerin en alt ve en
                 ust noktalari sabit kalir (dikkat: en ust nokta cavity'nin bittigi yer olmayabilir).
        """
        d = b_yeni - b_eski
        if yontem == "esnet":
            alt, ust = [], []
            for ch in chler:
                lo, hi = model.cav[ch].r_aralik()
                if lo < b_eski - 1e-9:
                    alt.append(lo)
                if hi > b_eski + 1e-9:
                    ust.append(hi)
            a = min(alt) if alt else None
            c = max(ust) if ust else None
            if a is not None and b_yeni <= a:
                raise ValueError(f"Yeni sınır yarıçapı ({b_yeni:g}), alttaki cavity'nin sabit kalan iç ucundan "
                                 f"({a:g}) büyük olmalı.")
            if c is not None and b_yeni >= c:
                raise ValueError(f"Yeni sınır yarıçapı ({b_yeni:g}), üstteki cavity'nin sabit kalan dış ucundan "
                                 f"({c:g}) küçük olmalı.")

            def phi(r):
                if r <= b_eski:
                    if a is None:
                        return r + d
                    return r if r <= a else a + (r - a) * (b_yeni - a) / (b_eski - a)
                if c is None:
                    return r + d
                return r if r >= c else c - (c - r) * (c - b_yeni) / (c - b_eski)

            acik = (f"Sınır taşıma (doğrusal esnet): {b_eski:g} -> {b_yeni:g}  (sabit kalan uçlar: "
                    f"{'-' if a is None else f'{a:g}'} / {'-' if c is None else f'{c:g}'})")
            k = cls(chler, phi, 0.0, akis_filtresi=lambda r: abs(r - b_eski) <= tol, aciklama=acik)
            k.bant = None
            return k

        lo_b, hi_b = sorted((b_eski, b_yeni))

        def phi(r):
            if abs(r - b_eski) <= tol:
                return r + d                       # sinirdaki nokta: aynen tasinir
            if lo_b < r < hi_b:
                return b_yeni                      # yeni sinirin gectigi bantta: sinira itilir
            return r                               # digerleri yerinde

        k = cls(chler, phi, 0.0, akis_filtresi=lambda r: abs(r - b_eski) <= tol,
                aciklama=f"Sınır taşıma (sadece sınırdaki noktalar): {b_eski:g} -> {b_yeni:g}")
        k.bant = (b_eski, b_yeni, tol)
        return k


def nokta_haritasi(model, hareketler, bagla=True, tol=1e-3):
    """
    hareketler: {(nchamb, yuzey_no, i): (x, r)} -> (harita {tok.bas: deger}, bagli nokta sayisi,
    uc noktalarin yaricap kaymalari [(r_eski, r_yeni)], etkilenen cavity'ler).
    """
    harita, uclar, chler, bagli = {}, [], set(), 0
    tum = [(c.nchamb, y, j) for c in model.cavler for y in c.yuzeyler for j in range(min(len(y.x), len(y.r)))]
    for (ch, sno, i), (xn, rn) in hareketler.items():
        y = model.cav[ch].yuzeyler[sno - 1]
        x0, r0 = y.x[i].deger, y.r[i].deger
        hedefler = [(ch, y, i)]
        if bagla:
            for c2, y2, j in tum:
                if (c2, y2.no, j) == (ch, sno, i) or (c2, y2.no, j) in hareketler:
                    continue
                if abs(y2.x[j].deger - x0) <= tol and abs(y2.r[j].deger - r0) <= tol:
                    hedefler.append((c2, y2, j))
                    bagli += 1
        for c2, y2, j in hedefler:
            harita[y2.x[j].bas] = xn
            harita[y2.r[j].bas] = rn
            chler.add(c2)
            if (j == 0 or j == len(y2.r) - 1) and abs(rn - r0) > 1e-12:
                uclar.append((r0, rn))
    return harita, bagli, uclar, chler


def sinir_cavityleri(model, b, birim):
    """b yaricapina kenariyla degen cavity'ler (varsayilan secim)."""
    tol = ESLESME_TOL_M / UZUNLUK_M[birim]
    out = []
    for c in model.cavler:
        lo, hi = c.r_aralik()
        if abs(lo - b) <= tol or abs(hi - b) <= tol:
            out.append(c.nchamb)
        elif any(abs(t.deger - b) <= tol for t in c.rin + c.rout):
            out.append(c.nchamb)
    return out


def sinir_adaylari(model):
    """Akis yaricaplari: [(r, aciklama)] - sinir tasima icin secim listesi."""
    d = {}
    for c in model.cavler:
        for yon, e, t in c.akislar():
            d.setdefault(round(t.deger, 6), []).append(f"CH{c.nchamb} {'giriş' if yon == 'IN' else 'çıkış'} el{e}")
    return [(r, ", ".join(v)) for r, v in sorted(d.items())]


def degisiklikleri_hesapla(model, kay, eleman_guncelle=True, komsu_guncelle=True):
    """Kaydirmanin dosyada degistirecegi tum degerler -> [Degisiklik], uyarilar."""
    dlar, uyarilar, goruldu = [], [], set()

    def ekle(adres, konum, tok, yeni, tur):
        if tok.bas in goruldu:
            return
        goruldu.add(tok.bas)
        if abs(yeni - tok.deger) > 1e-12:
            dlar.append(Degisiklik(adres, konum, tok, tok.deger, yeni, tur))

    nokta = getattr(kay, "nokta", None)
    if nokta is not None:                     # nokta duzenleme: yalnizca tasinan / bagli noktalar
        for c in model.cavler:
            for y in c.yuzeyler:
                for ad, liste in (("X", y.x), ("R", y.r)):
                    for i, t in enumerate(liste):
                        if t.bas in nokta:
                            ekle(("SURF", c.nchamb, y.no, ad, i), f"CH{c.nchamb} SURF{y.no} {ad}[{i + 1}]", t,
                                 nokta[t.bas], "cavity" if c.nchamb in kay.hedef else "komsu")
    for ch in sorted(kay.chler):
        c = model.cav[ch]
        for y in (c.yuzeyler if nokta is None else ()):
            if kay.yuzeyler is not None and (ch, y.no) not in kay.yuzeyler:
                continue
            for i, t in enumerate(y.x):
                ekle(("SURF", ch, y.no, "X", i), f"CH{ch} SURF{y.no} X[{i + 1}]", t, t.deger + kay.dx, "cavity")
            for i, t in enumerate(y.r):
                ekle(("SURF", ch, y.no, "R", i), f"CH{ch} SURF{y.no} R[{i + 1}]", t, kay.phi(t.deger), "cavity")
            for i, t in enumerate(y.rb):
                ekle(("SURF", ch, y.no, "RB", i), f"CH{ch} SURF{y.no} RB[{i + 1}]", t, kay.phi(t.deger), "cavity")
        if not kay.akis_tasi:
            continue
        tur = "cavity" if nokta is None or ch in kay.hedef else "komsu"   # ortak köşeden etkilenen komşu
        for i, t in enumerate(c.rin):
            ekle(("FLOWCAV", ch, "RIN1", i), f"CH{ch} RIN1[{i + 1}] (el{c.win[i] if i < len(c.win) else '?'})",
                 t, kay.akis_phi(t.deger), tur)
        for i, t in enumerate(c.rout):
            ekle(("FLOWCAV", ch, "ROUT1", i), f"CH{ch} ROUT1[{i + 1}] (el{c.wout[i] if i < len(c.wout) else '?'})",
                 t, kay.akis_phi(t.deger), tur)

    degisen_el = {}          # eleman -> {eski deger: yeni deger}
    if not kay.akis_tasi:
        eleman_guncelle = komsu_guncelle = False
    elif eleman_guncelle:
        for e in model.bagli_elemanlar(kay.chler):
            el = model.elemanlar.get(e)
            for ad, t in model.eleman_yaricap_toklari(e, kay.chler):
                yeni = kay.akis_phi(t.deger)
                ekle(("EL", e, ad), f"El{e} {el.tip} {ad}", t, yeni, "eleman")
                degisen_el.setdefault(e, {})[t.deger] = yeni
    if kay.akis_tasi and not eleman_guncelle:
        for ch in kay.chler:
            for yon, e, t in model.cav[ch].akislar():
                degisen_el.setdefault(e, {})[t.deger] = kay.akis_phi(t.deger)

    if komsu_guncelle:
        for c in model.cavler:
            if c.nchamb in kay.chler:
                continue
            for i, (yon, e, t) in enumerate(c.akislar()):
                for eski, yeni in degisen_el.get(e, {}).items():
                    if abs(t.deger - eski) < 1e-6 and abs(yeni - eski) > 1e-9:
                        k = i if yon == "IN" else i - len(c.win)
                        ad = "RIN1" if yon == "IN" else "ROUT1"
                        ekle(("FLOWCAV", c.nchamb, ad, k),
                             f"CH{c.nchamb} {ad}[{k + 1}] (el{e}) [komsu]", t, yeni, "komsu")
                        uyarilar.append(f"Komşu CH{c.nchamb}: el{e} {ad} {eski:g} -> {yeni:g} yapıldı, "
                                        f"ama bu cavity'nin yüzeyleri taşınmadı. Geometriyi kontrol edin.")
    for d in dlar:
        if d.adres[0] in ("SURF", "FLOWCAV") and d.adres[3 if d.adres[0] == "SURF" else 2] != "X" \
                and d.yeni <= 0:
            uyarilar.append(f"{d.konum}: yarıçap sıfır ya da negatif oluyor!")
    return dlar, uyarilar


def _formatla(tok, metin, yeni):
    eski_txt = metin[tok.bas:tok.son]
    ondalik = len(eski_txt.split(".")[1]) if "." in eski_txt and "e" not in eski_txt.lower() else 7
    if not tok.sabit:                          # namelist: gerekirse hassasiyeti artir
        ondalik = max(ondalik, 3)
        while ondalik < 5 and abs(round(yeni, ondalik) - yeni) > 5e-7:
            ondalik += 1
    txt = f"{yeni:.{ondalik}f}"
    if txt.startswith("-") and float(txt) == 0:
        txt = txt[1:]
    return txt


def metne_uygula(metin, degisiklikler):
    """Degisiklikleri metne uygular (sondan basa). Sabit kolonlarda hizayi korur."""
    for d in sorted(degisiklikler, key=lambda d: d.tok.bas, reverse=True):
        t = d.tok
        txt = _formatla(t, metin, d.yeni)
        bas, son = t.bas, t.son
        fazla = len(txt) - (son - bas)
        if fazla < 0:
            txt = " " * (-fazla) + txt
        elif fazla > 0:
            once = metin[:bas]
            bosluk = len(once) - len(once.rstrip(" "))
            if bosluk - 1 >= fazla:
                bas -= fazla
            elif t.sabit:
                raise ValueError(f"{d.konum}: yeni değer ({txt}) .flo'daki sabit genişlikli kolona sığmıyor.")
        metin = metin[:bas] + txt + metin[son:]
    return metin


def dogrula(metin, degisiklikler):
    """Yazilan metni tekrar okuyup her degisikligi adresinden kontrol eder."""
    m = Model(metin)
    hatali = []
    for d in degisiklikler:
        try:
            v = m.adres_tok(d.adres).deger
        except (KeyError, IndexError):
            hatali.append(f"{d.konum}: yazılan dosyada bulunamadı")
            continue
        if abs(v - d.yeni) > 1e-5 * max(1.0, abs(d.yeni)):
            hatali.append(f"{d.konum}: {v} != {d.yeni}")
    return hatali


def onizleme(model, sonuclar, birim, kay, eleman_guncelle=True, komsu_guncelle=True, haric=None):
    """
    Kaydirma tahmini: degisiklikler, uyarilar, eski/yeni kuvvetler ve yeni geometri.
    haric: kullanicinin yazilmasini istemedigi degerler {tok.bas}. Bunlar ne dosyaya yazilir
    ne de tahmine girer ("hepsi" listesinde durur, "haric" ile isaretli).
    """
    hepsi, uyarilar = degisiklikleri_hesapla(model, kay, eleman_guncelle, komsu_guncelle)
    haric = set(haric or ())
    dlar = [d for d in hepsi if d.tok.bas not in haric]
    n_haric = len(hepsi) - len(dlar)
    if n_haric:
        turler = sorted({d.tur for d in hepsi if d.tok.bas in haric})
        adlar = {"cavity": "cavity", "eleman": "bağlı eleman", "komsu": "komşu cavity"}
        uyarilar.insert(0, f"{n_haric} değeri yazılmayacak şekilde işaretlediniz ({', '.join(adlar[x] for x in turler)}). "
                           f"Cavity ile bağlı eleman/komşu yarıçapları arasında tutarsızlık kalabilir; "
                           f"kaydettikten sonra Model sekmesindeki eşleştirme tablosunu kontrol edin.")
    bant = getattr(kay, "bant", None)
    if bant:
        b0, b1, tl = bant
        lo_b, hi_b = sorted((b0, b1))
        itilen = [d.konum for d in hepsi if d.adres[0] == "SURF" and d.adres[3] == "R"
                  and abs(d.eski - b0) > tl and lo_b < d.eski < hi_b]
        if itilen:
            uyarilar.append(f"Yeni sınır {len(itilen)} yüzey noktasını geçiyordu; bu noktalar yeni sınıra "
                            f"({b1:g}) itildi: {', '.join(itilen[:6])}{' ...' if len(itilen) > 6 else ''}")
        for ch in kay.chler:
            for yon, e, tk in model.cav[ch].akislar():
                if abs(tk.deger - b0) > tl and lo_b < tk.deger < hi_b:
                    uyarilar.append(f"CH{ch} {'giriş' if yon == 'IN' else 'çıkış'} yarıçapı (el{e}, r = {tk.deger:g}) "
                                    f"yeni sınırın öbür tarafında kalıyor; sınırı bu kadar taşımak akış yolunu "
                                    f"bozar.")
    yeni = {d.tok.bas: d.yeni for d in dlar}
    L = UZUNLUK_M[birim]
    r_ch = {}
    for ch in (kay.chler if kay.akis_tasi else ()):
        cs = sonuclar.get(ch)
        if cs and cs.r_ch_m > 0:
            r_ch[ch] = kay.phi(cs.r_ch_m / L) * L
    eski_k, eski_r, eski_s = kuvvet_ozeti(model, sonuclar, birim)
    yeni_k, yeni_r, yeni_s = kuvvet_ozeti(model, sonuclar, birim, yeni, r_ch)
    # cavity ortusme kontrolu (komsu yuzey araliklari)
    geo = geometri(model, yeni)
    for ch in kay.chler:
        lo, hi = _geo_aralik(geo[ch])
        for c in model.cavler:
            if c.nchamb in kay.chler:
                continue
            lo2, hi2 = _geo_aralik(geo[c.nchamb])
            xlo, xhi = _geo_x(geo[ch])
            xlo2, xhi2 = _geo_x(geo[c.nchamb])
            if min(hi, hi2) - max(lo, lo2) > 1e-3 and min(xhi, xhi2) - max(xlo, xlo2) > 1e-3:
                ort_eski = _ortusme(geometri(model)[ch], geometri(model)[c.nchamb])
                ort_yeni = _ortusme(geo[ch], geo[c.nchamb])
                if ort_yeni > ort_eski + 1e-6:
                    uyarilar.append(f"CH{ch} kaydırıldıktan sonra CH{c.nchamb} ile üst üste biniyor olabilir "
                                    f"(geometriyi kontrol edin).")
    return {"degisiklikler": dlar, "hepsi": hepsi, "haric": haric & {d.tok.bas for d in hepsi},
            "uyarilar": uyarilar, "eski": eski_k, "yeni": yeni_k,
            "eski_rotor": eski_r, "yeni_rotor": yeni_r, "eski_stator": eski_s,
            "yeni_stator": yeni_s, "geo_yeni": geo, "yeni_degerler": yeni}


def _geo_aralik(g):
    rs = [r for _, _, _, rr in g["yuzeyler"] for r in rr]
    return (min(rs), max(rs)) if rs else (0, 0)


def _geo_x(g):
    xs = [x for _, _, xx, _ in g["yuzeyler"] for x in xx]
    return (min(xs), max(xs)) if xs else (0, 0)


def _ortusme(g1, g2):
    (a1, b1), (a2, b2) = _geo_aralik(g1), _geo_aralik(g2)
    (c1, d1), (c2, d2) = _geo_x(g1), _geo_x(g2)
    return max(0.0, min(b1, b2) - max(a1, a2)) * max(0.0, min(d1, d2) - max(c1, c2))


def tarama(model, sonuclar, birim, kurucu, degerler, eleman_guncelle=True, komsu_guncelle=True):
    """kurucu(deger) -> Kaydirma.  Donus: [(deger, rotor_toplam, {ch: rotor})]"""
    out = []
    for v in degerler:
        kay = kurucu(v)
        o = onizleme(model, sonuclar, birim, kay, eleman_guncelle, komsu_guncelle)
        out.append((v, o["yeni_rotor"], {ch: (k["rotor"] if k else None) for ch, k in o["yeni"].items()},
                    o["yeni_stator"]))
    return out


# ============================================================================
# Komut satiri
# ============================================================================
def _main():
    import argparse
    import os
    import sys
    ap = argparse.ArgumentParser(description="Cavity eslestirme + eksenel kuvvet ozeti")
    ap.add_argument("flo")
    ap.add_argument("cavout", nargs="?")
    ap.add_argument("--birim", choices=list(UZUNLUK_M), default=None)
    ap.add_argument("--yontem", choices=list(YONTEMLER), default="childs")
    ap.add_argument("--ab", choices=list(AB_KAYNAKLARI), default="akis",
                    help="a, b: akis = cavity IN/OUT yaricaplari, yuzey = yuzey baslangic/bitis")
    ap.add_argument("--detay", action="store_true", help="yuzey parcasi bazinda a, b, Ps(b), F")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    global KUVVET_YONTEMI
    KUVVET_YONTEMI = a.yontem
    global AB_KAYNAGI
    AB_KAYNAGI = a.ab
    model = Model.oku(a.flo)
    cavout = a.cavout
    if not cavout:
        aday = os.path.splitext(a.flo)[0] + ".cav.out"
        cavout = aday if os.path.exists(aday) else None
    sonuclar = cavout_oku(cavout) if cavout else {}
    birim, acik = (a.birim, "elle secildi") if a.birim else birim_tespit(model, sonuclar)
    print(f"Birim: {acik}\n")
    satirlar, uyarilar = kontrol(model, sonuclar, birim)
    k, top_r, top_s = kuvvet_ozeti(model, sonuclar, birim)
    print(f"{'CH':>4} {'Ad':<8} {'r_ic':>7} {'r_dis':>7} {'XK':>6} {'P[MPa]':>10} {'T[K]':>7}"
          f" {'Rotor Fx[N]':>13} {'Stator Fx[N]':>13}")
    for c in model.cavler:
        cs = sonuclar.get(c.nchamb)
        lo, hi = c.r_aralik()
        kk = k.get(c.nchamb)
        print(f"{c.nchamb:>4} {c.ad:<8} {lo:7.3f} {hi:7.3f} "
              f"{(cs.xk if cs else 0):6.3f} {(cs.p_pa / 1e6 if cs else 0):10.6f} {(cs.t_k if cs else 0):7.1f}"
              f" {(kk['rotor'] if kk else 0):13.1f} {(kk['stator'] if kk else 0):13.1f}")
    print(f"{'TOPLAM':>50} {top_r:13.1f} {top_s:13.1f}   ({YONTEMLER[KUVVET_YONTEMI]})\n")
    if a.detay:
        for c in model.cavler:
            kk = k.get(c.nchamb)
            if not kk:
                continue
            print(f"CH{c.nchamb}: Pch={kk['p_ch']:.1f} Pa  rch={kk['r_ch'] * 1000:.2f} mm  rho={kk['rho']:.4f} kg/m3"
                  f"  beta={kk['beta']:.4f}  omega={kk['omega']:.2f} rad/s")
            for d in kk["detay"]:
                print(f"   SURF{d['yuzey']} {'rotor ' if d['ixn'] > 0 else 'stator'} a={d['a'] * 1000:8.3f} mm"
                      f"  b={d['b'] * 1000:8.3f} mm  Ps(b)={d['ps_b']:12.1f} Pa  isaret={d['isaret']:+.0f}"
                      f"  F={d['F']:11.2f} N")
        print()
    print(f"{'CH':>4} {'Yon':<4} {'El':>3} {'Tip':<15} {'FLOWCAV':>8} {'cav.out':>8} {'Eleman':>8}  Durum")
    for s in satirlar:
        f = lambda v: f"{v:8.3f}" if v is not None else f"{'-':>8}"
        print(f"{s['ch']:>4} {s['yon']:<4} {s['eleman']:>3} {s['tip']:<15} {f(s['r_flowcav'])} "
              f"{f(s['r_cavout'])} {f(s['r_eleman'])}  {s['durum']}")
    if uyarilar:
        print("\nUyarilar:")
        for u in uyarilar:
            print("  - " + u)


if __name__ == "__main__":
    _main()
