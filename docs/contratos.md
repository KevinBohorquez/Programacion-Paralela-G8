# Contratos de CLI, configuración y CSV (T02)

**Responsable:** David · **Revisor:** Rhamses · **Versión del contrato:** 2 (S15: backend `mpi_omp_cuda` de EXT3, T54/T55)

Este documento fija las interfaces que comparten los backends. Describe lo que **ya implementan** `pp_serial`, `pp_openmp`, `pp_mpi_estatico` y `pp_mpi_dinamico` (código de Ashley en `src/core`, `src/io`, `src/stats` y de David en `src/backends/mpi`). Si algo cambia, se edita este archivo en el mismo PR y se sube la versión.

## 1. Índice global y clave

Una **configuración** `c` es una combinación de estación, régimen, capacidad `C`, umbral `U` y conjunto de parámetros. Cada configuración simula `N` temporadas.

| Concepto | Definición |
| --- | --- |
| Índice global | `i = c · N + j`, con `c = config_id` y `j ∈ [0, N)`. Una corrida de una sola configuración usa `config_id = 0` por defecto. |
| Reparto | Todo backend procesa rangos de `j`; el resultado no depende de quién procesa cada índice. |
| Clave | `derivar_clave(semilla, c) = splitmix64( splitmix64(semilla) ^ (c · 0xD6E8FEB86659FD93 + 0x2545F4914F6CDD1D) )`, 64 bits, partida en dos palabras de 32 bits para Philox4x32-10. |
| Contador Philox | `{ i bajo, i alto, día, sub }`; `sub = 0` decide la ocurrencia de lluvia y `sub ≥ 1` los intentos del muestreo gamma. Nada se siembra por proceso, hilo o bloque. |
| Aritmética de conteos | `uint64_t` (`MPI_UINT64_T` en MPI). El índice global debe caber en 64 bits (`validar` lo comprueba). |

Referencia: `include/simulacion.hpp` (`simular_escenario(params, clave, idx)` es una función pura).

## 2. Acumulador y reducción

Todo backend entrega por configuración un `pp::Acumulador` que se suma con `reduction(+)` o `MPI_SUM`:

| Campo | Tipo | Significado |
| --- | --- | --- |
| `k` | `uint64_t` | Escenarios con inundación (`Amax > U`). |
| `n` | `uint64_t` | Escenarios simulados. |
| `hist[512]` | `uint64_t[512]` | Histograma del máximo acumulado en clases de 1 mm: `min(floor(Amax), 511)`. |

**Invariantes** (V1, V3, V4): `n == N`; `Σ hist == n`; `k` e `hist` idénticos bit a bit entre `pp_serial`, `pp_openmp`, `pp_mpi_estatico` y `pp_mpi_dinamico` para cualquier número de hilos, procesos y `schedule`; dos corridas iguales dan lo mismo.

## 3. Configuración (YAML plano)

Pares `clave: valor` sin anidar; `#` inicia un comentario. Ejemplo en [`config/ejemplo.yaml`](../config/ejemplo.yaml). Las banderas de la CLI tienen prioridad.

| Clave | Tipo / unidad | Por defecto | Validación |
| --- | --- | --- | --- |
| `backend` | texto | el del ejecutable | Lo fija el ejecutable; el archivo no lo cambia. |
| `estacion` | texto | `sintetica` | Etiqueta que va al CSV. |
| `regimen` | texto | `normal` | `normal` o `el_nino` (etiqueta). |
| `config_id` | entero ≥ 0 | 0 | `config_id · n + n` no desborda `uint64`. |
| `semilla` | entero sin signo de 64 bits | 12345 | Se registra en cada CSV. |
| `n` | entero sin signo | 1 000 000 | `> 0`. |
| `dias` (`D`) | entero | 120 | `> 0`. |
| `p01`, `p11` | probabilidad | 0 | `[0, 1]`. Calibrados por T10. |
| `alfa`, `theta` | reales; `theta` en mm | 1 | `> 0`. Calibrados por T10. |
| `kappa` (`κ`) | real o `inf` | `inf` | `> 0`. Escala aleatoria por temporada (H5): cada escenario sortea M ~ Gamma(κ, 1/κ), de media 1, y multiplica todos sus montos por M. `inf` o ausente = desactivada (modelo sin H5, idéntico bit a bit). |
| `capacidad` (`C`) | real, mm/día | 0 | `≥ 0`. Rango de diseño 5–65, paso 5. |
| `umbral` (`U`) | real, mm | 0 | `≥ 0`. Referencias 30 / 50 / 80. |
| `hilos` | entero | 1 | `≥ 0`; 0 deja `OMP_NUM_THREADS`. Solo OpenMP e híbrido. |
| `schedule` | `static` \| `dynamic` \| `guided`, con `:chunk` opcional | vacío | Vacío respeta `OMP_SCHEDULE`. Solo OpenMP e híbrido. |
| `lote` (`B`) | entero | 62 500 | `> 0`. Solo `pp_mpi_dinamico`. |
| `bloques` | entero | 0 | `≥ 0`. Solo `pp_cuda`: bloques de la grilla; 0 = los que caben a la vez en la GPU (SM × bloques activos por SM). |
| `hilos_por_bloque` | entero | 256 | Múltiplo de 32 entre 32 y 1024. Solo `pp_cuda`. Además no puede superar el máximo del kernel en la GPU (640 en la RTX 4060, por los registros por hilo); si lo supera, `pp_cuda` termina con código 2. |
| `repeticion` | entero | 1 | `≥ 0`; 0 = calentamiento. |
| `salida` | ruta | vacía | Vacía = no escribe CSV. El directorio debe existir. |

## 4. Línea de comandos

Todos los ejecutables aceptan las mismas opciones (`--ayuda` las lista). Cada clave del YAML tiene su bandera (`--n`, `--semilla` o `--seed`, `--config-id`, `--capacidad`, `--umbral`, `--dias`, `--p01`, `--p11`, `--alfa`, `--theta`, `--kappa`, `--estacion`, `--regimen`, `--hilos`, `--schedule`, `--lote`, `--bloques`, `--hilos-por-bloque`, `--repeticion`, `--salida`) más:

```text
<ejecutable> [--config archivo.yaml] [opciones] [--calentamiento] [--verificar] [--silencioso]
```

- `--calentamiento`: marca la fila como calentamiento (repetición 0, indicador 1). Después van las repeticiones 1–5 con indicador 0.
- `--verificar` (solo MPI): el rango 0 recalcula la referencia secuencial y compara `k` e histograma bit a bit (V1); es para cargas pequeñas.
- `--silencioso`: no imprime el resumen.
- `--progreso`: escribe líneas de avance `[prog]` en `stderr` (formato en `docs/contrato-sala-control.md` §1); sin la opción la salida no cambia.
- Los ejecutables MPI se lanzan con `mpirun -np P`; el número de procesos lo fija `mpirun`.
- `pp_cuda` (EXT1, `-DPP_BUILD_CUDA=ON`, compilado en WSL con `scripts/cuda/compilar_wsl.sh`) usa el mismo núcleo que la CPU (`include/nucleo_hd.hpp`), con un hilo por escenario y lanzamientos de a lo sumo 2²⁰ escenarios para no superar el *watchdog* de Windows. Escribe `hilos = 1` y la grilla en `bloques` e `hilos_por_bloque`.
- `pp_mpi_omp_cuda` (EXT3, T54/T55; se compila con `-DPP_BUILD_MPI=ON`, con o sin CUDA) reparte con la cola E2 y cada trabajador procesa sus bloques en GPU (el primer trabajador de cada PC con GPU) o con OpenMP (`--hilos`, `--schedule`). Sin CUDA, o sin GPU visible (`CUDA_VISIBLE_DEVICES` vacío), todos los trabajadores usan la CPU. Detalle en §6.
- **Códigos de salida:** `0` correcto; `2` error de argumentos, configuración, E/S o MPI; `3` falló una verificación (suma ≠ N en `pp_openmp` y MPI, o V1 en MPI).

## 5. CSV de resultados

UTF-8, separador coma, `\n`, punto decimal, sin comillas. Una fila por corrida y configuración; el archivo se crea con la cabecera y las corridas siguientes se agregan. Cabecera exacta (`pp::encabezado_csv`):

```csv
backend,estacion,regimen,config_id,semilla,n,k,p_hat,wilson_inf,wilson_sup,dias,capacidad,umbral,p01,p11,alfa,theta,hilos,procesos,repeticion,calentamiento,schedule,afinidad,tiempo_s,commit,cpu,nucleos_fisicos,nucleos_logicos,hist512,hardware,nodos,distribucion,bloques,hilos_por_bloque,kappa
```

Las cinco últimas columnas (`hardware` … `hilos_por_bloque`) se agregaron para la entrega final (S15) **al final** de la cabecera: las columnas anteriores conservan su posición y los lectores por nombre (`csv.DictReader`) siguen funcionando. Un archivo con la cabecera anterior no se mezcla: `pp::escribir_csv` se niega a agregar filas a un CSV cuya cabecera no coincide.

La columna `kappa` (H5) se agregó después, también **al final**. Los lectores aceptan los CSV anteriores sin ella y les asignan `kappa = inf` (`pp::leer_primera_fila_csv` y `parametro()` de `scripts/run/_comun_cientifico.py`); para agregar filas nuevas a un CSV anterior hay que empezar un archivo nuevo.

| Columna | Tipo / unidad | Regla |
| --- | --- | --- |
| `backend` | texto | `serial`, `openmp`, `mpi_estatico`, `mpi_dinamico`, `hibrido`, `cuda`, `mpi_dinamico_gpu` (EXT2: E2 con el último rango en la GPU; escribe la grilla de la GPU en `bloques` e `hilos_por_bloque`) o `mpi_omp_cuda` (EXT3: E2 con GPU y OpenMP por trabajador; escribe la grilla solo si algún rango usó GPU). |
| `estacion`, `regimen`, `config_id`, `semilla` | texto, texto, entero, entero | Copia de la configuración. |
| `n`, `k` | `uint64` | `n` es lo **simulado** (debe ser igual a lo pedido, V3) y `k` las inundaciones. |
| `p_hat`, `wilson_inf`, `wilson_sup` | reales | `k / n` e intervalo de Wilson al 95 %. |
| `dias`, `capacidad`, `umbral`, `p01`, `p11`, `alfa`, `theta` | según §3 | Parámetros usados. |
| `hilos` | entero | Hilos efectivos por proceso (1 si no hay OpenMP). En `mpi_omp_cuda`, hilos de cada trabajador de CPU (1 si todos usaron GPU). |
| `procesos` | entero | Procesos MPI (1 si no hay MPI). |
| `repeticion`, `calentamiento` | entero | 0 y 1 para calentamiento; 1–5 y 0 para las medidas. |
| `schedule` | texto | `schedule` efectivo (por ejemplo `dynamic:1`); vacío si no aplica. |
| `afinidad` | texto | `OMP_PROC_BIND=…;OMP_PLACES=…` (`no_definida` si faltan). |
| `tiempo_s` | real, segundos | Tiempo de pared del cómputo y la reducción; no incluye leer la configuración. |
| `commit`, `cpu` | texto | Hash corto de Git y modelo de CPU del nodo del rango 0. |
| `nucleos_fisicos`, `nucleos_logicos` | entero | Del nodo del rango 0. |
| `hist512` | 512 enteros separados por `;` | `hist[0] … hist[511]`; su suma es `n`. |
| `hardware` | texto | `host=<nombre>;ram_gb=<GiB>` del nodo del rango 0 (`gethostname`, `MemTotal` de `/proc/meminfo`). En `pp_cuda` se agrega `;gpu=<nombre>;cc=<x.y>;sm=<n>;cuda_rt=<x.y>;driver=<x.y>`. |
| `nodos` | entero | Nodos distintos según `MPI_Get_processor_name`; 1 sin MPI. |
| `distribucion` | texto | Procesos por nodo, `host:p;host:p` en orden del primer rango de cada nodo (p. ej. `pc1:8;pc2:8`); `host:1` sin MPI. |
| `bloques`, `hilos_por_bloque` | entero o vacío | Grilla CUDA (bloques e hilos por bloque); **vacías** en los backends de CPU. |
| `kappa` | real o `inf` | Escala por temporada H5 usada (§3); `inf` = desactivada. |

El generador de gráficos de T18 usa su propio CSV de medición ([`protocolo-graficos-openmp.md`](protocolo-graficos-openmp.md)); falta unificarlo con este.

## 6. Log de verificación (MPI)

Los ejecutables MPI imprimen desde el rango 0 líneas con prefijo `[verif]`, para que los scripts y el CI las filtren:

```text
[verif] backend=mpi_estatico procesos=4 n_solicitado=10007 nivel_hilos_mpi=1 nucleo=pp_core
[verif] rango=0 inicio=0 fin=2502 n_local=2502 nodo=pc1 t_computo=0.007512 t_esquema=0.007530 msg_env=0 msg_rec=0 bytes_env=0 bytes_rec=0
[verif] rango=1 inicio=2502 fin=5005 n_local=2503 nodo=pc2 t_computo=0.009104 t_esquema=0.009121 msg_env=0 msg_rec=0 bytes_env=0 bytes_rec=0
...
[verif] comunicacion msg_esquema=0 bytes_esquema=0 reduccion=MPI_Reduce bytes_reduccion_por_rango=4112
[verif] suma_n=10007 suma_n_rangos=10007 suma_hist=10007 k=… estado=OK
[verif] v1_referencia=OK k_ref=…
```

En `mpi_dinamico` cada rango informa `bloques=` en lugar de `inicio`/`fin`, y el rango 0 comprueba que los bloques asignados cubran `[0, N)` sin solape ni huecos. Cualquier `estado` distinto de `OK` termina con código 3.

Campos de cada rango después de `n_local` (T32, para comparar E1 y E2 en nodos heterogéneos):

| Campo | Significado |
| --- | --- |
| `nodo` | `MPI_Get_processor_name` del rango: el nodo observado, no el deducido del hostfile. |
| `t_computo` | Segundos (`MPI_Wtime`) simulando escenarios. En E2 suma solo los bloques WORK, sin las esperas; el maestro tiene 0. |
| `t_esquema` | Segundos desde la barrera que abre la medición hasta que el rango termina su parte, antes de `MPI_Reduce`. `t_esquema − t_computo` es la espera y la comunicación del rango. |
| `msg_env`, `msg_rec` | Mensajes punto a punto del esquema que el rango envió y recibió. E1 y el híbrido: 0. E2: cada trabajador envía un REQ por bloque y uno más, y recibe un WORK por bloque y un STOP; el maestro recibe todos los REQ y responde a cada uno. |
| `bytes_env`, `bytes_rec` | Bytes de esos mensajes (REQ: 8; WORK y STOP: 16). |

La línea `[verif] comunicacion` suma los mensajes y bytes del esquema (contados por quien envía) e indica la reducción final, igual en todos los esquemas: un `MPI_Reduce` de `2 + 512` enteros de 8 bytes por rango. Los ejecutables que reutilizan E2 (`pp_mpi_dinamico_gpu`, `pp_mpi_omp_cuda`) publican los mismos campos; las comprobaciones finales propias de `pp_mpi_omp_cuda` no se cuentan como mensajes del esquema. `ejecutar_barridos.py` guarda la media de las repeticiones medidas en las columnas `nodo_rangos`, `t_computo_rangos`, `t_esquema_rangos`, `msg_env_rangos`, `msg_rec_rangos`, `bytes_env_rangos`, `bytes_rec_rangos`, `desbalance_tiempo` y `mensajes_esquema`.

### Híbrido MPI + OpenMP (`pp_hibrido`)

Reparte `[0, N)` entre los procesos como `pp_mpi_estatico` y, dentro de cada proceso, llama a `ejecutar_openmp` con `--hilos` hilos y `--schedule`. Solo el hilo principal llama a MPI: se inicializa con `MPI_Init_thread(MPI_THREAD_FUNNELED)`, el nivel concedido se registra en `nivel_hilos_mpi=` y, si es menor que FUNNELED, termina con código 2. El presupuesto de núcleos es `procesos × hilos`.

```text
[verif] backend=hibrido procesos=2 n_solicitado=10007 nivel_hilos_mpi=MPI_THREAD_FUNNELED nucleo=pp_core
[verif] hibrido procesos=2 hilos_por_proceso=4 nucleos_totales=8 schedule=dynamic:7 OMP_PROC_BIND=close OMP_PLACES=cores
[verif] rango=0 inicio=0 fin=5004 hilos=4 n_local=5004
```

En el CSV, `procesos` es P y `hilos` son los hilos efectivos por proceso. Un `procesos × hilos` mayor que los núcleos físicos del equipo está sobresuscrito y se analiza aparte.

**Afinidad.** Con su anclaje por defecto, Open MPI fija cada proceso a un núcleo y todos sus hilos compartirían ese núcleo. Hay dos combinaciones válidas:

| Lanzamiento | `OMP_PROC_BIND` | Por qué |
| --- | --- | --- |
| `mpirun --bind-to none` (el que usan `medir_hibrido.py` y `ejecutar_barridos.py` para el híbrido) | `false` (valor por defecto de `medir_hibrido.py --bind`; en `ejecutar_barridos.py` el valor por defecto de `--omp-bind` es `close`, así que para el híbrido pase `--omp-bind false`) | Sin anclaje MPI, cada proceso ve **todos** los núcleos y la misma lista de lugares. Con `close`, el hilo 0 de **cada** proceso iría al primer lugar y los hilos de procesos distintos se apilarían en los mismos núcleos; `spread` tiene el mismo problema, porque todos los procesos reparten sus hilos sobre lugares idénticos. Con `false` el planificador del sistema operativo reparte los `procesos × hilos` hilos. |
| `mpirun --map-by ppr:<procesos>:node:PE=<hilos>` | `close` u otro, con `OMP_PLACES=cores` | Open MPI reserva `hilos` núcleos distintos a cada proceso; la lista de lugares de cada proceso se limita a sus núcleos y `close` ya no solapa procesos. |

`OMP_PROC_BIND=close` con `--bind-to none` solo es aceptable cuando se verifica equivalencia y no se mide tiempo (por ejemplo, las pruebas CTest `pp_hibrido_<p>x<h>`). Los valores efectivos quedan en la columna `afinidad` y en el log `[verif]`; el ejemplo de arriba muestra el formato, no la afinidad recomendada.

### Tres niveles MPI + OpenMP + CUDA (`pp_mpi_omp_cuda`, EXT3)

El maestro (rango 0) y los mensajes REQ/WORK/STOP son los de `mpi_dinamico`; cambia cómo procesa cada trabajador su bloque WORK. Los rangos de cada PC se agrupan con `MPI_Comm_split_type(MPI_COMM_TYPE_SHARED)` y, dentro de cada PC, el trabajador en la posición `w` (sin contar al maestro) usa la GPU `w` si `w` < número de GPU visibles; los demás, y todos los de una PC sin GPU, usan `ejecutar_openmp` con `--hilos` y `--schedule`. Si una GPU no se puede usar (por ejemplo, un binario sin su arquitectura), ese rango vuelve a la CPU y lo informa. Exige `MPI_THREAD_FUNNELED` como el híbrido. La asignación, el contexto CUDA y la reserva de la grilla ocurren antes de la barrera que abre la medición, fuera de `tiempo_s`.

Además de las líneas `[verif]` de E2 (con `hilos=` por rango y una línea `tres_niveles`), el rango 0 imprime líneas `[ext3]`:

```text
[ext3] rango=0 nodo=pc1 local=0 rol=maestro
[ext3] rango=1 nodo=pc1 local=1 rol=gpu dispositivo=0 gpu=NVIDIA GeForce RTX 4060;cc=8.9;sm=24;cuda_rt=13.3;driver=13.5
[ext3] rango=2 nodo=pc1 local=2 rol=cpu motivo=la GPU de esta PC la usa un trabajador anterior
[ext3] procesos=3 nodos=1 trabajadores_gpu=1 trabajadores_cpu=1 cuda_compilado=1
[ext3] trabajadores=2 stop_recibidos=2 bloques_maestro=32 bloques_trabajadores=32 stop_por_trabajador=OK
[verif] backend=mpi_omp_cuda procesos=3 n_solicitado=2000000 nivel_hilos_mpi=MPI_THREAD_FUNNELED nucleo=pp_core
[verif] tres_niveles procesos=3 trabajadores_gpu=1 hilos_por_trabajador_cpu=4 schedule=static OMP_PROC_BIND=no_definida OMP_PLACES=no_definida
[verif] rango=1 bloques=21 hilos=1 n_local=1312500
```

`stop_por_trabajador=OK` exige que cada trabajador haya salido de la cola con su STOP y que los bloques procesados sumen los asignados por el maestro; si no, el rango 0 marca la ejecución como incoherente (`estado=FALLO`, código 3). Con GPU, la igualdad bit a bit de V1 es empírica, como en EXT2; el criterio formal de la GPU es V2 (diferencia relativa del conteo ≤ 10⁻⁶).
