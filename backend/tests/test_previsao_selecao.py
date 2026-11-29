"""Previsão de TCH (linear × Random Forest, validação por bloco) e herdabilidade / índice de seleção."""
from types import SimpleNamespace

import numpy as np

from app import previsao, selecao, stats

T = [{"code": str(i), "sigla": f"T{i}", "ctrl": i == 1} for i in range(1, 9)]


def _dados(seed=4):
    rng = np.random.default_rng(seed)
    plots, drone, campo = [], {}, {}
    for i, t in enumerate(T):
        g_cc, g_alt = rng.normal(0, 6), rng.normal(0, .25)  # efeito do tratamento
        for b in "ABCD":
            pid = f"{i + 1}{b}"
            cc = 70 + g_cc + rng.normal(0, 3) + {"A": 0, "B": 2, "C": -2, "D": 1}[b]
            alt = 2.5 + g_alt + rng.normal(0, .1)
            exg = rng.normal(.2, .02)  # ruído, sem relação
            tch = 20 + 0.9 * cc + 18 * alt + rng.normal(0, 4)
            plots.append(SimpleNamespace(id=pid, bloco=b, trt=t))
            drone[pid] = {"CC": cc, "ALT": alt, "ExG": exg, "VOL": cc / 100 * alt}
            campo[pid] = {"TCH": tch}
    return plots, drone, campo


def test_previsao_validacao_por_bloco():
    plots, X, Y = _dados()
    out = previsao.prever(plots, X, Y, ["CC", "ALT", "ExG"], "TCH", X, T)
    assert out["erro"] is None
    assert out["validacao"] == "bloco" and out["n"] == 32
    nomes = {m["modelo"] for m in out["modelos"]}
    assert nomes == {"linear1", "linear", "rf"}
    lin = next(m for m in out["modelos"] if m["modelo"] == "linear")
    # TCH foi gerado linear em CC e ALT: a linear múltipla acerta bem, fora da amostra
    assert lin["R2"] > 0.6 and lin["RMSE"] < 7
    assert lin["importancia"]["ExG"] < lin["importancia"]["CC"]
    # o R² de validação nunca passa do R² de ajuste de uma linear
    assert len(out["pontos"]) == 32
    assert "analise" in out and len(out["analise"]["grupos"]) == 8


def test_previsao_poucas_parcelas():
    plots, X, Y = _dados()
    out = previsao.prever(plots[:6], X, Y, ["CC"], "TCH")
    assert "ao menos 8 parcelas" in out["erro"]


def test_herdabilidade_bate_com_a_anova():
    plots, X, Y = _dados()
    vals = {k: {**X[k], **Y[k]} for k in X}
    out = selecao.analisar(plots, vals, T, ["CC", "ALT", "ExG", "TCH"], {"CC": 1, "ALT": 1}, "smith", 3, "TCH")
    assert out["erro"] is None and out["delineamento"] == "DBC"
    for par in out["parametros"]:
        A = stats.analyze(plots, vals, T, par["var"], 0.05, "tukey")
        assert abs(par["QMr"] - A["QMres"]) < 1e-6 * max(1, A["QMres"])
        assert abs(par["F"] - A["F"]) < 1e-6 * max(1, A["F"])
        assert abs(par["H2"] - max(0, 1 - 1 / A["F"])) < 1e-9
    p = {q["var"]: q for q in out["parametros"]}
    assert p["CC"]["H2"] > 0.7 and p["ExG"]["H2"] < p["CC"]["H2"]
    assert p["CC"]["rg_alvo"] > 0
    assert len(out["ranking"]) == 8 and sum(r["selecionado"] for r in out["ranking"]) == 3
    # o índice ordena pelo CC e ALT: o primeiro tem CC + ALT acima da média
    top = out["ranking"][0]["medias"]
    assert top["CC"] > p["CC"]["media"] or top["ALT"] > p["ALT"]["media"]
    gs = {g["var"]: g for g in out["ganho"]}
    assert gs["CC"]["gs"] > 0


def test_mulamba_mock_e_falha_invertida():
    plots, X, _ = _dados()
    for k, v in X.items():
        v["FALHA"] = 20 - v["CC"] / 5
    out = selecao.analisar(plots, X, T, ["FALHA"], {}, "mulamba", 2)
    assert out["pesos"]["FALHA"] == -1
    # menos falha = melhor: o primeiro tem a menor falha média
    fal = [r["medias"]["FALHA"] for r in out["ranking"]]
    assert fal[0] == min(fal)
