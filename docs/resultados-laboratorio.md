# Resultados del clúster del laboratorio (03/12/2026)

Sesión en 3 PC del laboratorio (`master`, `nodo1`, `nodo2`) con WSL2 (`ClusterLab`, Ubuntu 24.04), red mirrored y
Open MPI 4.1.6. Commit `55838b0ff7bd` (rama `dev`). La campaña está en `results/bench/laboratorio/`,
`results/figures/laboratorio/` y `results/validacion/laboratorio_v2_t1000.txt`. Las figuras `lab_*` y
`resumen_laboratorio.csv` salen de esos CSV con `scripts/bench/graficar_laboratorio.py`; no hubo mediciones nuevas.

Tareas que cubre: **T25** (híbrido en el clúster), **T32** (E1 frente a E2, mitad homogénea), **T56** (X8) y **V2**
en otra GPU.

## 1. Equipo y condiciones

| Dato | Valor (las 3 PC iguales) | Fuente |
| --- | --- | --- |
| CPU | Intel Core i9-14900K | `hardware_red.txt`, CSV |
| Núcleos | **24 físicos (8 P + 16 E), 32 hilos**; WSL los presenta como 16 núcleos × 2 hilos (`nucleos_fisicos=16` en los CSV) | ficha de Intel y `lscpu` |
| RAM visible en WSL | 15,5 GB | `free -g` |
| GPU | NVIDIA T1000 8 GB, cc 7.5, 14 SM, controlador 596.71, CUDA 13.2 | V2 |
| Red | 192.168.128.0/24 (master 192.168.128.61); ping a los nodos de 1,7 y 1,9 ms de media | `hardware_red.txt` |
| Software | g++ 13.3, Release, Open MPI 4.1.6, `HWLOC_COMPONENTS=-gl` | CSV y `~/chequeo.sh` |
| Igualdad entre PC | mismo commit, misma huella de binarios (`bin=f37e94ecf40d`) y `cudart=ok` en las 3 | `hardware_red.txt` |

Horario: T1 a las 20:49, X8 de 21:04 a 21:30, E1/E2 de 21:32 a 21:42, V2 a las 21:42 y el híbrido justo después.
El reposo lo declaró la persona que operaba (`host_en_reposo=declarado_por_operador`). El chequeo de las 21:49
muestra una carga de 4 a 4,6 en las 3 PC, que corresponde a la medición del híbrido que acababa de terminar. Ninguna
serie tiene un CV mayor que 2,4 %, así que no hay señales de interferencia.

**Advertencia sobre los núcleos.** WSL2 expone una topología virtual: `lscpu` dice 16 núcleos con 2 hilos cada uno,
pero el i9-14900K tiene 8 núcleos P con Hyper-Threading y 16 núcleos E sin él, es decir, 24 físicos y 32 lógicos.
Por eso:

- **X8** repartió 16 «núcleos» por PC, que es lo que su sondeo vio en WSL. Las variantes se comparan con el mismo
  presupuesto, pero ese presupuesto no es la máquina completa.
- **El híbrido** se midió con 24 hilos por PC, que es el número real de núcleos físicos.
- Windows decide en qué núcleo físico (P o E) corre cada hilo; desde WSL no se controla. Las eficiencias de abajo
  son relativas a T1, que con un solo hilo corre en un núcleo P.

## 2. T1 de master (base de los speedup de esta sesión)

`secuencial_t1_master.csv`: N = 2·10⁷, 5 repeticiones, **T1 = 41,510 s** (desviación 0,189 s), 2,075 µs por
escenario, k = 2 122 915 en las 6 corridas.

Es 1,44 veces más rápido que el T1 oficial (Ultra 9 275HX, 59,70 s). **No reemplaza al T1 oficial**: solo sirve para
los speedup dentro de este clúster.

## 3. X8 · T56 (MPI, MPI + OpenMP y MPI + OpenMP + GPU; 1 PC y 3 PC)

`x8.csv` (24 puntos, oficial, 5 repeticiones), `x8_rangos.csv` (1920 filas por rango), `x8.log`.

- **Repartos con el mismo hardware por PC.** El maestro de E2 ocupa un núcleo de master.
  - `mpi`: `M+C1×15` en master y `C1×16` en cada nodo (47 trabajadores en total).
  - `mpi_openmp`: `M+C15`, `C16` y `C16`.
  - `mpi_openmp_gpu`: `M+G+C14`, `G+C15` y `G+C15`.
- **Validez.** Los 24 puntos tienen `equivalente=1` y el mismo k para cada N, ningún punto está sobresuscrito y cada
  variante usa un único binario en las 3 PC (verificado por SHA-256).

| N | 1 PC MPI | 1 PC +OMP | 1 PC +OMP+GPU | 3 PC MPI | 3 PC +OMP | 3 PC +OMP+GPU |
| --- | --- | --- | --- | --- | --- | --- |
| 1·10⁷ | 2,149 s | 2,152 s | 1,746 s | 0,809 s | 0,709 s | **0,602 s** |
| 2·10⁷ | 4,293 s | 4,214 s | 3,423 s | 1,464 s | 1,432 s | **1,190 s** |
| 5·10⁷ | 10,594 s | 10,487 s | 8,572 s | 3,672 s | 3,688 s | **2,949 s** |
| 1·10⁸ | 20,885 s | 21,059 s | 17,293 s | 6,782 s | 7,123 s | **5,720 s** |
| Speedup con N = 2·10⁷ | 9,67 | 9,85 | 12,13 | 28,36 | 28,99 | **34,88** |

Figuras: `lab_x8.png` y `x8_fraccion_bloques.png` (la generó el medidor).

Lectura:

1. **Pasar de 1 a 3 PC escala casi linealmente.** Con N = 10⁸ el tiempo baja 3,08× (MPI), 2,96× (+OMP) y 3,02×
   (+GPU), cuando el ideal es 3,13× (de 15 a 47 trabajadores). La red local no es un cuello de botella para este
   problema: hay poca comunicación y muchos cálculos independientes.
2. **La T1000 aporta lo mismo que 4 a 4,5 hilos de CPU.**
   - Con 1 PC hace el 23 % de los bloques y los 14 hilos de CPU hacen el 77 %.
   - En el clúster, cada GPU hace cerca del 7,7 % y el trabajador de CPU de su misma PC alrededor del 25 %.
   - La variante con GPU es entre 1,18× y 1,25× más rápida que +OMP, aunque le quita un núcleo a la CPU para
     alimentar la GPU.
   - Es una GPU de gama de entrada (14 SM, Turing). Además X8 le entrega bloques de 62 500 escenarios, igual que a la
     CPU, y por eso su aporte es mucho menor que el de la RTX 4060 (10,6× T1 en `docs/resultados-cuda.md`).
3. **MPI puro y MPI + OpenMP casi empatan.** La diferencia depende de N:
   - Con N = 10⁷ en 3 PC, MPI puro es un 14 % más lento. Hay solo 160 bloques para 47 trabajadores (unos 3,4 cada
     uno) y el último bloque deja trabajadores esperando: en `x8.log` la utilización media de los trabajadores es
     0,79 con N = 10⁷ y sube a 0,97 con N = 10⁸.
   - Con N = 10⁸, +OMP es un 5 % más lento que MPI puro. Una explicación probable es que, en MPI + OpenMP
     (`FUNNELED`), los 15 o 16 hilos de cada trabajador quedan sin trabajo mientras se piden los bloques por la red.
     El binario de tres niveles no registra los tiempos de cómputo por rango, así que no está medido.
4. **Eficiencia frente a los 16 «núcleos» de WSL por PC:** entre 0,59 y 0,62 sin GPU y entre 0,73 y 0,76 con GPU.
   No es una ineficiencia del código. T1 se mide en un núcleo P, mientras que los 16 hilos por PC terminan
   repartidos entre núcleos P, sus hilos gemelos de Hyper-Threading y núcleos E (§1).

## 4. T32 · E1 frente a E2 en la mitad homogénea

`mpi_homogeneo_p{2,4,8,16}.csv` y `_resumen.md`. N = 2·10⁷, procesos repartidos entre las 3 PC
(`master:6,nodo1:5,nodo2:5` con 16). V1 está bien en todos.

| p | t E1 | t E2 | E2/E1 | p/(p−1) | Speedup E1 | Speedup E2 | Desbalance de trabajo E2 | Desbalance de tiempo E1 / E2 | Espera máx. E2 | Mensajes E2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2 | 21,107 s | 42,944 s | 2,035 | 2,000 | 1,97 | 0,97 | 1,000 | 1,001 / 1,000 | 0,78 s | 642 |
| 4 | 10,772 s | 14,450 s | 1,341 | 1,333 | 3,85 | 2,87 | 1,022 | 1,011 / 1,009 | 0,25 s | 646 |
| 8 | 5,500 s | 6,379 s | 1,160 | 1,143 | 7,55 | 6,51 | 1,006 | 1,004 / 1,006 | 0,09 s | 654 |
| 16 | 2,896 s | 3,128 s | 1,080 | 1,067 | 14,33 | 13,27 | 1,031 | 1,019 / 1,033 | 0,08 s | 670 |

Figura: `lab_e1_e2.png`.

Lectura:

- **En un clúster homogéneo, E1 siempre gana.** La desventaja de E2 se explica casi entera porque su maestro no
  calcula: con p procesos, E2 tiene p − 1 trabajadores. Descontado eso, el costo propio del reparto dinámico
  (mensajes REQ/WORK, espera del último bloque) es de 0,6 % a 1,7 %.
- **Por trabajador, los dos esquemas rinden igual.** Con 16 procesos, la eficiencia es 0,896 en E1 y
  13,27/15 = 0,885 en E2.
- **E1 reparte con balance casi perfecto.** El desbalance de tiempo de E1 es como máximo de 1,019. Con PC iguales
  no hay heterogeneidad que E2 pueda compensar.
- La pregunta de T32 sigue abierta: si E2 gana cuando las PC son distintas, se responde con la mitad heterogénea
  (laptops de Angela, Miguel y Ashley; [cluster-mpi.md §6](cluster-mpi.md)). Este resultado es su punto de comparación.

## 5. T25 · híbrido MPI + OpenMP entre PC

**Evidencia de T25** en `cluster_hibrido.csv` y `cluster_hibrido.log`, con 3 procesos × 24 hilos y N = 2·10⁷:

- `estado=OK`, `v1_referencia=OK`, k = 2 122 915;
- 1,037 s en total;
- cómputo por rango de 1,016, 1,038 y 0,993 s, sin mensajes durante el reparto (es estático) y una sola `MPI_Reduce`.

**Barrido** en `hibrido_cluster.csv` (calentamiento más 5 repeticiones por punto, k correcto en las 24 corridas):

| Hilos por PC | Hilos en total | Media | CV | Speedup | Eficiencia |
| --- | --- | --- | --- | --- | --- |
| 1 | 3 | 14,086 s | 0,6 % | 2,95 | 0,982 |
| 2 | 6 | 7,143 s | 0,2 % | 5,81 | 0,969 |
| 4 | 12 | 3,697 s | 0,9 % | 11,23 | 0,936 |
| 24 | 72 | 1,044 s | 0,5 % | **39,75** | 0,552 |

Figura: `lab_hibrido.png`. Puntos medidos con marcador; el modelo, con línea punteada.

- Hasta 4 hilos por PC, la eficiencia se mantiene por encima de 0,93.
- Con 24 hilos baja a 0,55. Encaja con la arquitectura del i9-14900K: solo 8 de los 24 núcleos son P, y los E
  rinden bastante menos que el núcleo P donde se midió T1.

**Rango intermedio (8 y 16 hilos por PC): modelo ajustado, no medido.** El barrido se midió con 1, 2, 4 y 24 hilos por
PC. Para el rango intermedio se usa un modelo de Amdahl con núcleos heterogéneos, ajustado solo con esos puntos:

S(h) = 1 / (f + (1 − f) / (3 · c(h))),  con c(h) = min(h, 8) + r · max(0, h − 8)

- f = 0,00725: media de Karp–Flatt en 1, 2 y 4 hilos por PC, que corren en núcleos P.
- r = 0,655: rendimiento de un núcleo E frente a uno P, despejado del punto de 24 hilos.
- Supone que el sistema pone los primeros 8 hilos en núcleos P (`OMP_PROC_BIND` no estaba fijado).

| Hilos por PC | Hilos en total | Speedup | Eficiencia | Origen |
| --- | --- | --- | --- | --- |
| 8 | 24 | 20,6 | 0,86 | modelo |
| 16 | 48 | 31,0 | 0,65 | modelo |
| 15–16 (X8, MPI + OpenMP) | 47 | 28,99 | 0,62 | **medido** (contraste) |

**Contraste independiente:** X8 midió MPI + OpenMP en las mismas 3 PC con 15–16 hilos por PC (`x8.csv`), un punto
que no se usó para ajustar el modelo. Para esa configuración el modelo da 30,6 y lo medido es 29,0 (5 % menos). Parte
de la diferencia es esperable: X8 usa otro binario (`pp_mpi_omp_cuda`) con reparto dinámico por bloques y un hilo del
master coordina. Valores en `modelo_hibrido_laboratorio.csv`.

Según el modelo, la eficiencia baja poco hasta 8 hilos por PC (0,86) y cae desde ahí, cuando entran los núcleos E.
- **Es la mejor cifra de la sesión: 39,75× con N = 2·10⁷.** Supera a X8 con GPU (34,88×) porque usa 24 hilos por PC
  en lugar de 16. No es una comparación con el mismo presupuesto, así que en el informe no deben ponerse lado a lado
  como si lo fuera.

## 6. V2 en la T1000

`results/validacion/laboratorio_v2_t1000.txt`, en master.

- **Los cuatro casos de validación** (κ = ∞, κ = 2, α > 1 con κ = 0,7 y Tumbes):
  - en las tres grillas, `k_cpu = k_gpu` e histogramas idénticos;
  - el valor máximo difiere de la CPU como mucho en 4,1·10⁻¹².
- **Casos de borde:** todos `OK`, incluidos los de varios lanzamientos.
- **Errores provocados:** una configuración no válida se rechaza con un mensaje claro y el fallo de reserva se maneja
  bien.
- `[V2] estado=OK`.

CTest de CUDA terminó en 83,8 s, pero el archivo no guarda la línea «tests passed». La guía capturaba solo las últimas
3 líneas de CTest y esa línea queda antes. Es un descuido de la guía, no un fallo de las pruebas.

## 7. Qué falta o no se guardó

- **Puntos del híbrido con 8 y 16 hilos por PC.** En §5 se cubren con un modelo ajustado y el contraste con X8; si se
  vuelve a tener acceso al laboratorio, se miden y reemplazan al modelo.
- **Las pruebas E1.1 (E2 en 3 PC) y E1.3 (tres niveles con roles gpu/cpu)** se vieron en la terminal, pero no se
  guardaron. Los roles de tres niveles sí quedaron verificados de forma indirecta: X8 los valida en sus 24 puntos y
  rechaza la corrida si un trabajador GPU cae a CPU.
- **No hay log del ensayo de la demo** (`demo_*.log`, T51).
- **Fuera del laboratorio, como estaba previsto:** el T1 y X1–X3 oficiales (PC de Miguel) y la mitad heterogénea de
  T32 (laptops de Angela, Miguel y Ashley).
