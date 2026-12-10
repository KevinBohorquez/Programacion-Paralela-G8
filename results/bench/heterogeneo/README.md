# Clúster heterogéneo (09/12/2026)

Corridas del 09/12 en tres PC distintas, unidas por una red cableada `10.77.77.0/24` (Open MPI 4.1.6 por TCP). Todas usan el commit `55838b0` compilado en Release (`build/lab`) y la misma semilla (20261015). El montaje sigue [cluster-mpi.md §6](../../../docs/cluster-mpi.md#6-clúster-heterogéneo-para-t32-pc-de-angela-miguel-y-ashley).

| Nodo | Equipo | CPU | Núcleos e hilos | RAM | GPU | Sistema |
| --- | --- | --- | --- | --- | --- | --- |
| `master` | PC de Angela; lanza las corridas | Intel Core i5-12450HX | 12 hilos lógicos | 15 GB | RTX 3050 6 GB Laptop (cc 8.6) | WSL2 |
| `nodo1` | PC de Miguel (PC de referencia) | Intel Core Ultra 9 275HX | 24 núcleos, sin SMT | 23 GB (WSL) | — (WSL sin CUDA) | WSL2 |
| `nodo2` | PC de Ashley, HP ProBook 440 G6 (`achliii-HP-ProBook-440-G6`) | Intel Core i7-8565U | 4 núcleos / 8 hilos | 7 GB | — | Linux nativo |

Detalle en `hardware_red.txt` (lscpu, memoria, interfaces y ping: 2,2 ms a `nodo1` y 3,9 ms a `nodo2`).

Capacidad de cada nodo por separado (`capacidad_<nodo>.csv`, serial con N = 5×10⁶, tres repeticiones tras un calentamiento): `nodo1` 10,8 s (2,16 µs/temporada), `master` 14,9 s (2,98 µs) y `nodo2` 19,4 s (3,88 µs). `nodo2` además baja su frecuencia en carga (OpenMP con 4 hilos: de 24,4 s a 28,3 s entre la primera y la última corrida).

## T32: E1 frente a E2 con 2/4/8/16 procesos

N = 2×10⁷, un calentamiento y cinco repeticiones; lote de E2 B = 62 500. `k = 2 122 915` en E1 y E2 en todos los puntos (`equivalente = 1`).

| P | Slots | E1 (s) | E2 (s) | E2/E1 | Desbalance de tiempo E1 / E2 | Trabajo por nodo E2 (master / nodo1 / nodo2) |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | master:1, nodo2:1 | 41,06 ± 0,35 | 83,63 ± 0,29 | 2,04 | 1,16 / 1,00 | 0 / — / 20 000 000 |
| 4 | master:2, nodo1:1, nodo2:1 | 20,65 ± 0,76 | 20,37 ± 0,51 | 0,99 | 1,31 / 1,01 | 5 750 000 / 9 000 000 / 5 250 000 |
| 8 | master:3, nodo1:3, nodo2:2 | 12,37 ± 0,44 | 9,03 ± 0,34 | 0,73 | 1,45 / 1,07 | 5 750 000 / 12 000 000 / 2 250 000 |
| 16 | master:6, nodo1:6, nodo2:4 | 7,72 ± 0,03 | 4,64 ± 0,03 | 0,60 | 1,59 / 1,04 | 5 750 000 / 11 250 000 / 3 000 000 |

Lectura:

- Con P ≥ 4, E2 iguala o gana a E1: reparte más lotes a `nodo1`, la PC más rápida, y deja el desbalance de tiempo cerca de 1. E1 da a cada rango la misma cantidad y espera al más lento (`nodo2`), con desbalance de 1,31 a 1,59.
- Con P = 2, E2 pierde por diseño: el rango 0 solo coordina, así que todo el trabajo lo hace un único trabajador, y ese trabajador cayó en `nodo2`, la PC más lenta. `nodo1` no participa en ese punto.
- El resultado es el opuesto al del laboratorio homogéneo (`../laboratorio/mpi_homogeneo_p*`), donde E1 ganaba en todos los puntos (E2/E1 de 2,03 a 1,08).

## Tamaño de lote de E2 (`h3_p<P>_lote<B>.*`)

Mismo N y slots que T32, variando B. La columna `lote` del CSV queda en `-`; el valor de B está en el campo `comando` y en el nombre del archivo.

| P | B | E1 (s) | E2 (s) | E2/E1 | Desbalance de tiempo E2 | Mensajes E2 |
| --- | --- | --- | --- | --- | --- | --- |
| 8 | 15 625 | 10,74 | 8,82 ± 0,06 | 0,82 | 1,05 | 2574 |
| 8 | 62 500 (T32) | 12,37 | 9,03 ± 0,34 | 0,73 | 1,07 | 654 |
| 8 | 250 000 | 12,00 | 9,27 ± 0,30 | 0,77 | 1,01 | 174 |
| 8 | 1 000 000 | 12,00 | 10,08 ± 0,32 | 0,84 | 1,09 | 54 |
| 16 | 15 625 | 7,75 | 4,60 ± 0,01 | 0,59 | 1,03 | 2590 |
| 16 | 62 500 (T32) | 7,72 | 4,64 ± 0,03 | 0,60 | 1,04 | 670 |
| 16 | 250 000 | 7,75 | 4,95 ± 0,05 | 0,64 | 1,12 | 190 |
| 16 | 1 000 000 | 7,77 | 6,18 ± 0,02 | 0,80 | 1,33 | 70 |

Con lotes grandes el último lote deja PC ociosas y E2 pierde parte de su ventaja (con P = 16 y B = 10⁶, desbalance 1,33). Con lotes pequeños los mensajes pasan de 54 a unos 2600, pero el tiempo casi no cambia en esta red. B = 15 625 es el más rápido por poco; B = 62 500 queda a menos del 3 %. E1 no usa B: su variación entre corridas (10,7 a 12,4 s con P = 8) da una idea del ruido que mete `nodo2`.

## X8 en el clúster heterogéneo

`x8.csv`, `x8_rangos.csv`, `x8.log`, `x8_consola.txt` y la figura `../../figures/heterogeneo/x8_fraccion_bloques.*`: 24 puntos (N = 10⁷, 2×10⁷, 5×10⁷ y 10⁸; clúster y `master` solo; MPI, MPI + OpenMP y MPI + OpenMP + GPU), cinco repeticiones, todos equivalentes. Con N = 2×10⁷ y T1 de `master` (59,96 s): MPI 21,9×, MPI + OpenMP 20,7× y tres niveles con la RTX 3050 25,3× en el clúster; en `master` solo, 3,9× sin GPU y 9,1× con GPU. El speedup se calcula solo para el N de T1.

## Otras evidencias

- `secuencial_t1_master.*`: T1 de `master` = 59,96 ± 0,59 s (N = 2×10⁷, k idéntico en seis corridas). Sirve como referencia de las corridas lanzadas desde `master`; no reemplaza T59, que se mide en la PC de referencia.
- `cluster_hibrido.*`: híbrido MPI + OpenMP con 3 procesos × 4 hilos, uno por PC (T25 en PC distintas): 8,06 s, `v1_referencia=OK`.
- `prueba_e2_3pc.log` y `prueba_tres_niveles.log`: pruebas de humo de E2 (8 procesos) y de `pp_mpi_omp_cuda` (5 procesos, una GPU) con `v1_referencia=OK`. En `nodo1` y `nodo2` el binario detecta que no hay GPU usable y ese rango trabaja en CPU.
- `demo_2026-12-09.log`: ensayo completo de la demo, de 15:38 a 15:42, con N = 2×10⁷ y todos los bloques en código 0. Comprueba el clúster; corre E1 y E2 con 8 procesos dos veces cada uno (E1 9,96 y 10,04 s; E2 8,52 y 8,54 s), tres niveles con la RTX 3050 (N = 5×10⁷, 5,19 s) y el híbrido (8,12 s). Luego compara backends en `master` con N = 10⁷ (serial 29,54 s, OpenMP 5,47 s, E1 5,53 s, E2 6,29 s, híbrido 5,49 s, todos con k = 1 060 442), muestra el efecto de la afinidad en el híbrido (4 × 2 hilos: 8,72 s con `OMP_PROC_BIND=close`, 5,52 s con `false`) y calcula un punto de riesgo (Piura-Bernal El Niño, C = 6: p̂ = 0,228).
- `demo_ensayo_2026-12-09.log`: dos ensayos más, todos los bloques en código 0. El de 15:11 corre E1, E2 y tres niveles con N = 2×10⁷. El de 16:34 a 16:44 repite la demo con N = 10⁸: E1 52,22 y 55,93 s, E2 44,02 y 43,75 s, tres niveles 12,32 s (la RTX 3050 hace 23,3 de los 100 millones de escenarios) e híbrido con un proceso por PC 43,87 s, limitado por `nodo2` (43,9 s de cómputo frente a 5,2 s en `nodo1`). Con N = 10⁸, k = 10 612 438 en todos. Después recorre la parte de riesgo de la sala de control: puntos de riesgo de varias estaciones con C = 6 y la convergencia de p̂ con N de 10³ a 10⁷ (Piura-Bernal El Niño: 0,230 con 10³ y 0,2275 con 10⁷). El tercero, de 17:07 a 17:20, repite la demo con N = 10⁸: E1 59,14 y 59,66 s, E2 44,22 y 44,42 s, tres niveles 11,91, 11,81 y 12,27 s (la RTX 3050 hace entre 22,2 y 23,2 de los 100 millones), híbrido con un proceso por PC 44,78 y 49,75 s, y E1 y E2 con 36 procesos (`master:8,nodo1:24,nodo2:4`) 15,08 y 12,70 s. Luego repite la carrera en `master` con N = 10⁷ (serial 31,09 s, OpenMP 5,84 s), la afinidad del híbrido (`close` 9,21 s, `false` 5,96 s) y riesgo y convergencia de todas las estaciones. Sus 126 bloques terminan con código 0 y k coincide en todos (10 612 438 con N = 10⁸).
- `pruebas_build.txt`: CTest CPU 28/28 y pytest de integración 64 aprobadas, 5 omitidas, en `master`.
- `../../validacion/heterogeneo_v2_rtx3050.txt`: V2 y V8 (compute-sanitizer) en la RTX 3050: k e histograma de GPU idénticos a CPU en todos los casos.
- `verificacion_entrega.txt`: lista de comprobación del paquete (23 de 23).

Las líneas `Authorization required, but no authorization protocol specified` de los logs las imprime X11 al abrir sesión SSH en las PC con WSL; no afectan a MPI ni a los resultados. `host_en_reposo` en X8 está declarado por el operador; en la toma de `hardware_red.txt`, `nodo2` tenía una carga media de 1,66.
