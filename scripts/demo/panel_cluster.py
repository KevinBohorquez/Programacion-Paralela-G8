#!/usr/bin/env python3
# T51 | Demo en vivo del clúster desde la terminal de master.
"""Panel de la demo del clúster en la terminal, al estilo de btop.

Muestra en vivo los núcleos, la memoria y la GPU de cada PC del clúster (lee /proc/stat de cada nodo
por SSH) y lanza desde un menú cada paso de la demo: comprobar el clúster, MPI E1 estático,
MPI E2 dinámico, E1 frente a E2, tres niveles (MPI + OpenMP + GPU), híbrido MPI + OpenMP y los
resultados medidos. Al terminar cada corrida dibuja el trabajo y el tiempo de cada rango, el
reparto por PC y la comparación E1/E2. En master, además, lo que mostraba la sala de control: la
carrera de los 5 backends con su speedup y la prueba V1 (mismo k y misma huella), el error de
afinidad del híbrido y su corrección, y el explorador de riesgo con la convergencia de Wilson.
Todo lo que se ejecuta queda en un log (T51).

Solo usa la biblioteca estándar de Python 3 (curses). Uso en master, como mpiuser, en ClusterLab:
    . ~/.pp_lab; cd ~/pp
    python3 scripts/demo/panel_cluster.py
Prueba en una sola máquina (sin SSH ni --host; los tres recuadros leen la CPU local):
    python3 scripts/demo/panel_cluster.py --local --b build/docker/src/backends --g build/docker/src/backends

Teclas: ↑/↓ y Enter, o el número de cada opción · + / − cambia N · p cambia los procesos ·
r repite la corrida 1/3/5/10 veces · k detiene la corrida · l muestra la salida completa · q sale. En «Riesgo»: Tab elige el campo,
←/→ lo cambia y c corre la convergencia.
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
import sys
import tempfile
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "demo"))
from sala import riesgo  # noqa: E402  (Wilson, huella y curva: los mismos que la sala de control)

N_CARRERA = 10_000_000  # el serial tarda ≈ 30 s en master
N_AFINIDAD = 10_000_000
N_RIESGO = 1_000_000
NS_CONV = [1_000, 10_000, 100_000, 1_000_000, 10_000_000]
CAPS = [2, 4, 5, 6, 8, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65]  # mm/día (X6)
NS = [5_000_000, 10_000_000, 20_000_000, 50_000_000, 100_000_000, 200_000_000, 500_000_000]
REPS = [1, 3, 5, 10]  # repeticiones seguidas de una corrida del clúster (tecla r)
PAUSA_REP = 8  # segundos con el resultado en pantalla antes de la repetición siguiente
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
            cmd = (["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", self.alias, MONITOR] if self.remoto
                   else ["bash", "-c", MONITOR])
            try:
                self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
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
                                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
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
    def __init__(self, clave, titulo, cmd, env, log, ocupa=None, mapa=None, n=0):
        self.clave, self.titulo, self.cmd, self.env, self.log = clave, titulo, cmd, env, log
        self.ocupa = ocupa or {}  # alias -> texto de lo que corre allí
        self.lineas, self.rc, self.fin = [], None, None
        self.inicio = time.time()
        self.proc = None
        self.res = None
        # Relato en vivo (líneas [prog] de --progreso, que no cambian k ni hist512): PC de cada rango,
        # bloques que recibió cada rango (E2, tres niveles) y avance de cada tramo (E1, híbrido).
        self.mapa, self.n = list(mapa or []), n
        self.bloques, self.tam_bloque, self.avance = collections.Counter(), 0, {}
        self.eventos = collections.deque(maxlen=60)  # (segundos desde el inicio, texto)
        self.listas, self.n_prog, self._resumen = set(), 0, 0.0
        threading.Thread(target=self._correr, daemon=True).start()

    def pc(self, r):
        return self.mapa[r] if 0 <= r < len(self.mapa) else f"rango {r}"

    def _evento(self, texto):
        self.eventos.append((time.time() - self.inicio, texto))

    def bloques_por_pc(self):
        acc = {}
        for r, v in sorted(self.bloques.items()):
            acc[self.pc(r)] = acc.get(self.pc(r), 0) + v
        return acc

    def _progreso(self, linea):
        d = dict(re.findall(r"(\w+)=(\S+)", linea))
        try:
            r = int(d.get("rango", "-1"))
            self.n_prog += 1
            t = time.time() - self.inicio
            if "bloque" in d:
                i0, i1 = (int(v) for v in d["bloque"].split(","))
                if not self.bloques:
                    self.tam_bloque = i1 - i0
                    total = -(-self.n // self.tam_bloque) if self.n and self.tam_bloque else 0
                    self._evento(f"Master empieza a repartir {total} bloques de {corto(self.tam_bloque)} escenarios: "
                                 "le da uno a cada rango y otro a quien termina.")
                self.bloques[r] += 1
                if self.n and i1 >= self.n:
                    self._evento(f"Master entregó el último bloque ({sum(self.bloques.values())}); "
                                 "cada PC termina el que tiene en la mano.")
                elif t - self._resumen >= 2.0:
                    self._resumen = t
                    acc = sorted(self.bloques_por_pc().items(), key=lambda kv: -kv[1])
                    self._evento(f"Van {sum(self.bloques.values())} bloques entregados: "
                                 + ", ".join(f"{pc} {v}" for pc, v in acc) + ".")
            elif "hecho" in d and self.clave in ("e1", "hibrido"):
                if not self.avance:
                    cuenta = collections.Counter(self.mapa)
                    if self.clave == "e1":
                        self._evento(f"Master partió los {corto(self.n)} escenarios en {len(self.mapa)} tramos fijos de "
                                     f"{corto(self.n // max(1, len(self.mapa)))}: "
                                     + ", ".join(f"{pc} {k}" for pc, k in cuenta.items()) + ". Nadie pide más.")
                    else:
                        self._evento(f"Cada PC recibió un tramo fijo de {corto(self.n // max(1, len(self.mapa)))} "
                                     "escenarios y lo reparte entre sus hilos OpenMP.")
                self.avance[r] = (int(d["hecho"]), int(d["total"]))
                pc = self.pc(r)
                mios = [i for i, a in enumerate(self.mapa) if a == pc]
                if pc in self.listas or not mios or not all(
                        i in self.avance and self.avance[i][0] >= self.avance[i][1] for i in mios):
                    return
                self.listas.add(pc)
                hecho = sum(self.avance[i][1] for i in mios)
                faltan = [a for a in dict.fromkeys(self.mapa) if a not in self.listas]
                if faltan:
                    self._evento(f"{pc} terminó su parte ({corto(hecho)} escenarios) y se queda esperando, "
                                 f"sin trabajo, a {' y '.join(faltan)}.")
                else:
                    self._evento(f"{pc} terminó al último: recién ahora MPI junta los resultados de todos.")
        except (ValueError, IndexError):
            pass

    def _correr(self):
        texto = shlex.join(self.cmd)
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(f"\n== {datetime.datetime.now():%F %T} · {self.titulo}\n$ {texto}\n")
            try:
                self.proc = subprocess.Popen(self.cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                             env=self.env, cwd=RAIZ)
                for linea in self.proc.stdout:
                    if linea.startswith("[prog] "):  # avance para el relato; no va al log
                        self._progreso(linea)
                        continue
                    self.lineas.append(linea.rstrip("\n"))
                    f.write(linea)
                    f.flush()
                self.rc = self.proc.wait()
            except OSError as e:
                self.lineas.append(f"ERROR: {e}")
                self.rc = 127
            if self.n_prog:
                f.write(f"[panel] {self.n_prog} líneas [prog] de --progreso leídas para el relato (no se guardan)\n")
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


class Serie:
    """Varias corridas seguidas en master (carrera, afinidad, riesgo); cada una deja su fila CSV."""

    def __init__(self, clave, titulo, pasos, log, ocupa=None):
        self.clave, self.titulo, self.pasos, self.log = clave, titulo, pasos, log
        self.ocupa = ocupa or {}
        self.resultados = [None] * len(pasos)
        self.muestras = [[] for _ in pasos]
        self.vectores = [[] for _ in pasos]  # uso de cada CPU de master durante cada paso
        self.actual, self.lineas, self.rc, self.fin, self.res = 0, [], None, None, None
        self.inicio = self.t_paso = time.time()
        self.proc, self.parar = None, False
        self.cmd = pasos[0]["cmd"] if pasos else []
        threading.Thread(target=self._correr, daemon=True).start()

    def _correr(self):
        with open(self.log, "a", encoding="utf-8") as f:
            for i, p in enumerate(self.pasos):
                if self.parar:
                    self.rc = -15
                    break
                self.actual, self.t_paso, self.cmd = i, time.time(), p["cmd"]
                try:
                    os.remove(p["csv"])
                except OSError:
                    pass
                entorno = "".join(f"{v}={p['env'][v]} " for v in p["vars"])
                f.write(f"\n== {datetime.datetime.now():%F %T} · {self.titulo} · {p['etiqueta']}\n"
                        f"$ {entorno}{shlex.join(p['cmd'])}\n")
                try:
                    self.proc = subprocess.Popen(p["cmd"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                                 env=p["env"], cwd=RAIZ)
                    for linea in self.proc.stdout:
                        self.lineas.append(linea.rstrip("\n"))
                        f.write(linea)
                        f.flush()
                    rc = self.proc.wait()
                except OSError as e:
                    self.lineas.append(f"ERROR: {e}")
                    rc = 127
                pared = time.time() - self.t_paso
                fila = leer_fila(p["csv"]) if rc == 0 else None
                if fila:
                    f.write(f"[panel] k={fila['k']} p={fila['p']:.6f} huella={fila['huella']} tiempo_s={fila['tiempo']:.4f}\n")
                f.write(f"[codigo_salida] {rc} · {pared:.2f} s de pared\n")
                self.resultados[i] = dict(fila or {}, rc=rc, pared=pared)
                if rc != 0 or fila is None:
                    self.rc = rc or 1
                    break
            if self.rc is None:
                self.rc = 0
        self.fin = time.time()

    @property
    def activa(self):
        return self.fin is None

    def uso_medio(self, i):
        v = self.vectores[i]
        return [sum(x[j] for x in v) / len(v) for j in range(min(len(x) for x in v))] if v else []

    def ocupacion(self, i):
        m = self.muestras[i]
        return sum(m) / len(m) if m else None

    def detener(self):
        self.parar = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def leer_fila(ruta):
    """Última fila del CSV de un backend (contratos.md §5) con su curva y su huella."""
    try:
        with open(ruta, encoding="utf-8") as f:
            filas = list(csv.DictReader(f))
        x = filas[-1]
        hist = riesgo.leer_hist(x["hist512"])
        return {"tiempo": float(x["tiempo_s"]), "k": int(x["k"]), "n": int(x["n"]), "p": float(x["p_hat"]),
                "lo": float(x["wilson_inf"]), "hi": float(x["wilson_sup"]), "hist": hist,
                "huella": riesgo.huella(hist)}
    except (OSError, IndexError, KeyError, ValueError):
        return None


def reparto_hibrido(n):
    """procesos × hilos = n, con 4 procesos si se puede (como la sala: 8 → 4 × 2)."""
    for p in (4, 3, 2):
        if n % p == 0 and n // p >= 1:
            return p, n // p
    return 1, n


def pct(x, dec=1):
    return f"{x * 100:.{dec}f} %".replace(".", ",")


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


def curva(L, C, y, x, w, h, xs, ys, attr, marca=None):
    """Línea y = f(x) en braille (2 × 4 puntos por carácter); xs crecientes, ys en [0, 1]."""
    if len(xs) < 2:
        return
    x0, x1 = xs[0], xs[-1]
    celdas = {}
    j = 0
    for px in range(2 * w):
        u = x0 + (x1 - x0) * px / (2 * w - 1)
        while j < len(xs) - 2 and xs[j + 1] < u:
            j += 1
        a, b = xs[j], xs[j + 1]
        v = ys[j] + (ys[j + 1] - ys[j]) * ((u - a) / (b - a) if b > a else 0)
        py = int(round(max(0.0, min(1.0, v)) * (4 * h - 1)))
        fila, sub = h - 1 - py // 4, py % 4
        bits = BRAILLE_IZQ if px % 2 == 0 else BRAILLE_DER
        celdas[(fila, px // 2)] = celdas.get((fila, px // 2), 0) | bits[sub]
    if marca is not None and x1 > x0:
        cm = int(round((marca - x0) / (x1 - x0) * (w - 1)))
        if 0 <= cm < w:
            for f in range(h):
                if (f, cm) not in celdas:
                    L.put(y + f, x + cm, "┆", C.aviso)
    for (f, cx), bits in celdas.items():
        L.put(y + f, x + cx, chr(0x2800 | bits), attr)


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
        ("c", "Carrera en el clúster", "carrera3", "los 4 paralelos, mismo N: ¿quién gana?"),
        ("7", "Carrera de backends", "carrera", "serial → OpenMP → MPI → híbrido"),
        ("8", "Afinidad del híbrido", "afinidad", "el error y su corrección"),
        ("9", "Riesgo y convergencia", "riesgo", "P(Amax > U) y su intervalo"),
        ("0", "Resultados medidos", "medidos", "5 repeticiones por punto (H2)"),
    ]
    SECCIONES = {0: "CLÚSTER · LAS 3 PC", 7: "MASTER · EL PROBLEMA"}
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
        "carrera3": "E1, E2, híbrido y tres niveles, uno tras otro, con el mismo N y todos los núcleos de las 3 PC "
                    "(tres niveles suma la GPU de master). La barra más larga es la más rápida; a la derecha, cuánto "
                    "hizo cada PC. Al final: mismo k en todos y quién ganó.",
        "carrera": "Los 5 backends en master, uno tras otro y con el mismo N. El serial enciende un solo núcleo "
                   "(mírenlo arriba); los demás, todos. Al final, el speedup y la prueba V1: mismo k y misma huella "
                   "del histograma en todos.",
        "afinidad": "El mismo híbrido dos veces. Con OMP_PROC_BIND=close cada proceso pega sus hilos a los primeros "
                    "núcleos y se amontonan; con false se reparten. Miren cuántos núcleos se encienden en master.",
        "riesgo": "El resultado del problema: probabilidad de que el agua acumulada supere U mm en la temporada, con su "
                  "intervalo de Wilson. Tab elige estación, C o U; ←/→ lo cambia; c corre la convergencia: el "
                  "intervalo se estrecha como 1/√N.",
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
        self.reps, self.rep, self.rep_clave, self.pausa_hasta = a.repeticiones, (0, 0), None, 0.0
        self.relato = not a.sin_relato
        self.c3, self.c3_activa = None, False  # carrera en el clúster: {n, corridas{clave: Corrida}}
        self.log = Path(a.log)
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.t1 = leer_t1(a.t1_csv)
        self.commit = os.environ.get("PP_COMMIT") or git_commit()
        self.guion = [t for t in a.guion.split(",") if t] if a.guion else []
        self.espera_hasta = 0.0
        self.tmp = Path(tempfile.mkdtemp(prefix="pp_panel_"))
        self.series = {}  # última carrera y última afinidad terminadas
        self.configs = [c for c in riesgo.listar_configs(RAIZ / "config") if c["id"] != "ejemplo"]
        ids = [c["id"] for c in self.configs]
        self.r_cfg = ids.index("piura_bernal_el_nino") if "piura_bernal_el_nino" in ids else 0
        base = self.configs[self.r_cfg] if self.configs else {"c": 6.0, "u": 50.0}
        self.r_c, self.r_u, self.r_campo = base["c"] or 6.0, base["u"] or 50.0, 0
        self.r_res, self.r_fila, self.r_pendiente, self.conv = None, None, False, None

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

    def _reparto_actual(self):
        """En la carrera del clúster, un rango MPI por núcleo físico de cada PC (los mismos núcleos que usan el
        híbrido y tres niveles); fuera de ella, el reparto de siempre con p procesos."""
        if self.c3_activa:
            return [self._hilos(i) for i in range(len(self.alias))]
        return self._reparto(self.p)

    def _n_actual(self):
        return max(self.n, 50_000_000) if self.c3_activa else self.n  # tres niveles exige N ≥ 5e7

    def _hilos(self, i):
        return self.nucleos[i] if i < len(self.nucleos) and self.nucleos[i] else 2

    def construir(self, clave):
        b, g, cfg = self.a.b, self.a.g, self.a.config
        comun = ["--config", cfg, "--semilla", str(self.a.semilla)] + (["--verificar"] if self.verificar else [])
        if self.relato:
            comun.append("--progreso")  # solo agrega líneas [prog] en stderr; k e hist512 no cambian
        mpi = self._mpirun()
        if clave == "hostname":
            if self.a.local:
                return mpi + ["-np", str(len(self.alias)), "hostname"], {h: "hostname" for h in self.alias}
            return mpi + ["--host", ",".join(f"{h}:1" for h in self.alias), "-np", str(len(self.alias)),
                          "--map-by", "node", "hostname"], {h: "hostname" for h in self.alias}
        n_c = self._n_actual()
        if clave in ("e1", "e2"):
            exe = f"{b}/mpi/pp_mpi_estatico" if clave == "e1" else f"{b}/mpi/pp_mpi_dinamico"
            rep = self._reparto_actual()
            ocupa = {h: f"{k} proc." for h, k in zip(self.alias, rep) if k}
            hosts = [] if self.a.local else ["--host", ",".join(f"{h}:{k}" for h, k in zip(self.alias, rep) if k),
                                             "--map-by", "slot"]
            return mpi + hosts + ["-np", str(sum(rep)), exe, "--n", str(n_c)] + comun, ocupa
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
            arg = ["--n", str(n_c)] + comun
            if self.a.local:
                return mpi + ["--bind-to", "none", "-np", str(len(self.alias)), exe, "--hilos", "2"] + arg, \
                    {h: "1 rango" for h in self.alias}
            partes = mpi + ["--bind-to", "none"]
            for i, h in enumerate(self.alias):
                partes += ([":"] if i else []) + ["-np", "1", "--host", f"{h}:1", exe, "--hilos", str(self._hilos(i))] + arg
            return partes, {h: f"{self._hilos(i)} hilos" for i, h in enumerate(self.alias)}
        raise ValueError(clave)

    def _paso(self, etiqueta, backend, n, procesos=1, hilos=1, afin="false", extra=(), config=None):
        """Una corrida en master sola (como la sala de control), con su CSV propio."""
        b = self.a.b
        csvp = self.tmp / (re.sub(r"\W+", "_", f"{etiqueta}_{len(os.listdir(self.tmp))}") + ".csv")
        comunes = ["--config", config or self.a.config, "--n", str(n), *extra, "--salida", str(csvp)]
        env, vars_ = self._env(), []
        mpi = ["mpirun"] + (["--allow-run-as-root"] if os.geteuid() == 0 else []) + ["--oversubscribe",
                                                                                    "--bind-to", "none"]
        if backend == "serial":
            cmd = [f"{b}/serial/pp_serial", *comunes]
        elif backend == "openmp":
            env.update(OMP_PROC_BIND="close", OMP_PLACES="cores")
            vars_ = ["OMP_PROC_BIND", "OMP_PLACES"]
            cmd = [f"{b}/openmp/pp_openmp", *comunes, "--hilos", str(hilos)]
        elif backend in ("mpi_estatico", "mpi_dinamico"):
            env["OMP_NUM_THREADS"] = "1"
            vars_ = ["OMP_NUM_THREADS"]
            cmd = mpi + ["-x", "OMP_NUM_THREADS", "-x", "PP_COMMIT", "-np", str(procesos), f"{b}/mpi/pp_{backend}",
                         *comunes]
        else:
            env.update(OMP_PROC_BIND=afin, OMP_PLACES="cores")
            vars_ = ["OMP_PROC_BIND", "OMP_PLACES"]
            cmd = mpi + ["-x", "OMP_PROC_BIND", "-x", "OMP_PLACES", "-x", "PP_COMMIT", "-np", str(procesos),
                         f"{b}/hybrid/pp_hibrido", *comunes, "--hilos", str(hilos)]
        return {"etiqueta": etiqueta, "backend": backend, "cmd": cmd, "env": env, "vars": vars_, "csv": csvp,
                "procesos": procesos, "hilos": hilos}

    def serie(self, clave):
        h = self._hilos(0)
        semilla = ["--semilla", str(self.a.semilla)]
        maestro = {self.alias[0]: {"carrera": "carrera", "afinidad": "afinidad"}.get(clave, "riesgo")}
        if clave == "carrera":
            n = min(self.n, N_CARRERA)
            ph, hh = reparto_hibrido(h)
            pasos = [self._paso("Serial", "serial", n, extra=semilla),
                     self._paso("OpenMP", "openmp", n, hilos=h, extra=semilla),
                     self._paso("MPI E1 estático", "mpi_estatico", n, procesos=h, extra=semilla),
                     self._paso("MPI E2 dinámico", "mpi_dinamico", n, procesos=h, extra=semilla),
                     self._paso("Híbrido", "hibrido", n, procesos=ph, hilos=hh, extra=semilla)]
            return Serie(clave, f"Carrera en {self.alias[0]} · mismo N, uno tras otro", pasos, self.log, maestro)
        if clave == "afinidad":
            ph, hh = reparto_hibrido(h)
            pasos = [self._paso("close · el error", "hibrido", N_AFINIDAD, ph, hh, "close", semilla),
                     self._paso("false · corregido", "hibrido", N_AFINIDAD, ph, hh, "false", semilla)]
            return Serie(clave, f"Afinidad del híbrido · {ph} procesos × {hh} hilos", pasos, self.log, maestro)
        cfg = f"config/{self.configs[self.r_cfg]['id']}.yaml"
        cap = ["--capacidad", repr(float(self.r_c))]
        if clave == "explorar":
            pasos = [self._paso("riesgo", "openmp", N_RIESGO, hilos=h, extra=cap, config=cfg)]
            return Serie(clave, f"Riesgo · {self.configs[self.r_cfg]['id']} · C = {self.r_c:g}", pasos, self.log, maestro)
        extra = ["--config-id", "0", *cap, "--umbral", repr(float(self.r_u))]  # prefijos entre sí, como la sala
        pasos = [self._paso(f"N {corto(n)}", "openmp", n, hilos=h, extra=extra, config=cfg) for n in NS_CONV]
        return Serie(clave, f"Convergencia · C = {self.r_c:g} · U = {self.r_u:g} mm", pasos, self.log, maestro)

    TITULOS = {"hostname": "Comprobar el clúster", "e1": "MPI E1 · reparto estático", "e2": "MPI E2 · reparto dinámico",
               "tres": "Tres niveles · MPI + OpenMP + GPU", "hibrido": "Híbrido · MPI + OpenMP"}

    def ejecutar(self, clave, desde_cola=False):
        if self.corrida and self.corrida.activa:
            return
        if not desde_cola:
            self.cola, self.pausa_hasta, self.rep, self.rep_clave = [], 0.0, (0, 0), None
            self.c3_activa = False
        if clave == "medidos":
            self.vista = "medidos"
            return
        if clave == "riesgo":
            self.vista = "riesgo"
            if self.r_res is None:
                self.r_pendiente = True
            return
        if clave in ("carrera", "afinidad", "convergencia"):
            self.corrida = self.serie(clave)
            if clave == "convergencia":
                self.conv = self.corrida
            else:
                self.vista = "corrida"
            return
        if desde_cola:
            if clave == self.rep_clave:
                self.rep = (self.rep[0] + 1, self.rep[1])
        elif clave == "carrera3":
            self.c3_activa = True
            self.c3 = dict(n=self._n_actual(), corridas={})
            self.cola = ["e2", "hibrido", "tres"]
            clave = "e1"
        elif clave == "e1e2":
            self.cola = ["e2"] + ["e1", "e2"] * (self.reps - 1)
            clave = "e1"
            self.rep, self.rep_clave = (1, self.reps), "e1"
        elif clave != "hostname" and self.reps > 1:
            self.cola = [clave] * (self.reps - 1)
            self.rep, self.rep_clave = (1, self.reps), clave
        cmd, ocupa = self.construir(clave)
        n = int(cmd[cmd.index("--n") + 1]) if "--n" in cmd else 0
        self.corrida = Corrida(clave, self.TITULOS[clave], cmd, self._env(), self.log, ocupa, self._mapa(clave), n)
        self.corrida.c3 = self.c3_activa
        if self.c3_activa:
            self.c3["corridas"][clave] = self.corrida
        self.vista = "corrida"

    def _mapa(self, clave):
        """PC de cada rango, en el orden en que mpirun los coloca (--host h:k --map-by slot).

        En --local todo corre en esta PC; el relato usa igual el reparto de las 3 PC para poder ensayar."""
        a0 = self.alias[0]
        if clave in ("e1", "e2"):
            return [h for h, k in zip(self.alias, self._reparto_actual()) for _ in range(k)]
        if clave == "tres":
            return [a0] * 3 if self.a.local else [a0, f"la GPU de {a0}", a0] + self.alias[1:]
        if clave == "hibrido":
            return list(self.alias)
        return []

    def tick(self):
        c = self.corrida
        if isinstance(c, Serie):
            if c.activa:
                m = self.monitores[0]
                if m.ok and m.uso and time.time() - c.t_paso > 1.0:  # sin el arranque de mpirun
                    c.muestras[c.actual].append(sum(m.uso))
                    c.vectores[c.actual].append(list(m.uso))
            elif c.clave in ("carrera", "afinidad"):
                self.series[c.clave] = c
            elif c.clave == "explorar" and c.resultados[0] and c.resultados[0].get("hist") and self.r_fila is not c:
                self.r_res = riesgo.curva_riesgo(c.resultados[0]["hist"])
                self.r_fila = c
        if self.r_pendiente and not (c and c.activa):
            self.r_pendiente = False
            self.corrida = self.serie("explorar")
            return
        if c and not c.activa and c.clave not in ("hostname",) and not getattr(c, "visto", False):
            c.visto = True
            if c.rc == 0 and c.res and c.res["tiempo"] and not getattr(c, "c3", False):
                self.historial[c.clave] = c  # la carrera usa otro reparto: no se mezcla con E1 frente a E2
            if self.cola and c.rc == 0:
                if not self.pausa_hasta:  # con 1 repetición, E2 sigue a E1 sin pausa (como antes)
                    self.pausa_hasta = time.time() + (PAUSA_REP if self.rep[1] > 1 else 0.01)
            else:
                self.cola, self.pausa_hasta = [], 0.0
        if self.cola and self.pausa_hasta and time.time() >= self.pausa_hasta and not (c and c.activa):
            self.pausa_hasta = 0.0
            self.ejecutar(self.cola.pop(0), desde_cola=True)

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
        rep = ""
        if self.rep[1] > 1 and ((self.corrida and self.corrida.activa) or self.cola):
            rep = f"repetición {self.rep[0]}/{self.rep[1]} · "
            if self.pausa_hasta:
                rep += f"sigue en {max(0, int(self.pausa_hasta - time.time()) + 1)} s (k cancela) · "
        der = f" {rep}N = {corto(self.n)} · {self.p} procesos · commit {self.commit[:7]} · {datetime.datetime.now():%H:%M:%S} "
        if len(t) + len(der) + 2 > L.w:  # terminal angosta: sin commit ni hora
            der = f" {rep}N = {corto(self.n)} · {self.p} procesos "
        L.put(0, 1, t[: max(0, L.w - len(der) - 2)], C.sel)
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
        libre = h - 8
        nsec = len(self.SECCIONES)
        paso = 2 if libre >= len(self.MENU) * 2 + nsec * 2 else 1  # compacto en terminales bajas
        secciones = libre >= len(self.MENU) * paso + nsec * 2
        yy = y + 1
        items = list(enumerate(self.MENU))
        cabe = libre  # filas entre el borde de arriba y la línea de N / p / v / r
        if not secciones and len(items) > cabe:  # terminal baja: el menú se desplaza con la selección
            ini = min(max(0, self.sel - cabe // 2), len(items) - cabe)
            items = items[ini:ini + cabe]
        for i, (k, nombre, _, desc) in items:
            if secciones and i in self.SECCIONES:
                if i:
                    yy += 1
                L.put(yy, x + 2, self.SECCIONES[i][: w - 4], C.titulo)
                yy += 1
            sel = i == self.sel
            attr = C.sel if sel else (C.tenue if activa else C.texto)
            L.put(yy, x + 2, f" {k} {nombre} ".ljust(w - 4), attr)
            if paso == 2:
                L.put(yy + 1, x + 4, desc[: w - 6], C.tenue)
            yy += paso
        pista = self.PISTAS.get(self.MENU[self.sel][2], "")
        ytop = yy + 1
        if pista and ytop + 3 < y + h - 7:
            L.put(ytop, x + 2, "Qué mirar", C.aviso)
            for i, linea in enumerate(envolver(pista, w - 5)[: y + h - 8 - ytop]):
                L.put(ytop + 1 + i, x + 3, linea, C.texto)
        yy = y + h - 7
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
        L.put(yy + 4, x + 2, "r", C.titulo)
        L.put(yy + 4, x + 5, f"{self.reps:>5}", C.acento)
        L.put(yy + 4, x + 12, "repeticiones  (r)"[: w - 14], C.tenue)

    def _derecha(self, L, C, y, x, h, w):
        if self.vista == "medidos":
            return self._medidos(L, C, y, x, h, w)
        if self.vista == "riesgo":
            return self._riesgo(L, C, y, x, h, w)
        c = self.corrida
        if c is None or self.vista == "inicio":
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
        if isinstance(c, Serie) and c.clave not in ("carrera", "afinidad"):
            return self._riesgo(L, C, y, x, h, w)
        if isinstance(c, Serie):
            return self._carrera(L, C, y, x, h, w, c) if c.clave == "carrera" else self._afinidad(L, C, y, x, h, w, c)
        if getattr(c, "c3", False) and self.c3:
            return self._carrera_cluster(L, C, y, x, h, w)
        if c.activa:
            return self._en_curso(L, C, y, x, h, w, c)
        return self._resultado(L, C, y, x, h, w, c)

    C3_NOMBRES = [("e1", "MPI E1 · estático"), ("e2", "MPI E2 · dinámico"), ("hibrido", "Híbrido MPI+OpenMP"),
                  ("tres", "Tres niveles + GPU")]

    def grupos(self, c):
        """Trabajo por PC de una corrida terminada: {nombre: {rangos, n, bloques, t, hilos}} (la GPU aparte)."""
        r = c.res
        grupos = {}
        if not r or not r["rangos"]:
            return grupos
        for q in r["rangos"]:
            rr = int(q.get("rango", -1))
            rol = r["roles"].get(q.get("rango"), ("", ""))[0]
            nl = float(q.get("n_local", 0))
            if rol == "maestro" or (c.clave == "e2" and rr == 0 and nl == 0):
                continue
            if self.a.local and c.mapa:
                nombre = c.pc(rr)
            else:
                k = self.indice_pc(q.get("nodo"))
                nombre = self.monitores[k].alias if k >= 0 else q.get("nodo", "?")
            if rol == "gpu":
                nombre = f"la GPU de {nombre}"
            g = grupos.setdefault(nombre, dict(rangos=0, n=0.0, bloques=0, t=0.0, hilos=q.get("hilos", "")))
            g["rangos"] += 1
            g["n"] += nl
            g["bloques"] += int(float(q.get("bloques", 0) or 0))
            g["t"] = max(g["t"], float(q.get("t_computo", 0)))
        return grupos

    @staticmethod
    def avance(c):
        """Fracción ya repartida o hecha de una corrida en curso (líneas [prog])."""
        if c.bloques and c.n and c.tam_bloque:
            return min(1.0, sum(c.bloques.values()) * c.tam_bloque / c.n)
        if c.avance and c.n:
            return min(1.0, sum(h for h, _ in c.avance.values()) / c.n)
        return 0.0

    def _carrera_cluster(self, L, C, y, x, h, w):
        c3, N = self.c3, self.c3["n"]
        corr = c3["corridas"]
        en_marcha = any(k.activa for k in corr.values()) or bool(self.cola)
        nuc = sum(self._hilos(i) for i in range(len(self.alias)))
        caja(L, C, y, x, h, w, "Carrera en el clúster" + (" (simulada en esta PC)" if self.a.local else ""),
             C.aviso if en_marcha else C.ok, f"N = {corto(N)} para todos · l: salida")
        L.put(y + 1, x + 3, (f"Uno tras otro, con los {nuc} núcleos de las {len(self.alias)} PC; tres niveles suma la GPU "
                             "de master.")[: w - 6], C.tenue)
        fin = {k: v for k, v in corr.items() if not v.activa and v.rc == 0 and v.res and v.res["tiempo"]}
        tiempos = {k: v.res["tiempo"] for k, v in fin.items()}
        t_seq = self.t1[0] * N / self.t1[1] if self.t1 else None
        t_min = min(tiempos.values()) if tiempos else None
        # columnas: nombre 20 · tiempo 10 · speedup 8 · velocidad · reparto por PC
        resto = w - 49
        bv = max(10, resto * 3 // 5)
        br = max(8, resto - bv - 3)
        xt, xs = x + 26, x + 36
        xv, xr = x + 45, x + 45 + bv + 3
        fila = y + 3
        L.put(fila, x + 3, "programa", C.titulo)
        L.put(fila, xt, "tiempo", C.titulo)
        L.put(fila, xs, "speedup", C.titulo)
        L.put(fila, xv, "velocidad (más larga = más rápida)"[:bv], C.titulo)
        L.put(fila, xr, "quién calculó"[:br], C.titulo)
        paso = 2 if h >= 24 else 1
        if t_seq:
            fila += paso
            L.put(fila, x + 5, "Secuencial (T1)", C.tenue)
            L.put(fila, xt, f"{t_seq:7.1f} s", C.tenue)
            L.put(fila, xs, "   1,0×", C.tenue)
            barra(L, fila, xv, bv, (t_min / t_seq) if t_min else 0, C.tenue, C.tenue, "█", " ")
            L.put(fila, xr, "1 núcleo de master"[:br], C.tenue)
        for clave, nombre in self.C3_NOMBRES:
            fila += paso
            c = corr.get(clave)
            gana = bool(tiempos) and len(tiempos) == len(self.C3_NOMBRES) and tiempos.get(clave) == t_min
            L.put(fila, x + 3, ("★ " if gana else "  ") + nombre, C.ok if gana else C.texto)
            if clave in tiempos:
                t = tiempos[clave]
                L.put(fila, xt, f"{t:7.2f} s", C.ok if gana else C.texto)
                if t_seq:
                    L.put(fila, xs, f"{t_seq / t:6.1f}×".replace(".", ","), C.ok if gana else C.acento)
                barra(L, fila, xv, bv, t_min / t, C.ok if gana else C.acento, C.tenue, "█", " ")
                self._reparto_pc(L, C, fila, xr, br, c)
            elif c is not None and c.activa:
                t = time.time() - c.inicio
                L.put(fila, xt, f"{t:7.1f} s", C.aviso)
                L.put(fila, xs, f"   {SPIN[int(t * 10) % len(SPIN)]}", C.aviso)
                barra(L, fila, xv, bv, self.avance(c), C.aviso, C.tenue)
                L.put(fila, xr, f"corriendo… {pct(self.avance(c), 0)}"[:br], C.aviso)
            elif c is not None:
                L.put(fila, xt, f"falló (código {c.rc}) · l: salida completa"[: w - 29], C.mal)
            else:
                L.put(fila, xt, "en espera", C.tenue)
        fila += 2
        leyenda = [(a, C.pc[i % 4], "█") for i, a in enumerate(self.alias)] + [(f"GPU de {self.alias[0]}", C.pc[0], "▓")]
        L.put(fila, x + 3, "quién calculó:", C.tenue)
        xx = x + 18
        for nombre, attr, ch in leyenda:
            if xx + len(nombre) + 3 < x + w - 2:
                L.put(fila, xx, ch, attr)
                L.put(fila, xx + 2, nombre, C.tenue)
            xx += len(nombre) + 4
        if len(tiempos) == len(self.C3_NOMBRES):
            frases = self._conclusion_c3(fin, tiempos, t_seq)
            lineas = [l for f in frases for l in envolver(f, w - 8)]
            libres = y + h - 2 - (fila + 2)
            for i, linea in enumerate(lineas[:max(0, libres)]):
                L.put(fila + 2 + i, x + 3, linea, C.ok if i == 0 else C.texto)
        else:
            self._pista(L, C, y, x, h, w, "carrera3")

    def _reparto_pc(self, L, C, fila, xx, ancho, c):
        """Barra apilada: parte de los escenarios que calculó cada PC (la GPU con ▓, del color de su PC)."""
        grupos = self.grupos(c)
        total = sum(g["n"] for g in grupos.values()) or 1
        orden = sorted(grupos.items(), key=lambda kv: (self._indice_nombre(kv[0]), "GPU" not in kv[0]))
        usado = 0
        for i, (nombre, g) in enumerate(orden):
            n = ancho - usado if i == len(orden) - 1 else int(round(g["n"] / total * ancho))
            k = self._indice_nombre(nombre)
            L.put(fila, xx + usado, ("▓" if "GPU" in nombre else "█") * max(0, n), C.pc[k % 4] if k >= 0 else C.texto)
            usado += max(0, n)

    def _indice_nombre(self, nombre):
        for i, a in enumerate(self.alias):
            if nombre == a or nombre.endswith(f" {a}"):
                return i
        return 99

    def _conclusion_c3(self, fin, tiempos, t_seq):
        nombres = dict(self.C3_NOMBRES)
        orden = sorted(tiempos, key=tiempos.get)
        g, ult = orden[0], orden[-1]
        f = [f"Ganó {nombres[g]}: {tiempos[g]:.2f} s, {tiempos[ult] / tiempos[g]:.1f}× más rápido que {nombres[ult]}"
             + (f" y {t_seq / tiempos[g]:.0f}× más rápido que el secuencial." if t_seq else ".")]
        ks = {k: v.res["k"] for k, v in fin.items()}
        cpu = {k: ks[k] for k in ("e1", "e2", "hibrido") if k in ks}
        if len(set(cpu.values())) == 1:
            kc = next(iter(cpu.values()))
            if ks.get("tres") == kc:
                f.append(f"Los 4 dieron el mismo k = {kc}: el mismo resultado, solo cambia la velocidad.")
            else:
                f.append(f"Los 3 de CPU dieron el mismo k = {kc}; tres niveles dio {ks.get('tres')}: la GPU calcula "
                         "con otra aritmética y puede diferir en unos pocos escenarios (V2 tolera 1e-6).")
        else:
            f.append("Atención: los k no coinciden (" + ", ".join(f"{nombres[k]} {v}" for k, v in ks.items()) + ").")
        gt = self.grupos(fin["tres"]) if "tres" in fin else {}
        gpu = [(n, v) for n, v in gt.items() if "GPU" in n]
        if gpu:
            total = sum(v["n"] for v in gt.values()) or 1
            f.append(f"En tres niveles, {gpu[0][0]} sola calculó el {pct(gpu[0][1]['n'] / total, 0)} de los escenarios.")
        if "e1" in tiempos and "e2" in tiempos:
            t1, t2 = tiempos["e1"], tiempos["e2"]
            f.append(f"E2 le sacó {t1 / t2:.2f}× a E1: reparte por demanda y no espera a la PC lenta." if t2 < t1 else
                     f"E1 le ganó a E2 ({t2 / t1:.2f}×): con todos los núcleos, los mensajes de la cola pesaron más.")
        return f

    def _marco_serie(self, L, C, y, x, h, w, c):
        if c.activa:
            caja(L, C, y, x, h, w, c.titulo, C.aviso, "k para detener")
        else:
            caja(L, C, y, x, h, w, c.titulo, C.ok if c.rc == 0 else C.mal,
                 f"{c.fin - c.inicio:.1f} s · l: salida" if w < 100 else
                 f"{c.fin - c.inicio:.1f} s de pared · l: salida completa")

    def _estado_paso(self, L, C, fila, xx, c, i):
        """Escribe «calculando…» o «en espera» si el paso i no tiene resultado; devuelve el resultado o None."""
        r = c.resultados[i]
        if r and "tiempo" in r:
            return r
        if r:
            L.put(fila, xx, f"falló (código {r['rc']}) · l: salida", C.mal)
        elif c.activa and i == c.actual:
            t = time.time() - c.t_paso
            L.put(fila, xx, f"{SPIN[int(t * 10) % len(SPIN)]} calculando… {t:5.1f} s", C.aviso)
        else:
            L.put(fila, xx, "en espera" if c.activa else "—", C.tenue)
        return None

    def _carrera(self, L, C, y, x, h, w, c):
        self._marco_serie(L, C, y, x, h, w, c)
        h0 = self._hilos(0)
        n = c.pasos[0]["cmd"][c.pasos[0]["cmd"].index("--n") + 1]
        L.put(y + 1, x + 3, f"N = {corto(int(n))} en cada backend · {self.alias[0]} con {h0} núcleos · speedup frente "
                            f"al serial de esta carrera (ideal {h0}×)"[: w - 6], C.tenue)
        fila = y + 3
        ancho = w >= 100  # en terminales angostas se omiten «CPU activas» y la huella
        tx = x + (51 if ancho else 35)
        bw = max(6, w - (96 if ancho else 56))
        L.put(fila, x + 3, "backend          recursos       " + ("CPU activas" if ancho else ""), C.titulo)
        L.put(fila, tx, "tiempo", C.titulo)
        L.put(fila, tx + 2 + bw, "        speedup" + ("        k   huella" if ancho else ""), C.titulo)
        serial = c.resultados[0]["tiempo"] if c.resultados[0] and "tiempo" in c.resultados[0] else None
        tmax = serial or max((r["tiempo"] for r in c.resultados if r and "tiempo" in r), default=1)
        colores = [C.tenue, C.pc[0], C.aviso, C.ok, C.acento]
        for i, pso in enumerate(c.pasos):
            fila += 1
            rec = {"serial": "1 núcleo", "openmp": f"{pso['hilos']} hilos"}.get(
                pso["backend"], f"{pso['procesos']} procesos" if pso["backend"] != "hibrido"
                else f"{pso['procesos']} × {pso['hilos']} hilos")
            L.put(fila, x + 3, f"{pso['etiqueta']:<16} {rec:<14}", colores[i % len(colores)] | curses.A_BOLD)
            occ = c.ocupacion(i)
            if occ is not None and ancho:
                L.put(fila, x + 35, f"≈ {occ:4.1f}", C.nivel(occ / max(1, len(self.monitores[0].uso))))
            r = self._estado_paso(L, C, fila, tx, c, i)
            if not r:
                continue
            barra(L, fila, tx, bw, r["tiempo"] / tmax, colores[i % len(colores)], C.tenue, "█", " ")
            L.put(fila, tx + 1 + bw, f"{r['tiempo']:6.2f} s", C.texto)
            if serial:
                L.put(fila, tx + 12 + bw, f"{serial / r['tiempo']:5.2f}×", C.ok if i else C.tenue)
            if ancho:
                L.put(fila, tx + 19 + bw, f"{r['k']:>9}", C.texto)
                L.put(fila, tx + 29 + bw, r["huella"], C.tenue)
        fila += 2
        hechos = [r for r in c.resultados if r and "tiempo" in r]
        if hechos and not c.activa:
            ks, hs = {r["k"] for r in hechos}, {r["huella"] for r in hechos}
            if len(hechos) == len(c.pasos) and len(ks) == 1 and len(hs) == 1:
                L.put(fila, x + 3, f"✔ V1 · los {len(hechos)} backends dan el mismo k = {hechos[0]['k']} "
                                   f"(p̂ = {pct(hechos[0]['p'])}) y la misma huella"[: w - 6], C.ok)
            elif len(ks) > 1 or len(hs) > 1:
                L.put(fila, x + 3, "✘ V1 · los backends no coinciden: revisar la salida (l)", C.mal)
        elif c.activa:
            L.put(fila, x + 3, "Miren arriba el recuadro de master: cuántos núcleos enciende cada backend.", C.texto)
        if serial and fila + len(c.pasos) + 3 < y + h - 4:
            fila += 2
            L.put(fila, x + 3, "Speedup", C.titulo)
            L.put(fila, x + 12, f"(┆ = ideal {h0}×, un núcleo por unidad)", C.tenue)
            sw = w - 34
            for i, pso in enumerate(c.pasos):
                fila += 1
                r = c.resultados[i]
                L.put(fila, x + 3, pso["etiqueta"][:16], colores[i % len(colores)])
                if r and "tiempo" in r:
                    s = serial / r["tiempo"]
                    barra(L, fila, x + 20, sw, s / (h0 * 1.15), colores[i % len(colores)], C.tenue, "█", " ")
                    L.put(fila, x + 21 + sw, f"{s:5.2f}×", C.texto)
                L.put(fila, x + 20 + int(round(sw / 1.15)), "┆", C.aviso)
        self._pista(L, C, y, x, h, w, "carrera")

    def _afinidad(self, L, C, y, x, h, w, c):
        self._marco_serie(L, C, y, x, h, w, c)
        ncpu = max(1, len(self.monitores[0].uso))
        pso = c.pasos[0]
        L.put(y + 1, x + 3, f"N = {corto(N_AFINIDAD)} · {pso['procesos']} procesos × {pso['hilos']} hilos "
                            f"en {self.alias[0]} · mpirun --bind-to none"[: w - 6], C.tenue)
        fila = y + 3
        bw = max(10, w - 62)
        L.put(fila, x + 3, "OMP_PROC_BIND", C.titulo)
        L.put(fila, x + 25, "CPU activas", C.titulo)
        L.put(fila, x + 28 + bw, "tiempo", C.titulo)
        for i, p in enumerate(c.pasos):
            fila += 2
            L.put(fila, x + 3, p["etiqueta"], (C.mal if i == 0 else C.ok))
            occ = c.ocupacion(i)
            if occ is not None:
                barra(L, fila, x + 25, bw, occ / ncpu, C.nivel(occ / ncpu), C.tenue)
                L.put(fila + 1, x + 25, f"≈ {occ:.1f} de {ncpu} CPU", C.tenue)
            r = self._estado_paso(L, C, fila, x + 28 + bw, c, i)
            if r:
                L.put(fila, x + 28 + bw, f"{r['tiempo']:6.2f} s", C.texto)
        fila += 2
        vs = [c.uso_medio(i) for i in range(len(c.pasos))]
        if any(vs) and fila + 6 < y + h - 4:
            L.put(fila, x + 3, f"Uso medio de cada CPU de {self.alias[0]} durante cada corrida", C.titulo)
            mitad = (w - 6) // 2
            for i, v in enumerate(vs):
                xx = x + 3 + i * mitad
                L.put(fila + 1, xx, c.pasos[i]["etiqueta"], C.mal if i == 0 else C.ok)
                barras_v(L, C, fila + 2, xx, mitad - 2, 4, v)
            fila += 8
        a, b = c.resultados
        if a and b and "tiempo" in a and "tiempo" in b:
            L.put(fila, x + 3, f"Con close los hilos se amontonan en los mismos núcleos: {a['tiempo'] / b['tiempo']:.1f}× "
                               f"más lento. Mismo resultado: k = {a['k']} en los dos."[: w - 6],
                  C.aviso if a["k"] == b["k"] else C.mal)
        self._pista(L, C, y, x, h, w, "afinidad")

    def _riesgo(self, L, C, y, x, h, w):
        caja(L, C, y, x, h, w, "Riesgo de inundación", C.borde,
             "Tab campo · ←/→ cambia · c convergencia · q volver" if w >= 100 else "")
        limite = y + h - 1 - 3
        cfg = self.configs[self.r_cfg] if self.configs else {"estacion": "?", "regimen": "?", "id": "?"}
        corto_ = w < 100
        campos = [("" if corto_ else "Estación", f"{cfg['estacion']} · {cfg['regimen'].replace('_', ' ')}"),
                  ("C" if corto_ else "Capacidad C", f"{self.r_c:g} mm/día"), ("U" if corto_ else "Umbral U",
                                                                                 f"{self.r_u:g} mm")]
        xx, fila = x + 3, y + 1
        for i, (et, val) in enumerate(campos):
            if et:
                L.put(fila, xx, et, C.tenue)
                xx += len(et) + 1
            txt = f"‹ {val} ›"
            L.put(fila, xx, txt, C.sel if i == self.r_campo else C.acento)
            xx += len(txt) + (1 if corto_ else 3)
        c = self.corrida
        fila += 2
        if isinstance(c, Serie) and c.clave == "explorar" and c.activa:
            t = time.time() - c.inicio
            L.put(fila, x + 3, f"{SPIN[int(t * 10) % len(SPIN)]} calculando la curva con N = {corto(N_RIESGO)}…",
                  C.aviso)
        elif isinstance(c, Serie) and c.clave == "explorar" and c.rc:
            L.put(fila, x + 3, f"El cálculo falló (código {c.rc}); l muestra la salida.", C.mal)
        elif self.r_res is None:
            L.put(fila, x + 3, "Sin curva todavía.", C.tenue)
        if self.r_res is None or not self.r_res["u"]:
            self._pista(L, C, y, x, h, w, "riesgo")
            return
        cv, u = self.r_res, int(round(self.r_u))
        if 1 <= u <= len(cv["u"]):
            p, lo, hi = cv["p"][u - 1], cv["lo"][u - 1], cv["hi"][u - 1]
        else:
            p, (lo, hi) = 0.0, riesgo.wilson(0, cv["n"])
        if not (c and c.clave == "explorar" and c.activa):
            r = self.r_fila.resultados[0]
            L.put(fila, x + 3, f"P(Amax > {u} mm) =", C.texto)
            L.put(fila, x + 22, pct(p), C.ok | curses.A_BOLD)
            intervalo = f"[{pct(lo, 2)}, {pct(hi, 2)}]"
            detalle = intervalo if corto_ else f"Wilson 95 % {intervalo} · N = {corto(cv['n'])} · "                                                f"{r['tiempo']:.2f} s".replace(".", ",")
            L.put(fila, x + 32, detalle[: w - 35], C.tenue)
        fila += 2
        gh = max(3, min(8, h - 21))
        umax = next((uu for uu, pp in zip(cv["u"], cv["p"]) if pp < 0.01), cv["u"][-1])
        umax = min(cv["u"][-1], max(umax, u + 20))
        xs = [0] + [uu for uu in cv["u"] if uu <= umax]
        ys = [1.0] + cv["p"][: len(xs) - 1]
        pw = w - 14
        if fila + gh + 1 < limite:
            L.put(fila, x + 3, "100 %", C.tenue)
            L.put(fila + gh - 1, x + 3, "  0 %", C.tenue)
            curva(L, C, fila, x + 10, pw, gh, xs, ys, C.pc[0], marca=u)
            ejes = f"0 mm{'':>{max(1, pw // 2 - 6)}}{umax // 2} mm"
            L.put(fila + gh, x + 10, ejes, C.tenue)
            L.put(fila + gh, x + 10 + pw - len(f"{umax} mm"), f"{umax} mm", C.tenue)
            L.put(fila + gh, x + 10 + max(0, min(pw - 6, int(u / max(1, umax) * (pw - 1)) - 1)), f"U", C.aviso)
            fila += gh + 2
        if fila >= limite:
            self._pista(L, C, y, x, h, w, "riesgo")
            return
        L.put(fila, x + 3, "Convergencia: la misma P con N creciente (c)", C.titulo)
        conv = self.conv
        if conv is None:
            L.put(fila + 1, x + 5, f"Pulsa c: N = {corto(NS_CONV[0])} … {corto(NS_CONV[-1])} con este C y este U; "
                                   "el intervalo se estrecha como 1/√N."[: w - 8], C.tenue)
            self._pista(L, C, y, x, h, w, "riesgo")
            return
        hechos = [r for r in conv.resultados if r and "tiempo" in r]
        a = min((r["lo"] for r in hechos), default=0.0)
        b = max((r["hi"] for r in hechos), default=1.0)
        if b - a < 0.01:
            a, b = max(0.0, (a + b) / 2 - 0.005), min(1.0, (a + b) / 2 + 0.005)
        bw = max(10, w - 44)
        for i, n in enumerate(NS_CONV):
            fila += 1
            if fila >= limite:
                break
            L.put(fila, x + 5, f"N = {corto(n):>4}", C.texto)
            r = self._estado_paso(L, C, fila, x + 16, conv, i)
            if not r:
                continue

            def pos(v):
                return x + 16 + int(round((v - a) / (b - a) * (bw - 1)))
            i0, i1, ip = pos(r["lo"]), pos(r["hi"]), pos(r["p"])
            L.put(fila, i0, "─" * max(1, i1 - i0 + 1), C.tenue)
            L.put(fila, i0, "├", C.tenue)
            L.put(fila, i1, "┤", C.tenue)
            L.put(fila, ip, "●", C.ok)
            L.put(fila, x + 18 + bw, f"{pct(r['p'], 2)} ± {pct((r['hi'] - r['lo']) / 2, 2)}", C.texto)
        self._pista(L, C, y, x, h, w, "riesgo")

    def _en_curso(self, L, C, y, x, h, w, c):
        caja(L, C, y, x, h, w, c.titulo, C.aviso, "k para detener")
        t = time.time() - c.inicio
        L.put(y + 2, x + 3, f"{SPIN[int(t * 10) % len(SPIN)]}  calculando…  {t:6.1f} s", C.aviso)
        cmd = shlex.join(c.cmd)
        L.put(y + 3, x + 3, cmd if len(cmd) <= w - 6 else cmd[: w - 7] + "…", C.tenue)
        fila = y + 5
        ancho = max(10, w - 46)
        if c.bloques or c.avance:
            L.put(fila, x + 3, "Trabajo de cada PC, en vivo" + (" (simulado en esta PC)" if self.a.local else ""),
                  C.texto)
            for pc, frac, texto in self._vivo(c):
                fila += 1
                k = self.alias.index(pc) if pc in self.alias else (0 if "GPU" in pc else -1)
                col = C.pc[k % 4] if k >= 0 else C.texto
                L.put(fila, x + 5, f"{pc[:14]:<14}", col)
                barra(L, fila, x + 20, ancho, frac, col, C.tenue)
                L.put(fila, x + 21 + ancho, texto[: w - ancho - 25], C.texto)
        else:
            L.put(fila, x + 3, "Mira arriba cómo se llenan los núcleos de cada PC:", C.texto)
            for i, m in enumerate(self.monitores):
                fila += 1
                L.put(fila, x + 5, f"{m.alias:<14}", C.pc[i % 4])
                barra(L, fila, x + 20, ancho, m.total, C.nivel(m.total), C.tenue)
                L.put(fila, x + 21 + ancho, f"{m.total * 100:4.0f}%", C.nivel(m.total))
        if self.historial.get("e1") and c.clave == "e2":
            fila += 2
            L.put(fila, x + 3, f"E1 tardó {self.historial['e1'].res['tiempo']:.2f} s: ¿bajará con E2?", C.aviso)
        pista = envolver("» " + self.PISTAS.get(c.clave, ""), w - 8)[:3]
        fila += 2
        tope = y + h - 2 - len(pista)
        if c.eventos and tope - fila >= 2:
            L.put(fila, x + 3, "Lo que está pasando", C.titulo)
            lineas = []
            for t, texto in c.eventos:
                partes = envolver(texto, w - 16)
                lineas += [(f"{t:5.1f} s", partes[0])] + [("", p) for p in partes[1:]]
            for i, (t, texto) in enumerate(lineas[-(tope - fila - 1):]):
                L.put(fila + 1 + i, x + 3, f"{t:>7}", C.tenue)
                L.put(fila + 1 + i, x + 12, texto, C.texto)
        self._pista(L, C, y, x, h, w, c.clave)

    def _vivo(self, c):
        """(PC, fracción de la barra, texto) por PC: bloques recibidos (E2, tres) o avance del tramo (E1, híbrido)."""
        orden = list(dict.fromkeys(c.mapa))
        if c.bloques:
            acc = c.bloques_por_pc()
            total = sum(acc.values()) or 1
            mx = max(acc.values()) or 1
            return [(pc, acc.get(pc, 0) / mx, f"{acc.get(pc, 0):>4} bloques  {pct(acc.get(pc, 0) / total, 0):>5}")
                    for pc in orden if pc in acc or not pc.startswith("la GPU")]
        filas = []
        for pc in orden:
            mios = [c.avance[i] for i, a in enumerate(c.mapa) if a == pc and i in c.avance]
            hecho, total = sum(h for h, _ in mios), sum(t for _, t in mios)
            frac = hecho / total if total else 0.0
            filas.append((pc, frac, "terminó, espera" if pc in c.listas else f"{pct(frac, 0)} de su parte"))
        return filas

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
        filas_max = h - 9 - (4 if c.clave in ("e1", "e2") else 0) - 3  # 3 filas para el relato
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
            fila += 4
        self._relato(L, C, fila + 2, x, y, h, w, c)

    def relato_final(self, c):
        """Lo que pasó en la corrida, en frases, a partir de las líneas [verif] de cada rango."""
        r = c.res
        if not r or not r["rangos"] or c.clave not in ("e1", "e2", "tres", "hibrido"):
            return []
        grupos = {}
        for q in r["rangos"]:
            rr = int(q.get("rango", -1))
            rol = r["roles"].get(q.get("rango"), ("", ""))[0]
            nl = float(q.get("n_local", 0))
            if rol == "maestro" or (c.clave == "e2" and rr == 0 and nl == 0):
                continue
            if self.a.local and c.mapa:
                nombre = c.pc(rr)
            else:
                k = self.indice_pc(q.get("nodo"))
                nombre = self.monitores[k].alias if k >= 0 else q.get("nodo", "?")
            if rol == "gpu":
                nombre = f"la GPU de {nombre}"
            g = grupos.setdefault(nombre, dict(rangos=0, n=0.0, bloques=0, t=0.0, hilos=q.get("hilos", "")))
            g["rangos"] += 1
            g["n"] += nl
            g["bloques"] += int(float(q.get("bloques", 0) or 0))
            g["t"] = max(g["t"], float(q.get("t_computo", 0)))
        if not grupos:
            return []
        N = sum(g["n"] for g in grupos.values()) or 1
        t = r["tiempo"] or 0
        orden = sorted(grupos.items(), key=lambda kv: kv[1]["t"])
        (rapida, gr), (lenta, gl) = orden[0], orden[-1]
        por_trabajo = sorted(grupos.items(), key=lambda kv: -kv[1]["n"])
        terminaron = ", ".join(f"{pc} a los {g['t']:.2f} s" for pc, g in orden)
        f = []
        if c.clave == "e1":
            p = sum(g["rangos"] for g in grupos.values())
            f.append(f"Master partió los {corto(int(N))} escenarios en {p} tramos iguales de {corto(int(N // p))}, "
                     "sin mirar qué PC es más rápida: "
                     + ", ".join(f"{pc} recibió {g['rangos']} ({pct(g['n'] / N, 0)})" for pc, g in grupos.items()) + ".")
            f.append(f"Terminaron de calcular: {terminaron}.")
            if len(grupos) > 1:
                f.append(f"{rapida} estuvo {gl['t'] - gr['t']:.2f} s sin trabajo esperando a {lenta}: por eso el "
                         f"tiempo de E1 ({t:.2f} s) lo marca la PC más lenta.")
        elif c.clave == "e2":
            nb = sum(g["bloques"] for g in grupos.values())
            tam = c.tam_bloque or (int(N // nb) if nb else 0)
            f.append(f"El rango 0, en master, no calculó: repartió {nb} bloques de {corto(tam)} "
                     "escenarios, uno a cada rango que pedía otro.")
            f.append("Se los llevaron así: " + ", ".join(
                f"{pc} {g['bloques']} bloques ({pct(g['n'] / N, 0)})" for pc, g in por_trabajo) + ".")
            f.append(f"La PC más rápida pidió más bloques y así todas terminaron casi juntas, entre {gr['t']:.2f} y "
                     f"{gl['t']:.2f} s.")
            e1 = self.historial.get("e1")
            if e1 and e1.res and e1.res["tiempo"]:
                t1 = e1.res["tiempo"]
                f.append(f"Con los mismos procesos y N, E1 tardó {t1:.2f} s y E2 {t:.2f} s"
                         + (f": E2 fue {t1 / t:.2f}× más rápido." if t < t1 else f": E1 fue {t / t1:.2f}× más rápido."))
        elif c.clave == "tres":
            f.append("Master solo coordinó la cola; la GPU y los núcleos de las PC pidieron bloques al mismo tiempo.")
            f.append("Reparto: " + ", ".join(
                f"{pc} {g['bloques']} bloques ({pct(g['n'] / N, 0)})" for pc, g in por_trabajo) + ".")
            gpu = [(pc, g) for pc, g in grupos.items() if pc.startswith("la GPU")]
            if gpu:
                pc, g = gpu[0]
                f.append(f"{pc[0].upper() + pc[1:]} sola hizo el {pct(g['n'] / N, 0)} del trabajo.")
        else:  # híbrido
            f.append("Un proceso MPI por PC y, dentro de cada uno, hilos OpenMP: "
                     + ", ".join(f"{pc} con {g['hilos'] or '?'} hilos" for pc, g in grupos.items()) + ".")
            f.append(f"Cada PC recibió la misma parte del trabajo. Terminaron: {terminaron}.")
            if len(grupos) > 1:
                f.append(f"Como el reparto entre PC es fijo, {lenta} marcó el tiempo total ({t:.2f} s) y {rapida} "
                         f"esperó {gl['t'] - gr['t']:.2f} s.")
        return f

    def _relato(self, L, C, fila, x, y, h, w, c):
        """Dibuja el relato final desde `fila`; si no cabe, deja la pista de siempre."""
        lineas = [l for frase in self.relato_final(c) for l in envolver(frase, w - 8)]
        libres = y + h - 2 - fila
        if not lineas or libres < 3:
            return self._pista(L, C, y, x, h, w, c.clave)
        L.put(fila, x + 3, "Qué pasó, en palabras" + (" (simulado en esta PC)" if self.a.local else ""), C.titulo)
        for i, linea in enumerate(lineas[: libres - 1]):
            L.put(fila + 1 + i, x + 5, linea, C.texto)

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
        if self.vista == "riesgo":
            partes = [("Tab", "campo"), ("← →", "cambiar"), ("c", "convergencia"), ("↑↓", "elegir"),
                      ("Enter/0-9", "ejecutar"), ("k", "detener"), ("q", "volver")]
        else:
            partes = [("↑↓", "elegir"), ("Enter/0-9", "ejecutar"), ("+ −", "N"), ("p", "procesos"), ("v", "V1"),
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
            if self.vista in ("medidos", "salida", "riesgo"):
                serie_riesgo = isinstance(self.corrida, Serie) and self.corrida.clave in ("explorar", "convergencia")
                self.vista = "corrida" if self.corrida and not serie_riesgo else "inicio"
                return True
            return activa  # no se sale con una corrida en marcha
        if self.vista == "riesgo" and self._tecla_riesgo(k, activa):
            return True
        if k == ord("k") and activa:
            self.cola, self.pausa_hasta = [], 0.0
            self.corrida.detener()
        elif k == ord("k") and self.cola:  # en la pausa entre repeticiones
            self.cola, self.pausa_hasta = [], 0.0
        elif k == ord("r") and not activa and not self.cola:
            self.reps = REPS[(REPS.index(self.reps) + 1) % len(REPS)] if self.reps in REPS else REPS[0]
        elif k == ord("l") and self.corrida:
            self.vista = "corrida" if self.vista == "salida" else "salida"
        elif k in (curses.KEY_UP, ord("w")):
            self.sel = (self.sel - 1) % len(self.MENU)
        elif k in (curses.KEY_DOWN, ord("s")):
            self.sel = (self.sel + 1) % len(self.MENU)
        elif k in (curses.KEY_ENTER, 10, 13, ord(" ")):
            self.ejecutar(self.MENU[self.sel][2])
        elif 0 <= k < 256 and chr(k) in [m[0] for m in self.MENU]:
            self.sel = [m[0] for m in self.MENU].index(chr(k))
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

    def _tecla_riesgo(self, k, activa):
        """Teclas propias del explorador de riesgo; True si la tecla se usó."""
        if k == 9:
            self.r_campo = (self.r_campo + 1) % 3
            return True
        if k == ord("c"):
            if not activa:
                self.ejecutar("convergencia")
            return True
        if k not in (curses.KEY_LEFT, curses.KEY_RIGHT):
            return False
        d = 1 if k == curses.KEY_RIGHT else -1
        if self.r_campo == 0 and self.configs:
            self.r_cfg = (self.r_cfg + d) % len(self.configs)
            self.r_pendiente, self.conv = True, None
        elif self.r_campo == 1:
            caps = sorted(set(CAPS) | {self.r_c})
            i = caps.index(self.r_c) + d
            if 0 <= i < len(caps):
                self.r_c = caps[i]
                self.r_pendiente, self.conv = True, None
        else:
            self.r_u = max(5.0, min(500.0, self.r_u + 5 * d))
            self.conv = None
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
        if t in ("der", "izq", "tab", "conv"):
            return {"der": curses.KEY_RIGHT, "izq": curses.KEY_LEFT, "tab": 9, "conv": ord("c")}[t]
        return ord(t[0])

    def cerrar(self):
        for m in self.monitores:
            m.detener()
        self.gpu.detener()
        if self.corrida:
            self.corrida.detener()
        shutil.rmtree(self.tmp, ignore_errors=True)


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
        return subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=RAIZ, stdin=subprocess.DEVNULL, capture_output=True, text=True,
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
    ap.add_argument("--n", type=int, default=100_000_000,
                    help="escenarios de las opciones del clúster (2 a 6); + y − lo cambian")
    ap.add_argument("--procesos", type=int, default=8)
    ap.add_argument("--repeticiones", type=int, choices=[1, 3, 5, 10], default=1,
                    help="veces seguidas que corre cada opción del clúster (2 a 6); la tecla r lo cambia")
    ap.add_argument("--sin-relato", action="store_true",
                    help="no pasar --progreso a los binarios (sin relato en vivo; el relato final se mantiene)")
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
