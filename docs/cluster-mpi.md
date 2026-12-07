# Clúster MPI de varias PC (T25)

Este documento describe cómo se ejecutó el simulador en un clúster MPI de tres PC y dónde están sus resultados. La corrida oficial se hizo el **03/12/2026** en el laboratorio, con tres PC iguales, sobre el commit `55838b0` de la rama `dev`. El clúster reemplaza al Swarm del plan original: Open MPI se comunica por TCP directamente entre las instancias WSL2, sin Docker.

## 1. Equipos y red

Datos tomados de [`results/bench/laboratorio/hardware_red.txt`](../results/bench/laboratorio/hardware_red.txt), registrado antes de medir.

| Nodo | CPU | Memoria en WSL | GPU | Software |
| --- | --- | --- | --- | --- |
| `master` | Intel Core i9-14900K (WSL2 muestra 16 núcleos y 32 hilos) | 15,5 GB | NVIDIA T1000 8 GB (CC 7.5, controlador 596.71) | Ubuntu 24.04 en WSL2, Open MPI 4.1.6, CUDA 13.2 |
| `nodo1` | igual | igual | igual | igual |
| `nodo2` | igual | igual | igual | igual |

- **Red:** LAN del laboratorio `192.168.128.0/24`, con un RTT de 1,3 a 2,4 ms entre nodos (`ping`).
- **Comprobación previa:** en las tres PC coinciden la versión de Open MPI, el commit (`55838b0ff7bd`), el hash del binario (`f37e94ecf40d`), el runtime de CUDA y `HWLOC_COMPONENTS=-gl`. Además, `mpirun` lanza `hostname` en las tres.
- **Carga al empezar:** la carga media de cada nodo era de 4,1 a 4,6. Los coeficientes de variación quedaron por debajo del 2,5 %.

> El i9-14900K tiene 24 núcleos (8 P + 16 E) y 32 hilos, pero `lscpu` en WSL2 informa 16 núcleos. Los CSV y las eficiencias usan los 16 que ve el sistema; el informe debe declararlo.

## 2. Requisitos de cada nodo

1. El mismo usuario (`mpiuser`), el repositorio en la misma ruta (`~/pp`) y el mismo commit, compilado en `build/lab` (CPU, `-DPP_BUILD_MPI=ON`) y `build/lab-gpu` (con `-DPP_BUILD_CUDA=ON`).
2. SSH sin contraseña entre todos los nodos y las claves de host ya aceptadas. Una pregunta `yes/no` pendiente cuelga `mpirun` sin mensaje.
3. `export HWLOC_COMPONENTS=-gl` en la primera línea del `~/.bashrc` de `mpiuser`, para que también llegue a las sesiones SSH no interactivas que abre `mpirun`.
4. Open MPI restringido a la interfaz de la LAN, tanto para los datos (`btl`) como para el control (`oob`):

```bash
RED="--mca btl tcp,self --mca btl_tcp_if_include 192.168.128.0/24 --mca oob_tcp_if_include 192.168.128.0/24"
```

Si `mpirun` se cuelga: `pkill -9 -f orted` en cada nodo y revisar, en este orden, las claves de host, `HWLOC_COMPONENTS`, que el nodo esté encendido y que la ruta y el commit coincidan.

## 3. Corridas

Todas usan `config/sintetico.yaml`, la semilla `20261015`, una corrida de calentamiento y cinco repeticiones. Ejemplo tomado de `mpi_homogeneo_p2.log`:

```bash
mpirun -np 2 --host master:1,nodo1:1 --map-by slot $RED \
  ~/pp/build/lab/src/backends/mpi/pp_mpi_estatico --config ~/pp/config/sintetico.yaml \
  --n 20000000 --semilla 20261015 --config-id 0 --silencioso --salida r.csv
```

El híbrido de T25 se lanzó con un rango por PC (`-np 3`, `--host master:1,nodo1:1,nodo2:1`) y 1, 2, 4 y 24 hilos por rango. Los logs del híbrido guardan la salida `[verif]` de cada rango, pero no la línea de `mpirun`. Las de E1/E2 y X8 sí quedan en `mpi_homogeneo_*.log` y `x8.log`.

## 4. Resultados

Referencia T1 = **41,51 s** (N = 2·10⁷, secuencial en `master`, desviación 0,19 s; `secuencial_t1_master.csv`). En todas las corridas, k = 2 122 915 coincide con el secuencial (V1) y la suma de escenarios por rango es N.

**Híbrido MPI + OpenMP en las tres PC** (`hibrido_cluster.csv`, un rango por PC, N = 2·10⁷):

| Hilos por rango | Núcleos usados | Tiempo medio (s) | Speedup frente a T1 |
| ---: | ---: | ---: | ---: |
| 1 | 3 | 14,09 | 2,95 |
| 2 | 6 | 7,14 | 5,81 |
| 4 | 12 | 3,70 | 11,23 |
| 24 | 72 hilos | 1,04 | 39,8 |

`cluster_hibrido.log` es la corrida de evidencia de T25: muestra `nodo=master`, `nodo=nodo1` y `nodo=nodo2` en sus tres rangos, `suma_n=20000000` y `v1_referencia=OK`.

**MPI E1 frente a E2 en PC iguales** (`mpi_homogeneo_p{2,4,8,16}_resumen.md`, N = 2·10⁷):

| Procesos | E1 (s) | E2 (s) | Speedup E1 | E2 / E1 |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 21,11 | 42,94 | 1,97 | 2,03 |
| 4 | 10,77 | 14,45 | 3,85 | 1,34 |
| 8 | 5,50 | 6,38 | 7,55 | 1,16 |
| 16 | 2,90 | 3,13 | 14,33 | 1,08 |

Con PC iguales gana E1: la carga ya está pareja y en E2 el rango 0 solo reparte (con 2 procesos hay un único trabajador). La ventaja de E2 aparece con recursos distintos, como CPU con GPU en X8 o CPU heterogéneas en T32, que sigue pendiente.

**X8, tres niveles** (`x8.csv`, `x8_rangos.csv`; análisis en [decision-cuda.md §9](decision-cuda.md#9-estado-del-repositorio)): con N = 2·10⁷ en las tres PC, MPI tarda 1,46 s, MPI + OpenMP 1,43 s y MPI + OpenMP + GPU 1,19 s (34,9× T1). En una sola PC los tiempos son 4,29, 4,21 y 3,42 s. Las GPU T1000 procesaron ≈ 23 % de los escenarios.

**V2 en la T1000:** [`results/validacion/laboratorio_v2_t1000.txt`](../results/validacion/laboratorio_v2_t1000.txt) (k e histograma idénticos a la CPU).

## 5. Archivos

| Archivo en `results/bench/laboratorio/` | Contenido |
| --- | --- |
| `hardware_red.txt` | Comprobación previa de los nodos, CPU, memoria, GPU y RTT. |
| `cluster_hibrido.csv`, `.log` | Corrida de evidencia de T25 (3 rangos × 24 hilos). |
| `hibrido_cluster.csv`, `.log` | Barrido del híbrido con 1, 2, 4 y 24 hilos por rango. |
| `mpi_homogeneo_p{2,4,8,16}.csv`, `.log`, `_resumen.csv`, `_resumen.md` | E1 y E2 con tiempo de cómputo, espera y mensajes por rango y mapa rango–nodo (script de T32). |
| `secuencial_t1_master.csv`, `.log` | T1 de la PC que lanza. |
| `x8.csv`, `x8_rangos.csv`, `x8.json`, `x8.log`, `x8_consola.log` | X8 (T56). La figura está en `results/figures/laboratorio/x8_fraccion_bloques.{png,svg}`. |

## 6. Clúster del equipo por Tailscale

Para trabajar fuera del laboratorio, el equipo montó un segundo clúster con PC distintas unidas por una red privada Tailscale: una VM con Ubuntu Server y dos instancias WSL2 con RTX 4060 y RTX 5060. Usa la misma configuración de Open MPI, cambiando la interfaz por `tailscale0` en `btl_tcp_if_include` y `oob_tcp_if_include`. Ese clúster está previsto para la comparación E1/E2 en CPU heterogéneas (T32). Las direcciones y las claves de la red no se versionan.
