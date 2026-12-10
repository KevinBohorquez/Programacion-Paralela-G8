#!/usr/bin/env python3
# T52 | Responsable: David (R1) | Manifiesto de la entrega final con SHA-256.
"""Genera docs/manifiesto-entrega.md: archivos de la entrega con su SHA-256 en una referencia de git.

Los hashes se calculan sobre el contenido versionado en --ref (por defecto la etiqueta entrega-final),
no sobre la copia de trabajo, para que coincidan en cualquier clon (Windows o Linux).

Ejemplo:
    python3 scripts/manifiesto_entrega.py --ref entrega-final
"""
import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/KevinBohorquez/Programacion-Paralela-G8"
# Carpetas o archivos que forman la entrega; las carpetas se expanden a sus archivos versionados.
ENTREGA = [
    "README.md",
    "reports/informe-final.pdf",
    "reports/informe",
    "reports/anexo-reproduccion.md",
    "presentacion",
    "docs/guia-reproduccion.md",
    "docs/manifiesto-entrega.md",
    "cronograma",
    "results/bench/analisis",
    "results/cientifico/t34_integridad.json",
    "results/figures/manifiesto-final.md",
]


def git(*args, raiz=RAIZ, binario=False):
    r = subprocess.run(["git", *args], cwd=raiz, capture_output=True, check=True)
    return r.stdout if binario else r.stdout.decode("utf-8").strip()


def archivos(ref, rutas, raiz=RAIZ):
    """Archivos versionados en ref bajo cada ruta; avisa de las rutas ausentes."""
    salida, faltan = [], []
    for ruta in rutas:
        lista = [f for f in git("ls-tree", "-r", "--name-only", ref, "--", ruta, raiz=raiz).splitlines() if f]
        (salida.extend(lista) if lista else faltan.append(ruta))
    return sorted(set(salida)), faltan


def sha256_en(ref, ruta, raiz=RAIZ):
    return hashlib.sha256(git("show", f"{ref}:{ruta}", raiz=raiz, binario=True)).hexdigest()


def generar(ref, rutas=ENTREGA, raiz=RAIZ):
    commit = git("rev-parse", f"{ref}^{{commit}}", raiz=raiz)
    lista, faltan = archivos(ref, [r for r in rutas if r != "docs/manifiesto-entrega.md"], raiz)
    filas = [f"| [`{f}`]({REPO_URL}/blob/{commit[:7]}/{f}) | `{sha256_en(ref, f, raiz)}` |" for f in lista]
    md = [
        "# Manifiesto de la entrega final (T52)",
        "",
        f"Referencia `{ref}`, commit [`{commit[:7]}`]({REPO_URL}/commit/{commit}). "
        "SHA-256 del contenido versionado en esa referencia (saltos de línea tal como están en git).",
        "",
        f"Para comprobarlo: `python3 scripts/manifiesto_entrega.py --ref {ref} --verificar`.",
        "",
        "| Archivo | SHA-256 |",
        "| --- | --- |",
        *filas,
        "",
    ]
    if faltan:
        md += ["Rutas de la entrega que no están en esta referencia: " + ", ".join(f"`{f}`" for f in faltan) + ".", ""]
    return "\n".join(md), faltan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", default="entrega-final", help="etiqueta o commit de la entrega")
    ap.add_argument("--salida", type=Path, default=RAIZ / "docs" / "manifiesto-entrega.md")
    ap.add_argument("--verificar", action="store_true", help="compara con el manifiesto existente sin escribir")
    a = ap.parse_args(argv)
    md, faltan = generar(a.ref)
    if a.verificar:
        ok = a.salida.exists() and a.salida.read_text(encoding="utf-8") == md
        print("manifiesto coincide" if ok else "manifiesto DISTINTO de la referencia")
        return 0 if ok else 1
    a.salida.write_text(md, encoding="utf-8", newline="\n")
    print(f"escrito {a.salida} ({md.count('| [`')} archivos)")
    for f in faltan:
        print(f"AVISO: {f} no está en {a.ref}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
