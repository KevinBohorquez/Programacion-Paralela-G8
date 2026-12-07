// T19,T20 | Responsable: David | Piezas comunes de los ejecutables MPI (contrato docs/contratos.md).
#pragma once

#include <mpi.h>

#include <cstdint>
#include <functional>
#include <string>

#include "resultados.hpp"

namespace mpi_pi {

// Procesa el escenario de índice local j (0 <= j < N) de la configuración y lo suma en el acumulador.
// El índice global que recibe el núcleo es config_id * N + j (contrato §1).
using FuncionEscenario = std::function<void(std::uint64_t j, pp::Acumulador&)>;

// Resumen de lo que hizo un rango, para el log de verificación.
struct ResumenRango {
    std::uint64_t inicio = 0;
    std::uint64_t fin = 0;
    std::uint64_t bloques = 0;
    std::uint64_t n_local = 0;
    std::uint64_t hilos = 1;     // hilos OpenMP efectivos de este rango (1 si no hay OpenMP)
    std::string schedule;        // schedule efectivo de este rango (vacío si no hay OpenMP)
    bool coherente = true;
    // T32: tiempo de este rango simulando escenarios (s, MPI_Wtime) y mensajes punto a punto del esquema
    // (E1: ninguno; E2: REQ/WORK/STOP). La reducción final (MPI_Reduce) se informa aparte.
    double t_computo = 0.0;
    std::uint64_t msg_env = 0;
    std::uint64_t msg_rec = 0;
    std::uint64_t bytes_env = 0;
    std::uint64_t bytes_rec = 0;
    // Solo en el rango 0 de mpi_omp_cuda (EXT3), que es el maestro y resume a los trabajadores para el CSV:
    std::uint64_t trabajadores_gpu = 0;     // rangos que usaron GPU
    std::uint64_t hilos_trabajadores = 0;   // hilos de cada trabajador de CPU (1 si todos usaron GPU)
};

// Esquema de reparto: procesa su parte y devuelve el acumulador local y su resumen.
using Esquema = std::function<ResumenRango(MPI_Comm, const pp::Configuracion&, const FuncionEscenario&, pp::Acumulador&)>;

// Preparación por rango ANTES del tiempo medido (T54/T55): la llaman todos los rangos, después de leer
// la configuración y antes de la barrera que abre la medición. El ejecutable de tres niveles la usa para
// decidir qué rango usa cada GPU, crear el contexto CUDA y reservar la grilla fuera del tiempo.
using Preparacion = std::function<void(MPI_Comm, const pp::Configuracion&)>;

// Escenario del modelo: llama a pp::simular_escenario con la clave de (semilla, config_id).
FuncionEscenario escenario_del_modelo(const pp::Configuracion& cfg);

// Backends cuyos rangos usan hilos OpenMP: exigen MPI_THREAD_FUNNELED (solo el hilo principal llama a MPI).
bool usa_openmp(const std::string& backend);

// Punto de entrada común: MPI_Init_thread, configuración, preparación opcional, esquema, reducción,
// verificación y CSV. Devuelve el código de salida del contrato §5.
int ejecutar_mpi(int argc, char** argv, const char* backend, const Esquema& esquema, const Preparacion& preparar = {});

}  // namespace mpi_pi
