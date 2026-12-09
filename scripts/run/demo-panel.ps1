# T51 | Prueba del panel de la demo (scripts/demo/panel_cluster.py) en una sola PC con Docker.
<#
.SYNOPSIS
  Abre el panel de la demo en modo local dentro de la imagen pp-g8: los tres recuadros leen la CPU de
  esta PC y las corridas MPI usan --oversubscribe. Sirve para ensayar el panel sin el clúster.
  En el clúster, el panel se abre en master (ClusterLab) con: python3 scripts/demo/panel_cluster.py
.EXAMPLE
  .\scripts\run\demo-panel.ps1
.EXAMPLE
  .\scripts\run\demo-panel.ps1 -N 10000000
#>
param(
    [int]$N = 5000000,
    [string]$BuildDir = "build/docker/src/backends"
)
$ErrorActionPreference = "Stop"
$raiz = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$commit = (git -C $raiz rev-parse --short=12 HEAD)
docker run -it --rm --shm-size=1g -e TERM=xterm-256color -e LANG=C.UTF-8 -e PP_COMMIT=$commit `
    -v "${raiz}:/work" -w /work pp-g8 `
    python3 scripts/demo/panel_cluster.py --local --hosts master,nodo1,nodo2 --nucleos 4,4,2 `
    --b $BuildDir --g $BuildDir --n $N --log /tmp/demo_panel.log `
    --t1-csv results/bench/laboratorio/secuencial_t1_master.csv
