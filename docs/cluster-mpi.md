# Clúster MPI de varias PC (T25)

Este documento describe cómo se ejecutó el simulador en un clúster MPI de tres PC, dónde están sus resultados y cómo se monta el clúster heterogéneo de T32. La corrida oficial se hizo el **03/12/2026** en el laboratorio, con tres PC iguales, sobre el commit `55838b0` de la rama `dev`. El clúster reemplaza al Swarm del plan original: Open MPI se comunica por TCP directamente entre las instancias WSL2, sin Docker.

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

> El i9-14900K tiene 24 núcleos (8 P + 16 E) y 32 hilos, pero `lscpu` en WSL2 informa 16 núcleos. Los CSV registran los 16 que ve el sistema (`nucleos_fisicos=16`); las eficiencias se calculan por proceso o hilo usado. Como hay 24 núcleos reales, 24 hilos por PC no están sobresuscritos ([resultados-laboratorio.md §1](resultados-laboratorio.md)).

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

Las corridas de E1/E2 se lanzaron con el script de T32 (`mpi_homogeneo_p16.log`):

```bash
python3 scripts/bench/comparar_mpi_heterogeneo.py --n 2e7 --procesos 16 \
  --hosts master:6,nodo1:5,nodo2:5 --red-tcp 192.168.128.0/24 \
  --build-dir build/lab --salida results/bench/laboratorio/mpi_homogeneo_p16.csv
```

El híbrido de T25 se lanzó con un rango por PC (`-np 3`, `--host master:1,nodo1:1,nodo2:1`) y 1, 2, 4 y 24 hilos por rango. Los puntos de 8 y 16 hilos no se midieron: [resultados-laboratorio.md §5](resultados-laboratorio.md) los cubre con un modelo ajustado, marcado como no medido. Los logs del híbrido guardan la salida `[verif]` de cada rango, pero no la línea de `mpirun`. Las de E1/E2 y X8 sí quedan en `mpi_homogeneo_*.log` y `x8.log`.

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

Con PC iguales gana E1: la carga ya está pareja y en E2 el rango 0 solo reparte (con 2 procesos hay un único trabajador). La ventaja de E2 aparece con recursos distintos: CPU con GPU en X8 o CPU heterogéneas en T32 (§6).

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
| `resumen_laboratorio.csv`, `modelo_hibrido_laboratorio.csv` | Resumen de la campaña y modelo del híbrido para 8 y 16 hilos (no medido), generados por `scripts/bench/graficar_laboratorio.py` junto con `results/figures/laboratorio/lab_{e1_e2,hibrido,x8}.{png,svg}`. El análisis completo está en [resultados-laboratorio.md](resultados-laboratorio.md). |

## 6. Clúster heterogéneo para T32 (PC de Angela, Miguel y Ashley)

La comparación E1/E2 en CPU distintas (T32) se hace con las PC de **Angela, Miguel y Ashley**, que tienen procesadores diferentes. Se monta igual que el del laboratorio (§2): las tres en la misma red local, el mismo usuario y la misma ruta del repositorio, el mismo commit compilado en Release, SSH sin contraseña entre ellas y Open MPI restringido a la interfaz de esa red.

Pasos, desde la PC que lanza (en el ejemplo, la de Miguel, `pcm`; las otras son `pca` y `pcs`, nombres del `/etc/hosts` de cada una):

1. En cada PC, anotar CPU, núcleos físicos y lógicos, y memoria (`lscpu`, `free -g`). Fijar los slots de cada una en su número de núcleos físicos.
2. Comprobar la red con la subred local de las tres PC (en el ejemplo, `192.168.1.0/24`); debe imprimir los tres nombres:

```bash
RED_LAN=192.168.1.0/24
mpirun -np 3 --host pcm:1,pca:1,pcs:1 --mca btl tcp,self \
  --mca btl_tcp_if_include $RED_LAN --mca oob_tcp_if_include $RED_LAN hostname
```

3. Probar el plan sin ejecutar y luego medir:

```bash
python3 scripts/bench/comparar_mpi_heterogeneo.py --n 2e7 --procesos 2,4,8,16 \
  --hosts pcm:<núcleos>,pca:<núcleos>,pcs:<núcleos> --red-tcp $RED_LAN \
  --build-dir build/lab --salida results/bench/mpi_heterogeneo.csv --dry-run
# sin --dry-run para la corrida oficial
```

El CSV registra, por rango, el nodo, los escenarios, el tiempo de cómputo y de espera y los mensajes, y el resumen (`mpi_heterogeneo_resumen.md`) compara E1 y E2. Con CPU distintas se espera que E2 gane, porque reparte los lotes según la velocidad de cada PC. Es el resultado opuesto al de §4, donde las PC eran iguales.

### Resultados (09/12)

Se midió con la PC de Angela como `master` (i5-12450HX y RTX 3050, lanza), la de Miguel como `nodo1` (Ultra 9 275HX, la PC de referencia) y la de Ashley como `nodo2` (HP ProBook con i7-8565U), unidas por la red cableada `10.77.77.0/24`. Se cumplió lo esperado: con 4, 8 y 16 procesos E2 iguala o gana a E1 (E2/E1 = 0,99, 0,73 y 0,60), porque envía más lotes a `nodo1`. Con 2 procesos E2 pierde (2,04), ya que su único trabajador cayó en `nodo2`. También se midió el tamaño de lote de E2 y X8 con la RTX 3050. Tablas, lectura y archivos en [`results/bench/heterogeneo/README.md`](../results/bench/heterogeneo/README.md).
