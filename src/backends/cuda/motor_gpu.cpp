// T55 | Responsable: Lita (revisión: Ashley) | Motor GPU de pp_mpi_omp_cuda (EXT3) sobre pp::MotorCuda.
//
// Cada trabajador que usa GPU crea UN motor al preparar el rango (antes del tiempo medido): fija su
// dispositivo, crea el contexto con espera bloqueante y reserva la grilla. Después lanza el kernel de
// EXT1 una vez por bloque WORK de la cola E2, sin volver a reservar memoria.
#include <memory>
#include <string>

#include "cuda.hpp"
#include "motor_gpu.hpp"

namespace pp {

namespace {

class MotorGpuCuda final : public MotorGpu {
public:
    MotorGpuCuda(int dispositivo, int bloques, int hilos_por_bloque) {
        inicializar_cuda(/*espera_bloqueante=*/true, dispositivo);
        motor_ = std::make_unique<MotorCuda>(bloques, hilos_por_bloque);
        descripcion_ = descripcion_gpu();
    }

    Acumulador simular(const Parametros& p, uint64_t clave, uint64_t base, uint64_t n) override {
        return motor_->simular(p, clave, base, n);
    }
    std::string descripcion() const override { return descripcion_; }
    int bloques() const override { return motor_->bloques(); }
    int hilos_por_bloque() const override { return motor_->hilos_por_bloque(); }
    int lanzamientos() const override { return motor_->lanzamientos(); }

private:
    std::unique_ptr<MotorCuda> motor_;
    std::string descripcion_;
};

}  // namespace

bool motor_gpu_compilado() { return true; }

int gpus_visibles(std::string& motivo) { return contar_gpus(&motivo); }

std::unique_ptr<MotorGpu> crear_motor_gpu(int dispositivo, int bloques, int hilos_por_bloque) {
    return std::make_unique<MotorGpuCuda>(dispositivo, bloques, hilos_por_bloque);
}

}  // namespace pp
