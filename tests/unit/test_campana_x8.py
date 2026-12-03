"""T56: contrato del medidor X8 sin inventar mediciones de hardware."""
import csv
import importlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/bench"))
x8 = importlib.import_module("_campana_x8")

NODOS = [dict(nombre="pc1", host="pc1", nucleos=6, gpus=1, cpu="CPU", gpu="GPU"),
         dict(nombre="pc2", host="pc2", nucleos=4, gpus=0, cpu="CPU", gpu="")]


@pytest.fixture
def args(tmp_path):
    hostfile = tmp_path / "hosts"
    hostfile.write_text("pc1 slots=6\npc2 slots=4\n", encoding="utf-8")
    return x8.parser().parse_args(["--experimento", "x8", "--hostfile", str(hostfile), "--cargas", "1e7,1e8"])


def test_plan_compara_las_tres_variantes_en_dos_ambitos(args):
    plan = x8.plan(args)
    assert len(plan) == 12 and len(set(plan)) == 12
    assert {v for _, _, v in plan} == set(x8.VARIANTES)
    assert {a for _, a, _ in plan} == {"local", "cluster"}
    args.ambitos = "local"
    assert {a for _, a, _ in x8.plan(args)} == {"local"}


@pytest.mark.parametrize("campo,valor", [("lote", 0), ("repeticiones", 0), ("cargas", "0"),
                                         ("cargas", "1e7,1e7"), ("ambitos", "nube"), ("ambitos", "local,local")])
def test_parametros_invalidos(args, campo, valor):
    setattr(args, campo, valor)
    with pytest.raises(ValueError):
        x8.plan(args)


def test_reparto_usa_los_nucleos_fisicos_de_cada_pc():
    mpi = x8.reparto("mpi", NODOS)
    assert [c["roles"] for c in mpi] == [["maestro"] + ["cpu"] * 5, ["cpu"] * 4]
    omp = x8.reparto("mpi_openmp", NODOS)
    assert [(c["roles"], c["hilos"]) for c in omp] == [(["maestro", "cpu"], 5), (["cpu"], 4)]
    gpu = x8.reparto("mpi_openmp_gpu", NODOS)
    assert [(c["roles"], c["hilos"]) for c in gpu] == [(["maestro", "gpu", "cpu"], 4), (["cpu"], 4)]
    assert x8.describir(gpu) == "pc1:M+G+C4;pc2:C4"
    for v in x8.VARIANTES:  # misma demanda que núcleos físicos: nada sobresuscrito
        assert x8.demanda(x8.reparto(v, NODOS)) == {"pc1": 6, "pc2": 4}


def test_variante_gpu_exige_alguna_gpu():
    with pytest.raises(ValueError, match="GPU"):
        x8.reparto("mpi_openmp_gpu", NODOS[1:])


def test_comando_mpmd_un_contexto_por_pc(args):
    cluster = x8.comando(args, 100, "cluster", "mpi_openmp_gpu", x8.reparto("mpi_openmp_gpu", NODOS))
    assert cluster.count(":") == 1 and "--hostfile" not in cluster
    assert "pc1:3" in cluster and "pc2:1" in cluster
    assert cluster.count("--salida") == 2 and cluster.count(x8.SALIDA) == 2
    assert [cluster[i + 1] for i, c in enumerate(cluster) if c == "--hilos"] == ["4", "4"]
    assert all("tres_niveles/pp_mpi_omp_cuda" in c for c in cluster if c.endswith("pp_mpi_omp_cuda"))
    assert not any("pp_mpi_dinamico_gpu" in c for c in cluster)
    assert "CUDA_VISIBLE_DEVICES" not in cluster
    local = x8.comando(args, 100, "local", "mpi_openmp", x8.reparto("mpi_openmp", NODOS[:1]))
    assert "localhost:2" in local and "CUDA_VISIBLE_DEVICES" in local and ":" not in local
    mpi = x8.comando(args, 100, "cluster", "mpi", x8.reparto("mpi", NODOS))
    assert "--hilos" not in mpi and any(c.endswith("mpi/pp_mpi_dinamico") for c in mpi)
    assert any("_lanzador_x8.py" in c for c in mpi)


def test_entorno_oculta_la_gpu_solo_en_variantes_cpu():
    assert x8.entorno({"CUDA_VISIBLE_DEVICES": "0"}, "mpi_openmp")["CUDA_VISIBLE_DEVICES"] == ""
    assert "CUDA_VISIBLE_DEVICES" not in x8.entorno({"CUDA_VISIBLE_DEVICES": ""}, "mpi_openmp_gpu")


def salida(n=10, lote=1, variante="mpi_openmp_gpu", cluster=True):
    """Salida de pp_mpi_omp_cuda con el reparto pc1:M+G+C4;pc2:C4 (rangos 0..3)."""
    out = (f"[ext3] rango=0 nodo=pc1 local=0 rol=maestro\n"
           f"[ext3] rango=1 nodo=pc1 local=1 rol={'gpu dispositivo=0 gpu=T1000;cc=7.5' if variante.endswith('gpu') else 'cpu'}\n"
           "[ext3] rango=2 nodo=pc1 local=2 rol=cpu\n"
           "[ext3] rango=3 nodo=pc2 local=0 rol=cpu\n"
           f"[verif] rango=0 bloques=10 hilos=1 n_local=0\n"
           f"[verif] rango=1 bloques=5 hilos=1 n_local=5\n"
           f"[verif] rango=2 bloques=3 hilos=4 n_local=3\n"
           f"[verif] rango=3 bloques=2 hilos=4 n_local=2\n"
           "[verif] suma_n=10 estado=OK\n")
    hosts = ["pc1", "pc1", "pc1", "pc2" if cluster else "pc1"]
    err = "".join(f"[x8-host] rango={r} host={h}\n" for r, h in enumerate(hosts))
    if variante.endswith("gpu"):
        err += "[gpu] rango=1 dispositivo=0 bloques_cola=5\n"
    return out, err


def test_rangos_con_roles_e_hilos_observados():
    ctx = x8.reparto("mpi_openmp_gpu", NODOS)
    out, err = salida()
    r = x8.verificar_rangos(out, err, 10, ctx, "cluster", "mpi_openmp_gpu", 1)
    assert [x["tipo"] for x in r] == ["maestro", "gpu", "cpu", "cpu"]
    assert [x["host"] for x in r] == ["pc1", "pc1", "pc1", "pc2"]
    assert sum(x["bloques"] for x in r if x["tipo"] != "maestro") == 10


@pytest.mark.parametrize("cambio,mensaje", [
    ("estado", "estado=OK"), ("rango", "faltan rangos"), ("suma", "suma"), ("bloques", "bloques"),
    ("fallback", "volvió a la CPU"), ("hilos", "hilos efectivos"), ("ext3", r"\[ext3\]"),
    ("mezcla", "varias PC")])
def test_rechaza_evidencia_incompleta_o_falsa(cambio, mensaje):
    ctx = x8.reparto("mpi_openmp_gpu", NODOS)
    out, err = salida()
    if cambio == "estado":
        out = out.replace("estado=OK", "")
    elif cambio == "rango":
        out = out.replace("[verif] rango=3 bloques=2 hilos=4 n_local=2\n", "")
    elif cambio == "suma":
        out = out.replace("n_local=2", "n_local=1")
    elif cambio == "bloques":
        out = out.replace("bloques=2", "bloques=1")
    elif cambio == "fallback":
        out = out.replace("rol=gpu dispositivo=0 gpu=T1000;cc=7.5", "rol=cpu motivo=sin_gpu")
        err = err.replace("[gpu] rango=1 dispositivo=0 bloques_cola=5\n", "")
    elif cambio == "hilos":
        out = out.replace("rango=3 bloques=2 hilos=4", "rango=3 bloques=2 hilos=2")
    elif cambio == "ext3":
        out = out.replace("[ext3] rango=3 nodo=pc2 local=0 rol=cpu\n", "")
    elif cambio == "mezcla":
        err = err.replace("[x8-host] rango=2 host=pc1", "[x8-host] rango=2 host=pc2")
    with pytest.raises(ValueError, match=mensaje):
        x8.verificar_rangos(out, err, 10, ctx, "cluster", "mpi_openmp_gpu", 1)


def test_cluster_no_se_simula_en_una_pc():
    ctx = x8.reparto("mpi_openmp_gpu", NODOS)
    out, err = salida(cluster=False)
    with pytest.raises(ValueError, match="misma PC"):
        x8.verificar_rangos(out, err, 10, ctx, "cluster", "mpi_openmp_gpu", 1)


def test_cpu_no_acepta_gpu_activa():
    ctx = x8.reparto("mpi_openmp", NODOS)
    ctx[0]["roles"] = ["maestro", "cpu", "cpu"]  # mismo número de rangos que la salida de prueba
    out, err = salida()
    with pytest.raises(ValueError):
        x8.verificar_rangos(out, err, 10, ctx, "cluster", "mpi_openmp", 1)


def test_firma_exige_n_k_histograma_y_tiempo():
    fila = dict(n="10", k="2", hist512=";".join(map(str, [8, 2] + [0] * 510)), tiempo_s=".1")
    assert x8.firma(fila, 10)[0] == 2
    with pytest.raises(ValueError):
        x8.firma({**fila, "tiempo_s": "nan"}, 10)
    with pytest.raises(ValueError):
        x8.firma({**fila, "n": "11"}, 10)


def test_hardware_compara_binarios_y_configuracion_por_rango(tmp_path):
    exe, config = tmp_path / "exe", tmp_path / "config"
    exe.write_bytes(b"binario")
    config.write_bytes(b"config")
    from _lanzador_x8 import sha256
    d = dict(rango=0, host="pc1", cpu="CPU", nucleos_fisicos=8, ram_gb=16,
             binario_sha256=sha256(exe), config_sha256=sha256(config))
    err = "[x8-hardware] " + json.dumps(d)
    assert x8.verificar_hardware(err, [{"rango": 0, "host": "pc1"}], exe, config)[0]["cpu"] == "CPU"
    config.write_bytes(b"distinta")
    with pytest.raises(ValueError, match="distintos"):
        x8.verificar_hardware(err, [{"rango": 0, "host": "pc1"}], exe, config)


def test_dry_run_sondea_y_no_crea_resultados(args, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(x8, "sondear", lambda a, nombres, env, log=None: [dict(d) for d in NODOS])
    monkeypatch.setattr(x8.socket, "gethostname", lambda: "pc1")
    salida_csv = tmp_path / "x8.csv"
    assert x8.main(["--experimento", "x8", "--hostfile", str(args.hostfile),
                    "--salida", str(salida_csv), "--dry-run"]) == 0
    texto = capsys.readouterr().out
    assert "24 puntos" in texto and "pc1:M+G+C4;pc2:C4" in texto
    assert not salida_csv.exists()


def test_la_primera_pc_debe_ser_la_que_lanza(args, monkeypatch, capsys):
    monkeypatch.setattr(x8, "sondear", lambda a, nombres, env, log=None: [dict(d) for d in NODOS])
    monkeypatch.setattr(x8.socket, "gethostname", lambda: "otra")
    assert x8.main(["--experimento", "x8", "--hostfile", str(args.hostfile), "--dry-run"]) == 1
    assert "la que lanza" in capsys.readouterr().out


def test_grafica_desde_fracciones_reales_del_csv(tmp_path):
    ruta = tmp_path / "rangos.csv"
    filas = [dict(n=10, ambito="cluster", variante="mpi", rango=r, host=f"pc{r}", tipo="cpu",
                  calentamiento=0, repeticion=1, fraccion_bloques=fraccion) for r, fraccion in ((1, .25), (2, .75))]
    x8.escribir(ruta, filas)
    x8.graficar(ruta, tmp_path / "figuras")
    assert (tmp_path / "figuras/x8_fraccion_bloques.svg").is_file()
    assert (tmp_path / "figuras/x8_fraccion_bloques.png").is_file()


@pytest.mark.parametrize("fallar", [False, True])
def test_campana_completa_o_error_quedan_diferenciados(tmp_path, monkeypatch, fallar):
    """Ejecutor doble de prueba: verifica el flujo, no produce evidencia científica."""
    from _lanzador_x8 import sha256
    cpu, gpu = tmp_path / "cpu", tmp_path / "gpu"
    for build, cuda in ((cpu, "OFF"), (gpu, "ON")):
        build.mkdir()
        (build / "CMakeCache.txt").write_text(f"CMAKE_BUILD_TYPE:STRING=Release\nPP_BUILD_CUDA:BOOL={cuda}\n")
        for exe in ("mpi/pp_mpi_dinamico", "tres_niveles/pp_mpi_omp_cuda", "serial/pp_serial"):
            ruta = build / "src/backends" / exe
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_bytes(b"doble-de-prueba")
    config, hosts = tmp_path / "config.yaml", tmp_path / "hosts"
    config.write_text("dias: 120\n")
    hosts.write_text("pc1\npc2\n")
    nodos = [dict(nombre="pc1", host="pc1", nucleos=3, gpus=1, cpu="CPU prueba", gpu="GPU"),
             dict(nombre="pc2", host="pc2", nucleos=2, gpus=0, cpu="CPU prueba", gpu="")]
    t1, salida_csv = tmp_path / "t1.csv", tmp_path / "x8.csv"
    x8.escribir(t1, [dict(commit="abc", tipo_build="Release", repeticiones=5, semilla=20261015,
                         config_id=0, cpu="CPU prueba", n=10000000, k=2, media=2,
                         **{f"t{i}": 2 for i in range(1, 6)})])
    monkeypatch.setattr(x8.cb, "commit_git", lambda: "abc")
    monkeypatch.setattr(x8.cb, "info_cpu", lambda: ("CPU prueba", 3, 3))
    monkeypatch.setattr(x8.cb, "info_gpu", lambda: "GPU prueba")
    monkeypatch.setattr(x8, "sondear", lambda a, nombres, env, log=None: [dict(d) for d in nodos])
    monkeypatch.setattr(x8.socket, "gethostname", lambda: "pc1")
    llamadas = []

    def falso(cmd, env, log, timeout):
        llamadas.append(cmd)
        n = int(cmd[cmd.index("--n") + 1])
        hist = ";".join(map(str, [n - 2, 2] + [0] * 510))
        fila = dict(n=str(n), k="2", hist512=hist, tiempo_s="1.0", commit="abc")
        if cmd[0] != "mpirun":
            return fila, "", ""
        con_gpu = any(str(gpu) in c for c in cmd)
        if con_gpu and fallar:
            raise ValueError("GPU no disponible (fallo simulado de prueba)")
        exe = cmd[cmd.index("python3") + 2]
        hosts_ctx, hilos = [], []
        for i, c in enumerate(cmd):  # un contexto MPMD por PC: -np k --host pc:k ... [--hilos h]
            if c == "--host":
                nombre, k = cmd[i + 1].rsplit(":", 1)
                hosts_ctx += ["pc1" if nombre == "localhost" else nombre] * int(k)
            if c == "--hilos":
                hilos.append(int(cmd[i + 1]))
        variante = "mpi" if exe.endswith("pp_mpi_dinamico") else ("gpu" if con_gpu else "omp")
        ctx = x8.reparto({"mpi": "mpi", "omp": "mpi_openmp", "gpu": "mpi_openmp_gpu"}[variante],
                         nodos if "pc2" in hosts_ctx else nodos[:1])
        roles = x8.roles_por_rango(ctx)
        hil = [c["hilos"] for c in ctx for _ in c["roles"]]
        bloques = n // 62500
        trab = len(roles) - 1
        por = [0] + [bloques // trab + (1 if w < bloques % trab else 0) for w in range(trab)]
        out, err = "", ""
        for r, rol in enumerate(roles):
            if variante != "mpi":
                out += f"[ext3] rango={r} nodo={hosts_ctx[r]} local=0 rol={rol}\n"
            nl = 0 if r == 0 else por[r] * 62500
            out += f"[verif] rango={r} bloques={bloques if r == 0 else por[r]} hilos={hil[r]} n_local={nl}\n"
            h = dict(rango=r, host=hosts_ctx[r], cpu="CPU prueba", nucleos_fisicos=3, ram_gb=16, gpu="GPU prueba",
                     binario_sha256=sha256(exe), config_sha256=sha256(config))
            err += f"[x8-host] rango={r} host={hosts_ctx[r]}\n[x8-hardware] {json.dumps(h)}\n"
            if rol == "gpu":
                err += f"[gpu] rango={r} dispositivo=0\n"
        out += "[verif] estado=OK\n"
        return fila, out, err

    monkeypatch.setattr(x8, "correr", falso)
    argv = ["--experimento", "x8", "--build-dir", str(gpu), "--build-cpu-dir", str(cpu),
            "--config", str(config), "--hostfile", str(hosts), "--t1-csv", str(t1),
            "--cargas", "1e7,1e8", "--host-en-reposo",
            "--salida", str(salida_csv), "--figuras", str(tmp_path / "figuras")]
    assert x8.main(argv) == int(fallar)
    estado = json.loads(salida_csv.with_suffix(".json").read_text())
    assert estado["estado"] == ("error" if fallar else "completada")
    with salida_csv.open(newline="", encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    assert len(filas) == (2 if fallar else 12)
    assert all(f["t_calentamiento"] == "1.0" and f["sobresuscrito"] == "0" for f in filas)
    if not fallar:
        assert len(llamadas) == 12 * 6 + 2
        assert all(f["speedup_t1"] == "" for f in filas if f["n"] == "100000000")
        assert all(f["speedup_t1"] == "2.0" for f in filas if f["n"] == "10000000")
        gpu_cluster = next(f for f in filas if f["ambito"] == "cluster" and f["variante"] == "mpi_openmp_gpu")
        assert gpu_cluster["reparto"] == "pc1:M+G+C1;pc2:C2" and gpu_cluster["nucleos_ocupados"] == "5"


def test_oficial_exige_cinco_repeticiones_y_reposo(args, capsys):
    assert x8.main(["--experimento", "x8", "--hostfile", str(args.hostfile), "--repeticiones", "1"]) == 1
    assert "--prueba" in capsys.readouterr().out
