# Avance de Angela — T34, T56 y T61

Fecha: 26/11/2026. Rama: `angela`, actualizada por fast-forward con `origin/master`
(`a2a8b84`). Este avance prepara y prueba herramientas; no declara terminadas las
campañas. El reparto y los estados administrativos del corte del 20/11 siguen en
[el plan de S15](plan-desarrollo-semana-15.md#angela-r2--datos-riesgo-y-campañas-x3-x6-y-x8)
y en `cronograma/cronograma-interno.xlsx`.

## T34 — Evidencia e integridad

`scripts/run/auditar_campana.py` comprueba `n`, `k`, las 512 clases del histograma,
la suma del histograma y el conteo de puntos exitosos de los manifiestos. Añade
SHA-256 del CSV y sus logs a los cuatro manifiestos X6/bootstrap y genera
`results/cientifico/t34_integridad.json`, con hashes de CSV, logs, tablas y
manifiestos de la carpeta científica. Los finales de línea de esos archivos se
fijan a LF en `.gitattributes` para que el sello sea reproducible en Windows y Linux.

| Modelo | X6 | Bootstrap | Total contabilizado | Diferencia frente a 13.000 millones |
| --- | ---: | ---: | ---: | ---: |
| Sin H5 | 170 × 10⁷ = 1.700 millones | 8.000 × 10⁶ = 8.000 millones | 9.700 millones | 3.300 millones |
| Con H5 | 170 × 10⁷ = 1.700 millones | 8.000 × 10⁶ = 8.000 millones | 9.700 millones | 3.300 millones |

Las campañas de ambos modelos **no se suman para alcanzar la meta**. En cada
bootstrap hay 72 filas que repiten una configuración de parámetros: el inventario
las distingue del número de configuraciones distintas. El total es trabajo
contabilizado, no una afirmación de independencia estadística.

Desde la raíz, en la imagen `pp-g8`:

```bash
python3 scripts/run/auditar_campana.py --actualizar-manifiestos
python3 scripts/run/auditar_campana.py --verificar
```

Pendiente para cerrar T34: completar el total mediante un plan de corridas
aprobado por el equipo o justificar y ajustar formalmente la meta; copiar la
carpeta científica a dos PC y registrar las ubicaciones. No se añadieron escenarios
ni se alteraron probabilidades, tiempos o semillas. El estado de validación del
modelo debe interpretarse con `docs/validacion-v6.md`, incluida su limitación
dentro de muestra para H5.

Para comprobar copias ya realizadas, cada ruta debe ser la raíz que contiene
`results/cientifico/`, no la carpeta científica directamente:

```bash
python3 scripts/run/auditar_campana.py \
  --respaldo 'PC_A=/mnt/respaldo-a/proyecto' \
  --respaldo 'PC_B=/mnt/respaldo-b/proyecto'
```

El programa **lee** las copias y compara hashes; no copia archivos. El nombre
del equipo es una declaración del operador y no una detección remota de su
identidad. Dos carpetas de una sola PC no satisfacen el criterio de dos equipos.
Una copia incompleta queda con `integridad_verificada=false`. Aquí no se dispone
de esas dos PC: `dos_respaldos_verificados` permanece en `false`.

## T56 — Medidor X8

> **Corrección del 03/12 (Lita), tras integrar T54/T55 en `dev`.** El medidor de este avance se probó con
> dobles de prueba; contra el ejecutable real tenía tres problemas: buscaba `pp_mpi_omp_cuda` en
> `src/backends/cuda/` (está en `src/backends/tres_niveles/`); con `--map-by slot` y el hostfile, los
> `--procesos` llenaban primero la PC que lanza, así que con slots = núcleos el clúster quedaba en una sola PC;
> y las tres variantes usaban el mismo número de procesos y hilos, es decir, presupuestos de núcleos
> distintos. Lo que sigue describe el medidor corregido.

```bash
python3 scripts/bench/medir_cpu_gpu.py --experimento x8 --hostfile ~/hosts   --build-cpu-dir build/lab --build-dir build/lab-gpu --t1-csv <T1 de la PC que lanza>   --cargas 1e7,2e7,5e7,1e8 --dry-run
```

**Reparto a igual hardware.** Antes de planear, el medidor sondea cada PC del hostfile con `mpirun`
(un rango por PC) y lee sus núcleos físicos y sus GPU NVIDIA; los `slots` del hostfile no se usan. Con eso,
cada variante ocupa exactamente los núcleos físicos de cada PC:

| Variante | Ejecutable | Por PC (el maestro E2 ocupa un núcleo de la primera) |
| --- | --- | --- |
| `mpi` | `pp_mpi_dinamico` | un proceso de un hilo por núcleo |
| `mpi_openmp` | `pp_mpi_omp_cuda` con `CUDA_VISIBLE_DEVICES` vacía | un trabajador con todos los núcleos en hilos |
| `mpi_openmp_gpu` | `pp_mpi_omp_cuda` (build con CUDA) | un trabajador por GPU y otro OpenMP con los núcleos restantes |

Cada variante se mide en el clúster (todas las PC) y en una sola PC (la que lanza): seis puntos por N, con
calentamiento y cinco repeticiones. Se lanza en modo MPMD, un contexto `-np k --host pc:k` por PC, porque
cada PC puede llevar otro `--hilos`. La columna `reparto` del CSV lo resume, p. ej. `master:M+G+C4;nodo1:G+C5`
(M maestro, G trabajador GPU, C*n* trabajador CPU con *n* hilos), junto con `nucleos` y `nucleos_ocupados`.

**Qué se verifica en cada corrida** (si algo falla, el punto se rechaza y `x8.json` queda en `estado=error`):

- `k`, `n` e `hist512` iguales a la referencia serial del mismo N (una por N, en la PC que lanza).
- `[verif]`: todos los rangos, maestro sin escenarios, bloques de los trabajadores = `ceil(N/lote)`, `estado=OK`.
- Cada contexto en una PC distinta y todos sus rangos en la misma (hostname observado por `_lanzador_x8.py`).
- Rol de cada rango según `[ext3]` de `pp_mpi_omp_cuda` (y `[gpu]` en stderr): un trabajador previsto como GPU
  que vuelve a la CPU invalida el punto; ninguna GPU en las variantes CPU.
- Hilos efectivos de cada trabajador CPU iguales a los pedidos; mismo SHA-256 de binario y YAML en todas las PC.

La campaña oficial exige cinco repeticiones, `--host-en-reposo`, N de 10⁷ a 10⁸, los dos ámbitos y un T1 de la
PC que lanza con el mismo commit, semilla y configuración (`medir_secuencial.py`); el speedup se calcula solo
en el N de ese T1. `--prueba` quita esas exigencias para comprobar el montaje (el CSV queda con `oficial=0`),
y `--ambitos local` mide solo la PC que lanza. Salidas: `results/bench/x8.csv`, `x8_rangos.csv`, `x8.log`,
`x8.json` y `results/figures/x8_fraccion_bloques.svg/.png` (por rango y por PC). No sobrescribe salidas.

Prueba funcional del 03/12 (no es medición): `--ambitos local --prueba --repeticiones 1 --cargas 1e6,2e6` en un
i5-12400F (6 núcleos) con RTX 4060, WSL Ubuntu-24.04: repartos `M+C1×5`, `M+C5` y `M+G+C4`, equivalencia con
el serial en todas las corridas y figura generada. El ámbito `cluster` se comprueba en el laboratorio.

## T61 — X3 listo para ejecutar

El plan oficial completo puede revisarse sin medir:

```bash
python3 scripts/bench/ejecutar_barridos.py --experimento x3 \
  --backend serial,openmp,mpi_estatico,mpi_dinamico,hibrido \
  --build-dir build/docker --recursos 8 --cargas 1e6,1e7,1e8,1e9 \
  --reps 5 --nucleos 24 --dry-run
```

`--nucleos 24` describe la PC de referencia; no convierte otra PC en equivalente.
Antes de medir, Ashley debe completar T59 y Miguel coordinar el turno de esa PC.
Compilar el commit vigente en Release con MPI, registrar `PP_COMMIT` y
`GIT_COMMIT`, comprobar el host en reposo y ejecutar los pasos en secuencia,
según `AGENTS.md`. Quitar `--dry-run` solo en ese entorno.

Se añadió la excepción permitida por T61 para una corrida serial de 10⁹ que no
quepa en el turno. No se activa por defecto:

```bash
python3 scripts/bench/ejecutar_barridos.py --experimento x3 \
  --backend serial,openmp,mpi_estatico,mpi_dinamico,hibrido \
  --build-dir build/docker --recursos 8 --cargas 1e6,1e7,1e8,1e9 \
  --reps 5 --nucleos 24 --excluir-serial-desde 1e9 \
  --motivo-exclusion 'La corrida serial de 1e9 no cabe en el turno disponible' \
  --dry-run
```

La exclusión omite tanto el punto serial como su referencia oculta. Para ese N,
`backend_referencia` identifica el primer backend paralelo y `nota` conserva el
motivo y aclara que la equivalencia **no es una validación contra serial**.
Para los N restantes sigue comparándose con serial. El motivo también debe
incluirse en el informe. El log conserva los comandos y la salida completa de
los simuladores, además del resumen. No se generaron `x3.csv` ni `x3.log` de
medición: los planes revisados se guardan como evidencia de `dry-run`.

## Validación y límites de este equipo

La revisión se realiza en Windows, sin Docker ni distribución WSL instalada.
El equipo local es un Intel Core i5-12450HX, con 8 núcleos físicos, 12 CPU
lógicas y aproximadamente 16 GB de RAM; no es la PC de referencia de las campañas.
Se usó Python 3.12 en un entorno aislado dentro de `_build/` exclusivamente para
auditoría y pruebas de herramientas; sus paquetes y binarios no se versionan.
El log `results/evidencia/angela_validacion_20261126.log` registra las pruebas,
el validador del cronograma, la comprobación de integridad y los límites del
entorno. Esta QA no sustituye CTest ni las pruebas de integración en Docker.

Pruebas nuevas: corrupción o ausencia de archivos, respaldos, conteos por
modelo, parámetros repetidos, exclusión serial sin corrida oculta, planes X8,
hostnames observados, reparto de bloques sin duplicar al maestro, GPU ausente,
hashes distintos entre PC, figuras y flujo de campaña completa/fracasada.
Los datos sintéticos de esas pruebas se crean en carpetas temporales, nunca
en los CSV de evidencia científica.
