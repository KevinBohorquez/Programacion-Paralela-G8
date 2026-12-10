"""Genera presentacion/presentacion-final.html a partir de plantilla.html y de los CSV versionados.

Cada cifra y cada gráfico salen de results/: no hay valores escritos a mano en los gráficos.
Uso (desde la raíz del repositorio):  python presentacion/construir.py
"""
import base64
import csv
import html
import math
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
P = RAIZ / "presentacion"
B = RAIZ / "results" / "bench"
F = RAIZ / "results" / "figures"
C = RAIZ / "results" / "cientifico"

# Paleta (de las referencias): hielo, cielo, acero, azul, marino, noche; Venice, Rock y Merino.
COL = dict(hielo="#c0e6fd", cielo="#80aad3", acero="#5b86b6", azul="#3f6593", marino="#1b3554", noche="#000f22",
           venice="#16587B", rock="#84B3CE", merino="#F5EEDD", oro="#f2c46d")
SERIE = {"openmp": "#5b86b6", "mpi_estatico": "#16587B", "mpi_dinamico": "#80aad3", "hibrido": "#f2c46d"}
NOMBRE = {"serial": "Secuencial", "openmp": "OpenMP", "mpi_estatico": "MPI E1", "mpi_dinamico": "MPI E2",
          "hibrido": "Híbrido"}


def leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v, dec=2):
    """Número con coma decimal y espacio de miles, como en el informe."""
    s = f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s


def b64(ruta):
    tipo = "image/png" if str(ruta).endswith(".png") else "image/jpeg"
    return f"data:{tipo};base64," + base64.b64encode(Path(ruta).read_bytes()).decode()


# ---------------------------------------------------------------- gráficos SVG
def ejes(W, H, m, ymax, yticks, fmt=lambda v: num(v, 0), ylab="", claro=False):
    """Rejilla horizontal y etiquetas del eje Y."""
    l, r, t, b = m
    tinta = "#4d6a8f" if claro else "#9fc0e3"
    rej = "#d3e3f4" if claro else "rgba(192,230,253,.12)"
    out = []
    for v in yticks:
        y = t + (H - t - b) * (1 - v / ymax)
        out.append(f'<line x1="{l}" y1="{y:.1f}" x2="{W - r}" y2="{y:.1f}" stroke="{rej}" stroke-width="1"/>')
        out.append(f'<text x="{l - 10}" y="{y + 4:.1f}" text-anchor="end" class="tk" fill="{tinta}">{fmt(v)}</text>')
    if ylab:
        out.append(f'<text x="{14}" y="{t + (H - t - b) / 2:.0f}" transform="rotate(-90 14 {t + (H - t - b) / 2:.0f})" '
                   f'text-anchor="middle" class="ax" fill="{tinta}">{ylab}</text>')
    return out


def lineas(series, xs, xlabels, ymax, yticks, W=760, H=420, ylab="", ideal=None, claro=False, fmt_y=None,
           etiquetas=True, m=(64, 150, 24, 46), xlab="recursos (hilos o procesos)"):
    """series: lista de (nombre, color, [y...], ancho). xs: posiciones 0..1."""
    l, r, t, b = m
    fmt_y = fmt_y or (lambda v: num(v, 0))
    pw, ph = W - l - r, H - t - b
    X = lambda u: l + pw * u
    Y = lambda v: t + ph * (1 - v / ymax)
    tinta = "#4d6a8f" if claro else "#9fc0e3"
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img">']
    out += ejes(W, H, m, ymax, yticks, fmt_y, ylab, claro)
    for u, lab in zip(xs, xlabels):
        out.append(f'<text x="{X(u):.1f}" y="{H - b + 22}" text-anchor="middle" class="tk" fill="{tinta}">{lab}</text>')
    out.append(f'<text x="{l + pw / 2:.0f}" y="{H - 4}" text-anchor="middle" class="ax" fill="{tinta}">{xlab}</text>')
    if ideal:
        pts = " ".join(f"{X(u):.1f},{Y(v):.1f}" for u, v in zip(xs, ideal))
        out.append(f'<polyline points="{pts}" fill="none" stroke="{tinta}" stroke-dasharray="6 6" stroke-width="2" opacity=".7"/>')
        out.append(f'<text x="{X(xs[-1]) - 6:.1f}" y="{Y(ideal[-1]) - 10:.1f}" text-anchor="end" class="tk" fill="{tinta}">ideal</text>')
    ult = []
    for i, (nom, col, ys, ancho) in enumerate(series):
        d = " ".join(("M" if j == 0 else "L") + f"{X(u):.1f},{Y(v):.1f}" for j, (u, v) in enumerate(zip(xs, ys)))
        dl = 0.25 + i * 0.35
        out.append(f'<path d="{d}" pathLength="1" class="ln" style="--d:{dl:.2f}s" fill="none" stroke="{col}" '
                   f'stroke-width="{ancho}" stroke-linecap="round" stroke-linejoin="round"/>')
        for j, (u, v) in enumerate(zip(xs, ys)):
            out.append(f'<circle cx="{X(u):.1f}" cy="{Y(v):.1f}" r="5.5" class="pt" style="--d:{dl + 0.25 + j * .12:.2f}s" '
                       f'fill="{col}" stroke="{"#fff" if claro else "#0b1a30"}" stroke-width="2"/>')
        ult.append([Y(ys[-1]), nom, col, ys[-1], dl])
    if etiquetas:  # etiquetas a la derecha sin solaparse
        ult.sort()
        for k in range(1, len(ult)):
            if ult[k][0] - ult[k - 1][0] < 22:
                ult[k][0] = ult[k - 1][0] + 22
        for y, nom, col, v, dl in ult:
            out.append(f'<text x="{X(xs[-1]) + 14:.1f}" y="{y + 5:.1f}" class="lb pt" style="--d:{dl + 1:.2f}s" fill="{col}">'
                       f'{nom} <tspan class="lbv">{fmt_y(v) if v < 100 else num(v, 0)}</tspan></text>')
    out.append("</svg>")
    return "\n".join(out)


def barras(grupos, nombres, colores, ymax, yticks, W=760, H=400, ylab="", claro=False, fmt_v=lambda v: num(v, 2),
           ref=None, reflab="", m=(64, 20, 30, 54), destacar=None, valores=True, ancho_rel=.72, ref_izq=False):
    """grupos: lista de (etiqueta, [valores por serie])."""
    l, r, t, b = m
    pw, ph = W - l - r, H - t - b
    Y = lambda v: t + ph * (1 - v / ymax)
    tinta = "#4d6a8f" if claro else "#9fc0e3"
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img">']
    out += ejes(W, H, m, ymax, yticks, lambda v: num(v, 1 if ymax < 5 else 0), ylab, claro)
    ng, ns = len(grupos), len(nombres)
    gw = pw / ng
    bw = gw * ancho_rel / ns
    for gi, (glab, vals) in enumerate(grupos):
        x0 = l + gi * gw + gw * (1 - ancho_rel) / 2
        for si, v in enumerate(vals):
            if v is None:
                continue
            x = x0 + si * bw
            y = Y(v)
            dl = 0.2 + gi * .12 + si * .06
            hl = destacar and destacar == (gi, si)
            out.append(f'<rect x="{x + 2:.1f}" y="{y:.1f}" width="{bw - 4:.1f}" height="{t + ph - y:.1f}" rx="5" class="br" '
                       f'style="--d:{dl:.2f}s" fill="{colores[si]}"{" stroke=" + chr(34) + COL["oro"] + chr(34) + " stroke-width=" + chr(34) + "3" + chr(34) if hl else ""}/>')
            if valores:
                out.append(f'<text x="{x + bw / 2:.1f}" y="{y - 7:.1f}" text-anchor="middle" class="bv pt" style="--d:{dl + .6:.2f}s" '
                           f'fill="{"#1b3554" if claro else "#e8f3fd"}">{fmt_v(v)}</text>')
        out.append(f'<text x="{l + gi * gw + gw / 2:.1f}" y="{H - b + 22}" text-anchor="middle" class="tk" fill="{tinta}">{glab}</text>')
    if ref is not None:
        y = Y(ref)
        out.append(f'<line x1="{l}" y1="{y:.1f}" x2="{W - r}" y2="{y:.1f}" stroke="{COL["oro"]}" stroke-width="2.5" stroke-dasharray="8 6" class="pt" style="--d:.1s"/>')
        out.append(f'<text x="{(l + 8) if ref_izq else (W - r - 4)}" y="{y - 8:.1f}" text-anchor="{"start" if ref_izq else "end"}" class="tk pt" style="--d:.2s" fill="{COL["oro"]}">{reflab}</text>')
    out.append("</svg>")
    return "\n".join(out)


def leyenda(nombres, colores, claro=False):
    return '<div class="legend">' + "".join(
        f'<span><i style="background:{c}"></i>{n}</span>' for n, c in zip(nombres, colores)) + "</div>"


# ---------------------------------------------------------------- datos de rendimiento (PC de referencia)
def datos_x():
    T = {}
    x1 = leer(B / "x1.csv")
    serial = next(float(f["media"]) for f in x1 if f["backend"] == "serial")
    rec = [1, 2, 4, 8, 16]
    xs = [i / 4 for i in range(5)]
    sp, ef, kf, mejor_h = {}, {}, {}, {}
    for bk in ("openmp", "mpi_estatico", "mpi_dinamico", "hibrido"):
        ys = []
        for r in rec:
            filas = [f for f in x1 if f["backend"] == bk and int(f["recursos"]) == r]
            f = min(filas, key=lambda f: float(f["media"]))
            s = serial / float(f["media"])
            ys.append(s)
            if bk == "hibrido":
                mejor_h[r] = f"{f['procesos']}×{f['hilos']}"
            ef.setdefault(bk, []).append(s / r)
            kf.setdefault(bk, []).append(None if r == 1 else (1 / s - 1 / r) / (1 - 1 / r))
        sp[bk] = ys
    T["X1_SVG"] = lineas([(NOMBRE[k], SERIE[k], v, 4 if k == "hibrido" else 3) for k, v in sp.items()],
                         xs, rec, 16, [0, 4, 8, 12, 16], ylab="speedup", ideal=rec,
                         fmt_y=lambda v: num(v, 1))
    T["X1_LEG"] = leyenda([NOMBRE[k] for k in sp], [SERIE[k] for k in sp])
    T["T1X1"] = num(serial, 2)
    T["S16_OMP"] = num(sp["openmp"][-1], 2)
    T["S16_E1"] = num(sp["mpi_estatico"][-1], 2)
    T["S16_E2"] = num(sp["mpi_dinamico"][-1], 2)
    T["S16_HIB"] = num(sp["hibrido"][-1], 2)
    T["HIB16_FACT"] = mejor_h[16]
    T["S8_OMP"] = num(sp["openmp"][3], 2)
    T["E8_OMP"] = num(ef["openmp"][3], 2)
    T["E16_OMP"] = num(ef["openmp"][4], 2)
    T["T16_HIB"] = num(serial / sp["hibrido"][-1], 2)
    # eficiencia por recursos
    grupos = [(str(r), [ef[k][i] for k in sp]) for i, r in enumerate(rec) if r > 1]
    T["EF_SVG"] = barras(grupos, [NOMBRE[k] for k in sp], [SERIE[k] for k in sp], 1.1, [0, .25, .5, .75, 1],
                         ylab="eficiencia S/p", fmt_v=lambda v: num(v, 2), ref=1, reflab="eficiencia ideal")
    T["KF16"] = num(kf["openmp"][-1], 3)
    T["KF8"] = num(kf["openmp"][3], 3)

    # X2 débil
    x2 = leer(B / "x2.csv")
    ser2 = [(NOMBRE[k], SERIE[k], [min(float(f["media"]) for f in x2 if f["backend"] == k and int(f["recursos"]) == r)
                                   for r in rec], 3) for k in ("openmp", "mpi_estatico", "mpi_dinamico", "hibrido")]
    t1x2 = next(float(f["media"]) for f in x2 if f["backend"] == "serial")
    T["X2_SVG"] = lineas(ser2, xs, rec, 12, [0, 3, 6, 9, 12], ylab="tiempo (s)", ideal=[t1x2] * 5,
                         fmt_y=lambda v: num(v, 1), xlab="recursos (cada uno con 2,5 millones de temporadas)")
    T["X2_LEG"] = T["X1_LEG"]
    T["X2_T1"] = num(t1x2, 2)
    T["X2_OMP16"] = num(ser2[0][2][-1], 2)
    T["X2_OMP8"] = num(ser2[0][2][3], 2)
    T["X2_GUST"] = num(t1x2 / ser2[0][2][-1] * 16, 1)

    # X3 carga: throughput (millones de temporadas por segundo)
    x3 = leer(B / "x3.csv")
    cargas = [1_000_000, 10_000_000, 100_000_000]
    bks = ["serial", "openmp", "mpi_estatico", "mpi_dinamico", "hibrido"]
    cols = ["#9fb4cc", SERIE["openmp"], SERIE["mpi_estatico"], SERIE["mpi_dinamico"], SERIE["hibrido"]]
    grupos = []
    for n in cargas:
        vals = []
        for k in bks:
            filas = [f for f in x3 if f["backend"] == k and int(f["n"]) == n]
            f = min(filas, key=lambda f: float(f["media"]))
            vals.append(n / float(f["media"]) / 1e6)
        grupos.append(({1_000_000: "N = 10⁶", 10_000_000: "N = 10⁷", 100_000_000: "N = 10⁸"}[n], vals))
    T["X3_SVG"] = barras(grupos, [NOMBRE[k] for k in bks], cols, 3.6, [0, 1, 2, 3], ylab="millones de temporadas / s",
                         fmt_v=lambda v: num(v, 2))
    T["X3_LEG"] = leyenda([NOMBRE[k] for k in bks], cols)
    e2 = [f for f in x3 if f["backend"] == "mpi_dinamico"]
    T["X3_E2_1E6"] = num(next(float(f["media"]) for f in e2 if f["n"] == "1000000"), 3)
    T["X3_OMP_1E6"] = num(next(float(f["media"]) for f in x3 if f["backend"] == "openmp" and f["n"] == "1000000"), 3)
    T["X3_SER_1E8"] = num(next(float(f["media"]) for f in x3 if f["backend"] == "serial" and f["n"] == "100000000"), 1)
    T["X3_HIB_1E8"] = num(min(float(f["media"]) for f in x3 if f["backend"] == "hibrido" and f["n"] == "100000000"), 1)

    t1 = leer(B / "secuencial_t1.csv")[0]
    T["T1"] = num(float(t1["media"]), 2)
    T["T1_US"] = num(float(t1["us_por_escenario"]), 3)
    T["T1_SD"] = num(float(t1["desviacion"]), 2)
    horas = 1.87e10 * float(t1["us_por_escenario"]) / 1e6 / 3600
    T["HORAS_SEQ"] = num(horas, 1)
    T["HORAS_SEQ_INT"] = str(round(horas))
    return T


# ---------------------------------------------------------------- E1 frente a E2 (homogéneo y heterogéneo)
def datos_e1e2():
    T = {}
    hom, het = [], []
    for p in (2, 4, 8, 16):
        f = leer(B / "laboratorio" / f"mpi_homogeneo_p{p}_resumen.csv")[0]
        hom.append(float(f["razon_e2_e1"]))
        g = leer(B / "heterogeneo" / f"mpi_heterogeneo_p{p}_resumen.csv")[0]
        clave = "razon_e2_e1" if "razon_e2_e1" in g else next(k for k in g if "e2" in k and "e1" in k and "raz" in k)
        het.append(float(g[clave]))
    grupos = [(f"p = {p}", [a, b]) for p, a, b in zip((2, 4, 8, 16), hom, het)]
    T["E1E2_SVG"] = barras(grupos, ["Clúster homogéneo (3 × i9-14900K)", "Clúster heterogéneo (3 laptops)"],
                           [COL["cielo"], COL["oro"]], 2.2, [0, .5, 1, 1.5, 2], ylab="tiempo E2 / tiempo E1",
                           fmt_v=lambda v: num(v, 2), ref=1, reflab="E1 = E2", destacar=(3, 1))
    T["E1E2_LEG"] = leyenda(["Laboratorio: 3 PC iguales", "Angela + Miguel + Elizabeth: 3 PC distintas"],
                            [COL["cielo"], COL["oro"]])
    T["HOM16"], T["HET16"] = num(hom[-1], 2), num(het[-1], 2)
    T["HET16_PCT"] = str(round((1 - het[-1]) * 100))
    # trabajo por nodo con 16 procesos (heterogéneo)
    g = leer(B / "heterogeneo" / "mpi_heterogeneo_p16.csv")
    T["HET_RAW"] = ""
    return T


def trabajo_het():
    """Trabajo por PC con 16 procesos, del resumen .md (E1 fijo, E2 según velocidad)."""
    txt = (B / "heterogeneo" / "mpi_heterogeneo_p16_resumen.md").read_text(encoding="utf-8").splitlines()[2]
    celdas = [c.strip() for c in txt.strip("|").split("|")]
    e1 = dict(x.split("=") for x in celdas[13].split(";"))
    e2 = dict(x.split("=") for x in celdas[14].split(";"))
    orden = [("master", "Angela · i5-12450HX"), ("nodo1", "Miguel · Ultra 9 275HX"),
             ("achliii-HP-ProBook-440-G6", "Elizabeth · i7-8565U")]
    filas = []
    for k, nom in orden:
        a, b = int(e1[k]) / 2e7 * 100, int(e2[k]) / 2e7 * 100
        filas.append((nom, a, b))
    return filas


def datos_h3():
    T = {}
    lotes = [15625, 62500, 250000, 1000000]
    series = []
    for p, col in ((8, COL["cielo"]), (16, COL["oro"])):
        ys = []
        for L in lotes:
            if L == 62500:
                f = leer(B / "heterogeneo" / f"mpi_heterogeneo_p{p}_resumen.csv")[0]
            else:
                f = leer(B / "heterogeneo" / f"h3_p{p}_lote{L}_resumen.csv")[0]
            ys.append(float(f["t_e2"]))
        series.append((f"E2 con {p} procesos", col, ys, 3.5))
        if p == 16:
            i = min(range(4), key=lambda j: ys[j])
            T["H3_BEST_L"], T["H3_BEST_T"] = num(lotes[i], 0), num(ys[i], 2)
            T["H3_WORST_T"], T["H3_DEF_T"] = num(max(ys), 2), num(ys[1], 2)
    T["H3_SVG"] = lineas(series, [0, 1 / 3, 2 / 3, 1], ["15 625", "62 500", "250 000", "1 000 000"], 12, [0, 3, 6, 9, 12],
                         ylab="tiempo (s)", xlab="tamaño del bloque B (temporadas por mensaje)", fmt_y=lambda v: num(v, 2))
    return T


# ---------------------------------------------------------------- X8 y CUDA
def datos_x8():
    T = {}
    lab = leer(B / "laboratorio" / "x8.csv")
    het = leer(B / "heterogeneo" / "x8.csv")
    var = ["mpi", "mpi_openmp", "mpi_openmp_gpu"]
    nom = ["MPI", "MPI + OpenMP", "MPI + OpenMP + GPU"]

    def s(filas, amb, v):
        return float(next(f["speedup_t1"] for f in filas if f["n"] == "20000000" and f["ambito"] == amb and f["variante"] == v))
    grupos = [("1 PC del lab", [s(lab, "local", v) for v in var]), ("3 PC del lab", [s(lab, "cluster", v) for v in var]),
              ("1 laptop (Angela)", [s(het, "local", v) for v in var]), ("3 laptops", [s(het, "cluster", v) for v in var])]
    cols = [COL["acero"], COL["cielo"], COL["oro"]]
    T["X8_SVG"] = barras(grupos, nom, cols, 40, [0, 10, 20, 30, 40], ylab="speedup frente a T1 (N = 2·10⁷)",
                         fmt_v=lambda v: num(v, 1), destacar=(1, 2))
    T["X8_LEG"] = leyenda(nom, cols)
    T["X8_LAB_GPU"] = num(grupos[1][1][2], 1)
    T["X8_LAB_CPU"] = num(grupos[1][1][0], 1)
    T["X8_HET_GPU"] = num(grupos[3][1][2], 1)
    return T


def datos_cuda():
    T = {}
    # docs/resultados-cuda.md §1 (RTX 4060, N = 10⁷ · tabla versionada); se leen de la tabla para no copiar a mano
    txt = (RAIZ / "docs" / "resultados-cuda.md").read_text(encoding="utf-8")
    fil = [l for l in txt.splitlines() if l.startswith("| ") and "×" in l and "Grilla" not in l]
    puntos = []
    for l in fil:
        c = [x.strip() for x in l.strip("|").split("|")]
        if len(c) < 5 or not re.match(r"^\d", c[0].strip("*")):
            continue
        grillas = [g.strip() for g in re.split(r"/", re.sub(r"\(.*?\)", "", c[0]))]
        sps = [float(x.replace(",", ".").replace("*", "")) for x in c[4].split("/")]
        for g, v in zip(grillas, sps):
            puntos.append((g.replace(" ", ""), v))
    sel = [p for p in puntos if p[0].endswith("×256")] + [p for p in puntos if p[0] in ("24×128", "120×128", "24×512")]
    vistos, orden = set(), []
    for g, v in sel:
        if g not in vistos:
            vistos.add(g)
            orden.append((g, v))
    orden.sort(key=lambda gv: (int(gv[0].split("×")[0]), gv[0]))
    best = max(orden, key=lambda gv: gv[1])
    grupos = [(g.replace("×", "×"), [v]) for g, v in orden]
    T["CUDA_SVG"] = barras(grupos, ["speedup"], [COL["cielo"]], 12, [0, 3, 6, 9, 12], ylab="speedup frente a T1",
                           fmt_v=lambda v: num(v, 1), ref=4.68, reflab="OpenMP, 6 hilos: 4,68×",
                           destacar=(orden.index(best), 0), ancho_rel=.6, ref_izq=True)
    T["CUDA_BEST"], T["CUDA_BEST_G"] = num(best[1], 2), best[0]
    return T


# ---------------------------------------------------------------- riesgo
EST = [("tumbes_puertopizarro", "Tumbes · Puerto Pizarro"), ("tumbes_eltigre", "Tumbes · El Tigre"),
       ("piura_miraflores", "Piura · Miraflores"), ("piura_bernal", "Piura · Bernal"), ("lima_chosica", "Lima · Chosica")]


def datos_riesgo():
    T = {}
    r = leer(C / "tablas_h5" / "riesgo.csv")
    get = lambda e, g, c: next(float(f["p_hat"]) for f in r if f["estacion"] == e and f["regimen"] == g and int(float(f["capacidad"])) == c)
    banda = lambda e, g, c: next((float(f["banda_inf"]), float(f["banda_sup"])) for f in r if f["estacion"] == e and f["regimen"] == g and int(float(f["capacidad"])) == c)
    filas = []
    for e, nom in EST:
        n6, ni6 = get(e, "normal", 6), get(e, "el_nino", 6)
        bi, bs = banda(e, "el_nino", 6)
        filas.append(
            f'<div class="rk a" style="--d:{.35 + len(filas) * .15:.2f}s"><div class="rk-n">{nom}</div>'
            f'<div class="rk-bars"><div class="rk-b"><i class="n" style="--w:{max(n6 * 100, .6):.2f}%"></i><span>{pct(n6)}</span></div>'
            f'<div class="rk-b"><i class="e" style="--w:{max(ni6 * 100, .6):.2f}%"></i><em class="band" style="--l:{bi * 100:.1f}%;--r:{bs * 100:.1f}%"></em>'
            f'<span>{pct(ni6)}</span></div></div></div>')
    T["RIESGO_FILAS"] = "\n".join(filas)
    # mapa de calor C = 2..65 para El Niño y normal
    caps = sorted({int(float(f["capacidad"])) for f in r})
    celdas = []
    for e, nom in EST:
        for g, gn in (("normal", "normal"), ("el_nino", "El Niño")):
            fila = [f'<div class="hm-l">{nom.split(" · ")[1]} <small>{gn}</small></div>']
            for i, c in enumerate(caps):
                v = get(e, g, c)
                a = min(1, math.sqrt(v / .75))
                fila.append(f'<div class="hm-c" title="C = {c} mm/día: {pct(v)}" style="--a:{a:.3f};--d:{.2 + i * .03:.2f}s"></div>')
            celdas.append("".join(fila))
    T["HEAT"] = "\n".join(f'<div class="hm-r">{c}</div>' for c in celdas)
    T["HEAT_CAPS"] = "".join(f"<span>{c}</span>" for c in caps)
    T["P_TIGRE_N6"] = pct(get("tumbes_eltigre", "normal", 6))
    T["P_PIZARRO_E6"] = pct(get("tumbes_puertopizarro", "el_nino", 6))
    T["P_BERNAL_E6"] = pct(get("piura_bernal", "el_nino", 6))
    T["P_BERNAL_N6"] = pct(get("piura_bernal", "normal", 6))
    return T


def pct(v):
    if v == 0:
        return "0 %"
    if v < 0.0001:
        m, e = f"{v:.0e}".split("e")
        sup = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
        return f"{m}·10{str(int(e)).translate(sup)}"
    if v < 0.001:
        return f"{v * 100:.2f} %".replace(".", ",")
    return f"{v * 100:.1f} %".replace(".", ",")


# ---------------------------------------------------------------- capturas del panel (ANSI → HTML)
def paleta256():
    base = ["#000000", "#cd3131", "#0dbc79", "#e5e510", "#2472c8", "#bc3fbc", "#11a8cd", "#e5e5e5",
            "#666666", "#f14c4c", "#23d18b", "#f5f543", "#3b8eea", "#d670d6", "#29b8db", "#ffffff"]
    pal = base[:]
    for r in range(6):
        for g in range(6):
            for b in range(6):
                f = lambda x: 0 if x == 0 else 55 + x * 40
                pal.append(f"#{f(r):02x}{f(g):02x}{f(b):02x}")
    for i in range(24):
        v = 8 + i * 10
        pal.append(f"#{v:02x}{v:02x}{v:02x}")
    return pal


PAL = paleta256()


def ansi_html(texto, max_lineas=None):
    fg = bg = None
    bold = rev = dim = False
    out = []
    lineas = texto.rstrip("\n").split("\n")
    while lineas and not re.sub(r"\x1b\[[0-9;]*m", "", lineas[-1]).strip():
        lineas.pop()
    if max_lineas:
        lineas = lineas[:max_lineas]
    for ln in lineas:
        partes = re.split(r"(\x1b\[[0-9;]*m)", ln)
        buf = []
        for p in partes:
            m = re.fullmatch(r"\x1b\[([0-9;]*)m", p)
            if m:
                cod = [int(x) if x else 0 for x in m.group(1).split(";")] if m.group(1) else [0]
                i = 0
                while i < len(cod):
                    c = cod[i]
                    if c == 0:
                        fg = bg = None; bold = rev = dim = False
                    elif c == 1:
                        bold = True
                    elif c == 2:
                        dim = True
                    elif c == 7:
                        rev = True
                    elif c == 22:
                        bold = dim = False
                    elif c == 27:
                        rev = False
                    elif 30 <= c <= 37:
                        fg = PAL[c - 30]
                    elif 90 <= c <= 97:
                        fg = PAL[c - 90 + 8]
                    elif 40 <= c <= 47:
                        bg = PAL[c - 40]
                    elif 100 <= c <= 107:
                        bg = PAL[c - 100 + 8]
                    elif c == 39:
                        fg = None
                    elif c == 49:
                        bg = None
                    elif c in (38, 48) and i + 2 < len(cod) and cod[i + 1] == 5:
                        (fg if False else None)
                        if c == 38:
                            fg = PAL[cod[i + 2]]
                        else:
                            bg = PAL[cod[i + 2]]
                        i += 2
                    elif c in (38, 48) and i + 4 < len(cod) and cod[i + 1] == 2:
                        col = "#%02x%02x%02x" % tuple(cod[i + 2:i + 5])
                        if c == 38:
                            fg = col
                        else:
                            bg = col
                        i += 4
                    i += 1
                continue
            if not p:
                continue
            f, b = fg, bg
            if rev:
                f, b = (b or "#0b1626"), (f or "#d6e4f5")
            st = []
            if f:
                st.append(f"color:{f}")
            if b:
                st.append(f"background:{b}")
            if bold:
                st.append("font-weight:700")
            if dim:
                st.append("opacity:.6")
            t = html.escape(p)
            buf.append(f'<span style="{";".join(st)}">{t}</span>' if st else t)
        out.append("".join(buf))
    return "\n".join(out)


def capturas():
    T = {}
    d = P / "recursos" / "capturas"
    for f in sorted(d.glob("cap_*.ans")):
        clave = "CAP_" + f.stem[4:].upper()
        T[clave] = ansi_html(f.read_text(encoding="utf-8", errors="replace"))
    reel = [("01_MENU", "Menú y uso de CPU de las 3 PC"), ("03_E1E2_VIVO2", "E1 frente a E2 · en marcha"),
            ("04_E1E2_FIN", "E1 frente a E2 · resultado"), ("06_CARRERA_FIN", "Carrera en el clúster"),
            ("11_CARRERA_BACKENDS_FIN", "Carrera de backends"), ("07_MEDIDOS", "Resultados medidos"),
            ("09_RIESGO2", "Explorador de riesgo")]
    T["REEL"] = "\n".join(
        f'<div class="term"><div class="bar"><i></i><i></i><i></i><span>panel_cluster.py · {t}</span></div>'
        f'<pre>{T["CAP_" + k]}</pre></div>' for k, t in reel if "CAP_" + k in T)
    return T


# ---------------------------------------------------------------- armado
def main():
    T = {}
    T.update(datos_x())
    T.update(datos_e1e2())
    T.update(datos_h3())
    T.update(datos_x8())
    T.update(datos_cuda())
    T.update(datos_riesgo())
    T.update(capturas())
    filas = trabajo_het()
    T["TRAB_HET"] = "\n".join(
        f'<div class="tw a" style="--d:{.3 + i * .2:.1f}s"><div class="tw-n">{n}</div>'
        f'<div class="tw-b"><i class="e1" style="--w:{a:.1f}%"><b>{num(a, 1)} %</b></i></div>'
        f'<div class="tw-b"><i class="e2" style="--w:{b:.1f}%"><b>{num(b, 1)} %</b></i></div></div>'
        for i, (n, a, b) in enumerate(filas))
    T["IMG_UNMSM"] = b64(P / "recursos" / "unmsm.png")
    T["IMG_RIESGO_TIGRE"] = b64(F / "h5" / "riesgo_tumbes_eltigre.png")
    T["IMG_ENSO"] = b64(F / "h5" / "riesgo_comparacion_enso.png")
    T["IMG_X8_FRAC"] = b64(F / "heterogeneo" / "x8_fraccion_bloques.png")
    T["IMG_LAB_HIB"] = b64(F / "laboratorio" / "lab_hibrido.png")
    plantilla = (P / "plantilla.html").read_text(encoding="utf-8")
    faltan = sorted(set(re.findall(r"\{\{([A-Z0-9_]+)\}\}", plantilla)) - set(T))
    if faltan:
        raise SystemExit(f"faltan valores para: {', '.join(faltan)}")
    salida = re.sub(r"\{\{([A-Z0-9_]+)\}\}", lambda m: T[m.group(1)], plantilla)
    (P / "presentacion-final.html").write_text(salida, encoding="utf-8")
    print(f"presentacion/presentacion-final.html ({len(salida) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
