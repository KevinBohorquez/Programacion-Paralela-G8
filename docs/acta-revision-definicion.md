# Revisión interna de la definición del proyecto

**Tarea:** T01 · **Responsable:** Rhamses · **Documento revisado:** [definicion-proyecto.docx](definicion-proyecto.docx)

## Estado y alcance de la revisión

La definición vigente está en un solo archivo. La copia revisada corresponde al commit `79e85d7` (`Initial commit`). El alcance, el modelo Monte Carlo, la arquitectura secuencial/OpenMP/MPI/híbrida, la extensión CUDA condicionada y las entregas hasta la semana 15 aparecen en ese documento. El [README](../README.md) enlaza la definición, los dos planes y ambos cronogramas.

**Estado al 07/12/2026: aprobada.** Los seis integrantes aprobaron la definición sin observaciones pendientes; la tabla de la revisión individual lo registra.

## Decisiones confirmadas por el equipo

| Tema | Definición actual | Evidencia que faltará revisar durante el desarrollo |
| --- | --- | --- |
| Resultado | Probabilidad de superar el umbral de agua acumulada durante una temporada; intervalo de Wilson y curva riesgo–capacidad. | CSV de simulación y comprobación de estimadores. |
| Lluvia y drenaje | Ocurrencia Markov, monto gamma y balance hídrico simplificado con parámetros calibrados desde SENAMHI. | Inventario, calibración y validación estadística. |
| Paralelismo | Referencia secuencial, OpenMP, MPI y MPI + OpenMP; CUDA condicionada a la decisión interna de S10. | Ejecutables, pruebas de equivalencia y mediciones. |
| Comparación de recursos | 2, 4, 8 y 16 hilos OpenMP o procesos MPI; combinaciones equivalentes en el híbrido. En CUDA se varían bloques e hilos por bloque, que no son núcleos físicos seleccionables. | CSV con carga y semilla constantes, calentamiento, cinco repeticiones, hardware, afinidad y sobresuscripción. |
| Estado del proyecto | E1–E3 tienen una marca administrativa de completado; los resultados técnicos requieren archivos y pruebas propios. | Enlace a cada evidencia antes de exponerla o citarla. |

## Revisión individual

Cada integrante revisó el alcance, el modelo, las variables, los entregables y las semanas. Las observaciones que surgieron durante el desarrollo se resolvieron en los documentos vigentes (ver «Cambios aprobados después de la definición»).

| Integrante | Estado | Fecha | Observación |
| --- | --- | --- | --- |
| David (R1) | Aprobado | 07/12/2026 | Sin observaciones pendientes. |
| Angela (R2) | Aprobado | 07/12/2026 | Sin observaciones pendientes. |
| Ashley (R3) | Aprobado | 07/12/2026 | Sin observaciones pendientes. |
| Lita (R4) | Aprobado | 07/12/2026 | Sin observaciones pendientes. |
| Miguel (R5) | Aprobado | 07/12/2026 | Sin observaciones pendientes. |
| Rhamses (R6) | Aprobado | 07/12/2026 | Sin observaciones pendientes. |

## Cambios aprobados después de la definición

El DOCX no se modificó. Estos cambios del desarrollo quedan aprobados junto con la definición y prevalecen sobre ella:

| Tema | Definición original | Vigente | Dónde consta |
| --- | --- | --- | --- |
| Despliegue multinodo | Docker Swarm en tres equipos | Open MPI sobre TCP entre WSL2, sin Swarm: tres PC iguales del laboratorio para las mediciones homogéneas y las PC de Angela, Miguel y Ashley para las heterogéneas | [cluster-mpi.md](cluster-mpi.md) |
| CUDA | Extensión condicionada a la decisión de S10 | Activada: kernel (EXT1), GPU como trabajador MPI (EXT2) y tres niveles MPI + OpenMP + CUDA (EXT3) | [decision-cuda.md](decision-cuda.md) |
| Tareas | 61 tareas | 60: T53 (acta de la exposición) se retiró el 07/12 | [plan-desarrollo-semana-15.md](plan-desarrollo-semana-15.md) |

## Cierre de T01

T01 queda acreditada: las seis revisiones están registradas, no quedan observaciones abiertas y el README enlaza la definición. Si el DOCX cambia, se registra aquí el nuevo commit y se repite la revisión de las secciones afectadas.
