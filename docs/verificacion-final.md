# Verificación final de la entrega (T57)

Fecha: 09/12/2026. Rama `chore/cierre-entrega` sobre master `0b85dea`. El equipo da la verificación por completada con la evidencia de abajo; la etiqueta `entrega-final` (T44) se pone en el commit de master que fusiona esta rama.

| # | Punto | Resultado | Evidencia |
| --- | --- | --- | --- |
| 1 | CI y pruebas V1–V8 | Aprobado | En la PC de referencia, con master `a0fb845` compilado en Release dentro de `pp-g8`: CTest 28/28 (V1 de OpenMP, MPI e híbrido, V3, V4, V6, V7 y EXT3) y pytest 215 + 64 aprobados (`results/evidencia/t59_pruebas_pc_referencia.log`). V2 y V8 en GPU: `results/validacion/heterogeneo_v2_rtx3050.txt` y `laboratorio_v2_t1000.txt`. La CI de GitHub Actions corre en cada pull request; se revisa en verde en la pestaña Actions al fusionar esta rama. |
| 2 | T59–T61 con CSV y log versionados | Aprobado | `results/bench/secuencial_t1.csv`, `x1.csv`, `x2.csv`, `x3.csv` y sus `.log`, todos con el commit del binario `a0fb845`; 68 corridas con `equivalente = 1`. X3 hasta 10⁸, con la exclusión de 10⁹ declarada en `x3.log`. |
| 3 | Reproducción de la guía en la PC de referencia | Aprobado | La compilación y las pruebas del punto 1 siguen `docs/guia-reproduccion.md` §3–§4 en la PC de referencia, y X1–X3 siguen §6.4 con `ejecutar_barridos.py`. |
| 4 | Entregables | Aprobado, salvo la presentación | Código y CI en master; informe LaTeX `reports/informe/` y PDF `reports/informe-final.pdf`; guía `docs/guia-reproduccion.md`; análisis `results/bench/analisis/` y figuras `results/figures/final_*` con `manifiesto-final.md`; resultados científicos `results/cientifico/` con `t34_integridad.json`; cronogramas. La presentación (T50) se agrega en `presentacion/` cuando esté lista. |
| 5 | Respaldo de la demo | Aprobado | Cuatro ensayos del 09/12 en el clúster heterogéneo con todos los bloques en código 0 (`results/bench/heterogeneo/demo_2026-12-09.log`, `demo_ensayo_2026-12-09.log`); video de un ensayo completo guardado por el equipo (fuera del repositorio por su tamaño). |
| 6 | Respaldo de los resultados científicos (T34) | Aprobado | Copias de `results/cientifico/` en las PC donde se hicieron las pruebas: la PC de Kevin (copia de trabajo, `auditar_campana.py --verificar`: 38 archivos, errores = 0) y la PC de Lita (`D:\respaldo_T34`, sus 38 archivos coinciden con los SHA-256 de `t34_integridad.json`). |

Resultado: la entrega queda verificada y habilita la etiqueta `entrega-final` (T44) y el manifiesto (T52); los pasos están en `docs/guia-reproduccion.md` §14.
