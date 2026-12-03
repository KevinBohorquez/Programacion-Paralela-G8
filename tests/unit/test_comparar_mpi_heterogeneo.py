"""Pruebas de T32 (scripts/bench/comparar_mpi_heterogeneo.py): partes puras, sin mpirun.

Uso:   python3 -m pytest -v tests/unit/test_comparar_mpi_heterogeneo.py
"""
import importlib.util
import sys
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[2] / "scripts" / "bench"


@pytest.fixture(scope="module")
def cmh():
    sys.path.insert(0, str(BENCH))
    spec = importlib.util.spec_from_file_location("comparar_mpi_heterogeneo", BENCH / "comparar_mpi_heterogeneo.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


HOSTS = [("nodo1", 2), ("nodo2", 2)]


def fila(backend, media, trabajo, procesos=4, n=400, eq=1, sd=0.1, desb=1.0):
    return dict(backend=backend, procesos=procesos, n=n, media=media, desviacion=sd, equivalente=eq,
                trabajo_rangos=trabajo, desbalance=desb)


def test_trabajo_por_nodo_texto(cmh):
    assert cmh.trabajo_nodos_texto(HOSTS, 4, "100;100;100;100") == "nodo1=200;nodo2=200"
    assert cmh.trabajo_nodos_texto(HOSTS, 4, "0;150;150;100") == "nodo1=150;nodo2=250"
    assert cmh.trabajo_nodos_texto([], 2, "5;5") == "local=10"
    assert cmh.trabajo_nodos_texto(HOSTS, 4, "") == ""


def test_argumentos_del_ejecutor(cmh):
    args = cmh.argumentos_ejecutor(cmh.construir_parser().parse_args(
        ["--n", "1e6", "--procesos", "4,8", "--hosts", "nodo1:4,nodo2:4", "--red-tcp", "eth0", "--lote", "1000"]))
    assert args[args.index("--experimento") + 1] == "x3"
    assert args[args.index("--backend") + 1] == "mpi_estatico,mpi_dinamico"
    assert args[args.index("--recursos") + 1] == "4,8"
    assert args[args.index("--cargas") + 1] == "1000000"
    assert args[args.index("--hosts") + 1] == "nodo1:4,nodo2:4"
    assert args[args.index("--lote") + 1] == "1000"


def test_resumir_empareja_e1_y_e2(cmh):
    filas = [fila("mpi_estatico", 2.0, "100;100;100;100", desb=1.0),
             fila("mpi_dinamico", 1.5, "0;150;150;100", desb=1.125),
             fila("mpi_estatico", 1.0, "", procesos=8)]
    r = cmh.resumir(filas, HOSTS)
    assert len(r) == 2
    p4 = r[0]
    assert (p4["procesos"], p4["n"]) == (4, 400)
    assert p4["t_e1"] == 2.0 and p4["t_e2"] == 1.5
    assert p4["razon_e2_e1"] == pytest.approx(0.75)
    assert p4["mas_rapido"] == "E2"
    assert p4["nodos_e2"] == "nodo1=150;nodo2=250"
    assert p4["equivalentes"] == 1
    p8 = r[1]
    assert p8["t_e2"] == "" and p8["razon_e2_e1"] == "" and p8["mas_rapido"] == ""


def test_resumir_marca_no_equivalente(cmh):
    filas = [fila("mpi_estatico", 2.0, "1;1;1;1"), fila("mpi_dinamico", 2.0, "0;2;1;1", eq=0)]
    assert cmh.resumir(filas, HOSTS)[0]["equivalentes"] == 0


def test_tabla_markdown(cmh):
    r = cmh.resumir([fila("mpi_estatico", 2.0, "1;1;1;1"), fila("mpi_dinamico", 1.0, "0;2;1;1")], HOSTS)
    tabla = cmh.tabla_markdown(r)
    lineas = tabla.splitlines()
    assert lineas[0].startswith("| procesos | n |") and set(lineas[1]) <= set("|- ")
    assert "E2" in lineas[2] and "0.500" in lineas[2]


# ---------- T32: tiempo de cómputo, espera y mensajes por rango (líneas [verif]) ----------
VERIF_E2 = ("[verif] rango=0 bloques=6 n_local=0 nodo=pc1 t_computo=0.000000 t_esquema=3.000000 "
            "msg_env=8 msg_rec=8 bytes_env=128 bytes_rec=64\n"
            "[verif] rango=1 bloques=4 n_local=400 nodo=pc1 t_computo=2.000000 t_esquema=2.900000 "
            "msg_env=5 msg_rec=5 bytes_env=40 bytes_rec=80\n"
            "[verif] rango=2 bloques=2 n_local=200 nodo=pc2 t_computo=2.500000 t_esquema=3.000000 "
            "msg_env=3 msg_rec=3 bytes_env=24 bytes_rec=48\n"
            "[verif] comunicacion msg_esquema=16 bytes_esquema=192 reduccion=MPI_Reduce\n")


def test_metricas_rangos_promedia_repeticiones(cmh):
    v1 = cmh.cb.parsear_verif(VERIF_E2)
    v2 = cmh.cb.parsear_verif(VERIF_E2.replace("t_computo=2.000000", "t_computo=4.000000"))
    m = cmh.cb.metricas_rangos([v1, v2])
    assert m["nodo"] == ["pc1", "pc1", "pc2"]
    assert m["t_computo"] == pytest.approx([0.0, 3.0, 2.5])
    assert m["msg_env"] == pytest.approx([8, 5, 3])
    assert cmh.cb.metricas_rangos([cmh.cb.parsear_verif("[verif] rango=0 bloques=1 n_local=5\n")]) == {}
    with pytest.raises(ValueError):
        cmh.cb.metricas_rangos([v1, v1[:2]])


def test_desbalance_de_tiempo_ignora_al_maestro(cmh):
    assert cmh.cb.desbalance_tiempo([0.0, 2.0, 2.5], [0, 400, 200]) == pytest.approx(2.5 / 2.25)
    assert cmh.cb.desbalance_tiempo([0.0], [0]) == ""


def test_resumen_con_metricas_por_nodo_observado(cmh):
    f2 = fila("mpi_dinamico", 3.0, "0;400;200")
    m = cmh.cb.metricas_rangos([cmh.cb.parsear_verif(VERIF_E2)])
    f2.update(nodo_rangos=";".join(m["nodo"]), mensajes_esquema=16,
              **{f"{c}_rangos": ";".join(str(x) for x in m[c]) for c in cmh.cb.CAMPOS_RANGO})
    f1 = fila("mpi_estatico", 4.0, "200;200;200")  # binario sin instrumentar: columnas vacías
    r = cmh.resumir([f1, f2], [("pc1", 2), ("pc2", 1)])[0]
    assert r["nodos_e2"] == "pc1=400;pc2=200"
    assert r["computo_nodos_e2"] == "pc1=2.000;pc2=2.500"
    assert r["espera_max_e2"] == pytest.approx(0.9)
    assert r["desbalance_tiempo_e2"] == pytest.approx(2.5 / 2.25)
    assert r["mensajes_e2"] == 16
    assert r["desbalance_tiempo_e1"] == "" and r["nodos_e1"] == "pc1=400;pc2=200"
    assert "pc1=2.000;pc2=2.500" in cmh.tabla_markdown([r])
