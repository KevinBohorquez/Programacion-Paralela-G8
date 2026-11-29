#!/usr/bin/env bash
# T55 | Responsable: Lita (revisión: Ashley) | Evidencia del lado GPU de pp_mpi_omp_cuda (EXT3):
#   results/validacion/t55_v2_tres_niveles.txt, con una sección por GPU que contiene
#   - V2 en esa GPU (pp_v2_cuda 1000000: |k_gpu - k_cpu| / k_cpu <= 1e-6 y suma del histograma = n);
#   - la asignación rango -> dispositivo de pp_mpi_omp_cuda con 4 procesos (maestro, trabajador GPU y dos de
#     CPU con OpenMP), con --verificar;
#   - la vuelta a la CPU con las GPU ocultas (CUDA_VISIBLE_DEVICES vacío).
#
# Se corre una vez en cada PC con GPU (RTX 4060 y RTX 5060); si la sección de esa GPU ya existe, se
# reemplaza y las de las otras GPU se conservan:
#
#   wsl -d Ubuntu-24.04 -- bash scripts/cuda/evidencia_t55.sh
#
# Exige un árbol de trabajo limpio, para que el commit de la sección sea exactamente el código medido.
# Compila con scripts/cuda/compilar_wsl.sh en BUILD_DIR (por defecto build/cuda).
set -euo pipefail
cd "$(dirname "$0")/../.."

BUILD_DIR="${BUILD_DIR:-build/cuda}"
OUT=results/validacion/t55_v2_tres_niveles.txt

# core.autocrlf=true: en un checkout de Windows (finales CRLF) leído desde WSL, git no debe ver cambios.
if [[ -n "$(git -c core.autocrlf=true status --porcelain --untracked-files=no)" ]]; then
  echo "error: hay cambios sin commit; la evidencia debe corresponder a un commit" >&2
  exit 2
fi
COMMIT="$(git rev-parse --short=12 HEAD)"
RAMA="$(git rev-parse --abbrev-ref HEAD)"
FECHA="$(date '+%Y-%m-%d %H:%M')"

BUILD_DIR="$BUILD_DIR" bash scripts/cuda/compilar_wsl.sh > /dev/null
V2="$BUILD_DIR/src/backends/cuda/pp_v2_cuda"
EXE="$BUILD_DIR/src/backends/tres_niveles/pp_mpi_omp_cuda"
SMI="$(command -v nvidia-smi || echo /usr/lib/wsl/lib/nvidia-smi)"
GPU="$("$SMI" --query-gpu=name --format=csv,noheader | head -1)"
CPU="$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | sed 's/^ *//')"
MPI=(mpirun --oversubscribe --bind-to none)
ARGS=(--config config/sintetico.yaml --n 1000000 --hilos 2 --schedule static --verificar --silencioso)

seccion="$(mktemp)"
trap 'rm -f "$seccion"' EXIT
ok=1
{
  echo "## GPU: $GPU"
  echo "# $FECHA · rama $RAMA, commit $COMMIT · host $(hostname) · CPU $CPU"
  echo "# $("$SMI" --query-gpu=name,driver_version,compute_cap --format=csv,noheader | head -1) · $(/usr/local/cuda/bin/nvcc --version | tail -1)"
  echo
  echo "### V2: pp_v2_cuda 1000000"
  "$V2" 1000000 || { echo "[V2] FALLA (código $?)"; ok=0; }
  echo
  echo "### Asignación rango -> dispositivo: mpirun -np 4 pp_mpi_omp_cuda ${ARGS[*]}"
  "${MPI[@]}" -np 4 "$EXE" "${ARGS[@]}" | grep -E '^\[(ext3|verif)\]' || { echo "[ext3] FALLA"; ok=0; }
  echo
  echo "### Sin GPU visible (CUDA_VISIBLE_DEVICES vacío): todos los trabajadores vuelven a la CPU"
  CUDA_VISIBLE_DEVICES= "${MPI[@]}" -np 3 "$EXE" "${ARGS[@]}" \
    | grep -E '^\[ext3\]|^\[verif\] (suma_n|v1_referencia)' || { echo "[ext3] FALLA"; ok=0; }
  echo
} > "$seccion"

# Reemplaza la sección de esta GPU (si existe) y conserva las demás.
python3 - "$OUT" "$seccion" "$GPU" <<'EOF'
import sys
from pathlib import Path
out, nueva, gpu = Path(sys.argv[1]), Path(sys.argv[2]).read_text(), sys.argv[3]
cabecera = ("# T55 | V2 de EXT3 por GPU y asignación rango -> dispositivo de pp_mpi_omp_cuda\n"
            "# Criterio: V2 <= 1e-6 en cada GPU; el primer trabajador de cada PC con GPU usa la GPU y los demás\n"
            "# rangos, y los de una PC sin GPU, usan la CPU. Se regenera con scripts/cuda/evidencia_t55.sh en cada PC.\n\n")
secciones = []
if out.exists():
    actual = None
    for linea in out.read_text().splitlines(keepends=True):
        if linea.startswith("## GPU: "):
            actual = [linea]
            secciones.append(actual)
        elif actual is not None:
            actual.append(linea)
secciones = ["".join(s) for s in secciones if s[0].strip() != f"## GPU: {gpu}"]
out.write_text(cabecera + "".join(secciones) + nueva)
EOF
echo "T55 -> $OUT ($GPU)"
[[ $ok -eq 1 ]] || { echo "la evidencia tiene fallos; revise $OUT" >&2; exit 1; }
