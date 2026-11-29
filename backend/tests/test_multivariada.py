"""Comparação multivariada (Mahalanobis / Hotelling / Wilks).

Valores de referência conferidos com statsmodels (MANOVA CC + ExG + ALT ~ trt + bloco) e com o cálculo à mão
do T² de Hotelling usando a covariância dos resíduos.
"""
from types import SimpleNamespace

import numpy as np
import pytest

from app import multivariada as mv

T = [{"code": str(i), "sigla": f"T{i}", "ctrl": i == 1} for i in range(1, 7)]


def _dados():
    rng = np.random.default_rng(1)
    plots, res = [], {}
    for i, t in enumerate(T):
        for b in "ABCD":
            pid = f"{i + 1}{b}"
            cc = 60 + 3 * i + rng.normal(0, 4) + {"A": 0, "B": 2, "C": -1, "D": 1}[b]
            exg = 0.1 + 0.004 * cc + rng.normal(0, .01)
            alt = 2 + .05 * i + rng.normal(0, .15)
            plots.append(SimpleNamespace(id=pid, bloco=b, trt=t))
            res[pid] = {"CC": cc, "ExG": exg, "ALT": alt, "GLI": exg * 1.0000001}
    return plots, res


def test_wilks_e_hotelling():
    plots, res = _dados()
    A = mv.analisar(plots, res, T, ["CC", "ExG", "ALT", "GLI"], 0.05)
    assert A["delineamento"] == "DBC" and A["gl_res"] == 15
    assert A["variaveis"] == ["CC", "ExG", "ALT"]
    assert A["removidas"][0]["var"] == "GLI"
    g = A["geral"]
    assert g["wilks"] == pytest.approx(0.103793267, rel=1e-6)
    assert g["F"] == pytest.approx(3.077024567, rel=1e-6)
    assert g["P"] == pytest.approx(0.002827128, rel=1e-5)
    p12 = A["pares"][0]
    assert (p12["a"], p12["b"]) == ("1", "2")
    assert p12["D2"] == pytest.approx(0.905729795, rel=1e-6)
    assert p12["F"] == pytest.approx(0.523310548, rel=1e-6)
    assert p12["P"] == pytest.approx(0.673793157, rel=1e-6)
    assert sorted(A["ordem"]) == [t["code"] for t in T]


def test_poucas_variaveis():
    plots, res = _dados()
    A = mv.analisar(plots, res, T, ["CC"], 0.05)
    assert A["erro"]
