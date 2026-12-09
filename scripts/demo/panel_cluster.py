#!/usr/bin/env python3
# T51 | Demo en vivo del clúster desde la terminal de master.
"""Panel de la demo del clúster en la terminal, al estilo de btop.

Muestra en vivo los núcleos, la memoria y la GPU de cada PC del clúster (lee /proc/stat de cada nodo
por SSH) y lanza desde un menú cada paso de la demo: comprobar el clúster, MPI E1 estático,
MPI E2 dinámico, E1 frente a E2, tres niveles (MPI + OpenMP + GPU), híbrido MPI + OpenMP y los
resultados medidos. Al terminar cada corrida dibuja el trabajo y el tiempo de cada rango, el
reparto por PC y la comparación E1/E2. Todo lo que se ejecuta queda en un log (T51).

Solo usa la biblioteca estándar de Python 3 (curses). Uso en master, como mpiuser, en ClusterLab:
    . ~/.pp_lab; cd ~/pp
    python3 scripts/demo/panel_cluster.py
Prueba en una sola máquina (sin SSH ni --host; los tres recuadros leen la CPU local):
    python3 scripts/demo/panel_cluster.py --local --b build/docker/src/backends --g build/docker/src/backends

Teclas: ↑/↓ y Enter, o el número de cada opción · + / − cambia N · p cambia los procesos ·
k detiene la corrida · l muestra la salida completa · q sale.
"""
from __future__ import annotations

import argparse
import collections
import csv
import curses
import datetime
import glob
import locale
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
NS = [5_000_000, 10_000_000, 20_000_000, 50_000_000, 100_000_000]
PROCESOS = [4, 8, 16]
REPARTO_3PC = {2: (1, 0, 1), 4: (2, 1, 1), 8: (3, 3, 2), 16: (6, 6, 4)}  # el de la guía (bloque E)
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BRAILLE_IZQ = (0x40, 0x04, 0x02, 0x01)  # de abajo hacia arriba
BRAILLE_DER = (0x80, 0x20, 0x10, 0x08)
BLOQUES_V = " ▁▂▃▄▅▆▇█"

MONITOR = r"""echo "@host $(hostname)"; echo "@cpu $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2)"
while :; do grep '^cpu' /proc/stat; echo "@load $(cut -d' ' -f1-3 /proc/loadavg)"
  awk '/^MemTotal|^MemAvailable/{print "@"$1" "$2}' /proc/meminfo; echo "@@"; sleep 0.5; done"""


# ----------------------------------------------------------------------------- datos en vivo
class Monitor(threading.Thread):
    """Lee /proc/stat de un nodo (local o por SSH) y calcula el uso por CPU."""

    def __init__(self, alias, remoto):
        super().__init__(daemon=True)
        self.alias, self.remoto = alias, remoto
        self.host, self.cpu = alias, ""
        self.uso, self.total = [], 0.0
        self.hist = collections.deque(maxlen=400)
        self.mem = (0.0, 0.0)
        self.carga = ""
        self.ok, self.error = False, "conectando…"
        self.vivo = True
        self.proc = None

    def run(self):
        while self.vivo:
            cmd = (["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", self.alias, MONITOR] if self.remoto
                   else ["bash", "-c", MONITOR])
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            except OSError as e:
                self.ok, self.error = False, str(e)
                time.sleep(3)
                continue
            previo, cuadro = {}, []
            for linea in self.proc.stdout:
                if not self.vivo:
                    break
                linea = linea.rstrip("\n")
                if linea == "@@":
                    previo = self._procesar(cuadro, previo)
                    cuadro = []
                elif linea.startswith("@host "):
                    self.host = linea[6:].strip() or self.alias
                elif linea.startswith("@cpu "):
                    self.cpu = " ".join(linea[5:].split())
                else:
                    cuadro.append(linea)
            self.ok, self.error = False, "sin conexión (SSH)"
            if self.vivo:
                time.sleep(2)

    def _procesar(self, cuadro, previo):
        actual, usos, total = {}, {}, None
        mem_total = mem_disp = 0.0
        for l in cuadro:
            p = l.split()
            if not p:
                continue
            if p[0].startswith("cpu"):
                v = [int(x) for x in p[1:9]]
                actual[p[0]] = (sum(v), v[3] + v[4])
            elif p[0] == "@load":
                self.carga = " ".join(p[1:4])
            elif p[0] == "@MemTotal:":
                mem_total = float(p[1]) / 1048576
            elif p[0] == "@MemAvailable:":
                mem_disp = float(p[1]) / 1048576
        for k, (t, i) in actual.items():
            if k in previo:
                dt, di = t - previo[k][0], i - previo[k][1]
                u = 0.0 if dt <= 0 else max(0.0, min(1.0, 1 - di / dt))
                if k == "cpu":
                    total = u
                else:
                    usos[int(k[3:])] = u
        if total is not None:
            self.uso = [usos[i] for i in sorted(usos)]
            self.total = total
            self.hist.append(total)
            self.ok, self.error = True, ""
        if mem_total:
            self.mem = (mem_total - mem_disp, mem_total)
        return actual

    def detener(self):
        self.vivo = False
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


class MonitorGPU(threading.Thread):
    """Uso de la GPU de master con nvidia-smi (en WSL está en /usr/lib/wsl/lib)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.exe = shutil.which("nvidia-smi") or ("/usr/lib/wsl/lib/nvidia-smi"
                                                  if os.path.exists("/usr/lib/wsl/lib/nvidia-smi") else None)
        self.nombre, self.uso, self.mem = "", 0.0, (0.0, 0.0)
        self.hist = collections.deque(maxlen=400)
        self.proc = None

    def run(self):
        if not self.exe:
            return
        try:
            self.proc = subprocess.Popen([self.exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                                          "--format=csv,noheader,nounits", "-lms", "500"],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            self.exe = None
            return
        for linea in self.proc.stdout:
            p = [x.strip() for x in linea.split(",")]
            if len(p) >= 4:
                try:
                    self.nombre = p[0].replace("NVIDIA GeForce ", "")
                    self.uso = float(p[1]) / 100
                    self.mem = (float(p[2]) / 1024, float(p[3]) / 1024)
                    self.hist.append(self.uso)
                except ValueError:
                    pass

    def detener(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


# ----------------------------------------------------------------------------- corridas
class Corrida:
    def __init__(self, clave, titulo, cmd, env, log, ocupa=None):
        self.clave, self.titulo, self.cmd, self.env, self.log = clave, titulo, cmd, env, log
        self.ocupa = ocupa or {}  # alias -> texto de lo que corre allí
        self.lineas, self.rc, self.fin = [], None, None
        self.inicio = time.time()
        self.proc = None
        self.res = None
        threading.Thread(target=self._correr, daemon=True).start()

    def _correr(self):
        texto = shlex.join(self.cmd)
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(f"\n== {datetime.datetime.now():%F %T} · {self.titulo}\n$ {texto}\n")
            try:
                self.proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                             env=self.env, cwd=RAIZ)
                for linea in self.proc.stdout:
                    self.lineas.append(linea.rstrip("\n"))
                    f.write(linea)
                    f.flush()
                self.rc = self.proc.wait()
            except OSError as e:
                self.lineas.append(f"ERROR: {e}")
                self.rc = 127
            f.write(f"[codigo_salida] {self.rc} · {time.time() - self.inicio:.2f} s de pared\n")
        self.res = analizar(self.lineas)
        self.fin = time.time()

    @property
    def activa(self):
        return self.fin is None

    def detener(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def analizar(lineas):
    r = {"rangos": [], "roles": {}, "tiempo": None, "k": None, "estado": None, "v1": None, "nodos": []}
    for l in lineas:
        if l.startswith("[verif] rango="):
            r["rangos"].append(dict(re.findall(r"(\w+)=(\S+)", l)))
        elif l.startswith("[ext3] rango="):
            m = re.search(r"rango=(\d+) .*rol=(\w+)", l)
            g = re.search(r"gpu=([^;]+)", l)
            if m:
                r["roles"][m.group(1)] = (m.group(2), g.group(1).replace("NVIDIA GeForce ", "") if g else "")
        elif l.startswith("[verif] suma_n="):
            d = dict(re.findall(r"(\w+)=(\S+)", l))
            r["k"], r["estado"] = d.get("k"), d.get("estado")
        elif l.startswith("[verif] v1_referencia="):
            r["v1"] = l.split("=")[1].split()[0]
        elif l.startswith("[verif] tiempo_s="):
            r["tiempo"] = float(l.split("=")[1])
        elif re.fullmatch(r"[A-Za-z0-9._-]+", l.strip() or "-") and not l.startswith("["):
            r["nodos"].append(l.strip())
    return r


# ----------------------------------------------------------------------------- dibujo
class Lienzo:
    """Escribe en curses y guarda una copia en texto (para --captura)."""

    def __init__(self, scr):
        self.scr = scr
        self.h, self.w = scr.getmaxyx()
        self.buf = [[" "] * self.w for _ in range(self.h)]

    def put(self, y, x, texto, attr=0):
        if y < 0 or y >= self.h or x >= self.w:
            return
        if x < 0:
            texto, x = texto[-x:], 0
        texto = texto[: self.w - x]
        if y == self.h - 1 and x + len(texto) >= self.w:
            texto = texto[: self.w - x - 1]
        try:
            self.scr.addstr(y, x, texto, attr)
        except curses.error:
            pass
        for i, c in enumerate(texto):
            self.buf[y][x + i] = c

    def texto(self):
        return "\n".join("".join(f).rstrip() for f in self.buf)


class Colores:
    def __init__(self):
        curses.start_color()
        try:
            curses.use_default_colors()
            fondo = -1
        except curses.error:
            fondo = curses.COLOR_BLACK
        ricos = curses.COLORS >= 256
        self._n = 1

        def par(fg256, fg8):
            curses.init_pair(self._n, fg256 if ricos else fg8, fondo)
            a = curses.color_pair(self._n)
            self._n += 1
            return a

        C = curses
        self.borde = par(60, C.COLOR_BLUE)
        self.titulo = par(81, C.COLOR_CYAN) | curses.A_BOLD
        self.texto = par(252, C.COLOR_WHITE)
        self.tenue = par(242, C.COLOR_WHITE) | (0 if ricos else curses.A_DIM)
        self.ok = par(78, C.COLOR_GREEN) | curses.A_BOLD
        self.mal = par(203, C.COLOR_RED) | curses.A_BOLD
        self.aviso = par(221, C.COLOR_YELLOW) | curses.A_BOLD
        self.sel = par(16, C.COLOR_BLACK) | curses.A_REVERSE | curses.A_BOLD
        self.acento = par(213, C.COLOR_MAGENTA) | curses.A_BOLD
        grad = [34, 40, 76, 112, 148, 184, 220, 214, 208, 196] if ricos else \
            [C.COLOR_GREEN] * 4 + [C.COLOR_YELLOW] * 3 + [C.COLOR_RED] * 3
        self.grad = [par(g, g) for g in grad]
        pcs = [(75, C.COLOR_CYAN), (114, C.COLOR_GREEN), (215, C.COLOR_YELLOW), (176, C.COLOR_MAGENTA)]
        self.pc = [par(a, b) | curses.A_BOLD for a, b in pcs]
        self.pc_tenue = [par(a, b) for a, b in [(31, C.COLOR_CYAN), (65, C.COLOR_GREEN), (130, C.COLOR_YELLOW),
                                                 (96, C.COLOR_MAGENTA)]]

    def nivel(self, u):
        return self.grad[max(0, min(len(self.grad) - 1, int(u * len(self.grad))))]


def caja(L, C, y, x, h, w, titulo="", color=None, derecha=""):
    color = C.borde if color is None else color
    if h < 2 or w < 4:
        return
    L.put(y, x, "╭" + "─" * (w - 2) + "╮", color)
    for i in range(1, h - 1):
        L.put(y + i, x, "│", color)
        L.put(y + i, x + w - 1, "│", color)
    L.put(y + h - 1, x, "╰" + "─" * (w - 2) + "╯", color)
    if titulo:
        L.put(y, x + 2, f" {titulo} "[: w - 4], C.titulo)
    if derecha:
        d = f" {derecha} "[: w - 6]
        L.put(y, x + w - 2 - len(d), d, C.tenue)


def barra(L, y, x, w, frac, attr, attr_vacio, lleno="█", vacio="░"):
    frac = max(0.0, min(1.0, frac))
    n = frac * w
    enteros = int(n)
    resto = " ▏▎▍▌▋▊▉"[int((n - enteros) * 8)] if enteros < w else ""
    L.put(y, x, lleno * enteros, attr)
    if enteros < w:
        if resto.strip():
            L.put(y, x + enteros, resto, attr)
            L.put(y, x + enteros + 1, vacio * (w - enteros - 1), attr_vacio)
        else:
            L.put(y, x + enteros, vacio * (w - enteros), attr_vacio)


def braille(L, C, y, x, w, h, serie):
    """Historial al estilo btop: 2 muestras por carácter y 4 niveles por fila."""
    datos = list(serie)[-2 * w:]
    datos = [0.0] * (2 * w - len(datos)) + datos
    for col in range(w):
        a, b = datos[2 * col], datos[2 * col + 1]
        for fila in range(h):
            base = (h - 1 - fila) * 4
            c = 0x2800
            for v, bits in ((a, BRAILLE_IZQ), (b, BRAILLE_DER)):
                n = max(0, min(4, int(round(v * 4 * h)) - base))
                for i in range(n):
                    c |= bits[i]
            if c != 0x2800:
                nivel = 1 - (fila / max(1, h - 1)) * 0.9 if h > 1 else max(a, b)
                L.put(y + fila, x + col, chr(c), C.nivel(min(max(a, b), nivel)))


def barras_v(L, C, y, x, w, h, usos):
    """Una barra vertical por CPU (como la sala de control), con su número debajo."""
    if not usos:
        return
    paso = 3 if len(usos) * 3 <= w else 2
    usos = usos[: max(1, w // paso)]
    for i, u in enumerate(usos):
        cx = x + i * paso
        niveles = u * h * 8
        for fila in range(h):
            n = max(0, min(8, int(round(niveles - (h - 1 - fila) * 8))))
            ch = BLOQUES_V[n]
            L.put(y + fila, cx, ch * (paso - 1) if n else "·" * (paso - 1), C.nivel(u) if n else C.tenue)
        L.put(y + h, cx, f"{i:<2d}"[: paso - 1] if paso == 3 else f"{i % 10}", C.tenue)


def corto(n):
    for d, s in ((1_000_000_000, "G"), (1_000_000, "M"), (1_000, "k")):
        if n >= d:
            v = n / d
            return f"{v:.0f}{s}" if v == int(v) or v >= 100 else f"{v:.1f}{s}"
    return str(n)


# ----------------------------------------------------------------------------- aplicación
class Panel:
    MENU = [
        ("1", "Comprobar el clúster", "hostname", "¿responden las 3 PC?"),
        ("2", "E1 · reparto estático", "e1", "tramos fijos por rango"),
        ("3", "E2 · reparto dinámico", "e2", "bloques a quien termina"),
        ("4", "E1 frente a E2", "e1e2", "las dos seguidas y comparadas"),
        ("5", "Tres niveles · MPI+OpenMP+GPU", "tres", "GPU + CPU de las 3 PC"),
        ("6", "Híbrido · MPI+OpenMP", "hibrido", "un rango por PC, hilos dentro"),
        ("7", "Resultados medidos", "medidos", "5 repeticiones por punto (H2)"),
    ]
    PISTAS = {
        "hostname": "MPI lanza un proceso en cada PC por SSH y se comunica por TCP en la red del cable. "
                    "Deben aparecer los tres nombres.",
        "e1": "Cada rango recibe un tramo fijo de N/p escenarios. Los rangos de la PC lenta tardan más; los demás "
              "terminan antes y quedan ociosos (·) esperándolos.",
        "e2": "El rango 0 solo reparte: entrega bloques de escenarios a quien termina. Las PC rápidas piden más "
              "bloques y todas acaban casi juntas.",
        "e1e2": "Corre E1 y después E2 con los mismos procesos y N. Al final, sus tiempos lado a lado: con PC "
                "distintas se espera que gane E2 (H2).",
        "tres": "La GPU de master es un trabajador más de la cola E2: toma bloques mientras los núcleos de las 3 PC "
                "toman otros. Miren la barra GPU de master.",
        "hibrido": "MPI entre PC y OpenMP dentro de cada una: un rango por PC con todos sus núcleos. El reparto entre "
                   "PC es fijo, así que la PC lenta marca el tiempo.",
        "medidos": "Tiempos medios de 5 repeticiones: E1 frente a E2 con 2 a 16 procesos, en estas PC y en el "
                   "laboratorio (PC iguales), para contrastar.",
    }

    def __init__(self, a):
        self.a = a
        self.alias = [h.strip() for h in a.hosts.split(",") if h.strip()]
        self.nucleos = [int(x) for x in a.nucleos.split(",")] if a.nucleos else [0] * len(self.alias)
        self.monitores = [Monitor(h, remoto=(not a.local and i > 0)) for i, h in enumerate(self.alias)]
        for m in self.monitores:
            m.start()
        self.gpu = MonitorGPU()
        self.gpu.start()
        self.sel, self.n, self.p = 0, a.n, a.procesos
        self.verificar = a.verificar
        self.corrida, self.historial = None, {}
        self.vista = "inicio"  # inicio | corrida | medidos | salida
        self.cola = []
        self.log = Path(a.log)
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.t1 = leer_t1(a.t1_csv)
        self.commit = os.environ.get("PP_COMMIT") or git_commit()
        self.guion = [t for t in a.guion.split(",") if t] if a.guion else []
        self.espera_hasta = 0.0

    # --- comandos
    def _mpirun(self):
        base = ["mpirun"]
        if os.geteuid() == 0:
            base.append("--allow-run-as-root")
        if self.a.local:
            base.append("--oversubscribe")
        return base + ["-x", "OMP_PROC_BIND", "-x", "OMP_PLACES", "-x", "PP_COMMIT"]

    def _env(self):
        e = dict(os.environ, OMP_PROC_BIND="false", OMP_PLACES="cores")
        e.setdefault("PP_COMMIT", self.commit)
        return e

    def _reparto(self, p):
        if len(self.alias) == 3 and p in REPARTO_3PC:
            return list(REPARTO_3PC[p])
        pesos = [max(1, n) for n in self.nucleos] if any(self.nucleos) else [1] * len(self.alias)
        r = [max(1, round(p * w / sum(pesos))) for w in pesos]
        r[0] += p - sum(r)
        return r

    def _hilos(self, i):
        return self.nucleos[i] if i < len(self.nucleos) and self.nucleos[i] else 2

    def construir(self, clave):
        b, g, cfg = self.a.b, self.a.g, self.a.config
        comun = ["--config", cfg, "--semilla", str(self.a.semilla)] + (["--verificar"] if self.verificar else [])
        mpi = self._mpirun()
        if clave == "hostname":
            if self.a.local:
                return mpi + ["-np", str(len(self.alias)), "hostname"], {h: "hostname" for h in self.alias}
            return mpi + ["--host", ",".join(f"{h}:1" for h in self.alias), "-np", str(len(self.alias)),
                          "--map-by", "node", "hostname"], {h: "hostname" for h in self.alias}
        if clave in ("e1", "e2"):
            exe = f"{b}/mpi/pp_mpi_estatico" if clave == "e1" else f"{b}/mpi/pp_mpi_dinamico"
            rep = self._reparto(self.p)
            ocupa = {h: f"{k} proc." for h, k in zip(self.alias, rep) if k}
            hosts = [] if self.a.local else ["--host", ",".join(f"{h}:{k}" for h, k in zip(self.alias, rep) if k),
                                             "--map-by", "slot"]
            return mpi + hosts + ["-np", str(self.p), exe, "--n", str(self.n)] + comun, ocupa
        if clave == "tres":
            n = max(self.n, 50_000_000)
            exe = f"{g}/tres_niveles/pp_mpi_omp_cuda"
            arg = ["--n", str(n)] + comun
            if self.a.local:
                return mpi + ["--bind-to", "none", "-np", "3", exe, "--hilos", "2"] + arg, {self.alias[0]: "3 rangos"}
            partes = mpi + ["--bind-to", "none", "--map-by", "slot"]
            ocupa = {}
            for i, h in enumerate(self.alias):
                if i == 0:
                    partes += ["-np", "3", "--host", f"{h}:3", exe, "--hilos", str(max(1, self._hilos(0) - 2))] + arg
                    ocupa[h] = "maestro+GPU+CPU"
                else:
                    partes += [":", "-np", "1", "--host", f"{h}:1", exe, "--hilos", str(self._hilos(i))] + arg
                    ocupa[h] = f"CPU {self._hilos(i)} hilos"
            return partes, ocupa
        if clave == "hibrido":
            exe = f"{b}/hybrid/pp_hibrido"
            arg = ["--n", str(self.n)] + comun
            if self.a.local:
                return mpi + ["--bind-to", "none", "-np", str(len(self.alias)), exe, "--hilos", "2"] + arg, \
                    {h: "1 rango" for h in self.alias}
            partes = mpi + ["--bind-to", "none"]
            for i, h in enumerate(self.alias):
                partes += ([":"] if i else []) + ["-np", "1", "--host", f"{h}:1", exe, "--hilos", str(self._hilos(i))] + arg
            return partes, {h: f"{self._hilos(i)} hilos" for i, h in enumerate(self.alias)}
        raise ValueError(clave)

    TITULOS = {"hostname": "Comprobar el clúster", "e1": "MPI E1 · reparto estático", "e2": "MPI E2 · reparto dinámico",
               "tres": "Tres niveles · MPI + OpenMP + GPU", "hibrido": "Híbrido · MPI + OpenMP"}

    def ejecutar(self, clave):
        if self.corrida and self.corrida.activa:
            return
        if clave == "medidos":
            self.vista = "medidos"
            return
        if clave == "e1e2":
            self.cola = ["e2"]
            clave = "e1"
        cmd, ocupa = self.construir(clave)
        self.corrida = Corrida(clave, self.TITULOS[clave], cmd, self._env(), self.log, ocupa)
        self.vista = "corrida"

    def tick(self):
        c = self.corrida
        if c and not c.activa and c.clave not in ("hostname",) and self.historial.get(c.clave) is not c:
            if c.rc == 0 and c.res and c.res["tiempo"]:
                self.historial[c.clave] = c
            if self.cola and c.rc == 0:
                siguiente = self.cola.pop(0)
                self.ejecutar(siguiente)
            else:
                self.cola = []

    # --- dibujo principal
    def dibujar(self, scr, C):
        scr.erase()
        L = Lienzo(scr)
        if L.w < 96 or L.h < 30:
            L.put(0, 0, f"Agranda la terminal o baja el zoom: mínimo 96 x 30 (ahora {L.w} x {L.h}).", C.aviso)
            scr.refresh()
            return L
        self._cabecera(L, C)
        alto_pc = 13 if L.h >= 40 else 11
        self._pcs(L, C, 1, alto_pc)
        y0 = 1 + alto_pc
        alto = L.h - y0 - 1
        ancho_menu = 44 if L.w >= 140 else 38
        self._menu(L, C, y0, 0, alto, ancho_menu)
        self._derecha(L, C, y0, ancho_menu, alto, L.w - ancho_menu)
        self._pie(L, C)
        scr.refresh()
        return L

    def _cabecera(self, L, C):
        L.put(0, 0, " " * L.w, C.sel)
        t = " PP-G8 · Monte Carlo de inundación urbana · clúster heterogéneo "
        L.put(0, 1, t, C.sel)
        der = f" N = {corto(self.n)} · {self.p} procesos · commit {self.commit[:7]} · {datetime.datetime.now():%H:%M:%S} "
        L.put(0, L.w - len(der) - 1, der, C.sel)

    def _pcs(self, L, C, y, h):
        n = len(self.monitores)
        anchos = [L.w // n] * n
        anchos[-1] += L.w - sum(anchos)
        x = 0
        ocupa = self.corrida.ocupa if self.corrida and self.corrida.activa else {}
        res = self.corrida.res if self.corrida and not self.corrida.activa and self.corrida.res else None
        for i, (m, w) in enumerate(zip(self.monitores, anchos)):
            cpu = re.sub(r"\(R\)|\(TM\)|CPU|Processor|with Radeon.*|\d+-Core|@.*", "", m.cpu).strip()
            cpu = re.sub(r"\s+", " ", cpu.replace("Intel Core", "").replace("AMD Ryzen", "Ryzen").replace("Gen ", "")).strip()
            titulo = f"{m.alias}" + (f" · {m.host}" if m.host != m.alias else "")
            derecha = ""
            if m.alias in ocupa:
                derecha = f"▶ {ocupa[m.alias]}"
            elif res and res["rangos"]:
                t = [float(r.get("t_esquema", 0)) for r in res["rangos"] if self.indice_pc(r.get("nodo")) == i]
                if t:
                    derecha = f"terminó en {max(t):.2f} s"
            caja(L, C, y, x, h, w, titulo, C.pc_tenue[i % 4], derecha)
            L.put(y, x + 3, f"{m.alias}", C.pc[i % 4])
            iw = w - 4
            if not m.ok:
                L.put(y + 2, x + 2, m.error[:iw], C.mal)
                x += w
                continue
            L.put(y + 1, x + 2, (cpu or "CPU")[: iw - 20], C.texto)
            L.put(y + 1, x + 2 + iw - 18, f"{len(m.uso):2d} CPU  carga {m.carga.split()[0] if m.carga else '-'}",
                  C.tenue)
            L.put(y + 2, x + 2, "CPU", C.titulo)
            barra(L, y + 2, x + 6, iw - 12, m.total, C.nivel(m.total), C.tenue, "■", "■")
            L.put(y + 2, x + 2 + iw - 5, f"{m.total * 100:4.0f}%", C.nivel(m.total) | curses.A_BOLD)
            gh = 3 if h >= 13 else 2
            braille(L, C, y + 3, x + 2, iw, gh, m.hist)
            bh = 3
            barras_v(L, C, y + 3 + gh, x + 2, iw, bh, m.uso)
            yy = y + 3 + gh + bh + 1
            usado, tot = m.mem
            L.put(yy, x + 2, "RAM", C.titulo)
            barra(L, yy, x + 6, max(4, iw // 2 - 8), usado / tot if tot else 0, C.acento, C.tenue, "■", "■")
            L.put(yy, x + 6 + max(4, iw // 2 - 8) + 1, f"{usado:.1f}/{tot:.0f} GB", C.tenue)
            if i == 0 and self.gpu.exe and self.gpu.nombre and yy + 1 < y + h - 1:
                L.put(yy + 1, x + 2, "GPU", C.titulo)
                barra(L, yy + 1, x + 6, max(4, iw // 2 - 8), self.gpu.uso, C.nivel(self.gpu.uso), C.tenue, "■", "■")
                L.put(yy + 1, x + 6 + max(4, iw // 2 - 8) + 1,
                      f"{self.gpu.uso * 100:3.0f}% {self.gpu.nombre}"[: iw // 2], C.nivel(self.gpu.uso))
            elif i == 0 and yy + 1 < y + h - 1:
                L.put(yy + 1, x + 2, "GPU  —", C.tenue)
            x += w

    def indice_pc(self, nodo):
        for i, m in enumerate(self.monitores):
            if nodo in (m.alias, m.host):
                return i
        return -1

    def _menu(self, L, C, y, x, h, w):
        caja(L, C, y, x, h, w, "menú")
        activa = self.corrida is not None and self.corrida.activa
        paso = 2 if h >= len(self.MENU) * 2 + 9 else 1  # compacto en terminales bajas
        for i, (k, nombre, _, desc) in enumerate(self.MENU):
            yy = y + 1 + i * paso
            sel = i == self.sel
            attr = C.sel if sel else (C.tenue if activa else C.texto)
            L.put(yy, x + 2, f" {k} {nombre} ".ljust(w - 4), attr)
            if paso == 2:
                L.put(yy + 1, x + 4, desc[: w - 6], C.tenue)
        pista = self.PISTAS.get(self.MENU[self.sel][2], "")
        ytop = y + 2 + len(self.MENU) * paso
        if pista and ytop + 3 < y + h - 6:
            L.put(ytop, x + 2, "Qué mirar", C.aviso)
            for i, linea in enumerate(envolver(pista, w - 5)[: y + h - 7 - ytop]):
                L.put(ytop + 1 + i, x + 3, linea, C.texto)
        yy = y + h - 6
        L.put(yy, x + 2, "─" * (w - 4), C.borde)
        L.put(yy + 1, x + 2, "N", C.titulo)
        L.put(yy + 1, x + 5, f"{corto(self.n):>5}", C.acento)
        L.put(yy + 1, x + 12, "escenarios  (+ / −)", C.tenue)
        L.put(yy + 2, x + 2, "p", C.titulo)
        rep = self._reparto(self.p)
        L.put(yy + 2, x + 5, f"{self.p:>5}", C.acento)
        L.put(yy + 2, x + 12, ("procesos " + "+".join(map(str, rep)) + "  (p)")[: w - 14], C.tenue)
        L.put(yy + 3, x + 2, "v", C.titulo)
        L.put(yy + 3, x + 5, f"{'sí' if self.verificar else 'no':>5}", C.acento)
        L.put(yy + 3, x + 12, "V1 en serie al final  (v)", C.tenue)

    def _derecha(self, L, C, y, x, h, w):
        if self.vista == "medidos":
            return self._medidos(L, C, y, x, h, w)
        c = self.corrida
        if c is None:
            caja(L, C, y, x, h, w, "demo")
            lineas = [
                ("Monte Carlo de inundación: millones de temporadas de lluvia independientes.", C.texto),
                ("Cada PC del clúster calcula una parte; al final MPI suma los histogramas.", C.texto),
                ("", 0),
                ("Arriba: núcleos, memoria y GPU de cada PC en vivo (leídos por SSH).", C.tenue),
                ("Elige un paso del menú con ↑/↓ y Enter, o con su número.", C.tenue),
                ("", 0),
                ("Pregunta de la demo (H2): con PC distintas, ¿qué reparto gana?", C.aviso),
                ("  E1 estático: cada rango recibe un tramo fijo de escenarios.", C.texto),
                ("  E2 dinámico: el maestro entrega bloques a quien termina primero.", C.texto),
            ]
            for i, (t, a) in enumerate(lineas):
                L.put(y + 2 + i, x + 3, t[: w - 6], a)
            return
        if self.vista == "salida":
            caja(L, C, y, x, h, w, f"salida · {c.titulo}", derecha="l para volver")
            for i, t in enumerate(c.lineas[-(h - 2):]):
                L.put(y + 1 + i, x + 2, t[: w - 4], C.texto)
            return
        if c.activa:
            return self._en_curso(L, C, y, x, h, w, c)
        return self._resultado(L, C, y, x, h, w, c)

    def _en_curso(self, L, C, y, x, h, w, c):
        caja(L, C, y, x, h, w, c.titulo, C.aviso, "k para detener")
        t = time.time() - c.inicio
        L.put(y + 2, x + 3, f"{SPIN[int(t * 10) % len(SPIN)]}  calculando…  {t:6.1f} s", C.aviso)
        cmd = shlex.join(c.cmd)
        fila = y + 4
        for trozo in [cmd[i:i + w - 8] for i in range(0, len(cmd), w - 8)][:4]:
            L.put(fila, x + 3, trozo, C.tenue)
            fila += 1
        fila += 1
        L.put(fila, x + 3, "Mira arriba cómo se llenan los núcleos de cada PC:", C.texto)
        for i, m in enumerate(self.monitores):
            fila += 1
            L.put(fila, x + 5, f"{m.alias:<8}", C.pc[i % 4])
            barra(L, fila, x + 14, max(10, w - 30), m.total, C.nivel(m.total), C.tenue)
            L.put(fila, x + 14 + max(10, w - 30) + 1, f"{m.total * 100:4.0f}%", C.nivel(m.total))
        if self.historial.get("e1") and c.clave == "e2":
            fila += 2
            L.put(fila, x + 3, f"E1 tardó {self.historial['e1'].res['tiempo']:.2f} s: ¿bajará con E2?", C.aviso)
        self._pista(L, C, y, x, h, w, c.clave)

    def _resultado(self, L, C, y, x, h, w, c):
        r = c.res
        ok = c.rc == 0 and (r["estado"] in (None, "OK"))
        caja(L, C, y, x, h, w, c.titulo, C.ok if ok else C.mal,
             f"{c.fin - c.inicio:.1f} s de pared · l: salida completa")
        if c.clave == "hostname":
            L.put(y + 2, x + 3, "Responden:" if c.rc == 0 else f"mpirun falló (código {c.rc})", C.ok if c.rc == 0 else C.mal)
            for i, nodo in enumerate(r["nodos"][:8]):
                k = self.indice_pc(nodo)
                L.put(y + 3 + i, x + 5, f"✔ {nodo}", C.pc[k % 4] if k >= 0 else C.texto)
            if c.rc != 0:
                for i, l in enumerate(c.lineas[-6:]):
                    L.put(y + 13 + i, x + 3, l[: w - 6], C.mal)
            return
        if not r["rangos"]:
            L.put(y + 2, x + 3, f"La corrida terminó con código {c.rc} y sin la salida esperada:", C.mal)
            for i, l in enumerate(c.lineas[-(h - 5):]):
                L.put(y + 3 + i, x + 3, l[: w - 6], C.texto)
            return
        tiempo = r["tiempo"] or 0
        fila = y + 1
        L.put(fila, x + 3, f"{tiempo:.3f} s", C.ok | curses.A_BOLD)
        info = f"N = {corto(int(sum(float(q.get('n_local', 0)) for q in r['rangos'])))} · {len(r['rangos'])} rangos"
        n_total = int(sum(float(q.get("n_local", 0)) for q in r["rangos"]))
        if self.t1 and tiempo and n_total:
            info += f" · speedup {self.t1[0] * n_total / self.t1[1] / tiempo:.1f}× frente al secuencial"
        L.put(fila, x + 15, info, C.texto)
        if r["v1"]:
            v1 = f"V1 {r['v1']}"
        elif self.t1 and n_total == self.t1[1] and r["k"] == self.t1[2]:
            v1 = "mismo k que el secuencial"
        else:
            v1 = "V1 con v"
        estado = f"k = {r['k']} · {r['estado'] or '?'} · {v1}"
        L.put(fila, x + w - len(estado) - 3, estado, C.ok if ok else C.mal)
        fila += 2
        # tabla por rango
        maxn = max(float(q.get("n_local", 0)) for q in r["rangos"]) or 1
        maxt = max(float(q.get("t_esquema", 0)) for q in r["rangos"]) or 1
        bw = max(8, (w - 48) // 2)
        L.put(fila, x + 3, "rango PC        papel   esc.", C.titulo)
        L.put(fila, x + 32, "trabajo", C.titulo)
        L.put(fila, x + 33 + bw, "tiempo:", C.titulo)
        L.put(fila, x + 41 + bw, "█ cálculo", C.ok)
        L.put(fila, x + 51 + bw, "░ mensajes", C.tenue)
        L.put(fila, x + 62 + bw, "· ocioso", C.tenue)
        filas_max = h - 9 - (4 if c.clave in ("e1", "e2") else 0)
        rangos = r["rangos"]
        if len(rangos) > filas_max:
            rangos = rangos[:filas_max - 1]
        for q in rangos:
            fila += 1
            k = self.indice_pc(q.get("nodo"))
            col = C.pc[k % 4] if k >= 0 else C.texto
            rol, gpu = r["roles"].get(q.get("rango"), ("", ""))
            if not rol:
                rol = "maestro" if float(q.get("n_local", 0)) == 0 and c.clave in ("e2", "tres") else "cpu"
            papel = {"maestro": "reparte", "gpu": "GPU", "cpu": f"{q.get('hilos', '1')}h CPU"}.get(rol, rol)
            nl, tc, te = float(q.get("n_local", 0)), float(q.get("t_computo", 0)), float(q.get("t_esquema", 0))
            L.put(fila, x + 3, f"{q.get('rango'):>4}  {(self.monitores[k].alias if k >= 0 else q.get('nodo', '?'))[:9]:<9}",
                  col)
            L.put(fila, x + 19, f"{papel:<7}", C.acento if rol == "gpu" else C.tenue)
            L.put(fila, x + 27, f"{corto(int(nl)):>5}", C.texto)
            barra(L, fila, x + 33, bw - 1, nl / maxn, col, C.tenue, "█", " ")
            xx = x + 33 + bw
            nc = int(round(tc / maxt * bw)) if rol != "maestro" else 0
            ne = max(0, int(round(te / maxt * bw)) - nc)
            L.put(fila, xx, "█" * nc, col)
            L.put(fila, xx + nc, "░" * ne, C.tenue)
            L.put(fila, xx + nc + ne, "·" * max(0, bw - nc - ne), C.tenue)
            L.put(fila, xx + bw + 1, f"{te:6.2f} s", C.texto)
        if len(rangos) < len(r["rangos"]):
            fila += 1
            L.put(fila, x + 3, f"… y {len(r['rangos']) - len(rangos)} rangos más (l: salida completa)", C.tenue)
        # reparto por PC
        fila += 2
        por_pc = collections.OrderedDict((m.alias, 0.0) for m in self.monitores)
        for q in r["rangos"]:
            k = self.indice_pc(q.get("nodo"))
            if k >= 0:
                por_pc[self.monitores[k].alias] += float(q.get("n_local", 0))
        total = sum(por_pc.values()) or 1
        L.put(fila, x + 3, "Escenarios por PC", C.titulo)
        ancho = w - 24
        xx = x + 22
        for i, (pc, v) in enumerate(por_pc.items()):
            n = int(round(v / total * ancho))
            etiqueta = f" {pc} {v / total * 100:.0f}% "
            L.put(fila, xx, (etiqueta + "█" * n)[:n] if n >= len(etiqueta) else "█" * n, C.pc[i % 4] | curses.A_REVERSE
                  if n >= len(etiqueta) else C.pc[i % 4])
            xx += n
        if c.clave in ("e1", "e2"):
            self._comparacion(L, C, fila + 2, x, w)
        self._pista(L, C, y, x, h, w, c.clave)

    def _pista(self, L, C, y, x, h, w, clave):
        lineas = envolver("» " + self.PISTAS.get(clave, ""), w - 8)[:3]
        for i, linea in enumerate(lineas):
            L.put(y + h - 1 - len(lineas) + i, x + 3, linea, C.aviso if i == 0 else C.texto)

    def _comparacion(self, L, C, fila, x, w):
        e1, e2 = self.historial.get("e1"), self.historial.get("e2")
        if not (e1 and e2):
            L.put(fila, x + 3, "Corre también la otra (2 / 3) o «E1 frente a E2» (4) para compararlas.", C.tenue)
            return
        t1, t2 = e1.res["tiempo"], e2.res["tiempo"]
        mx = max(t1, t2)
        ancho = w - 30
        L.put(fila, x + 3, "E1 estático", C.texto)
        barra(L, fila, x + 16, ancho, t1 / mx, C.aviso, C.tenue, "█", " ")
        L.put(fila, x + 17 + ancho, f"{t1:6.2f} s", C.texto)
        L.put(fila + 1, x + 3, "E2 dinámico", C.texto)
        barra(L, fila + 1, x + 16, ancho, t2 / mx, C.ok, C.tenue, "█", " ")
        L.put(fila + 1, x + 17 + ancho, f"{t2:6.2f} s", C.texto)
        gana = "E2" if t2 < t1 else "E1"
        razon = max(t1, t2) / min(t1, t2)
        L.put(fila + 2, x + 3, f"{gana} es {razon:.2f}× más rápido con estas PC", C.ok if gana == "E2" else C.aviso)

    def _medidos(self, L, C, y, x, h, w):
        caja(L, C, y, x, h, w, "resultados medidos · 5 repeticiones por punto", C.borde, "q / Esc para volver al menú")
        fila = y + 1
        fuentes = [(self.a.resultados, "Clúster heterogéneo (estas PC)"),
                   (str(RAIZ / "results/bench/laboratorio"), "Laboratorio · 3 PC iguales (03/12)")]
        for carpeta, titulo in fuentes:
            filas = leer_resumenes(carpeta)
            if fila >= y + h - 3:
                break
            L.put(fila + 1, x + 3, titulo, C.titulo)
            if not filas:
                L.put(fila + 2, x + 5, f"sin resúmenes en {carpeta} (se generan en el bloque E)", C.tenue)
                fila += 4
                continue
            L.put(fila + 2, x + 5, "proc.   E1 (s)   E2 (s)  E2/E1  gana", C.tenue)
            L.put(fila + 2, x + 49, "E1", C.aviso)
            L.put(fila + 2, x + 52, "E2", C.ok)
            L.put(fila + 2, x + 55, "(tiempo)", C.tenue)
            fila += 2
            mx = max(max(f["t_e1"], f["t_e2"]) for f in filas)
            bw = max(10, w - 54)
            for f in filas:
                if fila + 2 >= y + h - 3:
                    break
                fila += 1
                gana = f["mas_rapido"]
                L.put(fila, x + 5, f"{f['procesos']:>4}  {f['t_e1']:7.2f}  {f['t_e2']:7.2f}  {f['razon']:5.2f}  ",
                      C.texto)
                L.put(fila, x + 43, f"{gana:<4}", C.ok if gana == "E2" else C.aviso)
                barra(L, fila, x + 49, bw, f["t_e1"] / mx, C.aviso, C.tenue, "▆", " ")
                fila += 1
                barra(L, fila, x + 49, bw, f["t_e2"] / mx, C.ok, C.tenue, "▆", " ")
            fila += 1
        L.put(y + h - 2, x + 3, "Con PC iguales gana E1 (no hay desbalance que corregir); con PC distintas se espera E2.",
              C.tenue)

    def _pie(self, L, C):
        y = L.h - 1
        partes = [("↑↓", "elegir"), ("Enter/1-7", "ejecutar"), ("+ −", "N"), ("p", "procesos"), ("v", "V1"),
                  ("l", "salida"), ("k", "detener"), ("q", "salir")]
        x = 1
        for tecla, texto in partes:
            L.put(y, x, tecla, C.acento)
            L.put(y, x + len(tecla) + 1, texto, C.tenue)
            x += len(tecla) + len(texto) + 4

    # --- teclado
    def tecla(self, k):
        activa = self.corrida is not None and self.corrida.activa
        if k in (ord("q"), 27):
            if self.vista in ("medidos", "salida"):
                self.vista = "corrida" if self.corrida else "inicio"
                return True
            return activa  # no se sale con una corrida en marcha
        if k == ord("k") and activa:
            self.cola = []
            self.corrida.detener()
        elif k == ord("l") and self.corrida:
            self.vista = "corrida" if self.vista == "salida" else "salida"
        elif k in (curses.KEY_UP, ord("w")):
            self.sel = (self.sel - 1) % len(self.MENU)
        elif k in (curses.KEY_DOWN, ord("s")):
            self.sel = (self.sel + 1) % len(self.MENU)
        elif k in (curses.KEY_ENTER, 10, 13, ord(" ")):
            self.ejecutar(self.MENU[self.sel][2])
        elif ord("1") <= k <= ord(str(len(self.MENU))):
            self.sel = k - ord("1")
            self.ejecutar(self.MENU[self.sel][2])
        elif k in (ord("+"), ord("=")) and not activa:
            self.n = next((n for n in NS if n > self.n), self.n)
        elif k in (ord("-"), ord("_")) and not activa:
            self.n = next((n for n in reversed(NS) if n < self.n), self.n)
        elif k == ord("v") and not activa:
            self.verificar = not self.verificar
        elif k == ord("p") and not activa:
            self.p = PROCESOS[(PROCESOS.index(self.p) + 1) % len(PROCESOS)] if self.p in PROCESOS else PROCESOS[0]
        return True

    def guion_paso(self):
        """--guion para pruebas: números/letras como teclas, «w» espera a la corrida, «sN» duerme N s, «c» captura."""
        if not self.guion or time.time() < self.espera_hasta:
            return None
        t = self.guion[0]
        if t == "w":
            if self.corrida and (self.corrida.activa or self.cola):
                return None
            self.guion.pop(0)
            return None
        self.guion.pop(0)
        if t.startswith("s") and t[1:].replace(".", "").isdigit():
            self.espera_hasta = time.time() + float(t[1:])
            return None
        if t == "c":
            return "captura"
        if t == "enter":
            return 10
        if t == "abajo":
            return curses.KEY_DOWN
        return ord(t[0])

    def cerrar(self):
        for m in self.monitores:
            m.detener()
        self.gpu.detener()
        if self.corrida:
            self.corrida.detener()


def leer_t1(ruta):
    """(media, n, k) del T1 secuencial medido en master, o None."""
    try:
        f = next(csv.DictReader(open(ruta)))
        return float(f["media"]), int(f["n"]), f.get("k")
    except (OSError, StopIteration, KeyError, ValueError):
        return None


def envolver(texto, ancho):
    lineas, actual = [], ""
    for palabra in texto.split():
        if actual and len(actual) + 1 + len(palabra) > ancho:
            lineas.append(actual)
            actual = palabra
        else:
            actual = f"{actual} {palabra}".strip()
    return lineas + ([actual] if actual else [])


def leer_resumenes(carpeta):
    filas = []
    for p in glob.glob(os.path.join(carpeta, "mpi_*_p*_resumen.csv")):
        if re.search(r"_lote|h3_", p):
            continue
        try:
            for f in csv.DictReader(open(p)):
                filas.append({"procesos": int(f["procesos"]), "t_e1": float(f["t_e1"]), "t_e2": float(f["t_e2"]),
                              "razon": float(f["razon_e2_e1"]), "mas_rapido": f["mas_rapido"]})
        except (OSError, KeyError, ValueError):
            continue
    return sorted(filas, key=lambda f: f["procesos"])


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=RAIZ, capture_output=True, text=True,
                              timeout=5).stdout.strip() or "desconocido"
    except (OSError, subprocess.TimeoutExpired):
        return "desconocido"


def principal(scr, panel, captura):
    curses.curs_set(0)
    scr.nodelay(True)
    scr.keypad(True)
    C = Colores()
    capturas = []
    ultimo = None
    try:
        while True:
            panel.tick()
            ultimo = panel.dibujar(scr, C)
            paso = panel.guion_paso()
            if paso == "captura":
                capturas.append(ultimo.texto())
                paso = None
            if paso is not None:
                if paso == ord("q") and not panel.guion:
                    break
                panel.tecla(paso)
            k = scr.getch()
            if k == curses.KEY_RESIZE:
                scr.clear()
            elif k != -1:
                if not panel.tecla(k):
                    break
            if panel.a.guion and not panel.guion and not (panel.corrida and panel.corrida.activa):
                break
            time.sleep(0.12)
    finally:
        if captura:
            capturas.append(ultimo.texto() if ultimo else "")
            Path(captura).write_text("\n\n=====\n\n".join(capturas), encoding="utf-8")


def main():
    nuc = ",".join(os.environ.get(v, "") for v in ("NUC_MASTER", "NUC_NODO1", "NUC_NODO2"))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hosts", default="master,nodo1,nodo2", help="alias SSH; el primero es esta PC")
    ap.add_argument("--nucleos", default=nuc if nuc.count(",") == 2 and all(nuc.split(",")) else "",
                    help="núcleos físicos por PC (def. NUC_MASTER,NUC_NODO1,NUC_NODO2 de ~/.pp_lab)")
    ap.add_argument("--b", default="build/lab/src/backends", help="binarios CPU")
    ap.add_argument("--g", default="build/lab-gpu/src/backends", help="binarios con CUDA (tres niveles)")
    ap.add_argument("--config", default="config/sintetico.yaml")
    ap.add_argument("--semilla", type=int, default=20261015)
    ap.add_argument("--n", type=int, default=20_000_000)
    ap.add_argument("--procesos", type=int, default=8)
    ap.add_argument("--resultados", default=str(RAIZ / "results/bench/heterogeneo"))
    ap.add_argument("--t1-csv", default=str(RAIZ / "results/bench/heterogeneo/secuencial_t1_master.csv"))
    ap.add_argument("--log", default=str(RAIZ / f"results/bench/heterogeneo/demo_panel_{datetime.date.today()}.log"))
    ap.add_argument("--verificar", action="store_true",
                    help="V1 completo: rango 0 repite el cálculo en serie al final (tarda como el secuencial)")
    ap.add_argument("--local", action="store_true", help="prueba en una sola máquina (sin SSH ni --host)")
    ap.add_argument("--guion", default="", help=argparse.SUPPRESS)
    ap.add_argument("--captura", default="", help=argparse.SUPPRESS)
    a = ap.parse_args()
    locale.setlocale(locale.LC_ALL, "")
    os.environ.setdefault("ESCDELAY", "25")
    panel = Panel(a)
    try:
        curses.wrapper(principal, panel, a.captura)
    except KeyboardInterrupt:
        pass
    finally:
        panel.cerrar()
    print(f"Log de la demo: {panel.log}")


if __name__ == "__main__":
    main()
