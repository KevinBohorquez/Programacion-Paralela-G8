# Análisis de rendimiento (T33)

Procedencia: commit 43be549ae855, 6f6cf0bdd784, a0fb84542878 · Intel(R) Core(TM) Ultra 9 275HX (24 núcleos).

S = T1/Tp; E = S/p; E cómputo = S/(rangos que simulan × hilos) (E2: el rango 0 es maestro); Karp–Flatt e = (1/S − 1/p)/(1 − 1/p); E débil = T1(N)/Tp(pN); CV = sd/media.

## OpenMP (T16)

| backend | variante | p | T (s) | sd (s) | CV % | S | E | E cómputo | esc/s | Karp–Flatt | marcas |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| serial | - | 1 | 59.282 | 0.187 | 0.3 | 1.01 | 1.01 | 1.01 | 3.37e+05 | – | – |
| openmp | dynamic:1 | 2 | 32.133 | 1.241 | 3.9 | 1.86 | 0.93 | 0.93 | 6.22e+05 | 0.076 | – |
| openmp | dynamic:1 | 4 | 18.020 | 0.646 | 3.6 | 3.31 | 0.83 | 0.83 | 1.11e+06 | 0.069 | – |
| openmp | dynamic:1 | 8 | 9.970 | 0.298 | 3.0 | 5.99 | 0.75 | 0.75 | 2.01e+06 | 0.048 | p=8: todos los núcleos P |
| openmp | dynamic:1 | 16 | 5.524 | 0.035 | 0.6 | 10.81 | 0.68 | 0.68 | 3.62e+06 | 0.032 | p>8 núcleos P: incluye núcleos E |
| openmp | dynamic:64 | 2 | 29.820 | 0.219 | 0.7 | 2.00 | 1.00 | 1.00 | 6.71e+05 | -0.001 | – |
| openmp | dynamic:64 | 4 | 15.698 | 0.896 | 5.7 | 3.80 | 0.95 | 0.95 | 1.27e+06 | 0.017 | – |
| openmp | dynamic:64 | 8 | 9.464 | 0.113 | 1.2 | 6.31 | 0.79 | 0.79 | 2.11e+06 | 0.038 | p=8: todos los núcleos P |
| openmp | dynamic:64 | 16 | 5.423 | 0.032 | 0.6 | 11.01 | 0.69 | 0.69 | 3.69e+06 | 0.030 | p>8 núcleos P: incluye núcleos E |
| openmp | static | 2 | 29.961 | 0.805 | 2.7 | 1.99 | 1.00 | 1.00 | 6.68e+05 | 0.004 | – |
| openmp | static | 4 | 16.018 | 0.651 | 4.1 | 3.73 | 0.93 | 0.93 | 1.25e+06 | 0.024 | – |
| openmp | static | 8 | 10.014 | 0.345 | 3.4 | 5.96 | 0.75 | 0.75 | 2e+06 | 0.049 | p=8: todos los núcleos P |
| openmp | static | 16 | 5.459 | 0.114 | 2.1 | 10.94 | 0.68 | 0.68 | 3.66e+06 | 0.031 | p>8 núcleos P: incluye núcleos E |

## MPI E1/E2 (T21)

| backend | variante | p | T (s) | sd (s) | CV % | S | E | E cómputo | esc/s | Karp–Flatt | marcas |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| mpi_dinamico | - | 2 | 58.359 | 0.078 | 0.1 | 1.02 | 0.51 | 1.02 | 3.43e+05 | 0.955 | – |
| mpi_dinamico | - | 4 | 19.428 | 0.096 | 0.5 | 3.07 | 0.77 | 1.02 | 1.03e+06 | 0.101 | – |
| mpi_dinamico | - | 8 | 9.664 | 0.211 | 2.2 | 6.18 | 0.77 | 0.88 | 2.07e+06 | 0.042 | p=8: todos los núcleos P |
| mpi_dinamico | - | 16 | 5.687 | 0.013 | 0.2 | 10.50 | 0.66 | 0.70 | 3.52e+06 | 0.035 | p>8 núcleos P: incluye núcleos E |
| mpi_estatico | - | 2 | 29.232 | 0.109 | 0.4 | 2.04 | 1.02 | 1.02 | 6.84e+05 | -0.021 | – |
| mpi_estatico | - | 4 | 14.505 | 0.074 | 0.5 | 4.12 | 1.03 | 1.03 | 1.38e+06 | -0.009 | – |
| mpi_estatico | - | 8 | 8.486 | 0.044 | 0.5 | 7.04 | 0.88 | 0.88 | 2.36e+06 | 0.020 | p=8: todos los núcleos P |
| mpi_estatico | - | 16 | 5.247 | 0.023 | 0.4 | 11.38 | 0.71 | 0.71 | 3.81e+06 | 0.027 | p>8 núcleos P: incluye núcleos E |

## Híbrido MPI + OpenMP (T27)

| backend | variante | p | T (s) | sd (s) | CV % | S | E | E cómputo | esc/s | Karp–Flatt | marcas |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| hibrido | 16x1 | 16 | 5.178 | 0.036 | 0.7 | 11.53 | 0.72 | 0.72 | 3.86e+06 | 0.026 | p>8 núcleos P: incluye núcleos E |
| hibrido | 1x16 | 16 | 5.156 | 0.029 | 0.6 | 11.58 | 0.72 | 0.72 | 3.88e+06 | 0.025 | p>8 núcleos P: incluye núcleos E |
| hibrido | 1x2 | 2 | 29.057 | 0.040 | 0.1 | 2.05 | 1.03 | 1.03 | 6.88e+05 | -0.027 | – |
| hibrido | 1x4 | 4 | 14.400 | 0.019 | 0.1 | 4.15 | 1.04 | 1.04 | 1.39e+06 | -0.012 | – |
| hibrido | 1x8 | 8 | 8.527 | 0.100 | 1.2 | 7.00 | 0.88 | 0.88 | 2.35e+06 | 0.020 | p=8: todos los núcleos P |
| hibrido | 2x1 | 2 | 29.435 | 0.222 | 0.8 | 2.03 | 1.01 | 1.01 | 6.79e+05 | -0.014 | – |
| hibrido | 2x2 | 4 | 14.425 | 0.030 | 0.2 | 4.14 | 1.03 | 1.03 | 1.39e+06 | -0.011 | – |
| hibrido | 2x4 | 8 | 8.525 | 0.277 | 3.2 | 7.00 | 0.88 | 0.88 | 2.35e+06 | 0.020 | p=8: todos los núcleos P |
| hibrido | 2x8 | 16 | 5.154 | 0.023 | 0.5 | 11.58 | 0.72 | 0.72 | 3.88e+06 | 0.025 | p>8 núcleos P: incluye núcleos E |
| hibrido | 4x1 | 4 | 14.421 | 0.034 | 0.2 | 4.14 | 1.04 | 1.04 | 1.39e+06 | -0.011 | – |
| hibrido | 4x2 | 8 | 8.411 | 0.212 | 2.5 | 7.10 | 0.89 | 0.89 | 2.38e+06 | 0.018 | p=8: todos los núcleos P |
| hibrido | 4x4 | 16 | 5.163 | 0.017 | 0.3 | 11.56 | 0.72 | 0.72 | 3.87e+06 | 0.026 | p>8 núcleos P: incluye núcleos E |
| hibrido | 8x1 | 8 | 8.791 | 0.987 | 11.2 | 6.79 | 0.85 | 0.85 | 2.28e+06 | 0.025 | p=8: todos los núcleos P |
| hibrido | 8x2 | 16 | 5.195 | 0.013 | 0.3 | 11.49 | 0.72 | 0.72 | 3.85e+06 | 0.026 | p>8 núcleos P: incluye núcleos E |

## X1 escalabilidad fuerte

| backend | variante | p | T (s) | sd (s) | CV % | S | E | E cómputo | esc/s | Karp–Flatt | marcas |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| serial | - | 1 | 46.947 | 0.063 | 0.1 | 1.00 | 1.00 | 1.00 | 4.26e+05 | – | – |
| hibrido | 1x1 | 1 | 46.867 | 0.220 | 0.5 | 1.01 | 1.01 | 1.01 | 4.27e+05 | – | – |
| hibrido | 1x2 | 2 | 23.512 | 0.305 | 1.3 | 2.00 | 1.00 | 1.00 | 8.51e+05 | -0.002 | – |
| hibrido | 2x1 | 2 | 23.299 | 0.131 | 0.6 | 2.02 | 1.01 | 1.01 | 8.58e+05 | -0.011 | – |
| hibrido | 2x2 | 4 | 11.683 | 0.044 | 0.4 | 4.03 | 1.01 | 1.01 | 1.71e+06 | -0.003 | – |
| hibrido | 2x4 | 8 | 6.263 | 0.246 | 3.9 | 7.52 | 0.94 | 0.94 | 3.19e+06 | 0.009 | p=8: todos los núcleos P |
| hibrido | 2x8 | 16 | 4.193 | 0.038 | 0.9 | 11.24 | 0.70 | 0.70 | 4.77e+06 | 0.028 | p>8 núcleos P: incluye núcleos E |
| hibrido | 4x2 | 8 | 6.651 | 0.043 | 0.6 | 7.08 | 0.89 | 0.89 | 3.01e+06 | 0.018 | p=8: todos los núcleos P |
| hibrido | 4x4 | 16 | 4.213 | 0.031 | 0.7 | 11.18 | 0.70 | 0.70 | 4.75e+06 | 0.029 | p>8 núcleos P: incluye núcleos E |
| hibrido | 8x2 | 16 | 4.227 | 0.045 | 1.1 | 11.15 | 0.70 | 0.70 | 4.73e+06 | 0.029 | p>8 núcleos P: incluye núcleos E |
| mpi_dinamico | - | 1 | 46.833 | 0.212 | 0.5 | 1.01 | 1.01 | 1.01 | 4.27e+05 | – | – |
| mpi_dinamico | - | 2 | 46.705 | 0.259 | 0.6 | 1.01 | 0.50 | 1.01 | 4.28e+05 | 0.983 | – |
| mpi_dinamico | - | 4 | 15.607 | 0.031 | 0.2 | 3.02 | 0.75 | 1.01 | 1.28e+06 | 0.108 | – |
| mpi_dinamico | - | 8 | 7.385 | 0.286 | 3.9 | 6.38 | 0.80 | 0.91 | 2.71e+06 | 0.036 | p=8: todos los núcleos P |
| mpi_dinamico | - | 16 | 4.581 | 0.022 | 0.5 | 10.28 | 0.64 | 0.69 | 4.37e+06 | 0.037 | p>8 núcleos P: incluye núcleos E |
| mpi_estatico | - | 1 | 47.014 | 0.450 | 1.0 | 1.00 | 1.00 | 1.00 | 4.25e+05 | – | – |
| mpi_estatico | - | 2 | 23.432 | 0.015 | 0.1 | 2.01 | 1.01 | 1.01 | 8.54e+05 | -0.005 | – |
| mpi_estatico | - | 4 | 11.709 | 0.076 | 0.6 | 4.02 | 1.01 | 1.01 | 1.71e+06 | -0.002 | – |
| mpi_estatico | - | 8 | 6.275 | 0.191 | 3.0 | 7.51 | 0.94 | 0.94 | 3.19e+06 | 0.009 | p=8: todos los núcleos P |
| mpi_estatico | - | 16 | 4.227 | 0.027 | 0.6 | 11.15 | 0.70 | 0.70 | 4.73e+06 | 0.029 | p>8 núcleos P: incluye núcleos E |
| openmp | static | 1 | 46.931 | 0.047 | 0.1 | 1.00 | 1.00 | 1.00 | 4.26e+05 | – | – |
| openmp | static | 2 | 23.451 | 0.054 | 0.2 | 2.01 | 1.00 | 1.00 | 8.53e+05 | -0.005 | – |
| openmp | static | 4 | 11.810 | 0.093 | 0.8 | 3.99 | 1.00 | 1.00 | 1.69e+06 | 0.001 | – |
| openmp | static | 8 | 6.390 | 0.202 | 3.2 | 7.37 | 0.92 | 0.92 | 3.13e+06 | 0.012 | p=8: todos los núcleos P |
| openmp | static | 16 | 4.274 | 0.008 | 0.2 | 11.02 | 0.69 | 0.69 | 4.68e+06 | 0.030 | p>8 núcleos P: incluye núcleos E |

## X2 escalabilidad débil

| backend | variante | p | N | T (s) | sd (s) | E débil | marcas |
|---|---|---:|---:|---:|---:|---:|---|
| serial | - | 1 | 2500000 | 5.896 | 0.122 | 1.00 | – |
| hibrido | 1x1 | 1 | 2500000 | 5.878 | 0.024 | 1.00 | – |
| hibrido | 1x2 | 2 | 5000000 | 5.862 | 0.015 | 1.01 | – |
| hibrido | 2x1 | 2 | 5000000 | 5.853 | 0.024 | 1.01 | – |
| hibrido | 2x2 | 4 | 10000000 | 5.861 | 0.022 | 1.01 | – |
| hibrido | 2x4 | 8 | 20000000 | 6.155 | 0.072 | 0.96 | p=8: todos los núcleos P |
| hibrido | 2x8 | 16 | 40000000 | 8.473 | 0.025 | 0.70 | p>8 núcleos P: incluye núcleos E |
| hibrido | 4x2 | 8 | 20000000 | 6.733 | 0.101 | 0.88 | p=8: todos los núcleos P |
| hibrido | 4x4 | 16 | 40000000 | 8.483 | 0.058 | 0.70 | p>8 núcleos P: incluye núcleos E |
| hibrido | 8x2 | 16 | 40000000 | 8.468 | 0.038 | 0.70 | p>8 núcleos P: incluye núcleos E |
| mpi_dinamico | - | 1 | 2500000 | 5.828 | 0.033 | 1.01 | – |
| mpi_dinamico | - | 2 | 5000000 | 11.701 | 0.025 | 0.50 | – |
| mpi_dinamico | - | 4 | 10000000 | 7.869 | 0.024 | 0.75 | – |
| mpi_dinamico | - | 8 | 20000000 | 7.263 | 0.298 | 0.81 | p=8: todos los núcleos P |
| mpi_dinamico | - | 16 | 40000000 | 9.096 | 0.017 | 0.65 | p>8 núcleos P: incluye núcleos E |
| mpi_estatico | - | 1 | 2500000 | 5.856 | 0.011 | 1.01 | – |
| mpi_estatico | - | 2 | 5000000 | 5.873 | 0.021 | 1.00 | – |
| mpi_estatico | - | 4 | 10000000 | 5.850 | 0.020 | 1.01 | – |
| mpi_estatico | - | 8 | 20000000 | 6.299 | 0.146 | 0.94 | p=8: todos los núcleos P |
| mpi_estatico | - | 16 | 40000000 | 8.529 | 0.041 | 0.69 | p>8 núcleos P: incluye núcleos E |
| openmp | static | 1 | 2500000 | 5.830 | 0.057 | 1.01 | – |
| openmp | static | 2 | 5000000 | 5.809 | 0.012 | 1.01 | – |
| openmp | static | 4 | 10000000 | 5.877 | 0.101 | 1.00 | – |
| openmp | static | 8 | 20000000 | 6.203 | 0.106 | 0.95 | p=8: todos los núcleos P |
| openmp | static | 16 | 40000000 | 7.858 | 0.193 | 0.75 | p>8 núcleos P: incluye núcleos E |

## X3 tiempo frente a N

| backend | variante | p | T (s) | sd (s) | CV % | S | E | E cómputo | esc/s | Karp–Flatt | marcas |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| serial | - | 1 | 2.333 | 0.007 | 0.3 | 1.00 | 1.00 | 1.00 | 4.29e+05 | – | – |
| serial | - | 1 | 23.565 | 0.088 | 0.4 | 1.00 | 1.00 | 1.00 | 4.24e+05 | – | – |
| serial | - | 1 | 233.618 | 1.143 | 0.5 | 1.00 | 1.00 | 1.00 | 4.28e+05 | – | – |
| hibrido | 2x4 | 8 | 0.338 | 0.026 | 7.6 | 6.90 | 0.86 | 0.86 | 2.96e+06 | 0.023 | p=8: todos los núcleos P |
| hibrido | 2x4 | 8 | 3.330 | 0.038 | 1.2 | 7.08 | 0.88 | 0.88 | 3e+06 | 0.019 | p=8: todos los núcleos P |
| hibrido | 2x4 | 8 | 33.865 | 0.210 | 0.6 | 6.90 | 0.86 | 0.86 | 2.95e+06 | 0.023 | p=8: todos los núcleos P |
| hibrido | 4x2 | 8 | 0.331 | 0.016 | 4.7 | 7.04 | 0.88 | 0.88 | 3.02e+06 | 0.019 | p=8: todos los núcleos P |
| hibrido | 4x2 | 8 | 3.341 | 0.054 | 1.6 | 7.05 | 0.88 | 0.88 | 2.99e+06 | 0.019 | p=8: todos los núcleos P |
| hibrido | 4x2 | 8 | 33.823 | 0.354 | 1.0 | 6.91 | 0.86 | 0.86 | 2.96e+06 | 0.023 | p=8: todos los núcleos P |
| mpi_dinamico | - | 8 | 0.452 | 0.013 | 2.9 | 5.16 | 0.64 | 0.74 | 2.21e+06 | 0.079 | p=8: todos los núcleos P |
| mpi_dinamico | - | 8 | 3.852 | 0.103 | 2.7 | 6.12 | 0.76 | 0.87 | 2.6e+06 | 0.044 | p=8: todos los núcleos P |
| mpi_dinamico | - | 8 | 38.758 | 0.197 | 0.5 | 6.03 | 0.75 | 0.86 | 2.58e+06 | 0.047 | p=8: todos los núcleos P |
| mpi_estatico | - | 8 | 0.322 | 0.012 | 3.7 | 7.25 | 0.91 | 0.91 | 3.11e+06 | 0.015 | p=8: todos los núcleos P |
| mpi_estatico | - | 8 | 3.404 | 0.162 | 4.7 | 6.92 | 0.87 | 0.87 | 2.94e+06 | 0.022 | p=8: todos los núcleos P |
| mpi_estatico | - | 8 | 33.891 | 0.265 | 0.8 | 6.89 | 0.86 | 0.86 | 2.95e+06 | 0.023 | p=8: todos los núcleos P |
| openmp | static | 8 | 0.307 | 0.002 | 0.7 | 7.60 | 0.95 | 0.95 | 3.26e+06 | 0.008 | p=8: todos los núcleos P |
| openmp | static | 8 | 3.047 | 0.026 | 0.9 | 7.73 | 0.97 | 0.97 | 3.28e+06 | 0.005 | p=8: todos los núcleos P |
| openmp | static | 8 | 34.244 | 0.596 | 1.7 | 6.82 | 0.85 | 0.85 | 2.92e+06 | 0.025 | p=8: todos los núcleos P |

## X3: ajuste lineal t = a + b·N

| backend | variante | p | puntos | µs/escenario | a (s) | R² |
|---|---|---:|---:|---:|---:|---:|
| hibrido | 2x4 | 8 | 3 | 0.3389 | -0.029 | 1.0000 |
| hibrido | 4x2 | 8 | 3 | 0.3385 | -0.025 | 1.0000 |
| mpi_dinamico | - | 8 | 3 | 0.3873 | 0.024 | 1.0000 |
| mpi_estatico | - | 8 | 3 | 0.3389 | -0.002 | 1.0000 |
| openmp | static | 8 | 3 | 0.3444 | -0.208 | 0.9999 |
| serial | - | 1 | 3 | 2.3353 | 0.100 | 1.0000 |

