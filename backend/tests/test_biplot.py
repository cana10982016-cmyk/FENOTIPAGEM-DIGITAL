"""Biplot tratamento × variável."""
import numpy as np

from app import biplot
from app.geometry import plots_of

TRTS = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in range(1, 6)]
CRO = {"kind": "frac", "rows": 3, "cols": 5, "cells": [[f"{t}{b}" for t in range(1, 6)] for b in "ABC"],
       "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}


def _vals(seed=0):
    rng = np.random.default_rng(seed)
    out = {}
    for t in range(1, 6):
        for b in "ABC":
            g = t + rng.normal(0, 0.1)
            # A e B sobem juntos com o tratamento; C desce (oposto); D não tem relação
            out[f"{t}{b}"] = {"A": 10 + g, "B": 50 + 3 * g, "C": 100 - 2 * g, "D": float(rng.normal(5, 1))}
    return out


def test_setas_e_pontos_coerentes():
    r = biplot.analisar(plots_of(CRO, TRTS), _vals(), TRTS, ["A", "B", "C", "D"])
    assert not r["erro"] and len(r["trts"]) == 5 and len(r["vars"]) == 4
    assert r["explicada"][0] > 70 and sum(r["explicada"]) <= 100.0001
    v = {x["k"]: np.array([x["x"], x["y"]]) for x in r["vars"]}
    cos = lambda a, b: float(a @ b / np.linalg.norm(a) / np.linalg.norm(b))  # noqa: E731
    assert cos(v["A"], v["B"]) > 0.95 and cos(v["A"], v["C"]) < -0.95
    # T5 (maior A) fica do lado da seta de A; T1 do lado oposto
    t = {x["code"]: np.array([x["x"], x["y"]]) for x in r["trts"]}
    assert t["5"] @ v["A"] > 0 > t["1"] @ v["A"]
    s = biplot.svg(r)
    assert s.startswith("<svg") and "Componente 1" in s and s.count("<circle") == 5


def test_poucos_dados():
    assert biplot.analisar(plots_of(CRO, TRTS[:2]), _vals(), TRTS[:2], ["A", "B"])["erro"]
    assert biplot.analisar(plots_of(CRO, TRTS), _vals(), TRTS, ["A"])["erro"]
