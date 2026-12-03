#!/usr/bin/env python3
"""T56: metadatos observados en cada rango, antes de MPI_Init y del tiempo del simulador.

Uso interno de _campana_x8.py (mpirun ... python3 _lanzador_x8.py <binario> <args>):
  - con un binario: imprime [x8-host] y [x8-hardware] en stderr y se reemplaza por el binario (execv);
  - con --sondeo: solo imprime el hardware de la PC (núcleos físicos y GPU) para planear el reparto.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import sys

import _comun_bench as cb


def sha256(ruta):
    h = hashlib.sha256()
    with Path(ruta).open("rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloque)
    return h.hexdigest()


def hardware(rango):
    cpu, fisicos, logicos = cb.info_cpu()
    gpu = cb.info_gpu()
    return dict(rango=rango, host=socket.gethostname(), cpu=cpu, nucleos_fisicos=fisicos,
                nucleos_logicos=logicos, ram_gb=cb.ram_gb(), gpu=gpu,
                gpus=len([g for g in gpu.split(";") if g.strip()]))


def main():
    argv = sys.argv[1:]
    rango = int(os.environ.get("OMPI_COMM_WORLD_RANK", "0"))
    if argv == ["--sondeo"]:
        print("[x8-sondeo] " + json.dumps(hardware(rango), ensure_ascii=True), flush=True)
        return
    config = argv[argv.index("--config") + 1]
    datos = dict(hardware(rango), binario_sha256=sha256(argv[0]), config_sha256=sha256(config))
    print(f"[x8-host] rango={rango} host={datos['host']}", file=sys.stderr, flush=True)
    print("[x8-hardware] " + json.dumps(datos, ensure_ascii=True), file=sys.stderr, flush=True)
    os.execv(argv[0], argv)


if __name__ == "__main__":
    main()
