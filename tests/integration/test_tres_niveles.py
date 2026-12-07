# T54,T55 | Responsable: Lita (revisión: Ashley) | Pruebas del ejecutable de tres niveles pp_mpi_omp_cuda (EXT3).
#
# Lado CPU (T54), siempre: con las GPU ocultas (CUDA_VISIBLE_DEVICES vacío) todos los trabajadores usan
# OpenMP. Se comprueba:
#   V1: k, n, p_hat, IC de Wilson e hist512 idénticos a pp_serial, con 1/2/4 procesos y 1/3 hilos;
#   V3: la suma de n_local es N; el maestro no simula y asigna ceil(N / lote) bloques;
#   cierre de E2: un STOP por trabajador y bloques procesados = bloques asignados ([ext3] ... stop_por_trabajador=OK);
#   V4: dos corridas iguales dan el mismo resultado;
#   CSV: backend=mpi_omp_cuda, hilos por trabajador, procesos y grilla vacía sin GPU;
#   vuelta a CPU: sin GPU visible ningún rango usa GPU y cada trabajador informa el motivo.
# Lado GPU (T55), solo si el binario tiene CUDA y hay GPU: el primer trabajador de la PC usa la GPU, los
#   demás la CPU, y el resultado coincide con pp_serial (n exacto; k dentro de la tolerancia de V2, 1e-6).
#
# Uso, tras compilar con -DPP_BUILD_MPI=ON (y -DPP_BUILD_CUDA=ON para el lado GPU):
#   PP_BIN_DIR=build/src/backends python3 -m pytest -q tests/integration/test_tres_niveles.py
# Sin PP_BIN_DIR las pruebas se omiten.
import csv
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "bench"))
from _comun_mpi import parse_verif  # noqa: E402

CONFIG = RAIZ / "config" / "sintetico.yaml"
N = 10007    # primo: no divisible entre ningún número de procesos probado
LOTE = 100   # 101 bloques, el último incompleto
TIEMPO_LIMITE = 180
COMUNES = ["--config", str(CONFIG), "--n", str(N), "--semilla", "777", "--config-id", "3", "--silencioso"]

BIN = Path(os.environ["PP_BIN_DIR"]) if os.environ.get("PP_BIN_DIR") else None
MPIEXEC = shutil.which("mpirun") or shutil.which("mpiexec")
EXE = BIN / "tres_niveles" / "pp_mpi_omp_cuda" if BIN else None

pytestmark = [
    pytest.mark.skipif(BIN is None, reason="defina PP_BIN_DIR (p. ej. build/src/backends)"),
    pytest.mark.skipif(MPIEXEC is None, reason="no hay mpirun en el PATH"),
]

_ROL = re.compile(r"^\[ext3\] rango=(\d+) nodo=(\S+) local=(\d+) rol=(\w+)(.*)$")
_PAR = re.compile(r"(\w+)=(\S+)")


def entorno(sin_gpu):
    env = dict(os.environ)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        env.setdefault("OMPI_ALLOW_RUN_AS_ROOT", "1")
        env.setdefault("OMPI_ALLOW_RUN_AS_ROOT_CONFIRM", "1")
    if sin_gpu:
        env["CUDA_VISIBLE_DEVICES"] = ""
    return env


def leer(ruta):
    with open(ruta, newline="") as f:
        return next(csv.DictReader(f))


def parse_ext3(texto):
    """Roles por rango, resumen de la asignación y comprobación de cierre de las líneas [ext3]."""
    d = {"roles": [], "resumen": {}, "cierre": {}}
    for linea in texto.splitlines():
        m = _ROL.match(linea)
        if m:
            resto = m.group(5)
            disp = re.search(r" dispositivo=(\d+)", resto)
            d["roles"].append({"rango": int(m.group(1)), "nodo": m.group(2), "local": int(m.group(3)),
                               "rol": m.group(4), "motivo": resto.split("motivo=", 1)[1] if "motivo=" in resto else "",
                               "dispositivo": int(disp.group(1)) if disp else None,
                               "gpu": resto.split(" gpu=", 1)[1] if " gpu=" in resto else ""})
        elif linea.startswith("[ext3] procesos="):
            d["resumen"] = dict(_PAR.findall(linea))
        elif linea.startswith("[ext3] trabajadores="):
            d["cierre"] = dict(_PAR.findall(linea))
    return d


def correr(np_, salida, hilos=2, sin_gpu=True, extra=()):
    if not EXE.exists():
        pytest.skip(f"no existe {EXE}; compile con -DPP_BUILD_MPI=ON")
    cmd = [MPIEXEC, "-np", str(np_), "--oversubscribe", "--bind-to", "none", str(EXE), *COMUNES,
           "--lote", str(LOTE), "--hilos", str(hilos), "--verificar", "--salida", str(salida), *extra]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=TIEMPO_LIMITE, env=entorno(sin_gpu))
    except subprocess.TimeoutExpired:
        pytest.fail(f"pp_mpi_omp_cuda con {np_} procesos no terminó en {TIEMPO_LIMITE} s (¿falta un STOP?)")
    assert r.returncode == 0, f"{' '.join(cmd)}\n{r.stdout}\n{r.stderr}"
    return leer(salida), parse_verif(r.stdout), parse_ext3(r.stdout)


@pytest.fixture(scope="module")
def serial(tmp_path_factory):
    exe = BIN / "serial" / "pp_serial"
    if not exe.exists():
        pytest.skip(f"no existe {exe}")
    salida = tmp_path_factory.mktemp("serial") / "s.csv"
    subprocess.run([str(exe), *COMUNES, "--salida", str(salida)], check=True, capture_output=True, text=True,
                   timeout=TIEMPO_LIMITE)
    return leer(salida)


@pytest.fixture(scope="module")
def hay_gpu(tmp_path_factory):
    """True si el binario tiene CUDA y el primer trabajador consiguió una GPU."""
    if EXE is None or not EXE.exists():
        return False
    _, _, e = correr(2, tmp_path_factory.mktemp("sonda") / "g.csv", sin_gpu=False)
    return any(r["rol"] == "gpu" for r in e["roles"])


# ------------------------------------------------------------------ T54: lado CPU (siempre)

@pytest.mark.parametrize("hilos", [1, 3])
@pytest.mark.parametrize("np_", [1, 2, 4])
def test_v1_igual_al_secuencial_en_cpu(np_, hilos, serial, tmp_path):
    fila, v, e = correr(np_, tmp_path / "r.csv", hilos=hilos)
    assert v["estado"] == "OK" and v["v1"] == "OK"
    assert v["backend"] == "mpi_omp_cuda" and v["procesos"] == np_
    assert v["nivel_hilos"] in ("MPI_THREAD_FUNNELED", "MPI_THREAD_SERIALIZED", "MPI_THREAD_MULTIPLE")
    for c in ("n", "k", "p_hat", "wilson_inf", "wilson_sup", "hist512"):
        assert fila[c] == serial[c], c
    assert all(r["rol"] in ("maestro", "cpu") for r in e["roles"])


@pytest.mark.parametrize("np_", [1, 2, 4])
def test_v3_suma_n_y_cierre_de_e2(np_, tmp_path):
    _, v, e = correr(np_, tmp_path / "r.csv")
    assert len(v["rangos"]) == np_
    assert sum(r["n_local"] for r in v["rangos"]) == N
    assert v["suma_n"] == N and v["suma_n_rangos"] == N
    bloques = -(-N // LOTE)
    trabajadores = v["rangos"][1:] if np_ > 1 else v["rangos"]
    if np_ > 1:
        assert v["rangos"][0]["n_local"] == 0, "el maestro no simula"
        assert v["rangos"][0]["bloques"] == bloques
        assert sum(t["bloques"] for t in trabajadores) == bloques
    c = e["cierre"]
    assert c["stop_por_trabajador"] == "OK"
    assert int(c["trabajadores"]) == len(trabajadores) == int(c["stop_recibidos"])
    assert int(c["bloques_trabajadores"]) == int(c["bloques_maestro"])


def test_hilos_por_trabajador_y_csv(tmp_path):
    fila, v, e = correr(3, tmp_path / "r.csv", hilos=3)
    assert v["rangos"][0]["hilos"] == 1, "el maestro no usa hilos OpenMP"
    for r in v["rangos"][1:]:
        assert r["hilos"] == 3, r
    assert fila["backend"] == "mpi_omp_cuda"
    assert fila["procesos"] == "3" and fila["hilos"] == "3"
    assert fila["bloques"] == "" and fila["hilos_por_bloque"] == "", "sin GPU la grilla va vacía"
    assert e["resumen"]["trabajadores_gpu"] == "0" and e["resumen"]["trabajadores_cpu"] == "2"


def test_vuelve_a_cpu_sin_gpu_visible(tmp_path):
    _, v, e = correr(3, tmp_path / "r.csv")
    assert v["estado"] == "OK" and v["v1"] == "OK"
    roles = {r["rango"]: r for r in e["roles"]}
    assert roles[0]["rol"] == "maestro"
    for r in (1, 2):
        assert roles[r]["rol"] == "cpu"
        assert roles[r]["motivo"], "el trabajador debe explicar por qué no usa GPU"
    assert e["resumen"]["trabajadores_gpu"] == "0"


def test_v4_reproducible(tmp_path):
    a, _, _ = correr(4, tmp_path / "a.csv", hilos=2, extra=("--schedule", "dynamic"))
    b, _, _ = correr(4, tmp_path / "b.csv", hilos=3, extra=("--schedule", "static"))
    assert (a["k"], a["n"], a["hist512"]) == (b["k"], b["n"], b["hist512"])


# ------------------------------------------------------------------ T55: lado GPU (si hay CUDA y GPU)

def test_primer_trabajador_de_la_pc_usa_gpu(hay_gpu, serial, tmp_path):
    if not hay_gpu:
        pytest.skip("binario sin CUDA o sin GPU visible")
    fila, v, e = correr(4, tmp_path / "r.csv", sin_gpu=False)
    roles = {r["rango"]: r for r in e["roles"]}
    assert roles[0]["rol"] == "maestro"
    # En la PC del maestro la GPU la toma el primer trabajador (rango local 1), no el maestro.
    gpu = [r for r in e["roles"] if r["rol"] == "gpu"]
    assert gpu and gpu[0]["rango"] == 1 and gpu[0]["local"] == 1
    assert gpu[0]["dispositivo"] == 0 and ";cc=" in gpu[0]["gpu"], gpu[0]
    assert all(roles[r]["rol"] == "cpu" for r in (2, 3)), "una GPU por PC: los demás trabajadores usan CPU"
    assert v["estado"] == "OK" and e["cierre"]["stop_por_trabajador"] == "OK"
    assert fila["n"] == serial["n"]
    k, k_ref = int(fila["k"]), int(serial["k"])
    assert abs(k - k_ref) <= 1e-6 * max(1, k_ref), "V2: diferencia relativa del conteo <= 1e-6"
    assert fila["bloques"] != "" or fila["hilos_por_bloque"] != "", "con GPU se escribe la grilla"


def test_un_solo_proceso_usa_gpu(hay_gpu, serial, tmp_path):
    if not hay_gpu:
        pytest.skip("binario sin CUDA o sin GPU visible")
    fila, v, e = correr(1, tmp_path / "r.csv", sin_gpu=False)
    assert e["roles"][0]["rol"] == "gpu"
    assert v["estado"] == "OK" and fila["n"] == serial["n"]
