"""Glossário das siglas: uma fonte só (frontend/glossario.json) para o sistema, o link do cliente e o laudo."""
import json
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-glos-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from app import config, glossario  # noqa: E402
from app.indices import INDICES  # noqa: E402


def test_todas_as_siglas_do_drone_tem_explicacao():
    d = json.loads((config.FRONTEND_DIR / "glossario.json").read_text(encoding="utf-8"))
    grupos = {g["id"] for g in d["grupos"]}
    for k in INDICES:
        assert k in d["siglas"], f"falta explicar {k} em frontend/glossario.json"
    for k, v in d["siglas"].items():
        assert v["grupo"] in grupos and v["nome"] and v["simples"] and v["leitura"], k


def test_laudo_mostra_so_as_siglas_usadas():
    h = '<table><tr><td>CC (%)</td><td>TCH</td></tr></table><p>CV (%) 12,3</p><img src="data:image/png;base64,NDVIGLIExG">'
    assert glossario.usadas(h) == ["CC", "TCH", "CV", "Letras"]
    p = glossario.pagina(h)
    assert "Siglas usadas neste relatório" in p and "Cobertura do canavial" in p and "NDVI" not in p
    assert glossario.pagina("<p>nada aqui</p>") == ""
