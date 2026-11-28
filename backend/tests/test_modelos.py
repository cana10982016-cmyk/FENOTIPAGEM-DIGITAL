"""Modelos de regressão (linear, quadrático, exponencial, logarítmico, potência) conferidos com o R (lm e nls),
e a escolha automática pelo menor AIC."""
from pathlib import Path

import numpy as np

from app import modelos

D = np.loadtxt(Path(__file__).parent / "dados" / "regressao_dados.csv", delimiter=",")
X, YQ, YE = D[:, 0], D[:, 1], D[:, 2]
# AIC(lm(...)) e AIC(nls(...)) no R 4.x para os mesmos dados
R_AIC_QUAD = {"linear": 180.2746, "quadratico": 136.0655, "logaritmico": 165.6052, "exponencial": 183.321, "potencia": 170.1591}
R_AIC_EXP = {"linear": 168.5890, "exponencial": 73.5879}


def test_aic_igual_ao_R():
    q = {f["modelo"]: f for f in modelos.todos(X, YQ)}
    for m, v in R_AIC_QUAD.items():
        assert abs(q[m]["AIC"] - v) < 1e-3, m
    e = {f["modelo"]: f for f in modelos.todos(X, YE)}
    for m, v in R_AIC_EXP.items():
        assert abs(e[m]["AIC"] - v) < 1e-3, m


def test_escolha_automatica():
    assert modelos.escolher(modelos.todos(X, YQ))["modelo"] == "quadratico"
    assert modelos.escolher(modelos.todos(X, YE))["modelo"] == "exponencial"
    rng = np.random.default_rng(7)
    yl = 3 + 2 * X + rng.normal(0, 4, len(X))
    assert modelos.escolher(modelos.todos(X, yl))["modelo"] == "linear"  # parcimônia: ΔAIC < 2 fica o mais simples


def test_banda_e_equacao():
    f = modelos.escolher(modelos.todos(X, YQ))
    b = modelos.banda(f, [X.min(), X.mean(), X.max()])
    assert all(lo < hi for _, lo, hi in b)
    assert (b[1][2] - b[1][1]) < (b[0][2] - b[0][1])  # faixa mais estreita no centro
    assert modelos.equacao(f).startswith("ŷ = ") and "x²" in modelos.equacao(f)
    assert modelos.ajustar("logaritmico", [-1, 1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6]) is None  # ln de x ≤ 0
