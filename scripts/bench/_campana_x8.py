"""T56 | Angela (corrección del reparto: Lita): campaña X8; entrada pública: medir_cpu_gpu.py --experimento x8.

Compara los tres niveles con el MISMO hardware, en el clúster y en una sola PC (la que lanza):

  mpi             un proceso de un hilo por núcleo físico (pp_mpi_dinamico, E2)
  mpi_openmp      un trabajador por PC con todos sus núcleos en hilos OpenMP (pp_mpi_omp_cuda, GPU ocultas)
  mpi_openmp_gpu  por PC, un trabajador por GPU y otro OpenMP con los núcleos restantes (pp_mpi_omp_cuda)

En las tres el maestro de la cola E2 es el rango 0 y ocupa un núcleo de la primera PC del hostfile; cada
trabajador GPU ocupa un núcleo (su hilo de control). Así la demanda de cada PC es igual a sus núcleos
físicos y ningún punto queda sobresuscrito. Los núcleos y las GPU de cada PC no se declaran: se sondean
con mpirun antes de planear (los «slots» del hostfile no se usan).

Cada variante se lanza en modo MPMD, un contexto por PC (-np k --host pc:k ... : ...), porque cada PC puede
necesitar otro --hilos. pp_mpi_omp_cuda da la GPU w de una PC a su trabajador w (los trabajadores GPU van
primero en cada contexto); si un trabajador previsto como GPU vuelve a la CPU, el punto se rechaza.
Nunca se sustituye pp_mpi_omp_cuda por la implementación EXT2 (pp_mpi_dinamico_gpu).
"""

import argparse
import csv
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import socket
import statistics
import subprocess
import tempfile

import _comun_bench as cb

VARIANTES = ("mpi", "mpi_openmp", "mpi_openmp_gpu")
AMBITOS = ("cluster", "local")
SALIDA = "@SALIDA@"  # correr() lo cambia por el CSV temporal del rango 0
LANZADOR = Path(__file__).with_name("_lanzador_x8.py").resolve()


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--experimento", required=True, choices=["x8"])
    ap.add_argument("--build-dir", type=Path, default=Path("build/cuda"),
                    help="build con -DPP_BUILD_CUDA=ON y MPI (pp_mpi_omp_cuda con GPU)")
    ap.add_argument("--build-cpu-dir", type=Path, default=Path("build/docker"),
                    help="build con MPI (pp_mpi_dinamico, pp_serial y pp_mpi_omp_cuda); puede ser el mismo")
    ap.add_argument("--config", type=Path, default=cb.RAIZ / "config/sintetico.yaml")
    ap.add_argument("--cargas", default="1e7,2e7,5e7,1e8")
    ap.add_argument("--ambitos", default="cluster,local", help="cluster, local o ambos")
    ap.add_argument("--lote", type=int, default=62500)
    ap.add_argument("--semilla", type=int, default=20261015)
    ap.add_argument("--config-id", type=int, default=0)
    ap.add_argument("--repeticiones", type=int, default=5)
    ap.add_argument("--hostfile", type=Path, help="2–3 PC de T25; la primera es la que lanza (obligatorio con cluster)")
    ap.add_argument("--mpirun-extra", default="", help="opciones de red/SSH de T25, como una cadena")
    ap.add_argument("--t1-csv", type=Path, default=cb.RAIZ / "results/bench/secuencial_t1.csv")
    ap.add_argument("--salida", type=Path, default=cb.RAIZ / "results/bench/x8.csv")
    ap.add_argument("--figuras", type=Path, default=cb.RAIZ / "results/figures")
    ap.add_argument("--timeout", type=float, default=None)
    ap.add_argument("--host-en-reposo", action="store_true", help="confirmación del operador en todas las PC")
    ap.add_argument("--prueba", action="store_true",
                    help="corrida de prueba: sin exigencias de la campaña oficial; el CSV queda con oficial=0")
    ap.add_argument("--dry-run", action="store_true", help="sondea las PC e imprime el reparto y los comandos")
    ap.add_argument("--graficar", action="store_true", help="solo regenera las figuras desde el CSV de rangos")
    return ap


def ambitos(a):
    lista = [x.strip() for x in a.ambitos.split(",") if x.strip()]
    if not lista or any(x not in AMBITOS for x in lista) or len(set(lista)) != len(lista):
        raise ValueError("--ambitos acepta cluster, local o ambos, sin repetir")
    return [x for x in AMBITOS if x in lista]


def plan(a):
    cargas = [int(float(n)) for n in a.cargas.split(",")]
    if (not cargas or any(n < 1 for n in cargas) or len(set(cargas)) != len(cargas) or
            a.lote < 1 or a.repeticiones < 1):
        raise ValueError("cargas distintas y positivas, lote y repeticiones >= 1")
    return [(n, ambito, variante) for n in cargas for ambito in ambitos(a) for variante in VARIANTES]


def binario(a, variante):
    if variante == "mpi":
        return a.build_cpu_dir / "src/backends/mpi/pp_mpi_dinamico"
    build = a.build_dir if variante == "mpi_openmp_gpu" else a.build_cpu_dir
    return build / "src/backends/tres_niveles/pp_mpi_omp_cuda"


# ---------- hardware de cada PC y reparto ----------
def sondear(a, nombres, env, log=None):
    """Núcleos físicos y GPU de cada PC, observados con un rango por PC (rango i -> nombres[i])."""
    hosts = ",".join(f"{h}:1" for h in nombres)
    cmd = ["mpirun", "--map-by", "node", "--bind-to", "none", "-np", str(len(nombres)), "--host", hosts,
           *shlex.split(a.mpirun_extra), "python3", str(LANZADOR), "--sondeo"]
    if log:
        log.write(f"$ {shlex.join(cmd)}\n")
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
    if log:
        log.write(f"{r.stdout}\n{r.stderr}\n[codigo_salida] {r.returncode}\n")
    if r.returncode:
        raise ValueError(f"no se pudo sondear las PC ({r.returncode}): {(r.stdout + r.stderr).strip()[-400:]}")
    datos = {}
    for linea in r.stdout.splitlines():
        if linea.startswith("[x8-sondeo] "):
            d = json.loads(linea.removeprefix("[x8-sondeo] "))
            datos[int(d["rango"])] = d
    if set(datos) != set(range(len(nombres))):
        raise ValueError("el sondeo no devolvió el hardware de todas las PC")
    return [dict(nombre=nombres[i], host=datos[i]["host"], nucleos=int(datos[i]["nucleos_fisicos"]),
                 gpus=int(datos[i]["gpus"]), cpu=datos[i]["cpu"], gpu=datos[i]["gpu"]) for i in range(len(nombres))]


def reparto(variante, nodos):
    """Un contexto MPMD por PC: roles de sus rangos en orden (maestro, GPU, CPU) e hilos de sus trabajadores CPU."""
    contextos = []
    for i, nodo in enumerate(nodos):
        maestro = 1 if i == 0 else 0
        libres = nodo["nucleos"] - maestro
        if libres < 1:
            raise ValueError(f"{nodo['nombre']}: sin núcleos libres para trabajadores")
        if variante == "mpi":
            roles, hilos = ["cpu"] * libres, 1
        elif variante == "mpi_openmp":
            roles, hilos = ["cpu"], libres
        else:
            g = min(nodo["gpus"], libres)
            resto = libres - g
            roles, hilos = ["gpu"] * g + (["cpu"] if resto >= 1 else []), max(resto, 1)
        contextos.append(dict(nombre=nodo["nombre"], host=nodo["host"], nucleos=nodo["nucleos"],
                              roles=["maestro"] * maestro + roles, hilos=hilos))
    if variante == "mpi_openmp_gpu" and not any("gpu" in c["roles"] for c in contextos):
        raise ValueError("ninguna PC del ámbito tiene GPU NVIDIA visible: no hay variante MPI + OpenMP + GPU")
    if sum(len(c["roles"]) for c in contextos) < 2:
        raise ValueError("se necesitan al menos el maestro y un trabajador")
    return contextos


def roles_por_rango(contextos):
    return [rol for c in contextos for rol in c["roles"]]


def describir(contextos):
    """'master:M+G+C5;nodo1:G+C6' (M maestro, G trabajador GPU, Cn trabajador CPU con n hilos)."""
    partes = []
    for c in contextos:
        r = ["M" if rol == "maestro" else "G" if rol == "gpu" else f"C{c['hilos']}" for rol in c["roles"]]
        partes.append(f"{c['nombre']}:" + "+".join(r))
    return ";".join(partes)


def demanda(contextos):
    """Núcleos ocupados por PC: maestro y GPU un hilo cada uno; CPU sus hilos."""
    return {c["host"]: sum(c["hilos"] if rol == "cpu" else 1 for rol in c["roles"]) for c in contextos}


def comando(a, n, ambito, variante, contextos):
    cmd = ["mpirun", "--bind-to", "none", "--map-by", "slot",
           "-x", "OMP_PROC_BIND", "-x", "OMP_PLACES", "-x", "PP_COMMIT", "-x", "GIT_COMMIT"]
    if variante != "mpi_openmp_gpu":
        cmd += ["-x", "CUDA_VISIBLE_DEVICES"]  # vacía: las variantes CPU nunca usan la GPU
    cmd += shlex.split(a.mpirun_extra)
    exe = str(binario(a, variante).resolve())
    for j, c in enumerate(contextos):
        k = len(c["roles"])
        host = "localhost" if ambito == "local" else c["nombre"]
        if j:
            cmd.append(":")
        cmd += ["-np", str(k), "--host", f"{host}:{k}", "python3", str(LANZADOR), exe,
                "--config", str(a.config.resolve()), "--n", str(n), "--semilla", str(a.semilla),
                "--config-id", str(a.config_id), "--lote", str(a.lote)]
        if variante != "mpi":
            cmd += ["--hilos", str(c["hilos"])]
        cmd += ["--salida", SALIDA]
    return cmd


def entorno(env, variante):
    e = dict(env)
    if variante == "mpi_openmp_gpu":
        e.pop("CUDA_VISIBLE_DEVICES", None)
    else:
        e["CUDA_VISIBLE_DEVICES"] = ""
    return e


# ---------- ejecución y verificación ----------
def correr(cmd, env, log, timeout):
    with tempfile.TemporaryDirectory() as d:
        salida = Path(d) / "salida.csv"
        argv = [str(salida) if x == SALIDA else x for x in cmd]
        if SALIDA not in cmd:
            argv += ["--salida", str(salida)]
        log.write(f"$ {shlex.join(argv)}\n")
        log.flush()
        r = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=timeout)
        log.write(f"{r.stdout}\n{r.stderr}\n[codigo_salida] {r.returncode}\n")
        log.flush()
        if r.returncode or not salida.exists():
            raise ValueError(f"falló el simulador ({r.returncode}); consulte el log")
        return cb.leer_fila_simulador(salida), r.stdout, r.stderr


def firma(fila, n):
    hist = [int(x) for x in fila["hist512"].split(";")]
    if (int(fila["n"]) != n or len(hist) != 512 or min(hist) < 0 or sum(hist) != n or
            not 0 <= int(fila["k"]) <= n or not math.isfinite(float(fila["tiempo_s"])) or
            float(fila["tiempo_s"]) <= 0):
        raise ValueError("CSV del simulador incoherente (n, k, hist512 o tiempo)")
    return int(fila["k"]), tuple(hist)


def parsear_ext3(texto):
    """Líneas '[ext3] rango=R nodo=H local=L rol=X ...' de pp_mpi_omp_cuda -> {R: {...}}."""
    rangos = {}
    for linea in texto.splitlines():
        if linea.startswith("[ext3] rango="):
            d = dict(re.findall(r"(\w+)=(\S+)", linea))
            m = re.search(r"motivo=(.*)$", linea)
            if m:
                d["motivo"] = m.group(1)
            rangos[int(d["rango"])] = d
    return rangos


def verificar_rangos(stdout, stderr, n, contextos, ambito, variante, lote):
    previstos = roles_por_rango(contextos)
    procesos = len(previstos)
    rangos = cb.parsear_verif(stdout)
    hosts = {int(r): h for r, h in re.findall(r"\[x8-host\] rango=(\d+) host=(\S+)", stderr)}
    esperados = set(range(procesos))
    estados = re.findall(r"\bestado=(\w+)", stdout)
    if not estados or any(e != "OK" for e in estados):
        raise ValueError("falta estado=OK global o falló V3")
    if {r["rango"] for r in rangos} != esperados or set(hosts) != esperados:
        raise ValueError("faltan rangos o hostnames observados; no se infiere el reparto del hostfile")
    if any("bloques" not in r or "n_local" not in r for r in rangos):
        raise ValueError("T54/T55 deben publicar bloques y n_local de cada rango")
    rangos = [{**r, "bloques": int(r["bloques"]), "n_local": int(r["n_local"])} for r in rangos]
    if sum(r["n_local"] for r in rangos) != n or rangos[0]["n_local"] != 0:
        raise ValueError("suma de escenarios por rango incorrecta o maestro con trabajo propio")
    trabajadores = rangos[1:]
    if sum(r["bloques"] for r in trabajadores) != math.ceil(n / lote):
        raise ValueError("los bloques de trabajadores no cubren N; no se suma el contador del maestro")
    if any(r["n_local"] < 0 or r["bloques"] < 0 or r["n_local"] > r["bloques"] * lote or
           (r["bloques"] == 0) != (r["n_local"] == 0) for r in trabajadores):
        raise ValueError("bloques y escenarios incoherentes por trabajador")

    # Cada contexto MPMD debe caer en una PC distinta y todos sus rangos en la misma.
    inicio, pcs = 0, []
    for c in contextos:
        observados = {hosts[r] for r in range(inicio, inicio + len(c["roles"]))}
        if len(observados) != 1:
            raise ValueError(f"los rangos previstos para {c['nombre']} quedaron en varias PC: {sorted(observados)}")
        pcs.append(observados.pop())
        inicio += len(c["roles"])
    if len(set(pcs)) != len(pcs):
        raise ValueError("dos contextos del reparto cayeron en la misma PC")
    if (ambito == "cluster" and len(pcs) < 2) or (ambito == "local" and len(pcs) != 1):
        raise ValueError(f"{ambito}: número de PC observado incorrecto: {len(pcs)}")

    # Rol observado de cada rango: [ext3] de pp_mpi_omp_cuda; [gpu] en stderr como respaldo.
    gpu = {int(r) for r in re.findall(r"\[gpu\] rango=(\d+)", stdout + "\n" + stderr)}
    if variante == "mpi":
        if gpu or "[ext3]" in stdout:
            raise ValueError("se detectó GPU o tres niveles en la variante MPI")
        observados = dict(enumerate(previstos))
    else:
        ext3 = parsear_ext3(stdout)
        if set(ext3) != esperados:
            raise ValueError("pp_mpi_omp_cuda no publicó el rol de todos los rangos ([ext3])")
        observados = {r: d["rol"] for r, d in ext3.items()}
        for r, rol in observados.items():
            if (rol == "gpu") != (r in gpu) and rol != "maestro":
                raise ValueError(f"rango {r}: [ext3] y [gpu] no coinciden")
    for r, previsto in enumerate(previstos):
        if observados[r] != previsto:
            motivo = parsear_ext3(stdout).get(r, {}).get("motivo", "")
            if previsto == "gpu":
                raise ValueError(f"rango {r}: previsto GPU y volvió a la CPU ({motivo or 'sin motivo'}); "
                                 "no se acepta el fallback CPU como X8 GPU")
            raise ValueError(f"rango {r}: rol {observados[r]} y se esperaba {previsto}")
    if variante == "mpi_openmp_gpu" and not any(observados[r["rango"]] == "gpu" and r["n_local"] > 0
                                                for r in trabajadores):
        raise ValueError("variante GPU sin trabajo GPU observado")

    # Hilos efectivos de los trabajadores CPU (pp_mpi_omp_cuda los publica en su línea [verif]).
    hilos_previstos = [c["hilos"] for c in contextos for _ in c["roles"]]
    for r in trabajadores:
        if variante != "mpi" and previstos[r["rango"]] == "cpu":
            if int(r.get("hilos", -1)) != hilos_previstos[r["rango"]]:
                raise ValueError(f"rango {r['rango']}: {r.get('hilos')} hilos efectivos y se pidieron "
                                 f"{hilos_previstos[r['rango']]}")
    return [{"rango": r["rango"], "bloques": r["bloques"], "n_local": r["n_local"], "host": hosts[r["rango"]],
             "tipo": previstos[r["rango"]],
             "hilos": 0 if previstos[r["rango"]] == "maestro" else
             (hilos_previstos[r["rango"]] if previstos[r["rango"]] == "cpu" else 1)} for r in rangos]


def verificar_hardware(stderr, rangos, exe, config):
    from _lanzador_x8 import sha256
    hardware = {}
    for linea in stderr.splitlines():
        if linea.startswith("[x8-hardware] "):
            datos = json.loads(linea.removeprefix("[x8-hardware] "))
            hardware[datos["rango"]] = datos
    if set(hardware) != {r["rango"] for r in rangos}:
        raise ValueError("faltan metadatos observados de algún rango")
    exe_sha, config_sha = sha256(exe), sha256(config)
    for r in rangos:
        h = hardware[r["rango"]]
        if (h["host"] != r["host"] or h["binario_sha256"] != exe_sha or h["config_sha256"] != config_sha or
                not h["cpu"] or int(h["nucleos_fisicos"]) < 1 or not h["ram_gb"]):
            raise ValueError("binario/configuración distintos entre PC o hardware incompleto")
    return hardware


def escribir(ruta, filas):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)


def graficar(ruta, destino):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with ruta.open(encoding="utf-8", newline="") as f:
        filas = [r for r in csv.DictReader(f) if r["calentamiento"] == "0" and r["tipo"] != "maestro"]
    if not filas:
        raise ValueError("no hay mediciones de trabajadores para graficar")
    grupos, etiquetas, repeticiones = {}, {}, {}
    for r in filas:
        punto = (int(r["n"]), r["ambito"], r["variante"])
        trabajador = (r["host"], int(r["rango"]), r["tipo"])
        repeticiones.setdefault(punto, set()).add(r["repeticion"])
        grupos.setdefault(punto, {}).setdefault(trabajador, []).append(float(r["fraccion_bloques"]))
        etiquetas[trabajador] = f"{trabajador[0]} / rango {trabajador[1]} ({trabajador[2]})"
    puntos = list(grupos)
    fig, ejes = plt.subplots(2, 1, figsize=(max(10, len(puntos) * .5), 9), sharex=True)
    for ax, por_pc in zip(ejes, (False, True)):
        series = {}
        for i, punto in enumerate(puntos):
            for trabajador, valores in grupos[punto].items():
                clave = trabajador[0] if por_pc else etiquetas[trabajador]
                series.setdefault(clave, [0.] * len(puntos))[i] += sum(valores) / len(repeticiones[punto])
        fondo = [0.] * len(puntos)
        for etiqueta, valores in series.items():
            ax.bar(range(len(puntos)), valores, bottom=fondo, label=etiqueta)
            fondo = [x + y for x, y in zip(fondo, valores)]
        ax.set_ylim(0, 1.05)
        ax.set_ylabel("fracción de bloques WORK")
        ax.set_title("Por PC" if por_pc else "Por rango (media de repeticiones medidas)")
        ax.legend(fontsize=6, loc="upper left", bbox_to_anchor=(1, 1), ncol=1 if len(series) < 30 else 2)
    ejes[-1].set_xticks(range(len(puntos)), [f"N={n:g}\n{a}\n{v}" for n, a, v in puntos], rotation=75, fontsize=6)
    fig.suptitle(f"X8 · fuente: {ruta.name}")
    fig.tight_layout()
    destino.mkdir(parents=True, exist_ok=True)
    for ext in ("svg", "png"):
        fig.savefig(destino / f"x8_fraccion_bloques.{ext}", dpi=180, bbox_inches="tight")
    plt.close(fig)


# ---------- campaña ----------
def leer_t1(a, commit):
    """T1 de la PC que lanza (mismo commit, CPU, semilla y configuración); None en --prueba si no sirve."""
    try:
        with a.t1_csv.open(encoding="utf-8", newline="") as f:
            t1, = list(csv.DictReader(f))
        if (t1["commit"] != commit or t1["tipo_build"] != "Release" or int(t1["repeticiones"]) != 5 or
                int(t1["semilla"]) != a.semilla or int(t1["config_id"]) != a.config_id or
                t1["cpu"] != cb.info_cpu()[0]):
            raise ValueError("T1 no corresponde al commit, equipo, semilla o configuración actual; "
                             "medirlo antes en esta PC (medir_secuencial.py)")
        if any(not math.isfinite(float(t1[f"t{i}"])) or float(t1[f"t{i}"]) <= 0 for i in range(1, 6)):
            raise ValueError("T1 debe conservar cinco tiempos positivos y finitos")
        if not math.isclose(float(t1["media"]), statistics.mean(float(t1[f"t{i}"]) for i in range(1, 6)),
                            rel_tol=1e-9):
            raise ValueError("la media de T1 no coincide con sus cinco tiempos")
        return t1
    except (OSError, ValueError, KeyError):
        if a.prueba:
            return None
        raise


def comprobar_oficial(a, puntos):
    if a.repeticiones != 5 or not a.host_en_reposo:
        raise ValueError("la campaña oficial requiere cinco repeticiones y --host-en-reposo en todas las PC "
                         "(use --prueba para una corrida de prueba)")
    if min(n for n, _, _ in puntos) != 10_000_000 or max(n for n, _, _ in puntos) != 100_000_000:
        raise ValueError("la campaña oficial debe cubrir desde N=1e7 hasta N=1e8")
    if ambitos(a) != list(AMBITOS):
        raise ValueError("la campaña oficial mide el clúster y una sola PC (--ambitos cluster,local)")


def main(argv=None):
    a = parser().parse_args(argv)
    estado_path = None
    try:
        puntos = plan(a)
        rangos_csv = a.salida.with_name(a.salida.stem + "_rangos.csv")
        if a.graficar:
            graficar(rangos_csv, a.figuras)
            return 0
        if "cluster" in ambitos(a):
            if a.hostfile is None:
                raise ValueError("el ámbito cluster necesita --hostfile")
            nombres = [h for h, _ in cb.leer_hostfile(a.hostfile)]
            if not 2 <= len(set(nombres)) == len(nombres) <= 3:
                raise ValueError("el hostfile debe identificar dos o tres PC distintas de T25")
        else:
            nombres = ["localhost"]
        if not a.dry_run and not a.prueba:
            comprobar_oficial(a, puntos)
        commit = cb.commit_git()
        env = dict(os.environ, OMP_PROC_BIND="false", OMP_PLACES="cores", PP_COMMIT=commit, GIT_COMMIT=commit)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            env.update(OMPI_ALLOW_RUN_AS_ROOT="1", OMPI_ALLOW_RUN_AS_ROOT_CONFIRM="1")
        nodos = sondear(a, nombres, env)
        if nodos[0]["host"] != socket.gethostname():
            raise ValueError(f"la primera PC ({nodos[0]['host']}) debe ser la que lanza ({socket.gethostname()}): "
                             "el rango 0 escribe el CSV en esta PC")
        if len({n["host"] for n in nodos}) != len(nodos):
            raise ValueError("dos nombres del hostfile apuntan a la misma PC")
        repartos = {(amb, v): reparto(v, nodos if amb == "cluster" else nodos[:1])
                    for amb in ambitos(a) for v in VARIANTES}
        if a.dry_run:
            for nodo in nodos:
                print(f"# {nodo['nombre']}: host={nodo['host']} nucleos_fisicos={nodo['nucleos']} "
                      f"gpus={nodo['gpus']} ({nodo['gpu'] or 'sin GPU'})")
            for (amb, v), ctx in repartos.items():
                print(f"# {amb:7s} {v:15s} {len(roles_por_rango(ctx)):3d} rangos  {describir(ctx)}")
            for n, ambito, variante in puntos:
                print(shlex.join(comando(a, n, ambito, variante, repartos[(ambito, variante)])))
            print(f"{len(puntos)} puntos: un calentamiento + {a.repeticiones} repeticiones; "
                  "además una referencia serial por N. No se ejecutaron simuladores.")
            return 0
        for build in (a.build_dir, a.build_cpu_dir):
            if cb.leer_cache_cmake(build, "CMAKE_BUILD_TYPE") != "Release":
                raise ValueError(f"{build}: se requiere Release")
        if cb.leer_cache_cmake(a.build_dir, "PP_BUILD_CUDA") != "ON":
            raise ValueError(f"{a.build_dir}: se requiere -DPP_BUILD_CUDA=ON para la variante GPU")
        for variante in VARIANTES:
            if not binario(a, variante).is_file():
                raise ValueError(f"falta {binario(a, variante)}; compilar con -DPP_BUILD_MPI=ON")
        t1 = leer_t1(a, commit)
        if any(p.exists() for p in (a.salida, rangos_csv, a.salida.with_suffix(".log"), a.salida.with_suffix(".json"))):
            raise ValueError("ya hay salidas X8: elija otra --salida para conservar la campaña anterior")
        a.salida.parent.mkdir(parents=True, exist_ok=True)
        filas, detalle, referencias = [], [], {}
        estado_path = a.salida.with_suffix(".json")
        estado = dict(estado="en_curso", oficial=int(not a.prueba), puntos_previstos=len(puntos),
                      puntos_completados=0, commit=commit)
        estado_path.write_text(json.dumps(estado, indent=2) + "\n", encoding="utf-8")
        with a.salida.with_suffix(".log").open("w", encoding="utf-8") as log:
            log.write(f"# T56 X8 commit={commit} oficial={int(not a.prueba)} "
                      f"host_en_reposo={'declarado_por_operador' if a.host_en_reposo else 'no_declarado'}\n")
            log.write(json.dumps({"nodos": nodos, "repartos": {f"{k[0]}/{k[1]}": describir(v)
                                                               for k, v in repartos.items()},
                                  "hostfile": a.hostfile.read_text() if a.hostfile else "", "t1": t1},
                                 ensure_ascii=False) + "\n")
            for n, ambito, variante in puntos:
                contextos = repartos[(ambito, variante)]
                if n not in referencias:
                    cmd = [str((a.build_cpu_dir / 'src/backends/serial/pp_serial').resolve()),
                           "--config", str(a.config.resolve()), "--n", str(n), "--semilla", str(a.semilla),
                           "--config-id", str(a.config_id)]
                    ref, _, _ = correr(cmd, env, log, a.timeout)
                    referencias[n] = firma(ref, n)
                    if ref["commit"] != commit or (t1 and n == int(t1["n"]) and int(t1["k"]) != referencias[n][0]):
                        raise ValueError("referencia serial con commit o conteo distintos de T1")
                exe = binario(a, variante)
                env_v = entorno(env, variante)
                muestras, t_calentamiento, nodos_hw = [], None, {}
                for i in range(a.repeticiones + 1):
                    fila, out, err = correr(comando(a, n, ambito, variante, contextos), env_v, log, a.timeout)
                    if firma(fila, n) != referencias[n] or fila["commit"] != commit:
                        raise ValueError("falló equivalencia serial o commit del binario; consulte el log")
                    rangos = verificar_rangos(out, err, n, contextos, ambito, variante, a.lote)
                    hardware = verificar_hardware(err, rangos, exe, a.config)
                    meta = dict(n=n, ambito=ambito, variante=variante, repeticion=i, calentamiento=int(i == 0),
                                commit=commit, fecha=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
                    total_bloques = sum(r["bloques"] for r in rangos if r["rango"] != 0)
                    for r in rangos:
                        h = hardware[r["rango"]]
                        nodos_hw[h["host"]] = {k: h[k] for k in ("cpu", "nucleos_fisicos", "nucleos_logicos",
                                                                 "ram_gb", "gpu") if k in h}
                        detalle.append({**meta, **r, "cpu": h["cpu"], "nucleos_fisicos": h["nucleos_fisicos"],
                                        "ram_gb": h["ram_gb"], "gpu": h["gpu"], "binario_sha256": h["binario_sha256"],
                                        "fraccion_bloques": r["bloques"] / total_bloques if r["rango"] else 0,
                                        "fraccion_escenarios": r["n_local"] / n})
                    if i:
                        muestras.append(float(fila["tiempo_s"]))
                    else:
                        t_calentamiento = float(fila["tiempo_s"])
                nucleos_pc = {c["host"]: c["nucleos"] for c in contextos}
                ocupados = demanda(contextos)
                media = statistics.mean(muestras)
                desv = statistics.stdev(muestras) if len(muestras) > 1 else 0.0
                roles = roles_por_rango(contextos)
                registro = dict(
                    n=n, ambito=ambito, variante=variante, procesos=len(roles),
                    trabajadores_cpu=roles.count("cpu"), trabajadores_gpu=roles.count("gpu"),
                    reparto=describir(contextos), nucleos=sum(nucleos_pc.values()),
                    nucleos_ocupados=sum(ocupados.values()), lote=a.lote, semilla=a.semilla, config_id=a.config_id,
                    config_sha256=hashlib.sha256(a.config.read_bytes()).hexdigest(), commit=commit,
                    cpu=cb.info_cpu()[0], gpu_local=cb.info_gpu(), host_local=socket.gethostname(),
                    hosts=";".join(c["host"] for c in contextos), repeticiones=a.repeticiones, equivalente=1,
                    sobresuscrito=int(any(ocupados[h] > nucleos_pc[h] for h in ocupados)),
                    hardware_nodos=json.dumps(nodos_hw, ensure_ascii=True, sort_keys=True),
                    host_en_reposo="declarado_por_operador" if a.host_en_reposo else "no_declarado",
                    oficial=int(not a.prueba), media=media, desviacion=desv, cv=desv / media,
                    speedup_t1=float(t1["media"]) / media if t1 and int(t1["n"]) == n else "",
                    nota_t1="speedup solo si N coincide con T1 (PC que lanza)", k=referencias[n][0],
                    t_calentamiento=t_calentamiento)
                registro.update({f"t{i}": t for i, t in enumerate(muestras, 1)})
                filas.append(registro)
                escribir(a.salida, filas)
                escribir(rangos_csv, detalle)
                estado["puntos_completados"] = len(filas)
                estado_path.write_text(json.dumps(estado, indent=2) + "\n", encoding="utf-8")
                print(f"{ambito:7s} {variante:15s} N={n:<10d} media={media:.4f}s CV={registro['cv']:.2%} "
                      f"{registro['reparto']}", flush=True)
        graficar(rangos_csv, a.figuras)
        estado["estado"] = "completada"
        estado_path.write_text(json.dumps(estado, indent=2) + "\n", encoding="utf-8")
        return 0
    except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError) as e:
        if estado_path is not None:
            estado.update(estado="error", error=str(e))
            estado_path.write_text(json.dumps(estado, indent=2) + "\n", encoding="utf-8")
        print(f"ERROR X8: {e}")
        return 1
