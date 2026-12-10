# Figuras finales (T45): figura → CSV → script

Generadas con `python3 scripts/bench/graficar-final.py` sobre master `d4f27a3` (09/12/2026). Cada figura existe en PNG (200 dpi) y SVG, con título, unidades, leyenda y un pie con el commit y el hardware de sus datos. Las métricas salen de `scripts/bench/_comun_analisis.py`, el mismo cálculo de `analizar-rendimiento.py` (T33).

| Figura | Datos | Qué muestra |
| --- | --- | --- |
| `final_speedup` | `results/bench/openmp.csv`, `mpi_resumen.csv`, `hibrido_resumen.csv`, `x1.csv`; T1 de `secuencial_t1_43be549.csv` (T16) y del secuencial de cada barrido (X1) | Speedup frente a recursos de todos los programas, con la recta ideal |
| `final_eficiencia` | las mismas | Eficiencia E = S/p |
| `final_karp_flatt` | las mismas | Fracción serial de Karp–Flatt (p > 1) |
| `final_x2_debil` | `results/bench/x2.csv` | Eficiencia de escalado débil T1(N)/Tp(pN) |
| `final_x3_tiempo` | `results/bench/x3.csv` | Tiempo frente a N con 8 recursos y ajuste t = a + b·N |
| `final_hibrido_factorizacion` | `results/bench/hibrido_resumen.csv` (T27) | Speedup del híbrido por factorización procesos × hilos |
| `final_e1_e2` | `results/bench/mpi_resumen.csv` (T21) | MPI E1 frente a E2: speedup y eficiencia |
| `final_sensibilidad` | `results/cientifico/tablas_h5/sensibilidad.csv` (X7, H5) | P(Amax > U) frente a U = 30/50/80 mm con C = 6, normal y El Niño |
| `h5/riesgo_<estacion>` (reutilizadas) | `results/cientifico/tablas_h5/riesgo.csv` (X6, H5) | P(Amax > U) frente a C con banda de Wilson; las genera `scripts/run/analizar-riesgo.py` |
