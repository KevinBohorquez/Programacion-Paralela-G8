// T54,T55 | Responsable: Lita (revisión: Ashley) | EXT3: ejecutable de tres niveles MPI + OpenMP + CUDA.
//
// pp_mpi_omp_cuda reparte la configuración con la cola dinámica E2 (maestro en el rango 0 y mensajes
// REQ/WORK/STOP de src/backends/mpi/dinamico.cpp, sin cambios) y cada trabajador procesa sus bloques WORK
// con el mejor recurso de su PC:
//   - T55, nivel GPU: el primer trabajador de cada PC con GPU lanza el kernel de EXT1 en esa GPU
//     (pp::MotorGpu); si la PC tiene varias GPU, los primeros trabajadores toman una cada uno.
//   - T54, nivel OpenMP: los demás trabajadores, y todos los de una PC sin GPU, simulan el bloque con
//     pp::ejecutar_openmp (--hilos y --schedule), que reduce k, n y el histograma entre hilos.
// Como la cola es dinámica, cada trabajador pide bloques a su ritmo y el reparto se ajusta solo a la
// diferencia de velocidad entre GPU, CPU con muchos hilos y PC distintas.
//
// Qué rango usa qué GPU (T55). Los rangos de una misma PC se agrupan con MPI_Comm_split_type
// (MPI_COMM_TYPE_SHARED; equivale a OMPI_COMM_WORLD_LOCAL_RANK pero no depende de Open MPI). Dentro de
// cada PC se cuentan solo los TRABAJADORES: en la PC del maestro la GPU la toma el primer trabajador (rango
// local 1), no el maestro, que no simula. El trabajador en la posición w usa la GPU w si w < número de GPU
// visibles (cudaGetDeviceCount, que respeta CUDA_VISIBLE_DEVICES); si no hay GPU, no hay controlador o la
// GPU no sirve (p. ej. un binario sin la arquitectura de esa GPU), ese rango vuelve a la CPU y lo informa.
//
// Equivalencia (V1/V2): CPU y GPU usan el mismo núcleo y el mismo contador Philox (include/nucleo_hd.hpp) y
// la reducción es de enteros, así que el resultado no depende de quién procesa cada bloque. Con GPU la
// igualdad bit a bit es empírica (≈ 85 % de los amax coinciden bit a bit; el criterio formal es V2, 1e-6).
//
// MPI_THREAD_FUNNELED (T54): solo el hilo principal llama a MPI; los hilos OpenMP trabajan dentro de
// ejecutar_openmp, entre un WORK y el siguiente REQ. ejecutar_mpi lo exige para este backend.
//
// Fuera del tiempo medido (ejecutar_mpi llama a preparar() antes de la barrera): la asignación de GPU, el
// contexto CUDA y la reserva de la grilla. Dentro del tiempo: la cola E2 y una comprobación final de que
// cada trabajador recibió su STOP y de que los bloques procesados son los que asignó el maestro.
//
// Líneas que imprime el rango 0 (además de las [verif] de ejecutar_mpi, docs/contratos.md):
//   [ext3] rango=<r> nodo=<host> local=<l> rol=maestro|gpu|cpu [dispositivo=<d> gpu=<nombre>;cc=..;sm=..] [motivo=<texto>]
//   [ext3] procesos=<P> nodos=<K> trabajadores_gpu=<G> trabajadores_cpu=<C> cuda_compilado=<0|1>
//   [ext3] trabajadores=<W> stop_recibidos=<S> bloques_maestro=<B> bloques_trabajadores=<B'> stop_por_trabajador=OK|FALLO
#include <mpi.h>
#include <omp.h>

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "motor_gpu.hpp"
#include "mpi_dinamico.hpp"
#include "openmp.hpp"
#include "simulacion.hpp"

namespace {

enum Rol : int { MAESTRO = 0, CPU = 1, GPU = 2 };

const char* nombre_rol(int rol) {
    switch (rol) {
        case MAESTRO: return "maestro";
        case GPU: return "gpu";
        default: return "cpu";
    }
}

constexpr int LARGO = 256;  // textos que viajan en las colectivas (nodo, descripción de la GPU, motivo)

// Estado de ESTE rango (un proceso = un rango), armado en preparar() y usado por el esquema.
struct Estado {
    Rol rol = CPU;
    int dispositivo = -1;                 // GPU asignada (-1 = ninguna)
    std::unique_ptr<pp::MotorGpu> motor;  // solo si rol == GPU
    std::uint64_t trabajadores_gpu = 0;   // en el rango 0: rangos que usan GPU en todo el clúster
};
Estado estado;

void copiar(char* destino, const std::string& texto) {
    std::strncpy(destino, texto.c_str(), LARGO - 1);
    destino[LARGO - 1] = '\0';
}

// Decide el rol de cada rango, crea el motor GPU donde toca e imprime la asignación (rango 0).
void preparar(MPI_Comm comm, const pp::Configuracion& cfg) {
    int rango = 0, procesos = 1;
    MPI_Comm_rank(comm, &rango);
    MPI_Comm_size(comm, &procesos);
    const bool maestro = procesos > 1 && rango == 0;  // con un solo proceso, el rango 0 es el trabajador

    // Rangos de esta PC, en orden de rango global, y cuántos trabajadores hay antes que este en ella.
    MPI_Comm nodo = MPI_COMM_NULL;
    MPI_Comm_split_type(comm, MPI_COMM_TYPE_SHARED, rango, MPI_INFO_NULL, &nodo);
    int local = 0, en_nodo = 1;
    MPI_Comm_rank(nodo, &local);
    MPI_Comm_size(nodo, &en_nodo);
    const int soy_trabajador = maestro ? 0 : 1;
    std::vector<int> trabajadores_nodo(static_cast<size_t>(en_nodo), 0);
    MPI_Allgather(&soy_trabajador, 1, MPI_INT, trabajadores_nodo.data(), 1, MPI_INT, nodo);
    MPI_Comm_free(&nodo);
    const int posicion = static_cast<int>(std::count(trabajadores_nodo.begin(), trabajadores_nodo.begin() + local, 1));

    std::string motivo;
    std::string descripcion;
    estado.rol = maestro ? MAESTRO : CPU;
    if (!maestro) {
        const int gpus = pp::gpus_visibles(motivo);
        if (posicion < gpus) {
            try {
                estado.motor = pp::crear_motor_gpu(posicion, cfg.bloques, cfg.hilos_por_bloque);
                estado.rol = GPU;
                estado.dispositivo = posicion;
                descripcion = estado.motor->descripcion();
                motivo.clear();
            } catch (const std::exception& e) {
                motivo = std::string("la GPU ") + std::to_string(posicion) + " no se pudo usar, vuelve a la CPU: " + e.what();
            }
        } else if (gpus == 1) {
            motivo = "la GPU de esta PC la usa un trabajador anterior";
        } else if (gpus > 1) {
            motivo = "las " + std::to_string(gpus) + " GPU de esta PC las usan trabajadores anteriores";
        }
        if (estado.rol == CPU && cfg.hilos > 0) omp_set_num_threads(cfg.hilos);
    }

    // Asignación de todos los rangos al rango 0, para el log y para T55 (rango -> dispositivo).
    char nombre[MPI_MAX_PROCESSOR_NAME] = {};
    int largo_nombre = 0;
    MPI_Get_processor_name(nombre, &largo_nombre);
    const int mios[3] = {static_cast<int>(estado.rol), local, estado.dispositivo};
    char textos[3 * LARGO] = {};
    copiar(textos, nombre);
    copiar(textos + LARGO, descripcion);
    copiar(textos + 2 * LARGO, motivo);
    const size_t p = static_cast<size_t>(procesos);
    std::vector<int> enteros(rango == 0 ? 3 * p : 0);
    std::vector<char> todos(rango == 0 ? 3 * LARGO * p : 0);
    MPI_Gather(mios, 3, MPI_INT, enteros.data(), 3, MPI_INT, 0, comm);
    MPI_Gather(textos, 3 * LARGO, MPI_CHAR, todos.data(), 3 * LARGO, MPI_CHAR, 0, comm);
    if (rango != 0) return;

    std::vector<std::string> nodos;
    std::uint64_t gpu = 0, cpu = 0;
    for (size_t r = 0; r < p; ++r) {
        const int rol = enteros[3 * r];
        const char* t = &todos[3 * LARGO * r];
        const std::string host(t), desc(t + LARGO), mot(t + 2 * LARGO);
        if (std::find(nodos.begin(), nodos.end(), host) == nodos.end()) nodos.push_back(host);
        gpu += rol == GPU;
        cpu += rol == CPU;
        std::cout << "[ext3] rango=" << r << " nodo=" << host << " local=" << enteros[3 * r + 1] << " rol=" << nombre_rol(rol);
        if (rol == GPU) std::cout << " dispositivo=" << enteros[3 * r + 2] << ' ' << desc;  // desc = "gpu=...;cc=..."
        if (!mot.empty()) std::cout << " motivo=" << mot;
        std::cout << '\n';
    }
    std::cout << "[ext3] procesos=" << procesos << " nodos=" << nodos.size() << " trabajadores_gpu=" << gpu
              << " trabajadores_cpu=" << cpu << " cuda_compilado=" << (pp::motor_gpu_compilado() ? 1 : 0) << '\n';
    estado.trabajadores_gpu = gpu;
}

mpi_pi::ResumenRango esquema_tres_niveles(MPI_Comm comm, const pp::Configuracion& cfg,
                                          const mpi_pi::FuncionEscenario& /*escenario*/, pp::Acumulador& local) {
    int rango = 0, procesos = 1;
    MPI_Comm_rank(comm, &rango);
    MPI_Comm_size(comm, &procesos);

    const pp::Parametros params = cfg.params;
    const std::uint64_t clave = pp::derivar_clave(cfg.semilla, cfg.config_id);
    mpi_pi::FuncionBloque bloque;
    if (estado.rol == GPU) {  // T55: un lanzamiento del kernel por bloque WORK, sobre la grilla ya reservada
        pp::MotorGpu* motor = estado.motor.get();
        const std::uint64_t base = cfg.config_id * cfg.n;  // índice global i = c*N + j
        bloque = [motor, params, clave, base](std::uint64_t i0, std::uint64_t i1, pp::Acumulador& acc) {
            acc.combinar(motor->simular(params, clave, base + i0, i1 - i0));
        };
    } else {  // T54: OpenMP sobre el bloque, con reducción de k, n e histograma entre hilos
        bloque = [&cfg, params, clave](std::uint64_t i0, std::uint64_t i1, pp::Acumulador& acc) {
            acc.combinar(pp::ejecutar_openmp(params, clave, cfg.config_id, cfg.n, i0, i1, cfg.hilos, cfg.schedule));
        };
    }
    mpi_pi::ResumenRango res = mpi_pi::esquema_dinamico_bloques(comm, cfg, bloque, local);

    // Llegar aquí siendo trabajador significa que el bucle de E2 terminó al recibir STOP.
    const bool trabajador = !(procesos > 1 && rango == 0);
    if (estado.rol == CPU) {
        res.hilos = static_cast<std::uint64_t>(pp::hilos_efectivos());
        res.schedule = pp::schedule_actual();
    }
    if (estado.rol == GPU && !cfg.silencioso)
        std::cerr << "[gpu] rango=" << rango << " dispositivo=" << estado.dispositivo << " bloques_cola=" << res.bloques
                  << " n_local=" << res.n_local
                  << " grilla=" << estado.motor->bloques() << "x" << estado.motor->hilos_por_bloque()
                  << " lanzamientos=" << estado.motor->lanzamientos() << " " << estado.motor->descripcion() << '\n';

    // Comprobación de cierre: un STOP por trabajador y bloques procesados = bloques asignados.
    const std::uint64_t mio[4] = {static_cast<std::uint64_t>(estado.rol), res.hilos, res.bloques,
                                  trabajador ? 1ULL : 0ULL};
    char schedule[32] = {};
    std::strncpy(schedule, res.schedule.c_str(), sizeof schedule - 1);
    const size_t p = static_cast<size_t>(procesos);
    std::vector<std::uint64_t> todos(rango == 0 ? 4 * p : 0);
    std::vector<char> schedules(rango == 0 ? sizeof schedule * p : 0);
    MPI_Gather(mio, 4, MPI_UINT64_T, todos.data(), 4, MPI_UINT64_T, 0, comm);
    MPI_Gather(schedule, sizeof schedule, MPI_CHAR, schedules.data(), sizeof schedule, MPI_CHAR, 0, comm);
    if (rango != 0) return res;

    std::uint64_t trabajadores = 0, stops = 0, bloques_trabajadores = 0, hilos_cpu = 0;
    std::string schedule_cpu;
    for (size_t r = 0; r < p; ++r) {
        const std::uint64_t* t = &todos[4 * r];
        if (t[0] == CPU) {
            hilos_cpu = std::max(hilos_cpu, t[1]);
            if (schedule_cpu.empty()) schedule_cpu = &schedules[sizeof schedule * r];
        }
        if (procesos > 1 && r == 0) continue;  // el maestro
        ++trabajadores;
        stops += t[3];
        bloques_trabajadores += t[2];
    }
    const std::uint64_t bloques_maestro = res.bloques;  // con un solo proceso: el bloque único [0, N)
    const bool ok = stops == trabajadores && bloques_trabajadores == bloques_maestro;
    std::cout << "[ext3] trabajadores=" << trabajadores << " stop_recibidos=" << stops << " bloques_maestro=" << bloques_maestro
              << " bloques_trabajadores=" << bloques_trabajadores << " stop_por_trabajador=" << (ok ? "OK" : "FALLO") << '\n';
    if (!ok) res.coherente = false;  // ejecutar_mpi lo convierte en estado=FALLO y código 3

    // El rango 0 resume a los trabajadores para el CSV: hilos y schedule de los trabajadores de CPU
    // (1 y vacío si todos usaron GPU) y cuántos rangos usaron GPU (decide si se escribe la grilla).
    // res.hilos sigue siendo el del propio rango 0 (1 en el maestro) para su línea [verif].
    res.hilos_trabajadores = hilos_cpu > 0 ? hilos_cpu : 1;
    res.schedule = schedule_cpu;
    res.trabajadores_gpu = estado.trabajadores_gpu;
    return res;
}

}  // namespace

int main(int argc, char** argv) {
    const int codigo = mpi_pi::ejecutar_mpi(argc, argv, "mpi_omp_cuda", esquema_tres_niveles, preparar);
    // La memoria de la GPU se libera aquí, antes de que el runtime de CUDA se descargue al salir del
    // proceso (destruir el motor durante la destrucción de estáticos dejaría cudaFree sin efecto).
    estado.motor.reset();
    return codigo;
}
