// T54 | Responsable: Lita (revisión: Ashley) | Motor GPU vacío de pp_mpi_omp_cuda (EXT3) para compilar
// sin CUDA: nunca hay GPU, así que todos los trabajadores procesan sus bloques en la CPU con OpenMP.
#include <stdexcept>
#include <string>

#include "motor_gpu.hpp"

namespace pp {

bool motor_gpu_compilado() { return false; }

int gpus_visibles(std::string& motivo) {
    motivo = "compilado sin CUDA (-DPP_BUILD_CUDA=OFF)";
    return 0;
}

std::unique_ptr<MotorGpu> crear_motor_gpu(int /*dispositivo*/, int /*bloques*/, int /*hilos_por_bloque*/) {
    throw std::runtime_error("pp_mpi_omp_cuda se compiló sin CUDA (-DPP_BUILD_CUDA=OFF)");
}

}  // namespace pp
