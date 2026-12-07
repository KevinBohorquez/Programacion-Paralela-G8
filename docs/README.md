# Documentación del proyecto

Índice de `docs/`, ordenado por tema. Los documentos **vigentes** describen el estado actual. Los **históricos** registran una revisión o una exposición pasada y no se actualizan; si contradicen a un vigente, vale el vigente. Estado revisado el 07/12/2026.

## 1. Definición y seguimiento

| Documento | Qué contiene | Estado |
| --- | --- | --- |
| [definicion-proyecto.docx](definicion-proyecto.docx) | Definición única: alcance, modelo, variables, entregables y criterios. | Vigente |
| [acta-revision-definicion.md](acta-revision-definicion.md) | Revisión interna de la definición (T01): aprobada por los seis y cambios posteriores. | Vigente |
| [plan-desarrollo-semana-15.md](plan-desarrollo-semana-15.md) | Ficha por tarea pendiente de S09–S15, con estados al 07/12. Reproduce la hoja `Tareas` del [cronograma interno](../cronograma/cronograma-interno.xlsx). | Vigente |
| [avance-angela.md](avance-angela.md) | Auditoría de la campaña X6 (T34) y preparación de X8 y X3 (T56, T61), 26/11. | Vigente |
| [plan-desarrollo-semana-8.md](plan-desarrollo-semana-8.md) | Plan de S06–S08: repositorio, datos, secuencial y OpenMP. | Histórico |
| [evaluacion-ashley-E3.md](evaluacion-ashley-E3.md) | Evaluación de las tareas de Ashley al 15/10. | Histórico |
| [revision-lita-T15-T20-T29-T43.md](revision-lita-T15-T20-T29-T43.md) | Revisión de T15, T20, T29 y T43 al 19/11. | Histórico |

## 2. Interfaces y arquitectura

| Documento | Qué contiene | Estado |
| --- | --- | --- |
| [contratos.md](contratos.md) | Contratos de CLI, configuración y CSV que comparten todos los backends (T02). | Vigente |
| [arquitectura-paralela.md](arquitectura-paralela.md) | Reparto de trabajo en OpenMP, MPI E1/E2 e híbrido, con referencias al código (T37). | Vigente |
| [decision-cuda.md](decision-cuda.md) | Decisión CUDA (T29) y estado de EXT1–EXT3 (T38–T41, T54–T58). | Vigente |

## 3. Datos y modelo

| Documento | Qué contiene | Estado |
| --- | --- | --- |
| [criterio-seleccion-estaciones.md](criterio-seleccion-estaciones.md) | Criterio de selección de las estaciones SENAMHI (T06). | Vigente |
| [auditoria-datos.md](auditoria-datos.md) | Auditoría de calidad de las series (T08). | Vigente |
| [validacion-v6.md](validacion-v6.md) | Validación V6 del generador frente a lo observado y diagnóstico de las colas (T13). | Vigente |

## 4. Entorno, clúster y GPU

| Documento | Qué contiene | Estado |
| --- | --- | --- |
| [guia-reproduccion.md](guia-reproduccion.md) | Cómo compilar, probar y repetir cada resultado desde un clon limpio; PC de referencia (T44). | Vigente |
| [cluster-mpi.md](cluster-mpi.md) | Clúster MPI de tres PC del laboratorio (03/12, T25) y montaje del clúster heterogéneo de T32. | Vigente |
| [inventario-gpu.md](inventario-gpu.md) | GPU disponibles y requisitos para EXT1/EXT2 (T23). | Vigente (decisión en `decision-cuda.md`) |

## 5. Resultados

| Documento | Qué contiene | Estado |
| --- | --- | --- |
| [protocolo-graficos-openmp.md](protocolo-graficos-openmp.md) | Tabla y gráficos OpenMP (T18). | Vigente |
| [resultados-cuda.md](resultados-cuda.md) | X5, EXT2 y EXT3 en GPU (T40, T41, T54, T55). | Vigente |
| [cluster-mpi.md §4](cluster-mpi.md#4-resultados) | Híbrido, E1/E2 y X8 en el clúster del laboratorio. | Vigente |

El informe técnico está en [`reports/informe/`](../reports/informe/) y su anexo de reproducción en [`reports/anexo-reproduccion.md`](../reports/anexo-reproduccion.md).

## 6. Demo y exposiciones

| Documento | Qué contiene | Estado |
| --- | --- | --- |
| [demo-sala-control.md](demo-sala-control.md) | Guía del operador de la sala de control de la demo en vivo. | Vigente |
| [contrato-sala-control.md](contrato-sala-control.md) | Contrato entre el simulador y la sala de control. | Vigente |
| [exposicion-semana-8.md](exposicion-semana-8.md) | Reparto y guion de la exposición de S08. | Histórico |
| [guion-exposicion-semana-11.md](guion-exposicion-semana-11.md) | Guion de la exposición de S11. | Histórico |
