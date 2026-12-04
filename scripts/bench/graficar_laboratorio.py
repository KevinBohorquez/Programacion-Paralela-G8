#!/usr/bin/env python3
"""Figuras de la sesión del clúster del laboratorio (03/12/2026) a partir de sus CSV.

Lee results/bench/laboratorio/{secuencial_t1_master,x8,mpi_homogeneo_p*,hibrido_cluster}.csv y escribe
results/figures/laboratorio/lab_{x8,e1_e2,hibrido}.{png,svg} y una tabla resumen en
results/bench/laboratorio/resumen_laboratorio.csv. No mide nada: solo resume lo ya medido.

Uso:   python3 scripts/bench/graficar_laboratorio.py [--dir results/bench/laboratorio]
"""
import argparse
import csv
import statistics as st
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
COLORES = {"mpi": "#1f77b4", "mpi_openmp": "#2ca02c", "mpi_openmp_gpu": "#d62728"}
NOMBRES = {"mpi": "MPI (1 rango por núcleo)", "mpi_openmp": "MPI + OpenMP", "mpi_openmp_gpu": "MPI + OpenMP + GPU"}


def leer(ruta):
    with ruta.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def t1_master(d):
    fila, = leer(d / "secuencial_t1_master.csv")
    return float(fila["media"]), int(fila["n"])


def guardar(fig, destino, nombre):
    destino.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "svg"):
        fig.savefig(destino / f"{nombre}.{ext}", dpi=160, bbox_inches="tight")
    plt.close(fig)


def figura_x8(d, destino, t1, n_t1, resumen):
    filas = leer(d / "x8.csv")
    fig, (a, b) = plt.subplots(1, 2, figsize=(12, 4.6))
    for ambito, estilo in (("cluster", "-"), ("local", "--")):
        for var in COLORES:
            pts = sorted((int(f["n"]), float(f["media"])) for f in filas
                         if f["ambito"] == ambito and f["variante"] == var)
            a.plot([n for n, _ in pts], [n / t / 1e6 for n, t in pts], estilo, marker="o", color=COLORES[var],
                   label=f"{NOMBRES[var]} · {'3 PC' if ambito == 'cluster' else '1 PC'}")
    a.set_xscale("log")
    a.set_xlabel("N (escenarios)")
    a.set_ylabel("rendimiento (millones de escenarios/s)")
    a.set_title("X8: rendimiento por variante (media de 5 repeticiones)")
    a.grid(alpha=.3)
    a.legend(fontsize=8)
    puntos = [f for f in filas if int(f["n"]) == n_t1]
    etiquetas, valores, colores = [], [], []
    for ambito in ("local", "cluster"):
        for var in COLORES:
            f, = [x for x in puntos if x["ambito"] == ambito and x["variante"] == var]
            s = t1 / float(f["media"])
            corto = {"mpi": "MPI", "mpi_openmp": "+OMP", "mpi_openmp_gpu": "+OMP\n+GPU"}[var]
            etiquetas.append(f"{'1 PC' if ambito == 'local' else '3 PC'}\n{corto}")
            valores.append(s)
            colores.append(COLORES[var])
            resumen.append(dict(experimento="x8", configuracion=f"{ambito} {var}", n=n_t1, recursos=f["reparto"],
                                media_s=f"{float(f['media']):.4f}", cv=f"{float(f['cv']):.4f}", speedup_t1=f"{s:.2f}",
                                eficiencia=f"{s / int(f['nucleos']):.3f}", equivalente=f["equivalente"]))
    barras = b.bar(etiquetas, valores, color=colores)
    b.bar_label(barras, fmt="%.1f", fontsize=8)
    b.set_ylabel(f"speedup frente a T1 de master ({t1:.1f} s)")
    b.set_title(f"X8: speedup con N = {n_t1:.0e} (16 núcleos por PC según WSL)")
    b.tick_params(axis="x", labelsize=8)
    b.grid(axis="y", alpha=.3)
    guardar(fig, destino, "lab_x8")


def figura_e1_e2(d, destino, t1, resumen):
    datos = []
    rutas = [r for r in d.glob("mpi_homogeneo_p*.csv") if not r.stem.endswith("_resumen")]
    for ruta in sorted(rutas, key=lambda r: int(r.stem.rsplit("_p", 1)[1])):
        filas = {f["backend"]: f for f in leer(ruta)}
        e1, e2 = filas["mpi_estatico"], filas["mpi_dinamico"]
        p = int(e1["procesos"])
        datos.append((p, float(e1["media"]), float(e2["media"])))
        for f, nombre in ((e1, "E1 estático"), (e2, "E2 dinámico")):
            s = t1 / float(f["media"])
            resumen.append(dict(experimento="t32_homogeneo", configuracion=nombre, n=f["n"], recursos=f"{p} procesos",
                                media_s=f"{float(f['media']):.4f}", cv=f"{float(f['desviacion']) / float(f['media']):.4f}",
                                speedup_t1=f"{s:.2f}", eficiencia=f"{s / p:.3f}", equivalente=f["equivalente"]))
    datos.sort()
    ps = [p for p, _, _ in datos]
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.2))
    a.plot(ps, [t1 / x for _, x, _ in datos], "o-", label="E1 estático (p trabajadores)")
    a.plot(ps, [t1 / y for _, _, y in datos], "s-", label="E2 dinámico (p − 1 trabajadores)")
    a.plot(ps, ps, ":", color="gray", label="ideal")
    a.set_xscale("log", base=2)
    a.set_yscale("log", base=2)
    a.set_xticks(ps, [str(p) for p in ps])
    a.set_yticks([1] + ps, ["1"] + [str(p) for p in ps])
    a.set_xlabel("procesos MPI repartidos entre las 3 PC")
    a.set_ylabel("speedup frente a T1 de master")
    a.set_title("E1 frente a E2, N = 2e7")
    a.grid(alpha=.3)
    a.legend(fontsize=8)
    b.plot(ps, [y / x for _, x, y in datos], "o-", color="#d62728", label="medido: t(E2) / t(E1)")
    b.plot(ps, [p / (p - 1) for p in ps], ":", color="gray", label="p / (p − 1): solo pierde el maestro")
    b.set_xscale("log", base=2)
    b.set_xticks(ps, [str(p) for p in ps])
    b.set_xlabel("procesos MPI")
    b.set_ylabel("t(E2) / t(E1)")
    b.set_title("Costo de E2 en un clúster homogéneo")
    b.grid(alpha=.3)
    b.legend(fontsize=8)
    guardar(fig, destino, "lab_e1_e2")


def figura_hibrido(d, destino, t1, resumen):
    grupos = {}
    for f in leer(d / "hibrido_cluster.csv"):
        if f["calentamiento"] == "1" or f["repeticion"] == "0":
            continue
        grupos.setdefault((int(f["procesos"]), int(f["hilos"])), []).append(float(f["tiempo_s"]))
    puntos = []
    for (p, h), ts in sorted(grupos.items()):
        m = st.mean(ts)
        puntos.append((p * h, t1 / m))
        resumen.append(dict(experimento="hibrido_cluster", configuracion=f"{p} procesos x {h} hilos", n=20000000,
                            recursos=f"{p * h} hilos", media_s=f"{m:.4f}", cv=f"{st.stdev(ts) / m:.4f}",
                            speedup_t1=f"{t1 / m:.2f}", eficiencia=f"{t1 / m / (p * h):.3f}", equivalente="1"))
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.2))
    xs = [x for x, _ in puntos]
    a.plot(xs, [s for _, s in puntos], "o-", label="medido")
    a.plot(xs, xs, ":", color="gray", label="ideal")
    a.set_xlabel("hilos en total (3 procesos, uno por PC)")
    a.set_ylabel("speedup frente a T1 de master")
    a.set_title("Híbrido MPI + OpenMP en las 3 PC, N = 2e7")
    a.grid(alpha=.3)
    a.legend(fontsize=8)
    for x, s in puntos:
        a.annotate(f"{s:.1f}", (x, s), textcoords="offset points", xytext=(4, -12), fontsize=8)
    b.plot(xs, [s / x for x, s in puntos], "o-", color="#2ca02c")
    b.set_ylim(0, 1.05)
    b.set_xlabel("hilos en total")
    b.set_ylabel("eficiencia (speedup / hilos)")
    b.set_title("Eficiencia (sin puntos medidos entre 12 y 72 hilos)")
    b.grid(alpha=.3)
    guardar(fig, destino, "lab_hibrido")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, default=RAIZ / "results/bench/laboratorio")
    ap.add_argument("--figuras", type=Path, default=RAIZ / "results/figures/laboratorio")
    a = ap.parse_args()
    t1, n_t1 = t1_master(a.dir)
    resumen = []
    figura_x8(a.dir, a.figuras, t1, n_t1, resumen)
    figura_e1_e2(a.dir, a.figuras, t1, resumen)
    figura_hibrido(a.dir, a.figuras, t1, resumen)
    with (a.dir / "resumen_laboratorio.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(resumen[0]))
        w.writeheader()
        w.writerows(resumen)
    print(f"T1 master = {t1:.3f} s (N={n_t1}); {len(resumen)} filas en resumen_laboratorio.csv; figuras en {a.figuras}")


if __name__ == "__main__":
    main()
