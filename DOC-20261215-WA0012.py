"""
Cavity Bükücü - cavity kaydırma / sınır taşıma + eksenel kuvvet tahmini (tkinter arayüzü).

Çalıştır:  py cavity_gui.py

Sekmeler
--------
1) Model ve Eşleştirme : .flo + .cav.out yüklenir. Her cavity için β (XK), basınç, sıcaklık,
                         windage, rotor/stator eksenel kuvveti. Seçili cavity'nin giriş/çıkış
                         yarıçapları ($FLOWCAV <-> cav.out <-> eleman) ve yüzey yüzey kuvvet hesabı
                         (Childs Denk. 5.162). Sağda X-R kesit çizimi (tıkla = seç).
2) Cavity Kaydırma     : a) Cavity'yi kaydır : seçili cavity'ler ΔX / ΔR kadar ötelenir.
                         b) Sınırı taşı      : iki cavity arasındaki akış yarıçapı (ör. 4.80) yeni
                                               değere taşınır, iki taraftaki yüzeyler esner.
                         Kapsam: sadece cavity / + bağlı elemanlar / + komşu cavity. Önizlemede her
                         değer tek tek yazılmayacak şekilde işaretlenebilir. "Kaydet" aynı .flo'yu
                         günceller ve geri okuyarak doğrular; "Geri al" önceki içeriğe döndürür.
3) Duyarlılık Taraması : ΔR ya da sınır yarıçapı bir aralıkta taranır -> rotor eksenel kuvveti grafiği.
4) Sonuç Karşılaştırma : önceki ve yeni (.flo + .cav.out) -> cavity başına gerçek değişim.

Bütün uzunluklar .flo'nun kendi biriminde gösterilir ve yazılır (Otomatik: cav.out ile bulunur).
Hesaplar cavity_model.py'den gelir (aynı klasörde olmalı).
"""

import json
import os
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, simpledialog, ttk

import cavity_model as cm

ROTOR_RENK = "#d9480f"
STATOR_RENK = "#495057"
ONIZLEME_RENK = "#2b8a3e"
IN_RENK = "#1c7ed6"
OUT_RENK = "#9c36b5"
REHBER_ZEMIN = "#e7f5ff"
REHBER_YAZI = "#1864ab"
BILGI_YAZI = "#1f4e79"

BIRIM_SECENEK = {"Otomatik (cav.out ile bul)": "Otomatik", "inç (in)": "in", "metre (m)": "m",
                 "milimetre (mm)": "mm"}
# Gösterim birimleri: cav.out'ta ENG yazıyorsa ENG, SI yazıyorsa SI (hesap içeride hep SI)
BIRIM_SISTEMI = {
    "SI": {"P": "MPa", "dP": "kPa", "F": "N", "L": "mm", "rho": "kg/m³"},
    "ENG": {"P": "psia", "dP": "psi", "F": "lbf", "L": "in", "rho": "lbm/ft³"}}
KAT = {"MPa": 1e6, "kPa": 1e3, "psia": 6894.757293168, "psi": 6894.757293168, "N": 1.0,
       "lbf": 4.4482216152605, "mm": 1e-3, "in": 0.0254, "kg/m³": 1.0, "lbm/ft³": 16.01846337396}
FMT = {"MPa": "{:.6f}", "kPa": "{:+.2f}", "psia": "{:.4f}", "psi": "{:+.3f}", "mm": "{:.3f}", "in": "{:.4f}",
       "kg/m³": "{:.4f}", "lbm/ft³": "{:.5f}"}
G = dict(BIRIM_SISTEMI["SI"], sistem="SI")       # aktif gösterim birimleri


def gosterim_ayarla(sistem):
    G.clear()
    G.update(BIRIM_SISTEMI[sistem], sistem=sistem)


def bas_(pa, fark=False):
    """Basınç [Pa] -> gösterim birimi (fark=True: ΔP birimi)."""
    if pa is None:
        return "-"
    b = G["dP" if fark else "P"]
    return FMT[b].format(pa / KAT[b])


def uz_(m):
    """Uzunluk [m] -> gösterim birimi."""
    return "-" if m is None else FMT[G["L"]].format(m / KAT[G["L"]])


def rho_(v):
    return "-" if v is None else FMT[G["rho"]].format(v / KAT[G["rho"]])


DOSYA = {"birim": "in"}                          # .flo'nun kendi uzunluk birimi (yazma bu birimde)


def r_g(v, birim=None):
    """.flo biriminde uzunluk -> gösterim birimi (sayı)."""
    return v * cm.UZUNLUK_M[birim or DOSYA["birim"]] / KAT[G["L"]]


def r_d(v):
    """Gösterim biriminde uzunluk -> .flo birimi (sayı)."""
    return v * KAT[G["L"]] / cm.UZUNLUK_M[DOSYA["birim"]]


def r_(v, birim=None):
    """.flo biriminde uzunluk -> gösterim biriminde metin."""
    return "-" if v is None else FMT[G["L"]].format(r_g(v, birim))


def geo_g(geo, birim=None):
    """cm.geometri() çıktısını (.flo birimi) gösterim birimine çevirir."""
    if not geo:
        return geo
    return {ch: dict(g, yuzeyler=[(no, ixn, [r_g(x, birim) for x in xs], [r_g(r, birim) for r in rs])
                                  for no, ixn, xs, rs in g["yuzeyler"]],
                     akis=[(yon, e, r_g(r, birim)) for yon, e, r in g["akis"]])
            for ch, g in geo.items()}


def baslik_metni(b, birim):
    for k in ("P", "dP", "F", "L", "rho"):
        b = b.replace("{" + k + "}", G[k])
    return b.replace("{b}", birim)


TUR_ADI = {"cavity": "cavity", "eleman": "bağlı eleman", "komsu": "komşu cavity"}
YON_ADI = {"IN": "Giriş", "OUT": "Çıkış"}


# ============================================================================
# Yardımcılar
# ============================================================================
def agac(master, kolonlar, yukseklik=8):
    """kolonlar: [(anahtar, başlık, genişlik)] -> (frame, treeview). Başlıktaki {b} = birim."""
    f = ttk.Frame(master)
    t = ttk.Treeview(f, columns=[k for k, _, _ in kolonlar], show="headings", height=yukseklik)
    for k, b, w in kolonlar:
        t.heading(k, text=baslik_metni(b, "-"))
        t.column(k, width=w, minwidth=30, stretch=False, anchor="e")
    if kolonlar:
        t.column(kolonlar[-1][0], stretch=True, anchor="w")
    ys = ttk.Scrollbar(f, orient="vertical", command=t.yview)
    xs = ttk.Scrollbar(f, orient="horizontal", command=t.xview)
    t.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    t.grid(row=0, column=0, sticky="nsew")
    ys.grid(row=0, column=1, sticky="ns")
    xs.grid(row=1, column=0, sticky="ew")
    f.grid_rowconfigure(0, weight=1)
    f.grid_columnconfigure(0, weight=1)
    t.tag_configure("uyari", foreground="#c92a2a")
    t.tag_configure("toplam", font=("Segoe UI", 10, "bold"), background="#f1f3f5")
    t.tag_configure("secili", background="#fff3bf")
    t.tag_configure("haric", foreground="#adb5bd")
    t._kolonlar = kolonlar
    return f, t


def basliklari_guncelle(t, birim):
    for k, b, _ in t._kolonlar:
        t.heading(k, text=baslik_metni(b, birim))


def sol_hizala(t, *anahtarlar):
    for k in anahtarlar:
        t.column(k, anchor="w")


def rehber(master, metin):
    """Sekmenin üstündeki kısa 'nasıl kullanılır' kutusu."""
    f = tk.Frame(master, bg=REHBER_ZEMIN)
    lb = tk.Label(f, text=metin, bg=REHBER_ZEMIN, fg=REHBER_YAZI, justify="left", anchor="w",
                  font=("Segoe UI", 9), wraplength=900)
    lb.pack(fill="x", padx=10, pady=6)
    f.bind("<Configure>", lambda e: lb.configure(wraplength=max(300, e.width - 30)))
    return f


class Ipucu:
    """Fareyle üzerine gelince açıklama gösterir."""

    def __init__(self, w, metin):
        self.w, self.metin, self.pen, self.zaman = w, metin, None, None
        w.bind("<Enter>", self._bekle, add="+")
        w.bind("<Leave>", self._gizle, add="+")
        w.bind("<ButtonPress>", self._gizle, add="+")

    def _bekle(self, _e):
        self.zaman = self.w.after(450, self._goster)

    def _goster(self):
        if self.pen:
            return
        x = self.w.winfo_rootx() + 12
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.pen = tk.Toplevel(self.w)
        self.pen.wm_overrideredirect(True)
        self.pen.wm_geometry(f"+{x}+{y}")
        tk.Label(self.pen, text=self.metin, justify="left", bg="#fffbe6", fg="#212529",
                 relief="solid", borderwidth=1, font=("Segoe UI", 9), wraplength=420,
                 padx=6, pady=4).pack()

    def _gizle(self, _e=None):
        if self.zaman:
            self.w.after_cancel(self.zaman)
            self.zaman = None
        if self.pen:
            self.pen.destroy()
            self.pen = None


def ipucu(w, metin):
    Ipucu(w, metin)
    return w


class KaydirilabilirCerceve(ttk.Frame):
    """Dikeyde kaydırılabilen panel (içerik ekrana sığmazsa fare tekerleğiyle kaydırılır)."""

    def __init__(self, master, genislik=340, **kw):
        super().__init__(master, **kw)
        self.cv = tk.Canvas(self, highlightthickness=0, width=genislik)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.ic = ttk.Frame(self.cv)
        self._p = self.cv.create_window((0, 0), window=self.ic, anchor="nw")
        self.cv.configure(yscrollcommand=sb.set)
        self.cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.ic.bind("<Configure>", lambda _e: self._boyut())
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self._p, width=e.width))
        self.ic.bind("<Enter>", lambda _e: self.cv.bind_all("<MouseWheel>", self._teker))
        self.ic.bind("<Leave>", lambda _e: self.cv.unbind_all("<MouseWheel>"))

    def _boyut(self):
        self.cv.configure(scrollregion=self.cv.bbox("all"))
        self.cv.configure(width=self.ic.winfo_reqwidth())

    def _teker(self, e):
        if self.ic.winfo_reqheight() > self.cv.winfo_height():
            self.cv.yview_scroll(int(-e.delta / 120), "units")


def sayi(entry, ad):
    txt = entry.get().strip().replace(",", ".")
    try:
        return float(txt)
    except ValueError:
        raise ValueError(f"'{ad}' kutusuna geçerli bir sayı yazın.")


def f_(v, fmt="{:.1f}"):
    return "-" if v is None else fmt.format(v)


def kuv(v, isaretli=False):
    """Kuvvet [N] -> gösterim birimi (N / lbf): binlik ayraçlı, 1 ondalık."""
    if v is None:
        return "-"
    v = v / KAT[G["F"]]
    return (f"{v:+,.1f}" if isaretli else f"{v:,.1f}").replace(",", " ")


def dosya_sor(var, baslik, tipler):
    yol = filedialog.askopenfilename(title=baslik, filetypes=tipler + [("Tüm dosyalar", "*.*")])
    if yol:
        var.set(yol)
    return yol


def cavout_tahmin(flo):
    aday = os.path.splitext(flo)[0] + ".cav.out"
    return aday if os.path.exists(aday) else ""


# ============================================================================
# X-R kesit çizimi
# ============================================================================
class GeoCanvas(tk.Canvas):
    def __init__(self, master, tikla=None, **kw):
        super().__init__(master, bg="white", highlightthickness=0, **kw)
        self.tikla = tikla
        self.geo, self.secili, self.onizleme, self.birim = {}, set(), None, "in"
        self.baslik = ""
        self._merkez = {}
        # nokta düzenleme
        self.tutamac = []            # [(i, x, r)] sürüklenebilir noktalar (gösterim biriminde)
        self.secili_yuzey = None     # (nchamb, yuzey_no): kalın çizilir
        self.surukle_cb = self.birak_cb = self.yuzey_sec_cb = None
        self._surukle = None         # sürüklenen tutamaç indeksi
        self._olcek = None           # (x0, x1, r0, r1, s, ox, oy); sürüklerken sabit tutulur
        self._yuzey_px = []          # [(ch, no, X, Y)] ekrandaki yüzey noktaları
        self._tutamac_px = []
        self.bind("<Configure>", lambda _e: self._ciz())
        self.bind("<Button-1>", self._tiklandi)
        self.bind("<B1-Motion>", self._suruklendi)
        self.bind("<ButtonRelease-1>", self._birakildi)

    def goster(self, geo, secili=(), onizleme=None, birim="in", baslik=""):
        self.geo, self.secili, self.onizleme = geo or {}, set(secili), onizleme
        self.birim, self.baslik = birim, baslik
        self._ciz()

    def _ters(self, X, Y):
        x0, _, r0, _, s, ox, oy = self._olcek
        return x0 + (X - ox) / s, r0 + (oy - Y) / s

    def _tiklandi(self, e):
        if self.surukle_cb is not None and self._olcek:          # nokta düzenleme modu
            yakin = [(abs(X - e.x) + abs(Y - e.y), i) for i, X, Y in self._tutamac_px]
            if yakin and min(yakin)[0] <= 12:
                self._surukle = min(yakin)[1]
                self.configure(cursor="fleur")
                return
            if self.yuzey_sec_cb and self._yuzey_px:
                d, ch, no = min(((X - e.x) ** 2 + (Y - e.y) ** 2, ch, no) for ch, no, X, Y in self._yuzey_px)
                if d <= 20 ** 2:
                    self.yuzey_sec_cb(ch, no)
            return
        if not self._merkez or not self.tikla:
            return
        ch = min(self._merkez, key=lambda c: (self._merkez[c][0] - e.x) ** 2 + (self._merkez[c][1] - e.y) ** 2)
        self.tikla(ch)

    def _suruklendi(self, e):
        if self._surukle is not None and self.surukle_cb:
            x, r = self._ters(e.x, e.y)
            self.surukle_cb(self._surukle, x, r)

    def _birakildi(self, _e):
        if self._surukle is not None:
            i, self._surukle = self._surukle, None
            self.configure(cursor="")
            if self.birak_cb:
                self.birak_cb(i)
            self._ciz()

    def _ciz(self):
        self.delete("all")
        self._merkez = {}
        self._yuzey_px = []
        self._tutamac_px = []
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50 or h < 50:
            return
        if not self.geo:
            self.create_text(w / 2, h / 2, text="Model yüklenmedi - 'Model ve Eşleştirme' sekmesinden .flo seçip YÜKLE'ye basın.", fill="#868e96")
            return
        pts = []
        for g in list(self.geo.values()) + list((self.onizleme or {}).values()):
            for _, _, xs, rs in g["yuzeyler"]:
                pts += list(zip(xs, rs))
        if not pts:
            return
        m_sol, m_alt, m = 55, 35, 18
        if self._surukle is not None and self._olcek:            # sürüklerken ölçek oynamasın
            x0, x1, r0, r1, s, ox, oy = self._olcek
        else:
            x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
            r0, r1 = min(p[1] for p in pts), max(p[1] for p in pts)
            if self.tutamac:                                     # sürükleme payı
                px, pr = (x1 - x0) * 0.04, (r1 - r0) * 0.04
                x0, x1, r0, r1 = x0 - px, x1 + px, r0 - pr, r1 + pr
            s = min((w - m_sol - m) / max(x1 - x0, 1e-9), (h - m_alt - m - 20) / max(r1 - r0, 1e-9))
            ox = m_sol + ((w - m_sol - m) - s * (x1 - x0)) / 2
            oy = h - m_alt - ((h - m_alt - m - 20) - s * (r1 - r0)) / 2
            self._olcek = (x0, x1, r0, r1, s, ox, oy)

        def T(x, r):
            return ox + (x - x0) * s, oy - (r - r0) * s

        # eksenler
        self.create_line(m_sol - 5, h - m_alt + 5, w - m, h - m_alt + 5, fill="#adb5bd")
        self.create_line(m_sol - 5, h - m_alt + 5, m_sol - 5, m, fill="#adb5bd")
        # X etiketleri: çizimin değil tuvalin genişliğine yayılır, üst üste binmez
        sol_x, sag_x = x0 - (ox - m_sol) / s, x0 + (w - m - ox) / s
        nx = max(2, min(7, int((w - m_sol - m) / 75)))
        for k in range(nx):
            xv = sol_x + (sag_x - sol_x) * k / nx
            X, _ = T(xv, r0)
            self.create_line(X, h - m_alt + 5, X, h - m_alt + 9, fill="#adb5bd")
            self.create_text(X, h - m_alt + 18, text=f"{xv:.2f}", fill="#868e96", font=("Segoe UI", 8))
        for k in range(6):
            rv = r0 + (r1 - r0) * k / 5
            _, Y = T(x0, rv)
            self.create_line(m_sol - 9, Y, m_sol - 5, Y, fill="#adb5bd")
            self.create_text(m_sol - 12, Y, text=f"{rv:.2f}", anchor="e", fill="#868e96", font=("Segoe UI", 8))
        self.create_text(w - m, h - 6, text=f"X [{self.birim}]", anchor="se", fill="#868e96", font=("Segoe UI", 8))
        self.create_text(4, 4, text=f"R [{self.birim}]", anchor="nw", fill="#868e96", font=("Segoe UI", 8))

        def cavity_ciz(ch, g, renk=None, kalin=1.5, kesik=None, etiket=True, sadece=None):
            noktalar = []
            for no, ixn, xs, rs in g["yuzeyler"]:
                if sadece is not None and no not in sadece:
                    continue
                xy = []
                for x, r in zip(xs, rs):
                    xy += T(x, r)
                    noktalar.append((x, r))
                    if etiket:
                        self._yuzey_px.append((ch, no, *T(x, r)))
                if len(xy) >= 4:
                    k = 4 if (ch, no) == self.secili_yuzey and etiket else kalin
                    self.create_line(*xy, fill=renk or (ROTOR_RENK if ixn > 0 else STATOR_RENK),
                                     width=k, dash=kesik, capstyle="round")
            if not noktalar:
                return
            cx = sum(p[0] for p in noktalar) / len(noktalar)
            cr = sum(p[1] for p in noktalar) / len(noktalar)
            if etiket:
                X, Y = T(cx, cr)
                self._merkez[ch] = (X, Y)
                self.create_text(X, Y, text=f"{ch}", fill="#212529" if ch in self.secili else "#868e96",
                                 font=("Segoe UI", 9, "bold" if ch in self.secili else "normal"))
            return cx

        cizilen_r = set()

        def akis_ciz(g, cx, renk=None, eski=None):
            xs = [x for _, _, xx, _ in g["yuzeyler"] for x in xx]
            if not xs:
                return
            xa, xb = min(xs), max(xs)
            for k, (yon, e, r) in enumerate(g["akis"]):
                if eski and k < len(eski["akis"]) and abs(eski["akis"][k][2] - r) < 1e-9:
                    continue
                c = renk or (IN_RENK if yon == "IN" else OUT_RENK)
                X1, Y = T(xa, r)
                X2, _ = T(xb, r)
                self.create_line(X1, Y, X2, Y, fill=c, dash=(2, 3))
                if round(r, 5) in cizilen_r:          # aynı yarıçapa ikinci etiket yazılmaz
                    continue
                cizilen_r.add(round(r, 5))
                self.create_text(X2 + 3, Y, text=f"{'>' if yon == 'IN' else '<'}el{e} {FMT[G['L']].format(r)}",
                                 anchor="w", fill=c, font=("Segoe UI", 7))

        for ch, g in self.geo.items():
            cx = cavity_ciz(ch, g, kalin=3 if ch in self.secili else 1.5)
            if ch in self.secili and cx is not None and not self.onizleme:
                akis_ciz(g, cx)
        if self.onizleme:
            for ch, g in self.onizleme.items():
                eski = self.geo.get(ch)
                if g == eski:
                    continue
                # yalnızca gerçekten yer değiştiren yüzeyler yeşil çizilir
                eski_y = {y[0]: y for y in (eski or {}).get("yuzeyler", [])}
                degisen = {y[0] for y in g["yuzeyler"] if eski_y.get(y[0]) != y}
                if degisen:
                    cavity_ciz(ch, g, renk=ONIZLEME_RENK, kalin=2, kesik=(6, 3), etiket=False, sadece=degisen)
                akis_ciz(g, None, ONIZLEME_RENK, eski)
        # sürüklenebilir noktalar
        for i, x, r in self.tutamac:
            X, Y = T(x, r)
            self._tutamac_px.append((i, X, Y))
            uc = i in (0, len(self.tutamac) - 1)
            self.create_rectangle(X - 5, Y - 5, X + 5, Y + 5, fill="#ffd43b" if uc else "white",
                                  outline="#212529", width=1.5 if self._surukle == i else 1)
            self.create_text(X + 8, Y - 8, text=str(i + 1), anchor="sw", font=("Segoe UI", 8, "bold"))
        # lejant
        y = 8
        for ad, renk, kesik in (("Rotor", ROTOR_RENK, None), ("Stator", STATOR_RENK, None)) + \
                ((("Yeni konum (önizleme)", ONIZLEME_RENK, (6, 3)),) if self.onizleme else ()):
            self.create_line(w - 175, y + 6, w - 150, y + 6, fill=renk, width=2, dash=kesik)
            self.create_text(w - 145, y + 6, text=ad, anchor="w", font=("Segoe UI", 8))
            y += 15
        if self.baslik:
            self.create_text(m_sol, 6, text=self.baslik, anchor="nw", font=("Segoe UI", 9, "bold"))


# ============================================================================
# Basit çizgi grafiği
# ============================================================================
class Grafik(tk.Canvas):
    def __init__(self, master, **kw):
        super().__init__(master, bg="white", highlightthickness=0, **kw)
        self.veri = None
        self.bind("<Configure>", lambda _e: self._ciz())

    def ciz(self, xs, seriler, xet, yet):
        self.veri = (xs, seriler, xet, yet)
        self._ciz()

    def _ciz(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if not self.veri or w < 80 or h < 60:
            return
        xs, seriler, xet, yet = self.veri
        ys = [y for _, yy, _ in seriler for y in yy if y is not None] + [0.0]
        if not xs or len(ys) < 2:
            return
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        if x1 - x0 < 1e-12:
            x0, x1 = x0 - 1, x1 + 1
        if y1 - y0 < 1e-12:
            y0, y1 = y0 - 1, y1 + 1
        pad = (y1 - y0) * 0.08
        y0, y1 = y0 - pad, y1 + pad
        ml, mr, mt, mb = 70, 20, 34, 40
        X = lambda v: ml + (v - x0) / (x1 - x0) * (w - ml - mr)
        Y = lambda v: h - mb - (v - y0) / (y1 - y0) * (h - mt - mb)
        self.create_rectangle(ml, mt, w - mr, h - mb, outline="#ced4da")
        for k in range(6):
            xv = x0 + (x1 - x0) * k / 5
            yv = y0 + (y1 - y0) * k / 5
            self.create_line(X(xv), mt, X(xv), h - mb, fill="#f1f3f5")
            self.create_line(ml, Y(yv), w - mr, Y(yv), fill="#f1f3f5")
            self.create_text(X(xv), h - mb + 12, text=f"{xv:.4g}", font=("Segoe UI", 8), fill="#495057")
            self.create_text(ml - 6, Y(yv), text=f"{yv:.4g}", anchor="e", font=("Segoe UI", 8), fill="#495057")
        if y0 < 0 < y1:
            self.create_line(ml, Y(0), w - mr, Y(0), fill="#868e96", dash=(4, 2))
        self.create_text((ml + w - mr) / 2, h - 8, text=xet, font=("Segoe UI", 9))
        self.create_text(8, 10, text=yet, anchor="w", font=("Segoe UI", 9))
        lx = ml + 10
        for ad, yy, renk in seriler:
            xy = [c for x, y in zip(xs, yy) if y is not None for c in (X(x), Y(y))]
            if len(xy) >= 4:
                self.create_line(*xy, fill=renk, width=2)
            for x, y in zip(xs, yy):
                if y is not None:
                    self.create_oval(X(x) - 3, Y(y) - 3, X(x) + 3, Y(y) + 3, fill=renk, outline="")
            self.create_line(lx, mt + 10, lx + 18, mt + 10, fill=renk, width=2)
            self.create_text(lx + 22, mt + 10, text=ad, anchor="w", font=("Segoe UI", 8))
            lx += 30 + 7 * len(ad)



# ============================================================================
# 1) Model ve Eşleştirme sekmesi
# ============================================================================
CAV_KOLON = [("ch", "CH", 45), ("ad", "Cavity adı", 85), ("rlo", "r alt [{L}]", 75), ("rhi", "r üst [{L}]", 75),
             ("xk", "β (XK)", 65), ("p", "Basınç [{P}]", 95), ("t", "Sıcaklık [K]", 85),
             ("rho", "ρ = P/(R·T) [{rho}]", 125), ("w", "Windage", 90), ("fr", "Rotor Fx [{F}]", 100),
             ("fs", "Stator Fx [{F}]", 100),
             ("durum", "Durum", 170)]
BAG_KOLON = [("ch", "CH", 45), ("yon", "Yön", 55), ("el", "Eleman", 60), ("tip", "Eleman tipi", 135),
             ("rf", "Cavity r ($FLOWCAV) [{L}]", 165), ("rc", "cav.out r [{L}]", 110),
             ("re", "Eleman r [{L}]", 110), ("kaynak", "Elemandaki alan", 115), ("xk", "Swirl kaynağı", 100),
             ("durum", "Durum", 320)]
DET_KOLON = [("ch", "CH", 45), ("yuz", "Yüzey", 55), ("tur", "Rotor / Stator", 100),
             ("rbas", "r başlangıç [{L}]", 115), ("rbit", "r bitiş [{L}]", 100), ("a", "a [{L}]", 80),
             ("b", "b [{L}]", 80), ("ps", "p₂ = Ps(b) [{P}]", 125), ("rho", "ρ [{rho}]", 95),
             ("beta", "β (XK)", 70), ("omega", "Ω [rad/s]", 85), ("isaret", "Yön (±)", 65), ("f", "F [{F}]", 110)]

FORMUL = "F = π·p₂·(b² − a²)  −  π·ρ·β²·Ω²·b²·(b² − a²)/2  +  π·ρ·β²·Ω²·(b⁴ − a⁴)/4"


class ModelSekmesi(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        pad = {"padx": 6, "pady": 3}
        rehber(self, "1) Model (.flo) ve cavity sonuç (.cav.out) dosyasını seçip YÜKLE'ye basın.   "
                     "2) Tablodan ya da sağdaki kesit çiziminden bir cavity seçin; alttaki sekmelerde giriş/çıkış "
                     "yarıçapları ve eksenel kuvvet hesabının ayrıntısı (a, b, p₂, F) görünür.   "
                     "3) Kırmızı satırlar yarıçap uyuşmazlığını gösterir (.flo ile cav.out ya da cavity ile "
                     "eleman arasında).").pack(fill="x", **pad)

        d = ttk.LabelFrame(self, text=" Dosyalar ve ayarlar ")
        d.pack(fill="x", **pad)
        self.flo = tk.StringVar()
        self.cav = tk.StringVar()
        self.birim_sec = tk.StringVar(value="Otomatik")
        self.birim_goster = tk.StringVar(value=next(k for k, v in BIRIM_SECENEK.items() if v == "Otomatik"))
        ttk.Label(d, text="Model dosyası (.flo)").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(d, textvariable=self.flo, width=40).grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(d, text="Gözat…", command=self._flo_sec).grid(row=0, column=2, **pad)
        ttk.Label(d, text="Cavity sonuçları (.cav.out)").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(d, textvariable=self.cav, width=40).grid(row=1, column=1, sticky="ew", **pad)
        ttk.Button(d, text="Gözat…", command=lambda: dosya_sor(
            self.cav, "Cavity sonuç dosyasını seçin", [("Cavity sonuçları", "*.cav.out *.out")])
                   ).grid(row=1, column=2, **pad)

        ttk.Label(d, text="Uzunluk birimi (.flo)").grid(row=0, column=3, sticky="e", **pad)
        cb = ttk.Combobox(d, textvariable=self.birim_goster, values=list(BIRIM_SECENEK), width=24,
                          state="readonly")
        cb.grid(row=0, column=4, sticky="w", **pad)
        cb.bind("<<ComboboxSelected>>", lambda _e: self.birim_sec.set(BIRIM_SECENEK[self.birim_goster.get()]))
        ipucu(cb, ".flo içindeki yarıçap ve koordinatların birimi. 'Otomatik' seçiliyse $FLOWCAV yarıçapları "
                  "cav.out'taki metre değerleriyle karşılaştırılarak bulunur. Program her değeri bu birimde "
                  "gösterir ve dosyaya yine bu birimde yazar.")
        ttk.Label(d, text="Eksenel kuvvet formülü").grid(row=1, column=3, sticky="e", **pad)
        self.yontem = tk.StringVar(value=cm.YONTEMLER["childs"])
        cb2 = ttk.Combobox(d, textvariable=self.yontem, values=list(cm.YONTEMLER.values()),
                           width=30, state="readonly")
        cb2.grid(row=1, column=4, sticky="w", **pad)
        cb2.bind("<<ComboboxSelected>>", lambda _e: self._yontem_degisti())
        ipucu(cb2, "Childs (Denk. 5.162): " + FORMUL + "\n\np₂: b yarıçapındaki statik basınç, β: cavity XK, "
                   "Ω = 2πn/60, ρ = P/(R·T): P ve T her chamber'ın kendi cav.out değeri, R = 287.05 J/(kg·K) sabit.\nİzotermal: aynı integralin sıkıştırılabilir hali "
                   "(bu modelde fark binde birin altında).")
        ttk.Label(d, text="a, b (iç / dış yarıçap)").grid(row=2, column=3, sticky="e", **pad)
        self.ab = tk.StringVar(value=cm.AB_KAYNAKLARI[cm.AB_KAYNAGI])
        cb3 = ttk.Combobox(d, textvariable=self.ab, values=list(cm.AB_KAYNAKLARI.values()),
                           width=34, state="readonly")
        cb3.grid(row=2, column=4, sticky="w", **pad)
        cb3.bind("<<ComboboxSelected>>", lambda _e: self._yontem_degisti())
        ipucu(cb3, "Childs formülündeki a ve b nereden alınsın?\n\n"
                   "• Cavity giriş/çıkış yarıçapı (IN / OUT): cav.out ELEMENT SUMMARY'deki IN ve OUT RADIUS "
                   "(= .flo $FLOWCAV RIN1 / ROUT1). a = en küçüğü, b = en büyüğü. Rotor ve stator birer disk yüzü "
                   "olarak hesaplanır.\n"
                   "• Yüzeyin başlangıç/bitiş yarıçapı: her $SURF yüzeyinin ilk ve son noktasının yarıçapı.")
        b = ttk.Button(d, text="YÜKLE", style="Vurgu.TButton", command=self.yukle)
        b.grid(row=0, column=5, rowspan=3, sticky="nsew", padx=10, pady=3)
        ipucu(b, "Dosyaları okur; cavity'leri, elemanları ve cav.out sonuçlarını eşleştirir.")
        d.grid_columnconfigure(1, weight=1)

        self.bilgi = tk.StringVar(value="Dosyaları seçip YÜKLE'ye basın.")
        ttk.Label(self, textvariable=self.bilgi, foreground=BILGI_YAZI).pack(anchor="w", padx=8)

        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, **pad)
        sol = ttk.Frame(pw)
        pw.add(sol, weight=3)
        sag = ttk.Frame(pw)
        pw.add(sag, weight=2)
        ttk.Label(sag, text="Kesit görünümü (X - R)  -  seçmek için cavity numarasına tıklayın",
                  foreground="#495057").pack(anchor="w")
        self.geo = GeoCanvas(sag, tikla=self._canvas_secti, width=320)
        self.geo.pack(fill="both", expand=True)
        # ilk açılışta çizim paneline ekranın ~%38'ini ver (tablo istekleri onu dışarı itmesin)
        self._sash_elle = False

        def sash(_e=None):
            if not self._sash_elle and pw.winfo_width() > 400:
                pw.sashpos(0, int(pw.winfo_width() * 0.62))
        pw.bind("<Configure>", lambda _e: self.after_idle(sash), add="+")
        pw.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_sash_elle", True), add="+")

        ust_sat = ttk.Frame(sol)
        ust_sat.pack(fill="x")
        ttk.Label(ust_sat, text="Cavity'ler", font=("Segoe UI", 10, "bold")).pack(side="left")
        ipucu(ttk.Label(ust_sat, text="   (Ctrl/Shift ile çoklu seçim  ·  Fx > 0 : +X yönü  ·  ⓘ r alt / r üst)",
                        foreground="#495057"),
              "r alt / r üst: cavity'nin yüzey ve akış yarıçaplarının en küçüğü / en büyüğü; sadece bilgi içindir.\n"
              "Eksenel kuvvet bunlardan DEĞİL, her yüzeyin kendi başlangıç ve bitiş yarıçapından hesaplanır "
              "(alttaki 'Kuvvet hesabı' sekmesi).").pack(side="left")
        f1, self.t_cav = agac(sol, CAV_KOLON, 9)
        sol_hizala(self.t_cav, "ad")
        f1.pack(fill="both", expand=True)
        self.t_cav.bind("<<TreeviewSelect>>", lambda _e: self._secim_degisti())

        alt = ttk.Notebook(sol)
        alt.pack(fill="both", expand=True, pady=(6, 0))
        f2, self.t_bag = agac(alt, BAG_KOLON, 8)
        sol_hizala(self.t_bag, "yon", "tip", "kaynak", "xk")
        f3 = ttk.Frame(alt)
        self.det_acik = tk.StringVar()
        ttk.Label(f3, textvariable=self.det_acik,
                  font=("Segoe UI", 9), foreground="#495057").pack(anchor="w", padx=4, pady=2)
        fa, self.t_det = agac(f3, DET_KOLON, 7)
        sol_hizala(self.t_det, "tur")
        fa.pack(fill="both", expand=True)
        self.uyari = tk.Text(alt, height=6, wrap="word", font=("Segoe UI", 9), foreground="#c92a2a")
        alt.add(f2, text=" Giriş / çıkış yarıçapları ")
        alt.add(f3, text=" Kuvvet hesabı (a, b, p₂, F) ")
        alt.add(self.uyari, text=" Uyarılar ")
        self.alt_nb = alt

    # ------------------------------------------------------------ dosya
    def _flo_sec(self):
        if dosya_sor(self.flo, "Model dosyasını (.flo) seçin", [("Flow Simulator modeli", "*.flo")]):
            self.cav.set(cavout_tahmin(self.flo.get()) or self.cav.get())

    def birim_ayarla(self, deger):
        self.birim_sec.set(deger)
        self.birim_goster.set(next(k for k, v in BIRIM_SECENEK.items() if v == deger))

    def yukle(self, sessiz=False):
        try:
            if not self.flo.get().strip():
                raise ValueError("Önce bir .flo dosyası seçin.")
            model = cm.Model.oku(self.flo.get())
            if not model.cavler:
                raise ValueError("Bu .flo dosyasında cavity tanımı bulunamadı "
                                 "(NAMELIST içinde $CAV / $SURF / $FLOWCAV blokları yok).")
            sonuclar = cm.cavout_oku(self.cav.get()) if self.cav.get().strip() else {}
            if self.birim_sec.get() == "Otomatik":
                birim, acik = cm.birim_tespit(model, sonuclar)
            else:
                birim, acik = self.birim_sec.get(), f".flo uzunluk birimi elle seçildi: {self.birim_sec.get()}"
        except Exception as e:
            if not sessiz:
                messagebox.showerror("Dosya yüklenemedi", str(e))
            return False
        self.app.model_ayarla(model, sonuclar, birim)
        sonuc_txt = (f"{len(sonuclar)} cavity sonucu (cav.out)" if sonuclar
                     else "cav.out seçilmedi: basınç ve kuvvet hesaplanamaz")
        sistem_txt = (f"Gösterim: {G['sistem']} ({G['P']}, {G['F']}, {G['L']}) - cav.out'a göre" if sonuclar
                      else "")
        self.bilgi.set(f"Yüklendi: {len(model.cavler)} cavity, {len(model.elemanlar)} eleman, {sonuc_txt}.   "
                       f"{acik}   {sistem_txt}")
        self.app.ayarlari_kaydet()
        return True

    def _yontem_degisti(self):
        cm.KUVVET_YONTEMI = next(k for k, v in cm.YONTEMLER.items() if v == self.yontem.get())
        cm.AB_KAYNAGI = next(k for k, v in cm.AB_KAYNAKLARI.items() if v == self.ab.get())
        self.yenile()
        self.app.kaydirma.son = None
        self.app.kaydirma._ciz()
        self.app.ayarlari_kaydet()

    # ------------------------------------------------------------ tablolar
    def yenile(self):
        app = self.app
        self.t_cav.delete(*self.t_cav.get_children())
        if not app.model:
            return
        for t in (self.t_cav, self.t_bag, self.t_det):
            basliklari_guncelle(t, app.birim)
        satirlar, uyarilar = cm.kontrol(app.model, app.sonuclar, app.birim)
        self._bag_satirlari = satirlar
        k, top_r, top_s = cm.kuvvet_ozeti(app.model, app.sonuclar, app.birim)
        self._kuvvetler = k
        uyarili = {s["ch"] for s in satirlar if s["durum"] != "OK"}
        for c in app.model.cavler:
            cs = app.sonuclar.get(c.nchamb)
            lo, hi = c.r_aralik()
            kk = k.get(c.nchamb)
            if app.sonuclar and cs is None:
                durum = "cav.out'ta sonuç yok"
            elif not c.aktif:
                durum = "Pasif (ACTIVE_CAV = 0)"
            elif c.nchamb in uyarili:
                durum = "Yarıçap uyuşmazlığı var"
            else:
                durum = "Tamam"
            self.t_cav.insert("", "end", iid=str(c.nchamb), tags=("uyari",) if durum != "Tamam" else (), values=(
                c.nchamb, c.ad, r_(lo), r_(hi), f_(cs and cs.xk, "{:.4f}"),
                bas_(cs and cs.p_pa), f_(cs and cs.t_k), rho_(cm.yogunluk(cs)), f_(cs and cs.windage),
                kuv(kk and kk["rotor"]), kuv(kk and kk["stator"]), durum))
        self.t_cav.insert("", "end", iid="top", tags=("toplam",), values=(
            "", "TOPLAM", "", "", "", "", "", "", "", kuv(top_r), kuv(top_s),
            cm.YONTEMLER[cm.KUVVET_YONTEMI]))
        self.uyari.delete("1.0", "end")
        self.uyari.insert("end", "\n".join("• " + u for u in uyarilar) if uyarilar else "Uyarı yok.")
        self.alt_nb.tab(2, text=f" Uyarılar ({len(uyarilar)}) " if uyarilar else " Uyarılar ")
        if cm.AB_KAYNAGI == "akis":
            self.det_acik.set(FORMUL + "      a, b = cavity giriş / çıkış yarıçapı (cav.out IN / OUT RADIUS = $FLOWCAV "
                              "RIN1 / ROUT1); rotor ve stator birer disk yüzü.")
        else:
            self.det_acik.set(FORMUL + "      a, b = her yüzeyin başlangıç / bitiş yarıçapı (küçüğü a, büyüğü b).")
        sec = [str(c) for c in app.secili if self.t_cav.exists(str(c))]
        if sec:
            self.t_cav.selection_set(sec)
        self._bag_doldur()
        self._ciz()

    def _det_doldur(self):
        self.t_det.delete(*self.t_det.get_children())
        sec = self.app.secili
        for ch, kk in sorted(getattr(self, "_kuvvetler", {}).items()):
            if not kk or (sec and ch not in sec):
                continue
            for d in kk["detay"]:
                self.t_det.insert("", "end", tags=("secili",) if d["ixn"] > 0 else (), values=(
                    ch, d["yuzey"], "rotor" if d["ixn"] > 0 else "stator", uz_(d["r_bas"]),
                    uz_(d["r_bit"]), uz_(d["a"]), uz_(d["b"]), bas_(d["ps_b"]), rho_(kk["rho"]),
                    f"{kk['beta']:.4f}", f"{kk['omega']:.2f}", f"{d['isaret']:+.0f}", kuv(d["F"])))
            self.t_det.insert("", "end", tags=("toplam",), values=(
                ch, "", "Rotor toplam", "", "", "", "", f"Pch = {bas_(kk['p_ch'])}",
                f"rch = {uz_(kk['r_ch'])} {G['L']}", "", "", "", kuv(kk["rotor"])))

    def _bag_doldur(self):
        self._det_doldur()
        self.t_bag.delete(*self.t_bag.get_children())
        sec = self.app.secili
        for s in getattr(self, "_bag_satirlari", []):
            if sec and s["ch"] not in sec:
                continue
            xk = s["xk_kaynak"].replace("CH ", "chamber ").replace("EL ", "eleman ")
            self.t_bag.insert("", "end", tags=("uyari",) if s["durum"] != "OK" else (), values=(
                s["ch"], YON_ADI[s["yon"]], s["eleman"], s["tip"], r_(s["r_flowcav"]),
                r_(s["r_cavout"]), r_(s["r_eleman"]),
                s["kaynak"] if s["r_eleman"] is not None else "-", xk or "-",
                "Tamam" if s["durum"] == "OK" else s["durum"]))

    def _ciz(self):
        app = self.app
        self.geo.goster(geo_g(cm.geometri(app.model)) if app.model else {}, app.secili, birim=G["L"])

    def _secim_degisti(self):
        sec = {int(i) for i in self.t_cav.selection() if i.isdigit()}
        if sec != self.app.secili:
            self.app.secili = sec
            self._bag_doldur()
            self._ciz()
            self.app.kaydirma.secimi_al()

    def _canvas_secti(self, ch):
        self.t_cav.selection_set(str(ch))
        self.t_cav.see(str(ch))


# ============================================================================
# 2) Cavity Kaydırma sekmesi
# ============================================================================
KUV_KOLON = [("ch", "CH", 45), ("ad", "Cavity adı", 85), ("fr0", "Rotor Fx önce [{F}]", 120),
             ("fr1", "Rotor Fx sonra [{F}]", 120), ("dfr", "Δ Rotor Fx [{F}]", 105),
             ("fs0", "Stator Fx önce [{F}]", 120), ("fs1", "Stator Fx sonra [{F}]", 120),
             ("dfs", "Δ Stator Fx [{F}]", 105), ("not", "Not", 90)]
NOK_KOLON = [("i", "Nokta", 50), ("x0", "X eski [{L}]", 95), ("r0", "R eski [{L}]", 95),
             ("x1", "X yeni [{L}]", 95), ("r1", "R yeni [{L}]", 95), ("dx", "ΔX [{L}]", 85),
             ("dr", "ΔR [{L}]", 85), ("not", "Not", 260)]
DEG_KOLON = [("yaz", "Yazılsın mı?", 85), ("konum", "Dosyadaki yer", 270), ("eski", "Eski [{L}]", 95),
             ("yeni", "Yeni [{L}]", 95), ("fark", "Fark [{L}]", 90), ("dosya", "Dosyaya yazılan [{b}]", 145),
             ("tur", "Tür", 110)]


class KaydirmaSekmesi(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.son = None              # son önizleme
        self.geri = None             # (yol, eski metin)
        self.haric = set()           # yazılmaması istenen değerler (tok.bas)
        pad = {"padx": 6, "pady": 3}
        rehber(self, "1) İşlemi seçin: bütün cavity'yi kaydırmak ya da iki cavity arasındaki sınır yarıçapını "
                     "taşımak.   2) Taşınacak cavity'leri listeden ya da çizimden tıklayarak seçin.   "
                     "3) Hangi yüzeyler taşınsın: tümü, sadece rotor, sadece stator ya da elle.   "
                     "4) Kapsamı seçin (dosyada neler değişsin).   5) 'Önizle' ile kuvvet değişimini ve yazılacak "
                     "değerleri görün; dosya bu adımda DEĞİŞMEZ.   6) Uygunsa 'Kaydet' ile .flo'ya yazın, sonra "
                     "Flow Simulator'ı yeniden çalıştırın.").pack(fill="x", **pad)

        govde = ttk.Frame(self)
        govde.pack(fill="both", expand=True)
        kc = KaydirilabilirCerceve(govde)
        kc.pack(side="left", fill="y", **pad)
        sol = kc.ic
        self.mod = tk.StringVar(value="oteleme")
        m = ttk.LabelFrame(sol, text=" 1. İşlem ")
        m.pack(fill="x")
        ttk.Radiobutton(m, text="Cavity'yi kaydır", value="oteleme", variable=self.mod,
                        command=self._mod_degisti).grid(row=0, column=0, columnspan=3, sticky="w", **pad)
        self.birim_et = []
        self.e_dx = self._giris(m, 1, "ΔX  eksenel", "0",
                                "Eksenel kaydırma (+ : +X yönü). Saf eksenel kaydırma eksenel kuvveti "
                                "değiştirmez, sadece geometriyi taşır.")
        self.e_dr = self._giris(m, 2, "ΔR  radyal", "0",
                                "Radyal kaydırma (+ : dışa / yukarı). Cavity'nin bütün yüzeyleri ve "
                                "giriş/çıkış yarıçapları bu kadar kayar.")
        ttk.Separator(m).grid(row=3, column=0, columnspan=3, sticky="ew", pady=4)
        ttk.Radiobutton(m, text="Sınır yarıçapını taşı", value="sinir", variable=self.mod,
                        command=self._mod_degisti).grid(row=4, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(m, text="Mevcut sınır").grid(row=5, column=0, sticky="w", **pad)
        self.sinir = tk.StringVar()
        self.cb_sinir = ttk.Combobox(m, textvariable=self.sinir, width=34)
        self.cb_sinir.grid(row=5, column=1, columnspan=2, sticky="w", **pad)
        self.cb_sinir.bind("<<ComboboxSelected>>", lambda _e: self._sinir_secildi())
        ipucu(self.cb_sinir, "İki cavity'nin paylaştığı akış yarıçapı (ör. 4.8000 : CH8 çıkışı = CH7 girişi). "
                             "Listeden seçince o sınıra değen cavity'ler otomatik işaretlenir.")
        self.e_ryeni = self._giris(m, 6, "Yeni sınır", "",
                                   "Sınırın taşınacağı yarıçap (dosyanın biriminde).")
        self.sinir_yontem = tk.StringVar(value="sinir")
        self.rb_yontem = []
        for satir, (deger, metin, acik) in enumerate((
                ("sinir", "Sadece sınırdaki noktaları taşı (önerilen)",
                 "Yalnızca sınırda (eski sınıra yakın) olan yüzey noktaları ve akış yarıçapları kayar; cavity'nin "
                 "geri kalanı yerinde durur. Yeni sınırın geçtiği bir nokta varsa o nokta sınıra itilir ve "
                 "uyarı verilir."),
                ("esnet", "Cavity'leri doğrusal esnet",
                 "Seçili cavity'lerin bütün yüzey noktaları orantılı kayar; her cavity'nin en alt ve en üst noktası "
                 "sabit kalır. DİKKAT: en üst/en alt nokta cavity'nin bittiği yer olmayabilir (ör. rotor dudağı); "
                 "bu durumda komşu cavity ile sınır da kayar ve kuvvet tahmini yanıltıcı olur.")), start=7):
            rb = ttk.Radiobutton(m, text=metin, value=deger, variable=self.sinir_yontem,
                                 command=self._degisti)
            rb.grid(row=satir, column=0, columnspan=3, sticky="w", padx=(22, 6), pady=1)
            ipucu(rb, acik)
            self.rb_yontem.append(rb)

        ttk.Separator(m).grid(row=9, column=0, columnspan=3, sticky="ew", pady=4)
        ipucu(ttk.Radiobutton(m, text="Noktaları düzenle (uzat / kısalt)", value="nokta", variable=self.mod,
                              command=self._mod_degisti),
              "Bir yüzeyin noktalarını tek tek taşıyın: çizimde sarı/beyaz kareleri fareyle sürükleyin ya da "
              "'Noktalar' tablosunda satıra çift tıklayıp değer yazın. Sarı kareler yüzeyin uç noktalarıdır; "
              "rotor ya da stator yüzeyini uzatmak / kısaltmak için uç noktayı taşıyın."
              ).grid(row=10, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(m, text="Yüzey").grid(row=11, column=0, sticky="w", **pad)
        self.nokta_yuz = tk.StringVar()
        self.cb_nokta = ttk.Combobox(m, textvariable=self.nokta_yuz, width=34, state="readonly")
        self.cb_nokta.grid(row=11, column=1, columnspan=2, sticky="w", **pad)
        self.cb_nokta.bind("<<ComboboxSelected>>", lambda _e: self._nokta_yuzey_secildi())
        ipucu(self.cb_nokta, "Düzenlenecek yüzey. Çizimde bir yüzeye tıklayarak da seçebilirsiniz.")
        self._nokta_map, self.nokta_sec, self.hareket = {}, None, {}
        self.bagla = tk.BooleanVar(value=True)
        self.dogrultu = tk.BooleanVar(value=True)
        self.nokta_kontrol = [self.cb_nokta]
        for satir, (var, metin, acik) in enumerate((
                (self.bagla, "Ortak köşeleri birlikte taşı (komşu cavity dahil)",
                 "Taşınan noktanın eski konumunda başka bir yüzeyin noktası varsa (aynı X ve R, ~0.001 in "
                 "toleransla) o da birlikte taşınır. Böylece komşu cavity ile aradaki köşe açılmaz.\n"
                 "Uç noktanın yarıçapı değişirse o yarıçaptaki giriş/çıkış yarıçapları, bağlı eleman ve komşu "
                 "değerleri de 'Kapsam' ayarına göre güncellenir."),
                (self.dogrultu, "Uç noktayı yüzey doğrultusunda taşı",
                 "İşaretliyse sürüklenen UÇ nokta yüzeyin kendi doğrultusunda kayar (yüzey aynı açıyla uzar / "
                 "kısalır). Ara noktalar her zaman serbest taşınır.")), start=12):
            cb = ttk.Checkbutton(m, text=metin, variable=var,
                                 command=self._degisti)
            cb.grid(row=satir, column=0, columnspan=3, sticky="w", padx=(22, 6), pady=1)
            ipucu(cb, acik)
            self.nokta_kontrol.append(cb)
        b0 = ttk.Button(m, text="Taşınan noktaları sıfırla", command=self._nokta_sifirla)
        b0.grid(row=14, column=0, columnspan=3, sticky="ew", padx=(22, 6), pady=(2, 4))
        self.nokta_kontrol.append(b0)

        c = ttk.LabelFrame(sol, text=" 2. Taşınacak cavity'ler (Ctrl / Shift ile çoklu) ")
        c.pack(fill="both", expand=True, pady=(6, 0))
        self.lb = tk.Listbox(c, selectmode="extended", height=6, exportselection=False,
                             font=("Consolas", 10), activestyle="none")
        self.lb.pack(fill="both", expand=True, padx=6, pady=4)
        self.lb.bind("<<ListboxSelect>>", lambda _e: (self._ciz(), self._degisti()))
        ttk.Button(c, text="Sınıra değen cavity'leri seç", command=self._otomatik_sec).pack(fill="x", padx=6,
                                                                                         pady=(0, 4))

        y = ttk.LabelFrame(sol, text=" 3. Taşınacak yüzeyler ")
        y.pack(fill="x", pady=(6, 0))
        self.yuzey_mod = tk.StringVar(value="hepsi")
        sat = ttk.Frame(y)
        sat.pack(fill="x", padx=4, pady=2)
        for deger, metin, acik in (
                ("hepsi", "Tümü", "Seçili cavity'nin bütün yüzeyleri (rotor + stator) birlikte taşınır."),
                ("rotor", "Sadece rotor", "Yalnızca dönen yüzeyler (IXN > 0) taşınır; stator yerinde kalır."),
                ("stator", "Sadece stator", "Yalnızca sabit yüzeyler (IXN = 0) taşınır; rotor yerinde kalır."),
                ("elle", "Elle seç", "Aşağıdaki listeden taşınacak yüzeyleri tek tek seçin (Ctrl/Shift).")):
            ipucu(ttk.Radiobutton(sat, text=metin, value=deger, variable=self.yuzey_mod,
                                  command=self._yuzey_mod_degisti), acik).pack(side="left", padx=3)
        self.lb_yuz = tk.Listbox(y, selectmode="extended", height=4, exportselection=False,
                                 font=("Consolas", 9), activestyle="none")
        self.lb_yuz.pack(fill="x", padx=6, pady=2)
        self.lb_yuz.bind("<<ListboxSelect>>", lambda _e: (self._ciz(yuzey_listesi=False), self._degisti()))
        self._yuz_anahtar = []
        self.akis_tasi = tk.BooleanVar(value=True)
        ipucu(ttk.Checkbutton(y, text="Giriş/çıkış yarıçaplarını da taşı\n(RIN/ROUT, bağlı eleman, komşu cavity)",
                              variable=self.akis_tasi, command=self._degisti),
              "İşaretliyse cavity'nin $FLOWCAV giriş/çıkış yarıçapları (ve kapsamdaki eleman/komşu değerleri) de "
              "kayar; cavity basınç dağılımı da onlarla birlikte taşınır.\nSadece bir duvarı (ör. yalnız rotor) "
              "oynatıyorsanız genelde işaretsiz bırakılır: akış yolu aynı kalır, sadece duvar yer değiştirir."
              ).pack(anchor="w", padx=4, pady=(2, 4))

        o = ttk.LabelFrame(sol, text=" 4. Kapsam - dosyada neler değişsin? ")
        o.pack(fill="x", pady=(6, 0))
        self.el_guncelle = tk.BooleanVar(value=True)
        self.komsu_guncelle = tk.BooleanVar(value=True)
        self.kapsam = tk.StringVar(value="hepsi")
        for deger, metin, acik in (
                ("sadece", "Sadece seçili cavity",
                 "Yalnızca cavity'nin kendi yüzey koordinatları ($SURF X/R) ve giriş/çıkış yarıçapları "
                 "($FLOWCAV RIN1/ROUT1) değişir. Elemanlara ve komşu cavity'lere dokunulmaz."),
                ("eleman", "Cavity + bağlı eleman yarıçapları",
                 "Ayrıca cavity'ye bağlı elemanların yarıçapları da güncellenir: vortex RADII, orifis/seal RAD, "
                 "CdComp RIN/REX."),
                ("hepsi", "Cavity + elemanlar + komşu cavity (tutarlı model)",
                 "Ayrıca aynı elemanı paylaşan komşu cavity'nin ortak RIN/ROUT değeri de güncellenir. "
                 "Flow Simulator modeli tutarlı kalır.")):
            ipucu(ttk.Radiobutton(o, text=metin, value=deger, variable=self.kapsam,
                                  command=self._kapsam_degisti), acik).pack(anchor="w", **pad)
        ttk.Label(o, text="Tek tek seçmek için: Önizle → 'Dosyaya yazılacak\ndeğerler' sekmesinde satıra çift tıklayın.",
                  foreground="#495057", font=("Segoe UI", 8)).pack(anchor="w", **pad)

        b = ttk.LabelFrame(sol, text=" 5. Uygula ")
        b.pack(fill="x", pady=(6, 0))
        ipucu(ttk.Button(b, text="Önizle  (dosyaya yazmaz)", style="Vurgu.TButton", command=self.onizle),
              "Kuvvet tahminini, yeni geometriyi (yeşil) ve yazılacak değerleri gösterir. Dosya değişmez."
              ).pack(fill="x", padx=6, pady=2)
        ipucu(ttk.Button(b, text="Kaydet  (aynı .flo dosyasına)", command=self.yaz),
              "Önizlemedeki 'Evet' işaretli değerleri yüklü .flo dosyasına yazar, dosyayı geri okuyup doğrular."
              ).pack(fill="x", padx=6, pady=2)
        ipucu(ttk.Button(b, text="Farklı kaydet…", command=self.farkli_kaydet),
              "Değişiklikleri yeni bir .flo dosyasına yazar; yüklü dosya değişmez."
              ).pack(fill="x", padx=6, pady=2)
        ipucu(ttk.Button(b, text="Son kaydetmeyi geri al", command=self.geri_al),
              "Son 'Kaydet' işleminden önceki .flo içeriğini geri yazar."
              ).pack(fill="x", padx=6, pady=(2, 6))

        sag = ttk.PanedWindow(govde, orient="vertical")
        sag.pack(side="left", fill="both", expand=True, **pad)
        ust = ttk.Frame(sag)
        sag.add(ust, weight=3)
        ttk.Label(ust, text="Kesit görünümü  -  kalın: seçili cavity, yeşil kesikli: önizlemedeki yeni konum "
                            "(cavity numarasına tıklayarak seçime ekle / çıkar)",
                  foreground="#495057").pack(anchor="w")
        self.geo = GeoCanvas(ust, tikla=self._canvas_secti, height=300)
        self.geo.pack(fill="both", expand=True)
        self.geo.yuzey_sec_cb = self._canvas_yuzey_secti
        alt = ttk.Frame(sag)
        sag.add(alt, weight=2)
        self.ozet = tk.StringVar(value="Henüz önizleme yapılmadı.  (Tahmin varsayımı: cavity basıncı, β ve "
                                       "sıcaklık sabit; basınç dağılımı cavity ile birlikte taşınır.)")
        ttk.Label(alt, textvariable=self.ozet, foreground=BILGI_YAZI, font=("Segoe UI", 10, "bold"),
                  wraplength=1000).pack(anchor="w", pady=(2, 4))
        nb = ttk.Notebook(alt)
        nb.pack(fill="both", expand=True)
        self.alt_nb = nb
        f1, self.t_kuv = agac(nb, KUV_KOLON, 7)
        sol_hizala(self.t_kuv, "ad")
        f2 = ttk.Frame(nb)
        fa, self.t_deg = agac(f2, DEG_KOLON, 7)
        sol_hizala(self.t_deg, "yaz", "konum", "tur")
        fa.pack(fill="both", expand=True)
        self.t_deg.bind("<Double-1>", lambda _e: self._haric_degistir())
        self.t_deg.bind("<space>", lambda _e: self._haric_degistir())
        bb = ttk.Frame(f2)
        bb.pack(fill="x", pady=3)
        ttk.Button(bb, text="Seçili satırları yazma / tekrar yaz  (çift tık)",
                   command=self._haric_degistir).pack(side="left", padx=2)
        ttk.Button(bb, text="Yalnız cavity'nin kendi değerlerini yaz",
                   command=lambda: self._haric_tur({"eleman", "komsu"})).pack(side="left", padx=2)
        ttk.Button(bb, text="Hepsini yaz", command=lambda: self._haric_tur(set())).pack(side="left", padx=2)
        self.t_uy = tk.Text(nb, height=6, wrap="word", font=("Segoe UI", 9), foreground="#c92a2a")
        f3 = ttk.Frame(nb)
        self.nokta_bilgi = tk.StringVar(value="'Noktaları düzenle' işlemini seçin.")
        ttk.Label(f3, textvariable=self.nokta_bilgi, foreground="#495057").pack(anchor="w", padx=4, pady=2)
        fn, self.t_nok = agac(f3, NOK_KOLON, 7)
        sol_hizala(self.t_nok, "not")
        fn.pack(fill="both", expand=True)
        self.t_nok.bind("<Double-1>", lambda _e: self._nokta_elle())
        self.t_nok.bind("<Return>", lambda _e: self._nokta_elle())
        nb.add(f1, text=" Eksenel kuvvet tahmini ")
        nb.add(f2, text=" Dosyaya yazılacak değerler ")
        nb.add(self.t_uy, text=" Uyarılar ")
        nb.add(f3, text=" Noktalar ")
        self.nokta_sekme = f3
        self._mod_degisti()
        self._yuzey_mod_degisti()

    def _degisti(self, *_):
        """Herhangi bir ayar değişince önizleme kısa bir gecikmeyle kendini yeniler."""
        if not hasattr(self, "geo"):
            return
        if getattr(self, "_oto", None):
            self.after_cancel(self._oto)
        self._oto = self.after(350, self._oto_onizle)

    def _oto_onizle(self):
        self._oto = None
        if not self.app.model or not getattr(self, "_chler", None):
            return
        if self.mod.get() == "nokta" and not self.hareket:
            return                                # taşınan nokta yok: mevcut mesaj kalsın
        self.onizle(sessiz=True)

    def _onizlemeyi_temizle(self, mesaj):
        self.son = None
        self.t_kuv.delete(*self.t_kuv.get_children())
        self.t_deg.delete(*self.t_deg.get_children())
        self.t_uy.delete("1.0", "end")
        self.alt_nb.tab(2, text=" Uyarılar ")
        self.ozet.set(mesaj)
        self._ciz()

    def _giris(self, master, satir, etiket, deger, acik):
        ttk.Label(master, text=etiket).grid(row=satir, column=0, sticky="w", padx=6, pady=3)
        e = ttk.Entry(master, width=12, justify="right")
        e.insert(0, deger)
        e.grid(row=satir, column=1, sticky="w", padx=6, pady=3)
        e.bind("<Return>", lambda _e: self.onizle())
        e.bind("<KeyRelease>", self._degisti, add="+")
        ipucu(e, acik)
        lb = ttk.Label(master, text="in")
        lb.grid(row=satir, column=2, sticky="w")
        self.birim_et.append(lb)
        return e

    def _mod_degisti(self):
        ot = self.mod.get() == "oteleme"
        for e in (self.e_dx, self.e_dr):
            e.configure(state="normal" if ot else "disabled")
        nk = self.mod.get() == "nokta"
        for rb in getattr(self, "rb_yontem", []):
            rb.configure(state="normal" if self.mod.get() == "sinir" else "disabled")
        self.cb_sinir.configure(state="normal" if self.mod.get() == "sinir" else "disabled")
        self.e_ryeni.configure(state="normal" if self.mod.get() == "sinir" else "disabled")
        self.lb.configure(state="disabled" if nk else "normal")   # nokta modunda cavity listesi kullanılmaz
        for w in getattr(self, "nokta_kontrol", []):
            w.configure(state=("readonly" if w is self.cb_nokta else "normal") if nk else "disabled")
        if hasattr(self, "geo"):
            if nk:
                self.akis_tasi.set(True)
                self.alt_nb.select(self.nokta_sekme)
                if self.nokta_sec is None and self._nokta_map:
                    self.nokta_yuz.set(next(iter(self._nokta_map)))
                    self.nokta_sec = self._nokta_map[self.nokta_yuz.get()]
            self.geo.surukle_cb = self._nokta_suruklendi if nk else None
            self.geo.birak_cb = (lambda _i: self.onizle(sessiz=True)) if nk else None
            self.son = None
            self._ciz()
            self._nokta_tablosu()
        self._degisti()

    def _yuzey_mod_degisti(self):
        m = self.yuzey_mod.get()
        self.akis_tasi.set(m == "hepsi")
        self.lb_yuz.configure(state="normal" if m == "elle" else "disabled")
        self._yuzey_listesi()
        self._degisti()

    def _yuzey_listesi(self):
        """Seçili cavity'lerin yüzeylerini listeler; seçim (cavity, yüzey) anahtarıyla korunur."""
        if not getattr(self, "_chler", None) or not self.app.model:
            return
        eski = {self._yuz_anahtar[i] for i in self.lb_yuz.curselection()} if self._yuz_anahtar else set()
        m = self.yuzey_mod.get()
        self.lb_yuz.configure(state="normal")
        self.lb_yuz.delete(0, "end")
        self._yuz_anahtar = []
        for ch in sorted(self._secili()):
            for y in self.app.model.cav[ch].yuzeyler:
                rs = [t.deger for t in y.r]
                self.lb_yuz.insert("end", f"CH{ch:<3} Yüzey {y.no}  {'rotor ' if y.rotor else 'stator'}"
                                          f"  r {r_(min(rs))}-{r_(max(rs))} {G['L']}")
                self._yuz_anahtar.append((ch, y.no))
                k = len(self._yuz_anahtar) - 1
                if m == "elle" and (ch, y.no) in eski or m == "rotor" and y.rotor or \
                        m == "stator" and not y.rotor or m == "hepsi":
                    self.lb_yuz.selection_set(k)
        if m != "elle":
            self.lb_yuz.configure(state="disabled")

    def _secili_yuzeyler(self, chler):
        m = self.yuzey_mod.get()
        if m == "hepsi":
            return None
        if m == "elle":
            sec = {self._yuz_anahtar[i] for i in self.lb_yuz.curselection()}
            sec = {k for k in sec if k[0] in chler}
            if not sec:
                raise ValueError("'Elle seç' modunda en az bir yüzey seçin (3. adımdaki liste).")
            return sec
        rotor = m == "rotor"
        sec = {(ch, y.no) for ch in chler for y in self.app.model.cav[ch].yuzeyler if y.rotor == rotor}
        if not sec:
            raise ValueError(f"Seçili cavity'lerde {'rotor' if rotor else 'stator'} yüzeyi yok.")
        return sec

    def _kapsam_degisti(self):
        k = self.kapsam.get()
        self.el_guncelle.set(k in ("eleman", "hepsi"))
        self.komsu_guncelle.set(k == "hepsi")
        self._degisti()
        self.app.ayarlari_kaydet()

    def _haric_degistir(self):
        sec = self.t_deg.selection()
        if not sec or not self.son:
            return
        bas = {int(i) for i in sec}
        if bas <= self.haric:
            self.haric -= bas
        else:
            self.haric |= bas
        self.onizle()
        mevcut = [i for i in sec if self.t_deg.exists(i)]
        if mevcut:
            self.t_deg.selection_set(mevcut)
            self.t_deg.see(mevcut[0])

    def _haric_tur(self, turler):
        """turler: yazılmayacak değişiklik türleri (boş küme = hepsini yaz)."""
        if not self.son:
            return
        self.haric = {d.tok.bas for d in self.son[1]["hepsi"] if d.tur in turler}
        self.onizle()

    # ------------------------------------------------------------ model
    def yenile(self):
        app = self.app
        for lb in self.birim_et:
            lb.configure(text=G["L"])
        self.lb.delete(0, "end")
        self._chler = []
        if not app.model:
            return
        for c in app.model.cavler:
            lo, hi = c.r_aralik()
            self.lb.insert("end", f"CH{c.nchamb:<3} {c.ad:<7} r {r_(lo)}-{r_(hi)} {G['L']}")
            self._chler.append(c.nchamb)
        # liste gösterim biriminde; seçilen satırın tam .flo değeri saklanır (yuvarlama hatası olmasın)
        self._sinir_map = {f"{r_(r)} {G['L']}   ({acik})": r for r, acik in cm.sinir_adaylari(app.model)}
        self.cb_sinir["values"] = list(self._sinir_map)
        self._nokta_map = {f"CH{c.nchamb} {c.ad} - Yüzey {y.no} ({'rotor' if y.rotor else 'stator'}, "
                           f"{min(len(y.x), len(y.r))} nokta)": (c.nchamb, y.no)
                           for c in app.model.cavler for y in c.yuzeyler if min(len(y.x), len(y.r)) >= 1}
        self.cb_nokta["values"] = list(self._nokta_map)
        self.hareket = {}                     # model yeniden okundu: eski konumlar geçersiz
        if self.nokta_sec not in self._nokta_map.values():
            self.nokta_sec = None
        self.nokta_yuz.set(next((k for k, v in self._nokta_map.items() if v == self.nokta_sec), ""))
        self.secimi_al()
        self.son = None
        self.haric = set()
        basliklari_guncelle(self.t_nok, app.birim)
        self._mod_degisti()

    def secimi_al(self):
        self.lb.selection_clear(0, "end")
        for i, ch in enumerate(getattr(self, "_chler", [])):
            if ch in self.app.secili:
                self.lb.selection_set(i)
        self._ciz()
        self._degisti()

    def _secili(self):
        return {self._chler[i] for i in self.lb.curselection()}

    def _canvas_secti(self, ch):
        i = self._chler.index(ch)
        if i in self.lb.curselection():
            self.lb.selection_clear(i)
        else:
            self.lb.selection_set(i)
        self._ciz()
        self._degisti()

    def _sinir_degeri(self):
        """Mevcut sınır, .flo biriminde."""
        if self.sinir.get() in getattr(self, "_sinir_map", {}):
            return self._sinir_map[self.sinir.get()]
        txt = self.sinir.get().split("(")[0].replace(G["L"], "").strip().replace(",", ".")
        try:
            return r_d(float(txt))
        except ValueError:
            raise ValueError("'Mevcut sınır' için listeden bir yarıçap seçin ya da sayı yazın.")

    def _sinir_secildi(self):
        b = self._sinir_degeri()
        self.e_ryeni.delete(0, "end")
        self.e_ryeni.insert(0, f"{r_g(b):.6g}")
        self._otomatik_sec()

    def _otomatik_sec(self):
        if not self.app.model:
            return
        try:
            b = self._sinir_degeri()
        except ValueError as e:
            messagebox.showinfo("Sınıra değen cavity'ler", str(e))
            return
        chler = cm.sinir_cavityleri(self.app.model, b, self.app.birim)
        self.lb.selection_clear(0, "end")
        for i, ch in enumerate(self._chler):
            if ch in chler:
                self.lb.selection_set(i)
        self._ciz()
        self._degisti()

    def kaydirma_kur(self, deger=None):
        """Arayüzdeki ayarlardan Kaydirma. deger verilirse taranan parametre (ΔR ya da yeni sınır)."""
        app = self.app
        if not app.model:
            raise ValueError("Önce 'Model ve Eşleştirme' sekmesinden dosyaları yükleyin.")
        if self.mod.get() == "nokta":
            if not self.hareket:
                raise ValueError("Henüz taşınan nokta yok: çizimdeki kareleri sürükleyin ya da 'Noktalar' "
                                 "tablosunda satıra çift tıklayın.")
            L = cm.UZUNLUK_M[app.birim]
            kay = cm.Kaydirma.noktalar(app.model, self.hareket, self.bagla.get(), cm.NOKTA_TOL_M / L,
                                       cm.ESLESME_TOL_M / L)
            kay.akis_tasi = self.akis_tasi.get()
            if not kay.akis_tasi:
                kay.aciklama += "  |  giriş/çıkış yarıçapları sabit"
            return kay
        chler = self._secili()
        if not chler:
            raise ValueError("Taşınacak en az bir cavity seçin (2. adım).")
        # kutulara yazılan değerler gösterim biriminde (mm / in); modele .flo biriminde verilir
        L = G["L"]
        if self.mod.get() == "oteleme":
            dx_g = sayi(self.e_dx, "ΔX")
            dr_g = sayi(self.e_dr, "ΔR") if deger is None else deger
            kay = cm.Kaydirma.oteleme(chler, r_d(dx_g), r_d(dr_g))
            kay.aciklama = f"Cavity kaydırma: ΔX = {dx_g:g} {L}, ΔR = {dr_g:g} {L}"
        else:
            b = self._sinir_degeri()
            yeni_g = sayi(self.e_ryeni, "Yeni sınır") if deger is None else deger
            tol = cm.ESLESME_TOL_M / cm.UZUNLUK_M[app.birim]
            kay = cm.Kaydirma.sinir(app.model, chler, b, r_d(yeni_g), tol, self.sinir_yontem.get())
            kay.aciklama = (f"Sınır taşıma ({'doğrusal esnet' if self.sinir_yontem.get() == 'esnet' else 'sadece sınırdaki noktalar'}): "
                            f"{r_(b)} → {FMT[L].format(yeni_g)} {L}")
        kay.yuzeyler = self._secili_yuzeyler(chler)
        kay.akis_tasi = self.akis_tasi.get()
        if kay.yuzeyler is not None:
            kay.aciklama += f"  |  taşınan yüzeyler: " + ", ".join(f"CH{c}-Y{n}" for c, n in sorted(kay.yuzeyler))
        if not kay.akis_tasi:
            kay.aciklama += "  |  giriş/çıkış yarıçapları sabit"
        return kay

    # ------------------------------------------------------------ nokta düzenleme
    def _harita(self):
        """Taşınan + bağlı noktalar: {tok.bas: yeni değer} (.flo biriminde)."""
        if not self.hareket or not self.app.model:
            return {}
        L = cm.UZUNLUK_M[self.app.birim]
        return cm.nokta_haritasi(self.app.model, self.hareket, self.bagla.get(), cm.NOKTA_TOL_M / L)[0]

    def _nokta_yuzey_secildi(self):
        self.nokta_sec = self._nokta_map.get(self.nokta_yuz.get())
        self._ciz()
        self._nokta_tablosu()

    def _canvas_yuzey_secti(self, ch, no):
        self.nokta_sec = (ch, no)
        self.nokta_yuz.set(next((k for k, v in self._nokta_map.items() if v == (ch, no)), ""))
        self._ciz()
        self._nokta_tablosu()

    def _nokta_sifirla(self):
        self.hareket = {}
        self.haric = set()
        self._onizlemeyi_temizle("Taşınan noktalar sıfırlandı.")
        self._nokta_tablosu()

    def _nokta_konumu(self, ch, no, i):
        """Noktanın şu anki (taşınmışsa yeni) konumu, .flo biriminde."""
        if (ch, no, i) in self.hareket:
            return self.hareket[(ch, no, i)]
        y = self.app.model.cav[ch].yuzeyler[no - 1]
        return y.x[i].deger, y.r[i].deger

    def _nokta_ata(self, i, x, r):
        """Seçili yüzeyin i. noktasını (x, r) [.flo birimi] konumuna taşır."""
        ch, no = self.nokta_sec
        y = self.app.model.cav[ch].yuzeyler[no - 1]
        n = min(len(y.x), len(y.r))
        if self.dogrultu.get() and n >= 2 and i in (0, n - 1):
            # uç nokta: komşu noktadan uca giden doğru üzerine izdüşüm
            j = 1 if i == 0 else n - 2
            xj, rj = self._nokta_konumu(ch, no, j)
            ux, ur = y.x[i].deger - y.x[j].deger, y.r[i].deger - y.r[j].deger
            d2 = ux * ux + ur * ur
            if d2 > 1e-18:
                t = ((x - xj) * ux + (r - rj) * ur) / d2
                x, r = xj + t * ux, rj + t * ur
        x0, r0 = y.x[i].deger, y.r[i].deger
        if abs(x - x0) < 1e-12 and abs(r - r0) < 1e-12:
            self.hareket.pop((ch, no, i), None)
        else:
            self.hareket[(ch, no, i)] = (x, r)

    def _nokta_suruklendi(self, i, x_g, r_g_):
        if not self.nokta_sec:
            return
        self._nokta_ata(i, r_d(x_g), r_d(r_g_))
        self._ciz()
        self._nokta_tablosu()
        self._degisti()

    def _nokta_elle(self):
        if not self.nokta_sec or not self.t_nok.selection():
            return
        i = int(self.t_nok.selection()[0])
        x, r = self._nokta_konumu(*self.nokta_sec, i)
        L = G["L"]
        yeni = simpledialog.askstring(
            f"Nokta {i + 1}", f"Yeni X ve R değerlerini [{L}] aralarında boşluk ya da ';' ile yazın:",
            initialvalue=f"{FMT[L].format(r_g(x))}; {FMT[L].format(r_g(r))}", parent=self)
        if not yeni:
            return
        try:
            xs, rs = [float(v.replace(",", ".")) for v in yeni.replace(";", " ").split()]
        except ValueError:
            messagebox.showerror("Nokta", "İki sayı yazın: X ve R (ör. 25.4; 121.92).")
            return
        eski = self.dogrultu.get()
        self.dogrultu.set(False)                 # elle yazılan değer olduğu gibi alınır
        try:
            self._nokta_ata(i, r_d(xs), r_d(rs))
        finally:
            self.dogrultu.set(eski)
        self._nokta_tablosu()
        self.onizle(sessiz=True)

    def _nokta_tablosu(self):
        t = self.t_nok
        t.delete(*t.get_children())
        app = self.app
        if not app.model or self.mod.get() != "nokta":
            return
        if not self.nokta_sec:
            self.nokta_bilgi.set("Listeden ya da çizimde bir yüzey seçin.")
            return
        ch, no = self.nokta_sec
        y = app.model.cav[ch].yuzeyler[no - 1]
        harita = self._harita()
        n = min(len(y.x), len(y.r))
        # bağlı noktalar: başka yüzeylerde değişenler
        bagli = []
        for c in app.model.cavler:
            for y2 in c.yuzeyler:
                if (c.nchamb, y2.no) == (ch, no):
                    continue
                if any(tk_.bas in harita and abs(harita[tk_.bas] - tk_.deger) > 1e-12 for tk_ in y2.r + y2.x):
                    bagli.append(f"CH{c.nchamb}-Y{y2.no}")
        for i in range(n):
            x0, r0 = y.x[i].deger, y.r[i].deger
            x1, r1 = harita.get(y.x[i].bas, x0), harita.get(y.r[i].bas, r0)
            notlar = ["uç"] if i in (0, n - 1) else []
            if (ch, no, i) in self.hareket:
                notlar.append("taşındı")
            elif (x1, r1) != (x0, r0):
                notlar.append("ortak köşe ile taşındı")
            t.insert("", "end", iid=str(i), tags=("secili",) if (x1, r1) != (x0, r0) else (), values=(
                i + 1, r_(x0), r_(r0), r_(x1), r_(r1), f"{r_g(x1 - x0):+.4f}", f"{r_g(r1 - r0):+.4f}",
                ", ".join(notlar)))
        self.nokta_bilgi.set(f"CH{ch} Yüzey {no} ({'rotor' if y.rotor else 'stator'}) - çizimde kareleri "
                             f"sürükleyin ya da satıra çift tıklayın.   Toplam taşınan nokta: {len(self.hareket)}"
                             + (f"   |   birlikte değişen diğer yüzeyler: {', '.join(bagli)}" if bagli else ""))

    # ------------------------------------------------------------ işlemler
    def onizle(self, sessiz=False):
        app = self.app
        try:
            kay = self.kaydirma_kur()
            o = cm.onizleme(app.model, app.sonuclar, app.birim, kay,
                            self.el_guncelle.get(), self.komsu_guncelle.get(), self.haric)
        except Exception as e:
            if sessiz:
                self._onizlemeyi_temizle(f"Önizleme yok: {e}")
            else:
                messagebox.showerror("Önizleme yapılamadı", str(e))
            return None
        self.son = (kay, o)
        self.t_kuv.delete(*self.t_kuv.get_children())
        for c in app.model.cavler:
            k0, k1 = o["eski"].get(c.nchamb), o["yeni"].get(c.nchamb)
            if not k0 and not k1:
                continue
            fr0, fr1 = k0 and k0["rotor"], k1 and k1["rotor"]
            fs0, fs1 = k0 and k0["stator"], k1 and k1["stator"]
            dfr = (fr1 - fr0) if k0 and k1 else None
            dfs = (fs1 - fs0) if k0 and k1 else None
            degisti = (dfr and abs(dfr) > 0.05) or (dfs and abs(dfs) > 0.05)
            self.t_kuv.insert("", "end", tags=("secili",) if degisti else (), values=(
                c.nchamb, c.ad, kuv(fr0), kuv(fr1), kuv(dfr, True), kuv(fs0), kuv(fs1), kuv(dfs, True),
                "taşındı" if c.nchamb in kay.chler else ""))
        d_r = o["yeni_rotor"] - o["eski_rotor"]
        d_s = o["yeni_stator"] - o["eski_stator"]
        self.t_kuv.insert("", "end", tags=("toplam",), values=(
            "", "TOPLAM", kuv(o["eski_rotor"]), kuv(o["yeni_rotor"]), kuv(d_r, True),
            kuv(o["eski_stator"]), kuv(o["yeni_stator"]), kuv(d_s, True), ""))
        self.t_deg.delete(*self.t_deg.get_children())
        for d in sorted(o["hepsi"], key=lambda d: (d.tur != "cavity", d.tur, d.tok.bas)):
            h = d.tok.bas in o["haric"]
            self.t_deg.insert("", "end", iid=str(d.tok.bas),
                              tags=("haric",) if h else (("uyari",) if d.tur == "komsu" else ()), values=(
                "Hayır" if h else "Evet", d.konum.replace("[komsu]", "[komşu]"), r_(d.eski),
                r_(d.yeni), f"{r_g(d.yeni - d.eski):+.5f}", f"{d.yeni:.5f}", TUR_ADI.get(d.tur, d.tur)))
        self.t_uy.delete("1.0", "end")
        self.t_uy.insert("end", "\n".join("• " + u for u in o["uyarilar"]) or "Uyarı yok.")
        n_uy = len(o["uyarilar"])
        self.alt_nb.tab(2, text=f" Uyarılar ({n_uy}) " if n_uy else " Uyarılar ")
        n_haric = f", {len(o['haric'])} değer yazılmayacak" if o["haric"] else ""
        self.ozet.set(f"{kay.aciklama}   |   {len(o['degisiklikler'])} değer değişecek{n_haric}   |   "
                      f"Rotor eksenel kuvveti: {kuv(o['eski_rotor'])} → {kuv(o['yeni_rotor'])} {G['F']}  "
                      f"(Δ = {kuv(d_r, True)} {G['F']})" + (f"   |   {n_uy} uyarı" if n_uy else "")
                      + "      [ön tahmin - dosya henüz değişmedi]")
        self._ciz()
        return o

    def _ciz(self, yuzey_listesi=True):
        app = self.app
        sec = self._secili() if getattr(self, "_chler", None) else set()
        if yuzey_listesi:
            self._yuzey_listesi()
        on = self.son[1]["geo_yeni"] if self.son else None
        self.geo.tutamac, self.geo.secili_yuzey = [], None
        if app.model and self.mod.get() == "nokta":
            sec = set()
            harita = self._harita()
            on = cm.geometri(app.model, harita) if harita else None
            if self.nokta_sec:
                ch, no = self.nokta_sec
                self.geo.secili_yuzey = self.nokta_sec
                sec = {ch}
                _, _, xs, rs = (on or cm.geometri(app.model))[ch]["yuzeyler"][no - 1]
                self.geo.tutamac = [(i, r_g(x), r_g(r)) for i, (x, r) in enumerate(zip(xs, rs))]
        self.geo.goster(geo_g(cm.geometri(app.model)) if app.model else {}, sec, geo_g(on), G["L"])

    def _yeni_metin(self):
        o = self.onizle()
        if o is None:
            return None, None
        if not o["degisiklikler"]:
            messagebox.showinfo("Değişiklik yok", "Yazılacak bir değer yok (bütün değerler aynı ya da "
                                                  "'Hayır' olarak işaretli).")
            return None, None
        metin = cm.metne_uygula(self.app.model.metin, o["degisiklikler"])
        hatali = cm.dogrula(metin, o["degisiklikler"])
        if hatali:
            raise RuntimeError("Doğrulama başarısız oldu, dosyaya hiçbir şey yazılmadı:\n" + "\n".join(hatali[:15]))
        return metin, o

    def yaz(self):
        app = self.app
        try:
            metin, o = self._yeni_metin()
            if metin is None:
                return
            yol = app.model.yol
            if not messagebox.askyesno(
                    "Kaydet", f"{len(o['degisiklikler'])} değer şu dosyaya yazılacak:\n\n{yol}\n\n"
                              f"İsterseniz sonra 'Son kaydetmeyi geri al' ile eski haline dönebilirsiniz.\n"
                              f"Devam edilsin mi?"):
                return
            with open(yol, "w", encoding="latin-1", newline="") as fh:
                fh.write(metin)
            with open(yol, "r", encoding="latin-1", newline="") as fh:
                hatali = cm.dogrula(fh.read(), o["degisiklikler"])
            if hatali:
                raise RuntimeError("Dosyaya yazıldı ama geri okumada doğrulama başarısız:\n" + "\n".join(hatali[:15]))
            self.geri = (yol, app.model.metin)
        except Exception as e:
            messagebox.showerror("Kaydedilemedi", str(e))
            return
        app.secili = self._secili()
        app.modeli_tekrar_oku()
        self.ozet.set(f"KAYDEDİLDİ ve doğrulandı: {len(o['degisiklikler'])} değer → {os.path.basename(yol)}.   "
                      f"Şimdi Flow Simulator'ı yeniden çalıştırın, ardından 'Sonuç Karşılaştırma' sekmesine "
                      f"bakın. (cav.out henüz eski geometriye ait olduğu için Model sekmesindeki yarıçap "
                      f"uyuşmazlığı uyarıları normaldir.)")

    def farkli_kaydet(self):
        try:
            metin, o = self._yeni_metin()
            if metin is None:
                return
            yol = filedialog.asksaveasfilename(
                title="Yeni .flo dosyasını kaydet", defaultextension=".flo",
                filetypes=[("Flow Simulator modeli", "*.flo")],
                initialdir=os.path.dirname(self.app.model.yol),
                initialfile=os.path.splitext(os.path.basename(self.app.model.yol))[0] + "_mod.flo")
            if not yol:
                return
            if os.path.abspath(yol) == os.path.abspath(self.app.model.yol):
                messagebox.showinfo("Aynı dosya", "Yüklü dosyanın üzerine yazmak için 'Kaydet (aynı .flo "
                                                  "dosyasına)' düğmesini kullanın; geri alma onunla çalışır.")
                return
            with open(yol, "w", encoding="latin-1", newline="") as fh:
                fh.write(metin)
        except Exception as e:
            messagebox.showerror("Kaydedilemedi", str(e))
            return
        self.ozet.set(f"Yeni dosyaya kaydedildi: {yol}  ({len(o['degisiklikler'])} değer). "
                      f"Yüklü model değişmedi. Dosya 'Sonuç Karşılaştırma' sekmesine 'yeni model' olarak eklendi.")
        self.app.karsilastir.yeni_flo.set(yol)

    def geri_al(self):
        if not self.geri:
            messagebox.showinfo("Geri al", "Geri alınacak bir kaydetme işlemi yok.")
            return
        yol, metin = self.geri
        try:
            with open(yol, "w", encoding="latin-1", newline="") as fh:
                fh.write(metin)
        except Exception as e:
            messagebox.showerror("Geri alınamadı", str(e))
            return
        self.geri = None
        self.app.modeli_tekrar_oku()
        self.ozet.set(f"Son kaydetme geri alındı; dosya önceki haline döndü: {os.path.basename(yol)}")


# ============================================================================
# 3) Duyarlılık Taraması sekmesi
# ============================================================================
class TaramaSekmesi(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        pad = {"padx": 6, "pady": 3}
        rehber(self, "'Cavity Kaydırma' sekmesindeki ayarlar (işlem, seçili cavity'ler, kapsam) kullanılır; "
                     "sadece taranan değer değişir. Cavity kaydırmada ΔR, sınır taşımada yeni sınır yarıçapı "
                     "taranır (ΔX eksenel kuvveti değiştirmez). Böylece Flow Simulator'ı çalıştırmadan, "
                     "hangi değerin ne kadar eksenel kuvvet değişimi getireceği önceden görülür."
               ).pack(fill="x", **pad)
        u = ttk.LabelFrame(self, text=" Tarama aralığı ")
        u.pack(fill="x", **pad)
        self.param = tk.StringVar(value="-")
        ttk.Label(u, text="Taranan büyüklük:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Label(u, textvariable=self.param, font=("Segoe UI", 10, "bold")).grid(
            row=0, column=1, columnspan=6, sticky="w", **pad)
        self.e = {}
        for k, (ad, v) in enumerate((("Başlangıç", "-0.1"), ("Bitiş", "0.1"), ("Nokta sayısı", "11"))):
            ttk.Label(u, text=ad).grid(row=1, column=2 * k, sticky="w", **pad)
            e = ttk.Entry(u, width=10, justify="right")
            e.insert(0, v)
            e.grid(row=1, column=2 * k + 1, **pad)
            e.bind("<Return>", lambda _e: self.tara())
            self.e[ad] = e
        ttk.Button(u, text="Taramayı başlat", style="Vurgu.TButton", command=self.tara).grid(
            row=1, column=6, padx=12)
        self.bilgi = tk.StringVar(value="Aralığı girip 'Taramayı başlat'a basın.")
        ttk.Label(self, textvariable=self.bilgi, foreground=BILGI_YAZI, wraplength=1200,
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=8)
        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True, **pad)
        self.grafik = Grafik(pw, height=320)
        pw.add(self.grafik, weight=3)
        f, self.t = agac(pw, [("v", "Taranan değer [{L}]", 130), ("fr", "Rotor Fx toplam [{F}]", 150),
                              ("dfr", "Δ Rotor Fx [{F}]", 120), ("dfs", "Δ Stator Fx [{F}]", 120),
                              ("det", "Cavity bazında Δ rotor Fx [{F}]", 400)], 8)
        self.t_ = f
        pw.add(f, weight=2)

    def guncelle_etiket(self):
        k = self.app.kaydirma
        b = G["L"]
        if not self.app.model:
            self.param.set("-  (önce model yükleyin)")
        elif k.mod.get() == "nokta":
            self.param.set("-  (nokta düzenlemede tarama yapılmaz; 'Cavity kaydır' ya da 'Sınır' işlemini seçin)")
        elif k.mod.get() == "oteleme":
            ch = ", ".join(f"CH{c}" for c in sorted(k._secili())) or "cavity seçilmedi!"
            self.param.set(f"ΔR - radyal kaydırma [{b}]     taşınan: {ch}")
        else:
            s = k.sinir.get().split("(")[0].strip() or "seçilmedi!"
            self.param.set(f"Yeni sınır yarıçapı [{b}]     mevcut sınır: {s}")
        basliklari_guncelle(self.t, b)

    def tara(self):
        app = self.app
        k = app.kaydirma
        self.guncelle_etiket()
        if k.mod.get() == "nokta":
            messagebox.showinfo("Tarama", "Nokta düzenleme modunda tarama yapılmaz. 'Cavity Kaydırma' "
                                          "sekmesinde 'Cavity'yi kaydır' ya da 'Sınır yarıçapını taşı' seçin.")
            return
        try:
            a, b = sayi(self.e["Başlangıç"], "Başlangıç"), sayi(self.e["Bitiş"], "Bitiş")
            n = int(sayi(self.e["Nokta sayısı"], "Nokta sayısı"))
            if n < 2 or n > 500:
                raise ValueError("Nokta sayısı 2 ile 500 arasında olmalı.")
            k.kaydirma_kur(a if k.mod.get() == "sinir" else None)     # ayar kontrolü
        except Exception as e:
            if not (k.mod.get() == "sinir" and "sınır" in str(e).lower() and "yarıçap" in str(e).lower()):
                messagebox.showerror("Tarama yapılamadı", str(e))
                return
        degerler = [a + (b - a) * i / (n - 1) for i in range(n)]
        sonuc, atlanan = [], []
        for v in degerler:
            try:
                kay = k.kaydirma_kur(v)
                o = cm.onizleme(app.model, app.sonuclar, app.birim, kay,
                                k.el_guncelle.get(), k.komsu_guncelle.get(), k.haric)
                sonuc.append((v, o))
            except ValueError:
                atlanan.append(v)
        if not sonuc:
            messagebox.showerror("Tarama yapılamadı", "Aralıktaki hiçbir değer hesaplanamadı. Sınır taşımada "
                                                      "yeni yarıçap, sabit kalan uçların arasında olmalı.")
            return
        o0 = sonuc[0][1]
        r0, s0 = o0["eski_rotor"], o0["eski_stator"]
        self.t.delete(*self.t.get_children())
        xs, dr, ds = [], [], []
        for v, o in sonuc:
            det = []
            for ch in sorted(o["yeni"]):
                e0, e1 = o["eski"].get(ch), o["yeni"].get(ch)
                if e0 and e1 and abs(e1["rotor"] - e0["rotor"]) > 0.05:
                    det.append(f"CH{ch}: {(e1['rotor'] - e0['rotor']) / KAT[G['F']]:+.0f}")
            self.t.insert("", "end", values=(f"{v:.4f}", kuv(o["yeni_rotor"]), kuv(o["yeni_rotor"] - r0, True),
                                             kuv(o["yeni_stator"] - s0, True), "    ".join(det)))
            xs.append(v)
            dr.append((o["yeni_rotor"] - r0) / KAT[G["F"]])
            ds.append((o["yeni_stator"] - s0) / KAT[G["F"]])
        self.grafik.ciz(xs, [("Δ Rotor Fx (toplam)", dr, ROTOR_RENK), ("Δ Stator Fx (toplam)", ds, STATOR_RENK)],
                        self.param.get().split("     ")[0], f"Δ Fx [{G['F']}]   (+ : +X yönü)")
        egim = (dr[-1] - dr[0]) / (xs[-1] - xs[0]) if len(xs) > 1 and xs[-1] != xs[0] else 0
        self.bilgi.set(f"Ortalama eğim: {egim:+,.1f} {G['F']}/{G['L']}      ".replace(",", " ")
                       + f"Mevcut rotor eksenel kuvveti: {kuv(r0)} {G['F']}"
                       + (f"      Hesaplanamayan değerler: {', '.join(f'{v:g}' for v in atlanan)}"
                          if atlanan else ""))


# ============================================================================
# 4) Sonuç Karşılaştırma sekmesi
# ============================================================================
KAR_KOLON = [("ch", "CH", 45), ("ad", "Cavity adı", 80), ("p0", "Basınç önce [{P}]", 125),
             ("p1", "Basınç sonra [{P}]", 125), ("dp", "ΔP [{dP}]", 80), ("xk0", "β önce", 70),
             ("xk1", "β sonra", 70), ("t0", "T önce [K]", 80), ("t1", "T sonra [K]", 80),
             ("r0", "ρ önce [{rho}]", 105), ("r1", "ρ sonra [{rho}]", 105),
             ("w0", "Windage önce", 115), ("w1", "Windage sonra", 115),
             ("f0", "Rotor Fx önce [{F}]", 120), ("f1", "Rotor Fx sonra [{F}]", 120),
             ("df", "Δ Rotor Fx [{F}]", 110), ("not", "Not", 160)]


class KarsilastirSekmesi(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        pad = {"padx": 6, "pady": 3}
        rehber(self, "Kaydırmadan sonra Flow Simulator'ı yeniden çalıştırın. Önceki modeli (baz) ve yeni modeli "
                     "(.flo + Flow Simulator'ın ürettiği yeni .cav.out) seçip 'Karşılaştır'a basın. Her cavity için "
                     "basınç, swirl (β), sıcaklık, windage ve rotor eksenel kuvvetindeki GERÇEK değişim listelenir."
               ).pack(fill="x", **pad)
        d = ttk.LabelFrame(self, text=" Karşılaştırılacak modeller ")
        d.pack(fill="x", **pad)
        self.baz_flo, self.baz_cav = tk.StringVar(), tk.StringVar()
        self.yeni_flo, self.yeni_cav = tk.StringVar(), tk.StringVar()
        ttk.Label(d, text="Model dosyası (.flo)", foreground="#495057").grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(d, text="Cavity sonuçları (.cav.out)", foreground="#495057").grid(row=0, column=4, sticky="w",
                                                                                   padx=6)
        for r, (ad, fv, cv) in enumerate((("Önceki model (baz)", self.baz_flo, self.baz_cav),
                                          ("Yeni model", self.yeni_flo, self.yeni_cav)), start=1):
            ttk.Label(d, text=ad, font=("Segoe UI", 10, "bold")).grid(row=r, column=0, sticky="w", **pad)
            ttk.Entry(d, textvariable=fv, width=35).grid(row=r, column=1, sticky="ew", **pad)
            ttk.Button(d, text="Gözat…", command=lambda fv=fv, cv=cv: self._flo(fv, cv)).grid(row=r, column=2)
            ttk.Entry(d, textvariable=cv, width=35).grid(row=r, column=4, sticky="ew", **pad)
            ttk.Button(d, text="Gözat…", command=lambda cv=cv: dosya_sor(
                cv, "Cavity sonuç dosyasını seçin", [("Cavity sonuçları", "*.cav.out *.out")])
                       ).grid(row=r, column=5, padx=(0, 6))
        ttk.Button(d, text="Önceki model = şu an yüklü model", command=self._baz_yuklu).grid(
            row=3, column=1, sticky="w", **pad)
        ttk.Button(d, text="Karşılaştır", style="Vurgu.TButton", command=self.karsilastir).grid(
            row=3, column=4, columnspan=2, sticky="e", **pad)
        d.grid_columnconfigure(1, weight=1)
        d.grid_columnconfigure(4, weight=1)
        self.bilgi = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.bilgi, foreground=BILGI_YAZI, wraplength=1300,
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=8)
        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True, **pad)
        f, self.t = agac(pw, KAR_KOLON, 10)
        sol_hizala(self.t, "ad")
        pw.add(f, weight=2)
        self.geo = GeoCanvas(pw, height=260)
        pw.add(self.geo, weight=2)

    def _flo(self, fv, cv):
        if dosya_sor(fv, "Model dosyasını (.flo) seçin", [("Flow Simulator modeli", "*.flo")]):
            cv.set(cavout_tahmin(fv.get()) or cv.get())

    def _baz_yuklu(self):
        m = self.app.model_sekmesi
        self.baz_flo.set(m.flo.get())
        self.baz_cav.set(m.cav.get())

    def karsilastir(self):
        try:
            for ad, v in (("Önceki model .flo", self.baz_flo), ("Önceki model .cav.out", self.baz_cav),
                          ("Yeni model .flo", self.yeni_flo), ("Yeni model .cav.out", self.yeni_cav)):
                if not v.get().strip():
                    raise ValueError(f"'{ad}' dosyası seçilmedi.")
            mb, mn = cm.Model.oku(self.baz_flo.get()), cm.Model.oku(self.yeni_flo.get())
            sb, sn = cm.cavout_oku(self.baz_cav.get()), cm.cavout_oku(self.yeni_cav.get())
            if sn or sb:                                  # birimler yeni cav.out'a göre (ENG / SI)
                gosterim_ayarla(next(iter((sn or sb).values())).sistem)
                basliklari_guncelle(self.t, "-")
            bb, _ = cm.birim_tespit(mb, sb)
            bn, _ = cm.birim_tespit(mn, sn)
            if bb != bn:
                raise ValueError(f"İki modelin uzunluk birimi farklı görünüyor: önceki {bb}, yeni {bn}.")
            kb, rb, _ = cm.kuvvet_ozeti(mb, sb, bb)
            kn, rn, _ = cm.kuvvet_ozeti(mn, sn, bn)
        except Exception as e:
            messagebox.showerror("Karşılaştırılamadı", str(e))
            return
        self.t.delete(*self.t.get_children())
        satirlar, uy = cm.kontrol(mn, sn, bn)
        uy_ch = {s["ch"] for s in satirlar if s["durum"] != "OK"}
        gb, gn = cm.geometri(mb), cm.geometri(mn)
        for ch in sorted(set(mb.cav) | set(mn.cav)):
            b, n = sb.get(ch), sn.get(ch)
            fb, fn = kb.get(ch), kn.get(ch)
            ad = (mn.cav.get(ch) or mb.cav.get(ch)).ad
            df = (fn["rotor"] - fb["rotor"]) if fb and fn else None
            geo_fark = ch in gb and ch in gn and gb[ch]["yuzeyler"] != gn[ch]["yuzeyler"]
            notlar = (["geometri değişti"] if geo_fark else []) + (["yarıçap uyuşmazlığı"] if ch in uy_ch else [])
            self.t.insert("", "end", tags=("secili",) if geo_fark else (), values=(
                ch, ad, bas_(b and b.p_pa), bas_(n and n.p_pa),
                bas_((n.p_pa - b.p_pa) if b and n else None, fark=True),
                f_(b and b.xk, "{:.4f}"), f_(n and n.xk, "{:.4f}"), f_(b and b.t_k), f_(n and n.t_k),
                rho_(cm.yogunluk(b)), rho_(cm.yogunluk(n)),
                f_(b and b.windage), f_(n and n.windage), kuv(fb and fb["rotor"]), kuv(fn and fn["rotor"]),
                kuv(df, True), ", ".join(notlar)))
        self.t.insert("", "end", tags=("toplam",), values=(
            "", "TOPLAM", "", "", "", "", "", "", "", "", "", "", "", kuv(rb), kuv(rn), kuv(rn - rb, True), ""))
        self.bilgi.set(f"Rotor toplam eksenel kuvveti: {kuv(rb)} → {kuv(rn)} {G['F']}   "
                       f"(Δ = {kuv(rn - rb, True)} {G['F']})"
                       + ("      Dikkat: yeni modelde yarıçap uyuşmazlığı var; seçilen cav.out bu .flo ile "
                          "çalıştırılmış olmayabilir." if uy_ch else ""))
        self.geo.goster(geo_g(gb, bb), set(), geo_g(gn, bn), G["L"], "Önceki model: düz çizgi     Yeni model: yeşil kesikli")
        self.app.ayarlari_kaydet()


# ============================================================================
# Uygulama
# ============================================================================
AYAR_YOLU = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "CavityBukucu", "ayarlar.json")


class Uygulama(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Cavity Bükücü  -  cavity kaydırma ve eksenel kuvvet")
        self.geometry("1280x740")
        self.minsize(1000, 600)
        try:
            self.state("zoomed")
        except tk.TclError:
            pass
        self._stil()
        self.model, self.sonuclar, self.birim, self.secili = None, {}, "in", set()
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=6, pady=6)
        self.model_sekmesi = ModelSekmesi(nb, self)
        self.kaydirma = KaydirmaSekmesi(nb, self)
        self.tarama = TaramaSekmesi(nb, self)
        self.karsilastir = KarsilastirSekmesi(nb, self)
        nb.add(self.model_sekmesi, text="  1 · Model ve Eşleştirme  ")
        nb.add(self.kaydirma, text="  2 · Cavity Kaydırma  ")
        nb.add(self.tarama, text="  3 · Duyarlılık Taraması  ")
        nb.add(self.karsilastir, text="  4 · Sonuç Karşılaştırma  ")
        nb.bind("<<NotebookTabChanged>>", lambda _e: self.tarama.guncelle_etiket())
        self.ayarlari_yukle()
        self.protocol("WM_DELETE_WINDOW", self.kapat)

    def _stil(self):
        for ad in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            try:
                tkfont.nametofont(ad).configure(family="Segoe UI", size=10)
            except tk.TclError:
                pass
        st = ttk.Style(self)
        st.configure("Treeview", rowheight=24, font=("Segoe UI", 10))
        st.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))
        st.configure("TNotebook.Tab", padding=(10, 4), font=("Segoe UI", 10))
        st.configure("TLabelframe.Label", font=("Segoe UI", 10, "bold"), foreground="#343a40")
        st.configure("Vurgu.TButton", font=("Segoe UI", 10, "bold"), padding=(10, 4))

    def model_ayarla(self, model, sonuclar, birim):
        self.model, self.sonuclar, self.birim = model, sonuclar, birim
        # gösterim birimleri: cav.out'ta ENG yazıyorsa ENG, SI yazıyorsa SI
        DOSYA["birim"] = birim
        gosterim_ayarla(next(iter(sonuclar.values())).sistem if sonuclar else ("ENG" if birim == "in" else "SI"))
        for t in (self.kaydirma.t_kuv, self.kaydirma.t_deg):
            basliklari_guncelle(t, birim)
        self.secili = {c for c in self.secili if c in model.cav}
        self.model_sekmesi.yenile()
        self.kaydirma.yenile()
        self.tarama.guncelle_etiket()
        if not self.karsilastir.baz_flo.get():
            self.karsilastir._baz_yuklu()

    def modeli_tekrar_oku(self):
        self.model_sekmesi.yukle()

    # ------------------------------------------------------------ ayarlar
    def ayarlari_kaydet(self):
        m, k = self.model_sekmesi, self.karsilastir
        veri = {"flo": m.flo.get(), "cav": m.cav.get(), "birim": m.birim_sec.get(),
                "yontem": cm.KUVVET_YONTEMI, "ab": cm.AB_KAYNAGI, "kapsam": self.kaydirma.kapsam.get(),
                "baz_flo": k.baz_flo.get(), "baz_cav": k.baz_cav.get(),
                "yeni_flo": k.yeni_flo.get(), "yeni_cav": k.yeni_cav.get()}
        try:
            os.makedirs(os.path.dirname(AYAR_YOLU), exist_ok=True)
            with open(AYAR_YOLU + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(veri, fh, ensure_ascii=False, indent=2)
            os.replace(AYAR_YOLU + ".tmp", AYAR_YOLU)
        except OSError:
            pass

    def ayarlari_yukle(self):
        try:
            with open(AYAR_YOLU, "r", encoding="utf-8") as fh:
                v = json.load(fh)
        except (OSError, ValueError):
            v = {}
        m, k = self.model_sekmesi, self.karsilastir
        if not v.get("flo"):                       # ilk açılış: klasördeki ilk .flo
            klasor = os.path.dirname(os.path.abspath(__file__))
            flolar = sorted(f for f in os.listdir(klasor) if f.lower().endswith(".flo"))
            if flolar:
                v["flo"] = os.path.join(klasor, flolar[0])
                v["cav"] = cavout_tahmin(v["flo"])
        m.flo.set(v.get("flo", ""))
        m.cav.set(v.get("cav", ""))
        if v.get("birim") in ["Otomatik"] + list(cm.UZUNLUK_M):
            m.birim_ayarla(v["birim"])
        if v.get("kapsam") in ("sadece", "eleman", "hepsi"):
            k_ = self.kaydirma
            k_.kapsam.set(v["kapsam"])
            k_.el_guncelle.set(v["kapsam"] in ("eleman", "hepsi"))
            k_.komsu_guncelle.set(v["kapsam"] == "hepsi")
        if v.get("yontem") in cm.YONTEMLER:
            cm.KUVVET_YONTEMI = v["yontem"]
            m.yontem.set(cm.YONTEMLER[v["yontem"]])
        if v.get("ab") in cm.AB_KAYNAKLARI:
            cm.AB_KAYNAGI = v["ab"]
            m.ab.set(cm.AB_KAYNAKLARI[v["ab"]])
        for ad in ("baz_flo", "baz_cav", "yeni_flo", "yeni_cav"):
            getattr(k, ad).set(v.get(ad, ""))
        if m.flo.get() and os.path.exists(m.flo.get()):
            self.after(100, lambda: m.yukle(sessiz=True))

    def kapat(self):
        self.ayarlari_kaydet()
        self.destroy()


if __name__ == "__main__":
    Uygulama().mainloop()
