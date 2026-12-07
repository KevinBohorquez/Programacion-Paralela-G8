# T54,T55 | Responsable: Lita (revisión: Ashley) | EXT3: ejecutable de tres niveles pp_mpi_omp_cuda.
# Lo incluye el CMakeLists raíz con -DPP_BUILD_MPI=ON (y OpenMP). Con -DPP_BUILD_CUDA=ON enlaza el motor
# GPU de src/backends/cuda; sin CUDA enlaza el motor vacío y todos los trabajadores usan CPU + OpenMP.
if(NOT TARGET pp_openmp_lib OR NOT TARGET pp_mpi_esquemas)
  message(FATAL_ERROR "pp_mpi_omp_cuda necesita pp_openmp_lib (PP_BUILD_OPENMP=ON) y pp_mpi_esquemas (src/backends/mpi).")
endif()

add_executable(pp_mpi_omp_cuda tres_niveles.cpp)
target_link_libraries(pp_mpi_omp_cuda PRIVATE pp_mpi_esquemas pp_openmp_lib)
if(TARGET pp_motor_gpu)
  target_link_libraries(pp_mpi_omp_cuda PRIVATE pp_motor_gpu)
  set(EXT3_CON_CUDA ON)
else()
  target_sources(pp_mpi_omp_cuda PRIVATE motor_gpu_vacio.cpp)
  set(EXT3_CON_CUDA OFF)
endif()

# ---------------------------------------------------------------------------------------------------------
# Pruebas ext3_* (CTest). Todas con --verificar: V1 (k e hist512 idénticos a la referencia secuencial),
# V3 (estado=OK: suma de n_local = N y cobertura exacta de la cola) y cierre de E2 (stop_por_trabajador=OK:
# un STOP por trabajador y bloques procesados = bloques asignados). N = 10007 es primo y --lote 100 deja
# 101 bloques, el último incompleto.
set(EXT3_ARGS --config ${PROJECT_SOURCE_DIR}/config/sintetico.yaml --dias 30 --lote 100 --verificar --silencioso)
set(EXT3_EXTRA "")
execute_process(COMMAND ${MPIEXEC_EXECUTABLE} --version OUTPUT_VARIABLE EXT3_MPI_VERSION ERROR_QUIET)
if(EXT3_MPI_VERSION MATCHES "Open MPI|OpenRTE")
  # Sin --bind-to none, Open MPI ancla cada proceso a un núcleo y sus hilos OpenMP lo comparten.
  set(EXT3_EXTRA --oversubscribe --bind-to none)
endif()

# Registra ext3_<nombre> con <np> procesos y argumentos extra separados por comas.
function(ext3_prueba nombre np argumentos etiquetas pasa entorno falla)
  string(REPLACE "," ";" extra "${argumentos}")
  add_test(NAME ext3_${nombre}
           COMMAND ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} ${np} ${EXT3_EXTRA}
                   $<TARGET_FILE:pp_mpi_omp_cuda> ${EXT3_ARGS} ${extra}
                   --salida ${CMAKE_BINARY_DIR}/pruebas/ext3_${nombre}.csv)
  set_tests_properties(ext3_${nombre} PROPERTIES LABELS "${etiquetas}" TIMEOUT 300 PASS_REGULAR_EXPRESSION "${pasa}")
  if(entorno)
    set_tests_properties(ext3_${nombre} PROPERTIES ENVIRONMENT "${entorno}")
  endif()
  if(falla)
    set_tests_properties(ext3_${nombre} PROPERTIES FAIL_REGULAR_EXPRESSION "${falla}")
  endif()
endfunction()

# T54 (lado CPU): siempre, también sin CUDA. CUDA_VISIBLE_DEVICES vacío oculta las GPU, así que con o sin
# CUDA todos los trabajadores usan OpenMP; la prueba falla si algún rango aparece con rol=gpu.
set(EXT3_PASA_CPU "rol=cpu.*stop_por_trabajador=OK.*nivel_hilos_mpi=MPI_THREAD_(FUNNELED|SERIALIZED|MULTIPLE).*estado=OK.*v1_referencia=OK")
set(EXT3_CASOS_CPU
    "cpu_np1_h2|1|--n,10007,--hilos,2"
    "cpu_np2_h2|2|--n,10007,--hilos,2"
    "cpu_np3_h2_kappa|3|--n,10007,--hilos,2,--kappa,2"
    "cpu_np4_h3_dynamic|4|--n,10007,--hilos,3,--schedule,dynamic"
    "cpu_np4_lote_grande|4|--n,300007,--lote,62500,--hilos,2")
foreach(caso IN LISTS EXT3_CASOS_CPU)
  string(REPLACE "|" ";" partes "${caso}")
  list(GET partes 0 nombre)
  list(GET partes 1 np)
  list(GET partes 2 argumentos)
  ext3_prueba(${nombre} ${np} "${argumentos}" "ext3" "${EXT3_PASA_CPU}" "CUDA_VISIBLE_DEVICES=" "rol=gpu")
endforeach()

# T55 (lado GPU): solo con CUDA. El primer trabajador de la PC usa la GPU y los demás la CPU con OpenMP.
# La igualdad bit a bit de V1 con la GPU es empírica (ver src/backends/cuda/CMakeLists.txt, EXT2): si una
# prueba falla solo en v1_referencia, hay que comparar k con la tolerancia de V2 antes de suponer un error.
if(EXT3_CON_CUDA)
  set(EXT3_CASOS_GPU
      "gpu_np1|1|--n,10007,--hilos,2|rango=0 nodo=[^ ]+ local=[0-9]+ rol=gpu"
      "gpu_np2|2|--n,10007|rango=1 nodo=[^ ]+ local=[0-9]+ rol=gpu"
      "gpu_np3_h2|3|--n,10007,--hilos,2|rango=1 nodo=[^ ]+ local=[0-9]+ rol=gpu.*rango=2 nodo=[^ ]+ local=[0-9]+ rol=cpu"
      "gpu_np4_h2_kappa_grilla|4|--n,10007,--hilos,2,--kappa,2,--bloques,4,--hilos-por-bloque,128|rango=1 nodo=[^ ]+ local=[0-9]+ rol=gpu.*trabajadores_gpu=1"
      "gpu_np3_lote_grande|3|--n,300007,--lote,62500,--hilos,2|rango=1 nodo=[^ ]+ local=[0-9]+ rol=gpu")
  foreach(caso IN LISTS EXT3_CASOS_GPU)
    string(REPLACE "|" ";" partes "${caso}")
    list(GET partes 0 nombre)
    list(GET partes 1 np)
    list(GET partes 2 argumentos)
    list(GET partes 3 roles)
    ext3_prueba(${nombre} ${np} "${argumentos}" "cuda;ext3"
                "${roles}.*stop_por_trabajador=OK.*estado=OK.*v1_referencia=OK" "" "")
  endforeach()

  # V8 del motor GPU de EXT3: un proceso (singleton MPI, sin mpirun) que usa la GPU, bajo compute-sanitizer
  # memcheck con detección de fugas: la grilla y los buffers se liberan antes de salir.
  if(PP_COMPUTE_SANITIZER)
    add_test(NAME ext3_v8_memcheck
             COMMAND ${PP_COMPUTE_SANITIZER} --tool memcheck --leak-check full --error-exitcode 9
                     $<TARGET_FILE:pp_mpi_omp_cuda> ${EXT3_ARGS} --n 20000 --hilos 2 --kappa 2)
    set_tests_properties(ext3_v8_memcheck PROPERTIES LABELS "cuda;v8;ext3" TIMEOUT 600
                         PASS_REGULAR_EXPRESSION "rol=gpu.*stop_por_trabajador=OK.*estado=OK.*v1_referencia=OK")
  endif()
endif()

# Pruebas de integración en Python (V1 frente a pp_serial, V3, V4, cierre de E2, CSV y vuelta a CPU sin GPU).
find_package(Python3 COMPONENTS Interpreter QUIET)
if(Python3_FOUND)
  add_test(NAME ext3_integracion
           COMMAND ${Python3_EXECUTABLE} -m pytest -q ${PROJECT_SOURCE_DIR}/tests/integration/test_tres_niveles.py)
  set_tests_properties(ext3_integracion PROPERTIES LABELS "ext3" TIMEOUT 900
                       ENVIRONMENT "PP_BIN_DIR=${CMAKE_BINARY_DIR}/src/backends")
endif()
