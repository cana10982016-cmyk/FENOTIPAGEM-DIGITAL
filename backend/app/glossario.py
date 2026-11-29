"""Glossário das siglas para o laudo e o link do cliente.

A fonte é frontend/glossario.json, a mesma usada pelo "?" dos índices e pela lista de siglas do sistema.
O laudo mostra só as siglas que aparecem nele.
"""
from __future__ import annotations

import html
import json
import re
from functools import lru_cache

from . import config

CSS = """
.glos{width:100%;border-collapse:collapse;font-size:10.5pt}
.glos td{text-align:left;vertical-align:top;padding:5px 6px;border-bottom:1px solid var(--linha,#ddd)}
.glos td:first-child{font-weight:700;white-space:nowrap;width:11%}
.glos td b{display:block}
.glos .lei{color:#444}
.glos-g{font-size:9.5pt;text-transform:uppercase;letter-spacing:.04em;color:#666;margin:12px 0 2px}
"""


@lru_cache(maxsize=1)
def _dados() -> dict:
    try:
        return json.loads((config.FRONTEND_DIR / "glossario.json").read_text(encoding="utf-8"))
    except Exception:
        return {"grupos": [], "siglas": {}}


def usadas(texto: str) -> list[str]:
    """Siglas do glossário que aparecem no texto (sem contar imagens embutidas nem estilos)."""
    texto = re.sub(r"data:[^\"')]+", " ", texto)
    texto = re.sub(r"<style.*?</style>", " ", texto, flags=re.S)
    texto = re.sub(r"<[^>]+>", " ", texto)
    ks = [k for k in _dados()["siglas"] if k != "Letras" and re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", texto)]
    if "CV" in ks:  # tabelas com teste de médias
        ks.append("Letras")
    return ks


def pagina(texto: str) -> str:
    """HTML da página 'Siglas usadas neste relatório' (vazio se nenhuma sigla aparece)."""
    d = _dados()
    ks = set(usadas(texto))
    if not ks:
        return ""
    e = html.escape
    partes = []
    for g in d["grupos"]:
        itens = [(k, v) for k, v in d["siglas"].items() if k in ks and v.get("grupo") == g["id"]]
        if not itens:
            continue
        partes.append(f'<div class="glos-g">{e(g["titulo"])}</div><table class="glos"><tbody>'
                      + "".join(f'<tr><td>{e(k)}</td><td><b>{e(v["nome"])}</b>{e(v["simples"])} <span class="lei">{e(v["leitura"])}</span></td></tr>'
                                for k, v in itens)
                      + "</tbody></table>")
    return f'<style>{CSS}</style><h2>Siglas usadas neste relatório</h2>' + "".join(partes)
