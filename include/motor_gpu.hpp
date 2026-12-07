// T54,T55 | Responsable: Lita (revisión: Ashley) | Motor de bloques en GPU del ejecutable de tres
// niveles pp_mpi_omp_cuda (EXT3).
//
// Esta cabecera no depende de CUDA. Tiene dos implementaciones y el ejecutable enlaza una sola:
//   - src/backends/cuda/motor_gpu.cpp (con -DPP_BUILD_CUDA=ON): usa pp::MotorCuda de EXT1/EXT2;
//   - src/backends/tres_niveles/motor_gpu_vacio.cpp (sin CUDA): no hay GPU, todos los trabajadores
//     usan la CPU. Así pp_mpi_omp_cuda compila y corre en la imagen pp-g8 y en la CI, que no traen CUDA.
#pragma once

#include <cstdint>
#include <memory>
#include <string>

#include "resultados.hpp"
#include "simulacion.hpp"

namespace pp {

// Simula bloques de escenarios en UNA GPU con la grilla y los buffers reservados al crearlo.
class MotorGpu {
public:
    virtual ~MotorGpu() = default;

    // Escenarios globales [base, base + n) en la GPU: k, n e histograma de 512 clases.
    virtual Acumulador simular(const Parametros& p, uint64_t clave, uint64_t base, uint64_t n) = 0;

    // "gpu=<nombre>;cc=<x.y>;sm=<n>;cuda_rt=<x.y>;driver=<x.y>" de la GPU de este motor
    virtual std::string descripcion() const = 0;
    virtual int bloques() const = 0;           // grilla efectiva (resuelve --bloques 0)
    virtual int hilos_por_bloque() const = 0;
    virtual int lanzamientos() const = 0;      // lanzamientos del kernel acumulados
};

// true si este ejecutable se compiló con la extensión CUDA.
bool motor_gpu_compilado();

// GPU utilizables por este proceso (respeta CUDA_VISIBLE_DEVICES). No lanza: sin CUDA, sin controlador
// o sin GPU devuelve 0 y deja el motivo en `motivo`.
int gpus_visibles(std::string& motivo);

// Crea el contexto CUDA en `dispositivo` con espera bloqueante (el hilo que espera al kernel duerme y
// deja libre su núcleo) y reserva la grilla. Lanza std::runtime_error si no se puede usar esa GPU
// (p. ej. un binario compilado para otra arquitectura); quien llama vuelve entonces a la CPU.
std::unique_ptr<MotorGpu> crear_motor_gpu(int dispositivo, int bloques, int hilos_por_bloque);

}  // namespace pp
