// T19,T20 | Responsable: David | Piezas comunes de los ejecutables MPI (contrato docs/contratos.md).
#include "mpi_comun.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "progreso.hpp"
#include "simulacion.hpp"

namespace mpi_pi {

namespace {
const char* nombre_nivel(int nivel) {
    switch (nivel) {
        case MPI_THREAD_SINGLE: return "MPI_THREAD_SINGLE";
        case MPI_THREAD_FUNNELED: return "MPI_THREAD_FUNNELED";
        case MPI_THREAD_SERIALIZED: return "MPI_THREAD_SERIALIZED";
        case MPI_THREAD_MULTIPLE: return "MPI_THREAD_MULTIPLE";
        default: return "desconocido";
    }
}

// E2, su variante con trabajador GPU (T41, mpi_dinamico_gpu) y el ejecutable de tres niveles (T54/T55,
// mpi_omp_cuda, que también reparte con la cola E2) informan bloques en lugar de intervalos.
bool es_dinamico(const std::string& backend) {
    return backend.rfind("mpi_dinamico", 0) == 0 || backend == "mpi_omp_cuda";
}

const char* entorno_o(const char* nombre, const char* defecto) {
    const char* e = std::getenv(nombre);
    return (e && *e) ? e : defecto;
}

struct Distribucion {
    int nodos = 0;
    std::string texto;               // "host:p;host:p", en orden de primer rango
    std::vector<std::string> host;   // host de cada rango (T32: nodo= en las líneas [verif] rango=)
};

// Nodos distintos y procesos por nodo. Colectiva: la llaman todos los rangos; el resultado solo es
// válido en el rango 0.
Distribucion distribucion_por_nodo(MPI_Comm comm, int rango, int procesos) {
    char nombre[MPI_MAX_PROCESSOR_NAME] = {};
    int largo = 0;
    MPI_Get_processor_name(nombre, &largo);
    std::vector<char> todos(rango == 0 ? static_cast<size_t>(procesos) * MPI_MAX_PROCESSOR_NAME : 0);
    MPI_Gather(nombre, MPI_MAX_PROCESSOR_NAME, MPI_CHAR, todos.data(), MPI_MAX_PROCESSOR_NAME, MPI_CHAR, 0, comm);
    Distribucion d;
    if (rango != 0) return d;
    std::vector<std::pair<std::string, int>> cuenta;
    for (int r = 0; r < procesos; ++r) {
        const std::string host(&todos[static_cast<size_t>(r) * MPI_MAX_PROCESSOR_NAME]);
        d.host.push_back(host);
        auto it = std::find_if(cuenta.begin(), cuenta.end(), [&](const auto& c) { return c.first == host; });
        if (it == cuenta.end()) cuenta.emplace_back(host, 1);
        else ++it->second;
    }
    for (const auto& [host, p] : cuenta) d.texto += (d.texto.empty() ? "" : ";") + host + ":" + std::to_string(p);
    d.nodos = static_cast<int>(cuenta.size());
    return d;
}

// Segundos con microsegundos, sin notación científica (las líneas [verif] se leen con k=v).
std::string segundos(double s) {
    char buf[32];
    std::snprintf(buf, sizeof buf, "%.6f", s);
    return buf;
}
}  // namespace

bool usa_openmp(const std::string& backend) { return backend == "hibrido" || backend == "mpi_omp_cuda"; }

FuncionEscenario escenario_del_modelo(const pp::Configuracion& cfg) {
    const pp::Parametros params = cfg.params;
    const std::uint64_t clave = pp::derivar_clave(cfg.semilla, cfg.config_id);
    const std::uint64_t base = cfg.config_id * cfg.n;  // índice global i = c*N + j
    return [=](std::uint64_t j, pp::Acumulador& acc) { acc.agregar(pp::simular_escenario(params, clave, base + j)); };
}

int ejecutar_mpi(int argc, char** argv, const char* backend, const Esquema& esquema, const Preparacion& preparar) {
    int provisto = 0;
    if (MPI_Init_thread(&argc, &argv, MPI_THREAD_FUNNELED, &provisto) != MPI_SUCCESS) return 2;
    int rango = 0, procesos = 1;
    MPI_Comm_rank(MPI_COMM_WORLD, &rango);
    MPI_Comm_size(MPI_COMM_WORLD, &procesos);

    pp::Configuracion cfg;
    cfg.backend = backend;
    try {
        if (!pp::parsear_argumentos(argc, argv, cfg)) {  // --ayuda
            MPI_Finalize();
            return 0;
        }
    } catch (const std::exception& e) {
        if (rango == 0) std::cerr << "error: " << e.what() << '\n';
        MPI_Finalize();
        return 2;
    }
    cfg.backend = backend;  // la etiqueta la fija el ejecutable, no el archivo de configuración
    pp::fijar_rango_progreso(rango);  // las líneas [prog] de MPI llevan rango= (solo con --progreso)

    // El híbrido y el de tres niveles llaman a MPI solo desde el hilo principal (los hilos OpenMP nunca
    // lo hacen): exigen al menos MPI_THREAD_FUNNELED.
    if (usa_openmp(cfg.backend) && provisto < MPI_THREAD_FUNNELED) {
        if (rango == 0)
            std::cerr << "error: MPI concedió " << nombre_nivel(provisto) << " y " << cfg.backend
                      << " exige MPI_THREAD_FUNNELED\n";
        MPI_Finalize();
        return 2;
    }

    int codigo = 0;
    try {
        const FuncionEscenario escenario = escenario_del_modelo(cfg);
        const Distribucion dist = distribucion_por_nodo(MPI_COMM_WORLD, rango, procesos);
        if (preparar) preparar(MPI_COMM_WORLD, cfg);  // fuera del tiempo medido (contexto CUDA, grilla)

        MPI_Barrier(MPI_COMM_WORLD);
        const double t0 = MPI_Wtime();
        pp::Acumulador local;
        const ResumenRango res = esquema(MPI_COMM_WORLD, cfg, escenario, local);
        const double t_esquema = MPI_Wtime() - t0;  // T32: cómputo + esperas y mensajes del esquema

        // Una sola colectiva: k, n y los bins se suman en el rango 0 (contrato §3).
        std::vector<std::uint64_t> en(2 + pp::NBINS), fuera(2 + pp::NBINS, 0);
        en[0] = local.k;
        en[1] = local.n;
        std::copy(local.hist.begin(), local.hist.end(), en.begin() + 2);
        MPI_Reduce(en.data(), fuera.data(), 2 + pp::NBINS, MPI_UINT64_T, MPI_SUM, 0, MPI_COMM_WORLD);
        const double tiempo = MPI_Wtime() - t0;

        constexpr int NU = 10;
        const std::uint64_t mio[NU] = {res.inicio, res.fin, res.bloques, res.n_local, res.coherente ? 1ULL : 0ULL,
                                       res.hilos, res.msg_env, res.msg_rec, res.bytes_env, res.bytes_rec};
        std::vector<std::uint64_t> todos(rango == 0 ? NU * static_cast<size_t>(procesos) : 0);
        MPI_Gather(mio, NU, MPI_UINT64_T, todos.data(), NU, MPI_UINT64_T, 0, MPI_COMM_WORLD);
        const double tiempos_mios[2] = {res.t_computo, t_esquema};
        std::vector<double> tiempos(rango == 0 ? 2 * static_cast<size_t>(procesos) : 0);
        MPI_Gather(tiempos_mios, 2, MPI_DOUBLE, tiempos.data(), 2, MPI_DOUBLE, 0, MPI_COMM_WORLD);

        if (rango == 0) {
            pp::Acumulador g;
            g.k = fuera[0];
            g.n = fuera[1];
            std::copy(fuera.begin() + 2, fuera.end(), g.hist.begin());

            std::cout << "[verif] backend=" << cfg.backend << " procesos=" << procesos << " n_solicitado=" << cfg.n
                      << " nivel_hilos_mpi=" << nombre_nivel(provisto) << " nucleo=pp_core\n";
            if (cfg.backend == "hibrido")
                std::cout << "[verif] hibrido procesos=" << procesos << " hilos_por_proceso=" << res.hilos
                          << " nucleos_totales=" << static_cast<std::uint64_t>(procesos) * res.hilos
                          << " schedule=" << res.schedule << " OMP_PROC_BIND=" << entorno_o("OMP_PROC_BIND", "no_definida")
                          << " OMP_PLACES=" << entorno_o("OMP_PLACES", "no_definida") << '\n';
            if (cfg.backend == "mpi_omp_cuda")  // EXT3: res es el del maestro, que resume a los trabajadores
                std::cout << "[verif] tres_niveles procesos=" << procesos << " trabajadores_gpu=" << res.trabajadores_gpu
                          << " hilos_por_trabajador_cpu=" << res.hilos_trabajadores << " schedule=" << res.schedule
                          << " OMP_PROC_BIND=" << entorno_o("OMP_PROC_BIND", "no_definida")
                          << " OMP_PLACES=" << entorno_o("OMP_PLACES", "no_definida") << '\n';
            std::uint64_t suma_local = 0, msg_total = 0, bytes_total = 0;
            bool coherentes = true;
            for (int r = 0; r < procesos; ++r) {
                const std::uint64_t* t = &todos[NU * static_cast<size_t>(r)];
                const double* tt = &tiempos[2 * static_cast<size_t>(r)];
                std::cout << "[verif] rango=" << r;
                if (es_dinamico(cfg.backend)) std::cout << " bloques=" << t[2];
                else std::cout << " inicio=" << t[0] << " fin=" << t[1];
                if (usa_openmp(cfg.backend)) std::cout << " hilos=" << t[5];
                // T32: después de n_local, para no romper a quien lee hasta ese campo.
                std::cout << " n_local=" << t[3] << " nodo=" << dist.host[static_cast<size_t>(r)]
                          << " t_computo=" << segundos(tt[0]) << " t_esquema=" << segundos(tt[1])
                          << " msg_env=" << t[6] << " msg_rec=" << t[7] << " bytes_env=" << t[8]
                          << " bytes_rec=" << t[9] << '\n';
                suma_local += t[3];
                msg_total += t[6];
                bytes_total += t[8];
                coherentes = coherentes && t[4] == 1;
            }
            // Mensajes punto a punto del esquema (cada uno contado una vez, por quien lo envía) y la
            // reducción final, que es la misma en todos los esquemas: 2 + 512 enteros de 8 bytes por rango.
            std::cout << "[verif] comunicacion msg_esquema=" << msg_total << " bytes_esquema=" << bytes_total
                      << " reduccion=MPI_Reduce bytes_reduccion_por_rango=" << (2 + pp::NBINS) * sizeof(std::uint64_t)
                      << '\n';
            if (!es_dinamico(cfg.backend)) {  // intervalos contiguos, sin solape ni huecos
                std::uint64_t esperado = 0;
                for (int r = 0; r < procesos; ++r) {
                    const std::uint64_t* t = &todos[NU * static_cast<size_t>(r)];
                    if (t[0] != esperado || t[1] < t[0]) coherentes = false;
                    esperado = t[1];
                }
                if (esperado != cfg.n) coherentes = false;
            }
            std::uint64_t suma_hist = 0;
            for (std::uint64_t h : g.hist) suma_hist += h;
            const bool ok = coherentes && g.n == cfg.n && suma_local == cfg.n && suma_hist == g.n && g.k <= g.n;
            std::cout << "[verif] suma_n=" << g.n << " suma_n_rangos=" << suma_local << " suma_hist=" << suma_hist
                      << " k=" << g.k << " estado=" << (ok ? "OK" : "FALLO") << '\n';
            if (!ok) codigo = 3;

            if (cfg.verificar && ok) {  // V1: igual a la referencia secuencial, bit a bit
                pp::Acumulador ref;
                for (std::uint64_t j = 0; j < cfg.n; ++j) escenario(j, ref);
                const bool igual = ref == g;
                std::cout << "[verif] v1_referencia=" << (igual ? "OK" : "FALLO") << " k_ref=" << ref.k << '\n';
                if (!igual) codigo = 3;
            }
            std::cout << "[verif] tiempo_s=" << tiempo << '\n';

            if (codigo == 0) {
                pp::FilaResultado fila;
                fila.cfg = cfg;
                fila.acc = g;
                fila.meta = pp::capturar_metadatos();
                fila.meta.tiempo_s = tiempo;
                // En mpi_omp_cuda el rango 0 es el maestro: el CSV lleva los hilos de los trabajadores de CPU.
                fila.meta.hilos_usados =
                    static_cast<int>(cfg.backend == "mpi_omp_cuda" ? res.hilos_trabajadores : res.hilos);
                fila.meta.schedule_usado = res.schedule;
                fila.meta.procesos = procesos;
                fila.meta.nodos = dist.nodos;
                fila.meta.distribucion = dist.texto;
                // T41 y T55: grilla de los trabajadores GPU (0 = automática); vacía si ningún rango usó GPU.
                if (cfg.backend == "mpi_dinamico_gpu" || (cfg.backend == "mpi_omp_cuda" && res.trabajadores_gpu > 0)) {
                    fila.meta.bloques = cfg.bloques;
                    fila.meta.hilos_por_bloque = cfg.hilos_por_bloque;
                }
                if (!cfg.silencioso) pp::imprimir_resumen(fila);
                if (!cfg.salida.empty()) pp::escribir_csv(cfg.salida, fila);
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "error en el rango " << rango << ": " << e.what() << '\n';
        MPI_Abort(MPI_COMM_WORLD, 2);
    }
    MPI_Bcast(&codigo, 1, MPI_INT, 0, MPI_COMM_WORLD);
    MPI_Finalize();
    return codigo;
}

}  // namespace mpi_pi
