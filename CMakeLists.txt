# T04 | Responsable: Ashley | Compilación C/C++ del proyecto (C++17) y registro de pruebas CTest.
cmake_minimum_required(VERSION 3.16)
project(simulacion_inundacion VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Tipo de compilación" FORCE)
endif()

option(PP_BUILD_OPENMP "Compilar el backend OpenMP (T15)" ON)
option(PP_BUILD_MPI    "Compilar los backends MPI estático/dinámico e híbrido (T19, T20, T24)" OFF)
option(PP_BUILD_CUDA   "Extensión CUDA (EXT1, T38): pp_cuda y V2; necesita nvcc" OFF)
set(PP_SANITIZE "none" CACHE STRING "Instrumentación para V5: none | thread | address")
set_property(CACHE PP_SANITIZE PROPERTY STRINGS none thread address)

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  # -ffp-contract=off: sin FMA implícito, para que V1 sea bit a bit y no dependa del nivel de optimización.
  add_compile_options(-Wall -Wextra -ffp-contract=off)
  if(PP_SANITIZE STREQUAL "thread")
    add_compile_options(-fsanitize=thread -g -fno-omit-frame-pointer)
    add_link_options(-fsanitize=thread)
  elseif(PP_SANITIZE STREQUAL "address")
    add_compile_options(-fsanitize=address,undefined -g -fno-omit-frame-pointer)
    add_link_options(-fsanitize=address,undefined)
  endif()
endif()

enable_testing()

# Módulos compartidos (orden por dependencias)
add_subdirectory(src/core)
add_subdirectory(src/stats)
add_subdirectory(src/io)

# Backends disponibles
add_subdirectory(src/backends/serial)
if(PP_BUILD_OPENMP)
  add_subdirectory(src/backends/openmp)
endif()
# MPI, híbrido y CUDA son opcionales: no se exigen para compilar el núcleo.
if(PP_BUILD_MPI)
  add_subdirectory(src/backends/mpi)
  add_subdirectory(src/backends/hybrid)
endif()
if(PP_BUILD_CUDA)
  add_subdirectory(src/backends/cuda)
endif()
# EXT3 (T54/T55): MPI + OpenMP + CUDA. Va después de cuda/ porque usa su motor GPU si existe; sin CUDA
# compila igual con el motor vacío (todos los trabajadores en CPU).
if(PP_BUILD_MPI AND PP_BUILD_OPENMP)
  add_subdirectory(src/backends/tres_niveles)
endif()

# Prueba de humo (T04)
add_executable(smoke tests/smoke/smoke.cpp)
target_link_libraries(smoke PRIVATE pp_io pp_stats pp_core)
add_test(NAME smoke COMMAND smoke)

# Auxiliar de V6: imprime los estadísticos del generador Markov-gamma (T13)
add_executable(pp_v6_generador tests/unit/v6_generador.cpp)
target_link_libraries(pp_v6_generador PRIVATE pp_io pp_stats pp_core)

find_package(Python3 COMPONENTS Interpreter QUIET)

# V6 (estadística del generador frente a los parámetros que recibe): pytest sobre pp_v6_generador (T13)
if(Python3_FOUND)
  add_test(NAME v6_generador
           COMMAND ${Python3_EXECUTABLE} -m pytest -q -k "not observado" ${PROJECT_SOURCE_DIR}/tests/unit/test_estadistico.py)
  set_tests_properties(v6_generador PROPERTIES LABELS "v6"
                       ENVIRONMENT "PP_V6_GENERADOR=${CMAKE_BINARY_DIR}/pp_v6_generador")

  # V6 frente a las series observadas de SENAMHI (data/raw + data/processed), con el criterio
  # estadístico de docs/validacion-v6.md (IC bootstrap por temporadas, KS con bootstrap paramétrico y
  # Bonferroni por grupo). Los grupos que no pasan por limitaciones conocidas del modelo están marcados
  # como xfail estricto en test_estadistico.py, así que la prueba queda en verde y avisa si cambian.
  # Se puede desactivar con -DPP_V6_OBSERVADO=OFF (tarda unos 30 s).
  option(PP_V6_OBSERVADO "Activar en CTest la prueba V6 frente a lo observado (T13)" ON)
  add_test(NAME v6_observado
           COMMAND ${Python3_EXECUTABLE} -m pytest -q -k "observado" ${PROJECT_SOURCE_DIR}/tests/unit/test_estadistico.py)
  set_tests_properties(v6_observado PROPERTIES LABELS "v6_observado"
                       ENVIRONMENT "PP_V6_GENERADOR=${CMAKE_BINARY_DIR}/pp_v6_generador")
  if(NOT PP_V6_OBSERVADO)
    set_tests_properties(v6_observado PROPERTIES DISABLED TRUE)
  endif()
endif()

# V1 (equivalencia serial vs OpenMP): pytest sobre los ejecutables compilados (T17)
if(PP_BUILD_OPENMP AND Python3_FOUND)
  add_test(NAME v1_equivalencia_openmp
           COMMAND ${Python3_EXECUTABLE} -m pytest -q ${PROJECT_SOURCE_DIR}/tests/integration/test_openmp_equivalencia.py)
  set_tests_properties(v1_equivalencia_openmp PROPERTIES ENVIRONMENT "PP_BIN_DIR=${CMAKE_BINARY_DIR}/src/backends")
endif()

# Sala de control: --progreso no cambia k ni hist512 y solo con la opción aparecen líneas [prog]
# (docs/contrato-sala-control.md §1). Con PP_BUILD_MPI=ON cubre también E1, E2 e híbrido.
if(Python3_FOUND)
  set(PROGRESO_ENTORNO "PP_BIN_DIR=${CMAKE_BINARY_DIR}/src/backends")
  if(PP_BUILD_MPI AND MPIEXEC_EXECUTABLE)
    execute_process(COMMAND ${MPIEXEC_EXECUTABLE} --version OUTPUT_VARIABLE PROGRESO_MPI_VERSION ERROR_QUIET)
    set(PROGRESO_MPI_EXTRA "")
    if(PROGRESO_MPI_VERSION MATCHES "Open MPI|OpenRTE")
      set(PROGRESO_MPI_EXTRA "--oversubscribe --bind-to none")
    endif()
    list(APPEND PROGRESO_ENTORNO "PP_MPIEXEC=${MPIEXEC_EXECUTABLE}" "PP_MPI_EXTRA=${PROGRESO_MPI_EXTRA}")
  endif()
  add_test(NAME progreso_sala_control
           COMMAND ${Python3_EXECUTABLE} -m pytest -q ${PROJECT_SOURCE_DIR}/tests/integration/test_progreso.py)
  set_tests_properties(progreso_sala_control PROPERTIES ENVIRONMENT "${PROGRESO_ENTORNO}" TIMEOUT 300)
endif()

# V7 (caso analítico con D = 1 frente al IC de Wilson): pytest sobre pp_serial (T13)
if(Python3_FOUND)
  add_test(NAME v7_analitico
           COMMAND ${Python3_EXECUTABLE} -m pytest -q ${PROJECT_SOURCE_DIR}/tests/unit/test_analitico.py)
  set_tests_properties(v7_analitico PROPERTIES ENVIRONMENT "PP_BIN_DIR=${CMAKE_BINARY_DIR}/src/backends")
endif()
