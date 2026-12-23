"""Número de colmos (ou perfilhos) por parcela estimado pelo drone, calibrado com a contagem feita no campo.

A cobertura do dossel explicou 69% da variação do número de colmos em Khuimphukhieo et al. (2025, Computers and Electronics
in Agriculture 237: 110658). A relação muda com a idade e a variedade, por isso o modelo é sempre ajustado com a contagem do
próprio ensaio, no voo mais próximo da data em que ela foi feita. Basta contar parte das parcelas (8 ou mais): as outras saem
do modelo. Se ele não acertar as parcelas que não viu, a estimativa não é mostrada.
"""
from __future__ import annotations

from datetime import date

from . import previsao
from .campo import espacamento

ALVOS = ("COLMOS", "PERF")
MEDIDAS = ("CC", "ESTANDE", "ALT", "VOL", "ExGveg", "NDVI", "NDRE")
R2_MIN = 0.3   # abaixo disso a estimativa não serve
DIAS_MAX = 15  # diferença entre a contagem e o voo a partir da qual sai aviso


def _d(s) -> date | None:
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def voo_mais_proximo(voos: list, data_aval: str):
    """(voo, dias de diferença). Sem data na contagem ou nos voos, o último voo."""
    da = _d(data_aval)
    com = [(abs((_d(f.data_voo) - da).days), f) for f in voos if _d(f.data_voo)] if da else []
    if not com:
        return voos[-1], None
    dias, f = min(com, key=lambda x: x[0])
    return f, dias


def estimar(plots, X: dict, Y: dict, alvo: str, trts: list, ficha: dict | None, dias: int | None, alpha: float = 0.05) -> dict:
    out = previsao.prever(plots, X, Y, [*MEDIDAS, *previsao.TEXTURA], alvo, X, trts, alpha)
    out["dias"] = dias
    out["contadas"] = sum(1 for p in plots if p.trt and (Y.get(p.id) or {}).get(alvo) is not None)
    if out.get("erro"):
        return out
    best = next(m for m in out["modelos"] if m["modelo"] == out["escolhido"])
    out["confiavel"] = best["R2"] is not None and best["R2"] >= R2_MIN
    if dias is None:
        out["avisos"].append("Sem data na contagem ou no voo: não dá para saber se foram feitos na mesma época.")
    elif dias > DIAS_MAX:
        out["avisos"].append(f"O voo mais próximo está a {dias} dias da contagem. O número de colmos muda nesse intervalo; "
                             "o ideal é voar na mesma semana.")
    if alvo == "COLMOS":
        out["por_ha"] = 10000 / espacamento(ficha)  # colmos/m de linha → colmos/ha
    if not out["confiavel"]:
        for k in ("previsto", "analise"):
            out.pop(k, None)
    return out
