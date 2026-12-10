"""T52: manifiesto de entrega con SHA-256 sobre un repositorio git temporal."""

import hashlib
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("manifiesto_entrega", ROOT / "scripts" / "manifiesto_entrega.py")
me = importlib.util.module_from_spec(spec)
spec.loader.exec_module(me)


def repo(tmp_path):
    def g(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True,
                       capture_output=True)
    g("init", "-q")
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "informe-final.pdf").write_bytes(b"%PDF prueba")
    (tmp_path / "README.md").write_text("hola\n", encoding="utf-8")
    g("add", ".")
    g("commit", "-q", "-m", "x")
    g("tag", "entrega-final")
    return tmp_path


def test_hashes_y_rutas_faltantes(tmp_path):
    r = repo(tmp_path)
    md, faltan = me.generar("entrega-final", ["README.md", "reports", "presentacion"], raiz=r)
    assert hashlib.sha256(b"%PDF prueba").hexdigest() in md
    assert hashlib.sha256(b"hola\n").hexdigest() in md
    assert faltan == ["presentacion"]
    assert "`presentacion`" in md


def test_hash_sobre_lo_versionado(tmp_path):
    r = repo(tmp_path)
    (r / "README.md").write_text("cambiado sin commit\n", encoding="utf-8")
    md, _ = me.generar("entrega-final", ["README.md"], raiz=r)
    assert hashlib.sha256(b"hola\n").hexdigest() in md
