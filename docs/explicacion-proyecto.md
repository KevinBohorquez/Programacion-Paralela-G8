# El proyecto explicado de principio a fin

Guía para entender qué hace el proyecto PP-G8, cómo encajan sus piezas y qué significa cada experimento. No hace
falta haber leído el código. Los detalles formales están en los documentos enlazados.

**En una frase:** el proyecto simula millones de temporadas de lluvia para estimar la probabilidad de que una ciudad
se inunde (la parte **científica**) y mide cuánto más rápido se obtiene esa estimación repartiendo el trabajo entre
núcleos, computadoras y GPU (la parte de **programación paralela**, que es lo que evalúa el curso).

---

## 1. La pregunta

> ¿Qué tan probable es que el agua acumulada en una ciudad supere un nivel peligroso durante una temporada de
> lluvias, según cuánta agua puede evacuar su sistema de drenaje?

- **Zonas:** 5 estaciones del SENAMHI de la costa norte y Lima: Piura Miraflores, Piura Bernal, Tumbes El Tigre,
  Tumbes Puerto Pizarro y Lima Chosica. Los criterios de selección están en
  [criterio-seleccion-estaciones.md](criterio-seleccion-estaciones.md).
- **Regímenes:** año **normal** y año **El Niño**. Cada estación tiene dos configuraciones, una por régimen, en
  `config/<estacion>_<regimen>.yaml`.
- **Temporada:** 120 días de lluvia.
- **Resultado:** una probabilidad, con su intervalo de confianza, para cada estación, régimen y capacidad de drenaje.

## 2. El modelo: cómo se simula una temporada

Cada temporada se simula día por día con cuatro piezas.

### 2.1 ¿Llueve hoy? → cadena de Markov

La lluvia tiene «memoria»: si ayer llovió, es más probable que hoy también llueva. Se modela con dos probabilidades:

| Parámetro | Significado |
| --- | --- |
| `p01` | Probabilidad de que llueva hoy si **ayer no** llovió (pasar de seco a lluvioso). |
| `p11` | Probabilidad de que llueva hoy si **ayer sí** llovió (que siga lloviendo). |

### 2.2 ¿Cuánto llueve? → distribución gamma

Si el día es lluvioso, la cantidad en mm se sortea de una **distribución gamma**, que solo da valores positivos:
muchos días con poca lluvia y pocos días con mucha.

| Parámetro | Significado |
| --- | --- |
| `alfa` (α) | **Forma.** Con α < 1, casi todos los días lluviosos son de poca lluvia y algunos pocos son muy fuertes. |
| `theta` (θ) | **Escala**, en mm. Cuanto mayor es θ, más grandes son las lluvias. La lluvia media de un día lluvioso es α·θ. |

### 2.3 ¿Fue una temporada especialmente lluviosa? → escala por temporada H5 (`kappa`, κ)

En la realidad hay temporadas mucho más lluviosas que otras en una misma estación. Sin esta pieza, el modelo
**subestimaba los extremos**: la validación V6 fallaba en la desviación estándar y en el percentil 99.

La hipótesis **H5** lo corrige así: al empezar cada temporada se sortea un factor **M** de media 1 (con distribución
Gamma(κ, 1/κ)) y todas las lluvias de esa temporada se multiplican por M.

- κ **pequeño**: las temporadas difieren mucho entre sí.
- κ **grande**: casi todas las temporadas se parecen.
- κ = `inf`: la pieza está apagada.

Con H5 calibrada, V6 frente a lo observado pasa en los 16 grupos de validación. El detalle está en
[validacion-v6.md](validacion-v6.md).

### 2.4 ¿Cuánta agua se acumula? → balance hídrico

Cada día la ciudad recibe la lluvia y evacua hasta **C** mm por su drenaje:

```
A(hoy) = máx(0, A(ayer) + lluvia(hoy) − C)
```

- `A` es el agua acumulada en mm; empieza en 0 y nunca baja de 0.
- `capacidad` (**C**) es la capacidad de drenaje en mm/día. Es **la variable de diseño**: se prueban valores de
  2 a 65.
- En el código está en `include/nucleo_hd.hpp` (`actualizar_acumulado`).

Esta recurrencia se conoce como **balance de Lindley**.

### 2.5 ¿Hubo inundación?

Al final de la temporada se mira el **máximo** de A en los 120 días (**Amax**). Si `Amax > U`, la temporada cuenta
como inundación. **U** (`umbral`) es el nivel peligroso en mm; el valor oficial es 50, y en la sensibilidad (X7) se
prueban 30, 50 y 80.

### 2.6 Ejemplo con parámetros reales

Piura Miraflores, calibrada con datos del SENAMHI:

| Parámetro | Normal | El Niño | Lectura |
| --- | --- | --- | --- |
| `p01` | 0,052 | 0,106 | En El Niño empieza a llover el doble de veces. |
| `p11` | 0,299 | 0,507 | En El Niño, si llueve, es mucho más probable que siga lloviendo. |
| `alfa` | 0,747 | 0,636 | |
| `theta` | 5,5 mm | 18,7 mm | En El Niño las lluvias son mucho más intensas. |
| `kappa` | 1,00 | 4,87 | En año normal las temporadas varían mucho entre sí. |

## 3. Monte Carlo: de una temporada a una probabilidad

Una sola temporada simulada no dice nada: puede tocar un año seco o uno extremo. Por eso se simulan **N temporadas**
(millones) y se cuentan las que terminaron en inundación (**k**):

- **Probabilidad estimada:** p̂ = k / N.
- **Intervalo de confianza de Wilson al 95 %:** el rango en el que con mucha seguridad está la probabilidad real.
  Cuanto mayor es N, más estrecho es el intervalo. Por eso hacen falta millones de escenarios cuando la probabilidad
  es pequeña.
- **`hist512`:** además de k, cada corrida guarda un histograma de 512 clases con la distribución de Amax. Sirve para
  calcular la probabilidad con otros umbrales sin volver a simular, y para comparar resultados entre versiones del
  programa.

Ejemplo de la sesión del laboratorio, con la configuración sintética: N = 20 000 000 temporadas y k = 2 122 915
inundaciones, así que p̂ ≈ 10,6 %.

### 3.1 Números aleatorios reproducibles (Philox)

Cada temporada tiene un **número de escenario global** (`c·N + j`) y sus números aleatorios salen de un generador
llamado **Philox**, que depende solo de ese número y de la semilla oficial (20261015). Así:

- la temporada número 1 234 567 da siempre la misma lluvia, la calcule quien la calcule;
- **el resultado es idéntico hasta el último bit** con 1 núcleo, con 72 hilos, con MPI o en la GPU.

Esto es la base de la validación **V1**, y es lo que significan `equivalente=1` y «k idéntico» en todas las
mediciones. El contrato completo está en [contratos.md](contratos.md).

## 4. De dónde salen los parámetros: calibración

1. **Auditoría de datos** (T06–T08): series diarias de las estaciones del SENAMHI en `data/raw/`. Se revisan los años
   con datos faltantes ([auditoria-datos.md](auditoria-datos.md)).
2. **Clasificación de regímenes:** cada año se marca como normal o El Niño.
3. **Calibración** (T10, `scripts/run/calibrar.py`): se estiman `p01`, `p11`, `alfa`, `theta` y `kappa` por estación y
   régimen.
4. **Bootstrap:** se recalibra muchas veces remuestreando los años. Así se obtiene una **banda epistémica**, que mide
   cuánto cambia el riesgo si los parámetros fueran algo distintos por haber pocos datos.

La configuración `config/sintetico.yaml` tiene parámetros **inventados**. Se usa para las mediciones de rendimiento,
porque ahí importa la velocidad, no el riesgo real.

## 5. La parte paralela: las versiones del simulador

Las N temporadas son **independientes entre sí**: ninguna necesita el resultado de otra. Eso hace que el problema sea
ideal para paralelizar (se dice que es *embarrassingly parallel*). Al final solo hay que **sumar** los conteos de
todos. El proyecto implementa varias formas de repartirlas, todas sobre el mismo núcleo de simulación (`src/core/`):

| Versión | Ejecutable | Cómo reparte | Dónde corre |
| --- | --- | --- | --- |
| **Secuencial** | `pp_serial` | No reparte: un núcleo hace todo. Su tiempo es **T1**, la referencia de todos los speedup. | 1 núcleo |
| **OpenMP** | `pp_openmp` | Hilos que comparten la memoria de una PC; cada hilo toma temporadas y al final se suman los conteos. | 1 PC |
| **MPI E1 · estático** | `pp_mpi_estatico` | Divide N en partes iguales, una por proceso, desde el inicio. Al final, una suma colectiva (`MPI_Reduce`). | Varias PC |
| **MPI E2 · dinámico** | `pp_mpi_dinamico` | Esquema **maestro–trabajador**: el proceso 0 no simula; reparte **bloques** (lotes de temporadas) a pedido. Cada trabajador pide (REQ), recibe un bloque (WORK) y, cuando ya no hay más, recibe STOP. | Varias PC |
| **Híbrido** | `pp_hibrido` | Un proceso MPI por PC y, dentro de cada uno, hilos OpenMP (`MPI_THREAD_FUNNELED`: solo el hilo principal se comunica). | Varias PC |
| **CUDA** | `pp_cuda`, `pp_v2_cuda` | Miles de hilos en la GPU; cada uno simula temporadas, con una reducción en la GPU para sumar. | GPU |
| **Tres niveles** | `pp_mpi_omp_cuda` | E2 entre PC; cada trabajador usa su GPU (CUDA) o los núcleos de su CPU (OpenMP). | Varias PC con GPU |

**¿Por qué dos esquemas MPI?**
- **E1** es simple y casi no se comunica, pero si una PC es más lenta, todas la esperan al final.
- **E2** se adapta: la PC rápida pide más bloques. A cambio, un proceso (el maestro) no simula y hay más mensajes.
- La tarea **T32** compara ambos en PC iguales (laboratorio) y en PC distintas (laptops de Angela, Miguel y Ashley).

## 6. Validaciones: cómo sabemos que el programa está bien

| Validación | Qué comprueba |
| --- | --- |
| **V1** · equivalencia | Todas las versiones paralelas dan el **mismo k y el mismo `hist512`** que el secuencial. |
| **V2** · equivalencia GPU | La GPU da el mismo conteo que la CPU (tolerancia 10⁻⁶; en la práctica es idéntico). |
| **V3** · conservación | La suma de las temporadas que procesó cada proceso es exactamente N: ninguna se pierde ni se repite. |
| **V4** · reproducibilidad | Dos corridas iguales dan el mismo resultado. |
| **V5** · sin carreras | La herramienta Archer no detecta condiciones de carrera en OpenMP. |
| **V6** · generador | La lluvia simulada se parece a la observada (media, desviación, percentiles y prueba KS). Con H5 pasa en 16/16 grupos. |
| **V7** · analítica | En casos simples, el simulador coincide con la probabilidad calculable a mano. |
| **V8** · memoria GPU | `compute-sanitizer` no detecta errores de memoria ni carreras en CUDA. |

## 7. Experimentos: qué se mide y para qué

### 7.1 Rendimiento (la parte del curso)

| Experimento | Pregunta | Dónde |
| --- | --- | --- |
| **T1** | ¿Cuánto tarda el secuencial con N = 2·10⁷? Es la base de todos los speedup. | PC de referencia (Miguel); otro T1 en el laboratorio solo para sus propias comparaciones |
| **X1** · escalado fuerte | Con **el mismo N**, ¿cuánto más rápido va con 2, 4, 8 y 16 núcleos? | PC de referencia |
| **X2** · escalado débil | Si N crece **junto con** los núcleos, ¿el tiempo se mantiene? | PC de referencia |
| **X3** · carga | ¿Cómo crece el tiempo al aumentar N? Se ajusta una recta t = a + b·N: `a` es el costo fijo (arranque, comunicación) y `b` el costo por temporada. | PC de referencia |
| **X5** · GPU | ¿Cómo escala el kernel CUDA según los bloques e hilos de la GPU? | RTX 4060 |
| **X8** · CPU frente a GPU | Con el mismo hardware, ¿cuánto aporta la GPU frente a solo CPU, en 1 PC y en 3 PC? | Laboratorio |
| **T32** · E1 frente a E2 | ¿Cuál reparte mejor con PC iguales y con PC distintas? | Laboratorio (iguales) y laptops de Angela, Miguel y Ashley (distintas) |
| **T25** · híbrido en clúster | ¿Funciona MPI + OpenMP en PC reales conectadas por red? | Laboratorio |

**Regla importante:** todos los tiempos de una misma comparación deben medirse en la **misma máquina** y con la
máquina en reposo. Por eso los resultados del laboratorio llevan su propio T1 y no se mezclan con los de la PC de
referencia.

### 7.2 Ciencia (el resultado del simulador)

| Experimento | Pregunta | Salida |
| --- | --- | --- |
| **X6** · riesgo | ¿Cuál es la probabilidad de inundación para cada capacidad de drenaje C, por estación y régimen? | Curva riesgo–capacidad con su IC y su banda bootstrap |
| **Bootstrap** | ¿Cuánto cambia el riesgo por la incertidumbre de los parámetros? | Banda epistémica |
| **X7** · sensibilidad | ¿Cuánto cambia el riesgo si el umbral es 30, 50 u 80 mm? | Tablas y figuras de sensibilidad |
| **Comparación ENSO** | ¿Cuántas veces más riesgo hay en El Niño que en año normal? | Riesgo relativo por estación y capacidad |

Los resultados están en `results/cientifico/` (con H5 en `tablas_h5/`) y las figuras en `results/figures/`. La
explicación de cada archivo está en `results/cientifico/README.md`.

## 8. Las métricas de rendimiento

Sirven para **comparar versiones del programa**; no forman parte del modelo de lluvia. Las calcula
`scripts/bench/analizar-rendimiento.py`.

| Métrica | Fórmula | Cómo se lee |
| --- | --- | --- |
| **Speedup** | S = T1 / Tp | Cuántas veces más rápido que el secuencial. Ideal: S = p. |
| **Eficiencia** | E = S / p | Qué fracción de cada núcleo se aprovecha. 1 es perfecto, 0,5 es la mitad. |
| **Throughput** | N / t | Temporadas por segundo. |
| **µs por escenario** | t / N | Costo de una temporada. |
| **Karp–Flatt** | e = (1/S − 1/p) / (1 − 1/p) | Fracción serial **medida**. Si e se mantiene constante al crecer p, lo que limita es una parte secuencial del código; si e crece, lo que limita es la sobrecarga (comunicación, desbalance o hardware). |
| **Amdahl** | S = 1 / (f + (1 − f)/p) | Speedup máximo teórico si una fracción f del trabajo es serial. |
| **Escalado débil** | T1(N) / Tp(p·N) | 1 = el tiempo no crece aunque el problema crezca con los núcleos. |
| **Desbalance** | máx / media del trabajo (o del tiempo) por proceso | 1 = todos trabajan lo mismo. |
| **CV** | desviación / media de las 5 repeticiones | Estabilidad de la medición; un CV alto indica interferencia. |

Ejemplo del laboratorio (híbrido con 3 PC, N = 2·10⁷, T1 = 41,51 s):

| Hilos en total | Speedup | Eficiencia | Karp–Flatt |
| --- | --- | --- | --- |
| 3 | 2,95 | 0,98 | 0,009 |
| 6 | 5,81 | 0,97 | 0,0065 |
| 12 | 11,23 | 0,94 | 0,0063 |
| 72 | 39,75 | 0,55 | 0,0114 |

La fracción serial es muy baja (≈ 0,006). La caída con 72 hilos probablemente viene del hardware: el i9-14900K
mezcla 8 núcleos P (de alto rendimiento) con 16 núcleos E (de eficiencia). **No está comprobado:** faltan los puntos
de 8 y 16 hilos por PC. Ver [resultados-laboratorio.md](resultados-laboratorio.md).

## 9. Dónde se corre cada cosa

| Entorno | Para qué |
| --- | --- |
| **Imagen Docker `pp-g8`** | Entorno oficial para compilar y probar; trae CMake, g++, Open MPI y Python con sus librerías. Las instrucciones están en [README](../README.md) y [AGENTS.md](../AGENTS.md). |
| **PC de referencia** (Intel Core Ultra 9 275HX) | T1, X1, X2 y X3 oficiales ([guia-reproduccion.md](guia-reproduccion.md)). |
| **Clúster del laboratorio** (3 × i9-14900K + NVIDIA T1000, WSL2) | T25, T32 con PC iguales, X8 y V2 en la T1000. |
| **Clúster heterogéneo** (laptops de Angela, Miguel y Ashley, distintas entre sí; [cluster-mpi.md §6](cluster-mpi.md)) | T32 con PC distintas y la demo. |
| **PC con RTX 4060 / RTX 5060** | Desarrollo y validación de CUDA (V2, V8, X5). |

## 10. Mapa del repositorio

| Carpeta | Contenido |
| --- | --- |
| `src/core/`, `include/` | Núcleo del modelo: Philox, Markov–gamma, H5 y balance. |
| `src/backends/` | Las versiones paralelas: `serial`, `openmp`, `mpi`, `hybrid`, `cuda`, `tres_niveles`. |
| `config/` | Un YAML por estación y régimen, más el sintético. |
| `data/raw/`, `data/processed/` | Series del SENAMHI y parámetros calibrados. |
| `scripts/run/` | Calibración y corridas científicas (X6, X7, bootstrap). |
| `scripts/bench/` | Mediciones de rendimiento (T1, X1–X3, X8, T32) y análisis. |
| `scripts/demo/` | Demo web y sala de control para la exposición. |
| `tests/` | Pruebas unitarias, de integración, de concurrencia y de validación. |
| `results/bench/`, `results/cientifico/`, `results/figures/`, `results/validacion/` | Resultados medidos, tablas, figuras y evidencias. |
| `docs/` | Contratos, guías, decisiones y análisis. |

## 11. Glosario rápido

| Término | Significado |
| --- | --- |
| **Escenario / temporada** | Una simulación de 120 días. |
| **N** | Número de temporadas simuladas. |
| **k** | Temporadas con inundación. |
| **p̂** | Probabilidad estimada, k/N. |
| **T1 / Tp** | Tiempo con 1 núcleo / con p recursos. |
| **Núcleo físico / lógico** | El físico es el procesador real. El lógico es lo que ve el sistema operativo: con Hyper-Threading, un núcleo físico aparece como 2 lógicos. |
| **Núcleos P y E** | En CPU Intel recientes: núcleos de alto rendimiento (P) y de eficiencia (E), más lentos. |
| **Hilo** | Flujo de ejecución que comparte memoria con otros dentro de un proceso (OpenMP). |
| **Proceso / rango** | Programa independiente con su propia memoria; en MPI cada proceso tiene un número de rango. |
| **Bloque / lote** | Grupo de temporadas que el maestro de E2 entrega de una vez (62 500 en X8). |
| **Sobresuscripción** | Usar más hilos o procesos que núcleos disponibles; los resultados no sirven como escalabilidad. |
| **Calentamiento** | Una corrida inicial que no se cuenta, para que caché y frecuencia de la CPU se estabilicen. |
| **WSL2** | Linux dentro de Windows; se usó para el clúster del laboratorio. |
| **SM** | *Streaming Multiprocessor*: unidad de cómputo de una GPU NVIDIA (la T1000 tiene 14 y la RTX 4060, 24). |

## 12. Cómo se conectan las piezas

```
Datos SENAMHI ──► calibración ──► config/*.yaml (p01, p11, alfa, theta, kappa)
                                       │
                                       ▼
                     núcleo: Markov + gamma + H5 + balance (por temporada)
                                       │
          ┌──────────────┬─────────────┼──────────────┬─────────────────┐
          ▼              ▼             ▼              ▼                 ▼
      secuencial      OpenMP       MPI E1/E2       híbrido        CUDA / tres niveles
          │              │             │              │                 │
          └──────────────┴──── mismo k (V1, V2) ──────┴─────────────────┘
                     │                                   │
                     ▼                                   ▼
        ciencia: X6, X7, bootstrap         rendimiento: T1, X1–X3, X5, X8, T32
        (riesgo de inundación)             (speedup, eficiencia, Karp–Flatt)
```
