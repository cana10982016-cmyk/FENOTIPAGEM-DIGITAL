"""Correção espacial experimental (P-splines, tipo SpATS)."""
import numpy as np

from app import espacial
from app.geometry import plots_of

TRTS = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in range(1, 7)]
EFEITO = {str(i): 2.0 * i for i in range(1, 7)}


def _ensaio(gradiente: float, seed=1):
    rng = np.random.default_rng(seed)
    cells = [[f"{t}{b}" for t in rng.permutation(6) + 1] for b in "ABCD"]
    cro = {"kind": "frac", "rows": 4, "cols": 6, "cells": cells, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}
    plots = plots_of(cro, TRTS)
    vals = {}
    for p in plots:
        # mancha de solo: tendência suave nas colunas e linhas, que os blocos (linhas) não pegam inteira
        tend = gradiente * (np.sin(p.c / 5 * np.pi) + 0.5 * p.r / 3)
        vals[p.id] = {"CC": 50 + EFEITO[p.trt["code"]] + tend + rng.normal(0, 1.0)}
    return plots, vals


def test_corrige_tendencia_do_campo():
    plots, vals = _ensaio(8.0)
    r = espacial.analisar(plots, vals, TRTS, "CC")
    assert not r["erro"] and r["eficiencia"] > 1.5 and "reduziu" in r["conclusao"]
    verdade = np.array([EFEITO[t["code"]] for t in r["tratamentos"]])
    bruto = np.array([t["media"] for t in r["tratamentos"]])
    aj = np.array([t["media_aj"] for t in r["tratamentos"]])
    erro = lambda m: np.abs((m - m.mean()) - (verdade - verdade.mean())).mean()  # noqa: E731
    assert erro(aj) < erro(bruto)
    assert len(r["tendencia"]) == 24 and r["amplitude"] > 5


def test_sem_tendencia_quase_nao_muda():
    plots, vals = _ensaio(0.0)
    r = espacial.analisar(plots, vals, TRTS, "CC")
    assert not r["erro"] and r["eficiencia"] < 1.3
    for t in r["tratamentos"]:
        assert abs(t["media_aj"] - t["media"]) < 1.0


def test_poucos_dados():
    plots, vals = _ensaio(0.0)
    assert espacial.analisar(plots[:8], {p.id: vals[p.id] for p in plots[:8]}, TRTS, "CC")["erro"]
