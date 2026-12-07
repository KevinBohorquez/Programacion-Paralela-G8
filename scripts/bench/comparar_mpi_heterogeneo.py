#!/usr/bin/env python3
# T32 | Responsable: Lita | Comparación MPI estático/dinámico sobre nodos heterogéneos.
"""Compara E1 (pp_mpi_estatico) y E2 (pp_mpi_dinamico) con los MISMOS procesos, carga y semilla
repartidos entre varios nodos, usando ejecutar_barridos.py como biblioteca.

Por cada número de procesos: calentamiento + --reps repeticiones de cada esquema, verificación de k
entre ambos (deben coincidir), desbalance = max/media del trabajo (n_local) de los rangos que
trabajan (en E2 el maestro, rango 0, no procesa escenarios) y trabajo por nodo, asignando los rangos
con `--map-by slot` (llenan los slots de cada host en orden).

En nodos heterogéneos E1 reparte N/P fijo y espera al rango más lento; E2 da más bloques a los
nodos rápidos: su trabajo por nodo debería inclinarse hacia ellos. En un solo anfitrión (Compose)
los nodos son iguales y se espera desbalance ~1 en ambos.

Instrumentación (T32): cada rango publica en su línea [verif] el nodo donde corrió, t_computo (s
simulando escenarios), t_esquema (s desde la barrera hasta terminar su parte, con esperas y mensajes)
y los mensajes y bytes punto a punto que envió y recibió. Con ellos, por esquema: desbalance de tiempo
(max/media de t_computo de los rangos con trabajo), espera máxima de un trabajador (t_esquema -
t_computo), mensajes del esquema y trabajo/cómputo por nodo OBSERVADO (no deducido del hostfile).

Salidas: CSV completo (una fila por esquema y procesos), CSV resumen y una tabla Markdown en stdout.

Ejemplos (dentro del contenedor lanzador):
  python3 scripts/bench/comparar_mpi_heterogeneo.py --n 2e7 --procesos 4,8 \\
      --hosts nodo1:4,nodo2:4 --red-tcp eth0 --build-dir /opt/pp/build
  python3 scripts/bench/comparar_mpi_heterogeneo.py --n 2e5 --procesos 2 --reps 1 --build-dir build/docker
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _comun_bench as cb  # noqa: E402
import ejecutar_barridos as eb  # noqa: E402

ESQUEMAS = {"mpi_estatico": "e1", "mpi_dinamico": "e2"}


def construir_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=float, default=2e7)
    ap.add_argument("--procesos", default="4", help="lista separada por comas")
    ap.add_argument("--hosts", default="")
    ap.add_argument("--hostfile", default="")
    ap.add_argument("--red-tcp", default="")
    ap.add_argument("--lote", type=int, default=0)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--referencia", default="primera", choices=["serial", "primera", "ninguna"],
                    help="primera: E2 debe dar el mismo k que E1 (sin correr el secuencial)")
    ap.add_argument("--build-dir", default=str(eb.RAIZ / "build" / "docker"))
    ap.add_argument("--config", default=str(eb.RAIZ / "config" / "sintetico.yaml"))
    ap.add_argument("--semilla", type=int, default=20261015)
    ap.add_argument("--bind-mpi", default="")
    ap.add_argument("--salida", default=str(eb.RAIZ / "results" / "bench" / "mpi_heterogeneo.csv"))
    ap.add_argument("--desde-csv", default="",
                    help="CSV ya medidos (separados por comas): no ejecuta nada, solo resume en --salida")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--permitir-debug", action="store_true")
    return ap


def argumentos_ejecutor(a):
    """Traduce los argumentos de este script a los de ejecutar_barridos.py (x3 con una carga)."""
    args = ["--experimento", "x3", "--backend", "mpi_estatico,mpi_dinamico", "--recursos", a.procesos,
            "--cargas", str(int(a.n)), "--reps", str(a.reps), "--referencia", a.referencia,
            "--build-dir", a.build_dir, "--config", a.config, "--semilla", str(a.semilla),
            "--salida", a.salida]
    for bandera, valor in (("--hosts", a.hosts), ("--hostfile", a.hostfile), ("--red-tcp", a.red_tcp),
                           ("--bind-mpi", a.bind_mpi)):
        if valor:
            args += [bandera, valor]
    if a.lote:
        args += ["--lote", str(a.lote)]
    if a.dry_run:
        args.append("--dry-run")
    if a.permitir_debug:
        args.append("--permitir-debug")
    return args


def trabajo_nodos_texto(hosts, procesos, trabajo_rangos):
    """'nodo1=..;nodo2=..' a partir del n_local por rango ('a;b;c')."""
    if not trabajo_rangos:
        return ""
    trabajos = [int(x) for x in str(trabajo_rangos).split(";")]
    total = cb.trabajo_por_nodo(cb.asignar_rangos(hosts, int(procesos)), trabajos)
    return ";".join(f"{h}={t}" for h, t in total.items())


def _lista(texto, tipo=float):
    return [tipo(x) for x in str(texto).split(";")] if texto not in ("", None) else []


def metricas_esquema(f):
    """Métricas de T32 de una fila de ejecutar_barridos (vacías si el binario no publica t_computo)."""
    nodos = [x for x in str(f.get("nodo_rangos") or "").split(";") if x]
    tc, te = _lista(f.get("t_computo_rangos")), _lista(f.get("t_esquema_rangos"))
    trabajos = _lista(f.get("trabajo_rangos"), int)
    if not (nodos and tc and te and len(nodos) == len(tc) == len(te) == len(trabajos)):
        return {}
    con_trabajo = [r for r, n in enumerate(trabajos) if n > 0]
    fmt = lambda d, dec: ";".join(f"{h}={v:.{dec}f}" if isinstance(v, float) else f"{h}={v}" for h, v in d.items())
    return dict(
        desbalance_tiempo=cb.desbalance_tiempo(tc, trabajos),
        espera_max=max((te[r] - tc[r] for r in con_trabajo), default=0.0),
        mensajes=f.get("mensajes_esquema", ""),
        computo_nodos=fmt(cb.por_nodo([nodos[r] for r in con_trabajo], [tc[r] for r in con_trabajo]), 3),
        trabajo_nodos=fmt(cb.por_nodo(nodos, trabajos), 0),
    )


def resumir(filas, hosts):
    """Una fila por (procesos, n) con E1 y E2 lado a lado."""
    grupos = {}
    for f in filas:
        clave = (int(f["procesos"]), int(f["n"]))
        grupos.setdefault(clave, {})[ESQUEMAS[f["backend"]]] = f
    resumen = []
    for (procesos, n), g in grupos.items():
        r = dict(procesos=procesos, n=n)
        for e in ("e1", "e2"):
            f = g.get(e)
            r[f"t_{e}"] = float(f["media"]) if f else ""
            r[f"sd_{e}"] = float(f["desviacion"]) if f else ""
            r[f"desbalance_{e}"] = float(f["desbalance"]) if f and f.get("desbalance") not in ("", None) else ""
            m = metricas_esquema(f) if f else {}
            # Trabajo por nodo: el observado (nodo= de cada rango) si existe; si no, deducido del hostfile.
            r[f"nodos_{e}"] = m.get("trabajo_nodos") or (
                trabajo_nodos_texto(hosts, procesos, f.get("trabajo_rangos")) if f else "")
            for campo in ("desbalance_tiempo", "espera_max", "mensajes", "computo_nodos"):
                r[f"{campo}_{e}"] = m.get(campo, "")
        ambos = "e1" in g and "e2" in g
        r["razon_e2_e1"] = r["t_e2"] / r["t_e1"] if ambos and r["t_e1"] else ""
        r["mas_rapido"] = ("E2" if r["t_e2"] < r["t_e1"] else "E1") if ambos else ""
        r["equivalentes"] = int(all(str(f["equivalente"]) == "1" for f in g.values()))
        resumen.append(r)
    return resumen


def _fmt(x, dec):
    return f"{x:.{dec}f}" if isinstance(x, float) else str(x)


def tabla_markdown(resumen):
    cab = ["procesos", "n", "t_E1 (s)", "t_E2 (s)", "E2/E1", "más rápido", "desb. E1", "desb. E2",
           "desb. t E1", "desb. t E2", "espera máx E1 (s)", "espera máx E2 (s)", "mensajes E2",
           "trabajo por nodo E1", "trabajo por nodo E2", "cómputo por nodo E1 (s)", "cómputo por nodo E2 (s)", "V1"]
    lineas = ["| " + " | ".join(cab) + " |", "|" + "---|" * len(cab)]
    for r in resumen:
        celdas = [r["procesos"], r["n"], _fmt(r["t_e1"], 4), _fmt(r["t_e2"], 4), _fmt(r["razon_e2_e1"], 3),
                  r["mas_rapido"], _fmt(r["desbalance_e1"], 3), _fmt(r["desbalance_e2"], 3),
                  _fmt(r["desbalance_tiempo_e1"], 3), _fmt(r["desbalance_tiempo_e2"], 3),
                  _fmt(r["espera_max_e1"], 3), _fmt(r["espera_max_e2"], 3), r["mensajes_e2"],
                  r["nodos_e1"], r["nodos_e2"], r["computo_nodos_e1"], r["computo_nodos_e2"],
                  "ok" if r["equivalentes"] else "FALLA"]
        lineas.append("| " + " | ".join(str(c) for c in celdas) + " |")
    return "\n".join(lineas)


def main(argv=None):
    a = construir_parser().parse_args(argv)
    if a.desde_csv:  # solo resume CSV ya medidos por ejecutar_barridos.py (p. ej. docker/compose.yaml)
        codigo, filas = 0, []
        for ruta in a.desde_csv.split(","):
            with open(ruta, newline="") as f:
                filas += [r for r in csv.DictReader(f) if r["backend"] in ESQUEMAS]
    else:
        codigo = eb.main(argumentos_ejecutor(a))
        if a.dry_run or codigo not in (0, 2):
            return codigo
        with open(a.salida, newline="") as f:
            filas = list(csv.DictReader(f))
    hosts = cb.parsear_hosts(a.hosts) if a.hosts else (cb.leer_hostfile(a.hostfile) if a.hostfile else [])
    resumen = resumir(filas, hosts)
    ruta_resumen = Path(a.salida).with_name(Path(a.salida).stem + "_resumen.csv")
    with open(ruta_resumen, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(resumen[0].keys()))
        w.writeheader()
        w.writerows(resumen)
    tabla = tabla_markdown(resumen)
    Path(a.salida).with_name(Path(a.salida).stem + "_resumen.md").write_text(tabla + "\n", encoding="utf-8")
    print(tabla)
    print(f"escrito {ruta_resumen}")
    return codigo


if __name__ == "__main__":
    sys.exit(main())
