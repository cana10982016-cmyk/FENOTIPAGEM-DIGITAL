"""Previsão de TCH (ou outra variável de campo) a partir das medidas do drone, com validação honesta.

Modelos comparados:
- regressão linear com a melhor variável sozinha (em geral a cobertura, CC);
- regressão linear múltipla com todas as variáveis escolhidas;
- Random Forest (500 árvores), como em Khuimphukhieo et al. (2025, Computers and Electronics in Agriculture) e
  Som-ard et al. (2024); com câmera só RGB, cobertura + altura + índices, como em Sumesh et al. (2021);
- os dois últimos com a textura da imagem somada (GLCM), que em Rodrigues Junior et al. (2026, Sugar Tech) pesou mais que a
  altura. Com poucas parcelas ela também pode atrapalhar, por isso entra como modelo à parte e só é usada se errar menos.

Validação: as métricas (R², RMSE, MAE) são sempre calculadas com parcelas que o modelo NÃO viu no ajuste.
Com 3 blocos ou mais, deixa um bloco inteiro de fora por vez (o modelo nunca vê a parcela vizinha do mesmo bloco);
senão, validação cruzada em 5 partes repetida 10 vezes. O R² de ajuste (com todas as parcelas) não é mostrado
como qualidade do modelo, porque o Random Forest quase decora os dados de treino.
"""
from __future__ import annotations

import math

import numpy as np

from .stats import _clean

N_ARVORES = 500
TEXTURA = ("TEX_CON", "TEX_HOM", "TEX_ENT")
REF_TEXTURA = "Rodrigues Junior et al. (2026), Sugar Tech 28: 2042-2055"


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _modelo(tipo: str, seed: int = 0):
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.linear_model import LinearRegression
    if tipo == "rf":
        return RandomForestRegressor(n_estimators=N_ARVORES, min_samples_leaf=2, random_state=seed, n_jobs=1)
    return LinearRegression()


def _divisoes(blocos: list, n: int, seed: int = 0):
    """Partes da validação: um bloco de fora por vez (≥ 3 blocos) ou 5 partes × 10 repetições."""
    bl = sorted({b for b in blocos if b})
    if len(bl) >= 3 and all(b for b in blocos):
        return "bloco", [(np.array([i for i in range(n) if blocos[i] != b]), np.array([i for i in range(n) if blocos[i] == b])) for b in bl]
    rng = np.random.default_rng(seed)
    out = []
    k = 5 if n >= 10 else max(2, n // 2)
    for _ in range(10):
        idx = rng.permutation(n)
        for f in range(k):
            te = idx[f::k]
            out.append((np.setdiff1d(idx, te), te))
    return "kfold", out


def _metricas(y, p) -> dict:
    y, p = np.asarray(y, float), np.asarray(p, float)
    sse, sst = float(np.sum((y - p) ** 2)), float(np.sum((y - y.mean()) ** 2))
    rmse = math.sqrt(sse / len(y))
    r = float(np.corrcoef(y, p)[0, 1]) if np.std(p) > 0 else None
    return {"R2": 1 - sse / sst if sst > 0 else None, "RMSE": rmse, "RMSE_pct": 100 * rmse / float(y.mean()) if y.mean() else None,
            "MAE": float(np.mean(np.abs(y - p))), "vies": float(np.mean(p - y)), "r": r}


def _validar(tipo, X, y, divs):
    """Previsão fora da amostra de cada parcela (média das repetições no k-fold) e importância por permutação."""
    n, m = X.shape
    soma, cont = np.zeros(n), np.zeros(n)
    rng = np.random.default_rng(1)
    imp = np.zeros(m)
    for i, (tr, te) in enumerate(divs):
        if len(tr) < max(3, m + 2 if tipo != "rf" else 3) or not len(te):
            continue
        mod = _modelo(tipo, i).fit(X[tr], y[tr])
        p = mod.predict(X[te])
        soma[te] += p
        cont[te] += 1
        base = np.mean((y[te] - p) ** 2)
        for j in range(m):
            Xp = X[te].copy()
            Xp[:, j] = rng.permutation(Xp[:, j]) if len(te) > 1 else X[rng.integers(0, n), j]
            imp[j] += np.mean((y[te] - mod.predict(Xp)) ** 2) - base
    ok = cont > 0
    pred = np.where(ok, soma / np.where(ok, cont, 1), np.nan)
    return pred, imp / max(1, len(divs))


def prever(plots, X_vals: dict, y_vals: dict, variaveis: list[str], alvo: str = "TCH", aplicar: dict | None = None,
           trts: list | None = None, alpha: float = 0.05) -> dict:
    out: dict = {"alvo": alvo, "variaveis": [], "modelos": [], "erro": None, "avisos": [],
                 "referencias": ["Khuimphukhieo et al. (2025), Computers and Electronics in Agriculture",
                                 "Sumesh et al. (2021), Computers and Electronics in Agriculture 180: 105903"]}
    pp0 = [p for p in plots if p.trt and _num((y_vals.get(p.id) or {}).get(alvo)) is not None and p.id in X_vals]
    vs = [v for v in dict.fromkeys(variaveis) if sum(_num((X_vals.get(p.id) or {}).get(v)) is not None for p in pp0) >= max(4, 0.8 * len(pp0))]
    pp = [p for p in pp0 if all(_num(X_vals[p.id].get(v)) is not None for v in vs)]
    if not vs:
        out["erro"] = "Escolha ao menos 1 variável do drone com valores nas parcelas."
        return out
    if len(pp) < 8:
        out["erro"] = f"São necessárias ao menos 8 parcelas com {alvo} e com as medidas do drone (há {len(pp)})."
        return out
    X = np.array([[_num(X_vals[p.id][v]) for v in vs] for p in pp])
    y = np.array([_num(y_vals[p.id][alvo]) for p in pp])
    keep = [j for j in range(len(vs)) if np.std(X[:, j]) > 1e-12]
    vs, X = [vs[j] for j in keep], X[:, keep]
    if not vs:
        out["erro"] = "As variáveis escolhidas não variam entre as parcelas."
        return out
    n = len(y)
    out["variaveis"], out["n"] = vs, n
    blocos = [p.bloco for p in pp]
    esquema, divs = _divisoes(blocos, n)
    out["validacao"] = esquema
    out["n_blocos"] = len({b for b in blocos if b})
    if n < 20:
        out["avisos"].append(f"Só {n} parcelas: as métricas variam bastante de um ensaio para outro. Use como indicação.")

    # a textura fica em modelos à parte (se só ela foi escolhida, vale como medida comum)
    base = [j for j, v in enumerate(vs) if v not in TEXTURA] or list(range(len(vs)))
    todas = list(range(len(vs)))

    # melhor variável sozinha (maior |r| com o alvo)
    rs = {j: abs(float(np.corrcoef(X[:, j], y)[0, 1])) if np.std(X[:, j]) > 0 else 0 for j in base}
    jb = max(base, key=lambda j: rs[j])
    candidatos = [("linear1", f"Linear com {vs[jb]}", [jb])]
    if len(base) > 1 and n - 2 >= len(base) + 3:
        candidatos.append(("linear", "Linear múltipla", base))
    candidatos.append(("rf", "Random Forest", base))
    if len(todas) > len(base):
        if n - 2 >= len(todas) + 3:
            candidatos.append(("linear_tex", "Linear múltipla com textura", todas))
        candidatos.append(("rf_tex", "Random Forest com textura", todas))
        out["referencias"].append(REF_TEXTURA)
    res = {}
    for chave, nome, cols in candidatos:
        tipo = "rf" if chave.startswith("rf") else "lin"
        pred, imp = _validar(tipo, X[:, cols], y, divs)
        ok = np.isfinite(pred)
        if ok.sum() < 5:
            continue
        met = _metricas(y[ok], pred[ok])
        full = _modelo(tipo).fit(X[:, cols], y)
        item = {"modelo": chave, "nome": nome, "vars": [vs[j] for j in cols], **met}
        if tipo == "lin":
            item["coef"] = {vs[j]: float(c) for j, c in zip(cols, full.coef_)}
            item["intercepto"] = float(full.intercept_)
        tot = float(np.sum(np.clip(imp, 0, None))) or 1.0
        item["importancia"] = {vs[j]: float(max(0.0, imp[q]) / tot * 100) for q, j in enumerate(cols)}
        res[chave] = (item, pred, full, cols)
        out["modelos"].append(item)
    if not out["modelos"]:
        out["erro"] = "Não foi possível validar os modelos com estas parcelas."
        return out
    # escolhido: menor RMSE de validação; empate (diferença < 2%) fica o mais simples
    ordem = {"linear1": 0, "linear": 1, "rf": 2, "linear_tex": 3, "rf_tex": 4}
    best = min(out["modelos"], key=lambda m: m["RMSE"])
    simples = [m for m in out["modelos"] if m["RMSE"] <= best["RMSE"] * 1.02]
    best = min(simples, key=lambda m: ordem[m["modelo"]])
    out["escolhido"] = best["modelo"]
    item, pred, full, cols = res[best["modelo"]]
    com = [m["RMSE"] for m in out["modelos"] if m["modelo"].endswith("_tex")]
    if com:
        sem = min(m["RMSE"] for m in out["modelos"] if not m["modelo"].endswith("_tex"))
        out["textura"] = {"usada": best["modelo"].endswith("_tex"), "RMSE_sem": sem, "RMSE_com": min(com)}
    rf = any(m["modelo"].startswith("rf") for m in out["modelos"])
    if rf and not best["modelo"].startswith("rf"):
        out["avisos"].append("O Random Forest não superou a regressão linear na validação; com poucas parcelas, isso é comum. "
                             "Ficou o modelo mais simples.")
    if item.get("R2") is not None and item["R2"] < 0.3:
        out["avisos"].append("R² de validação baixo: as medidas do drone explicam pouco do " + alvo + " neste voo.")
    out["pontos"] = [{"id": p.id, "trt": p.trt.get("code"), "bloco": p.bloco, "obs": float(y[i]), "prev": float(pred[i])}
                     for i, p in enumerate(pp) if np.isfinite(pred[i])]

    # aplicar o modelo escolhido (ajustado com todas as parcelas) às medidas de outro voo (ou do mesmo)
    if aplicar is not None:
        prev = {}
        fora = 0
        lo, hi = X.min(axis=0), X.max(axis=0)
        span = np.where(hi > lo, hi - lo, 1)
        for p in plots:
            if not p.trt:
                continue
            row = [_num((aplicar.get(p.id) or {}).get(vs[j])) for j in cols]
            if any(v is None for v in row):
                continue
            xr = np.array(row, float)
            if np.any(xr < lo[cols] - 0.2 * span[cols]) or np.any(xr > hi[cols] + 0.2 * span[cols]):
                fora += 1
            prev[p.id] = {alvo: float(full.predict(xr[None, :])[0])}
        out["previsto"] = {k: v[alvo] for k, v in prev.items()}
        if fora:
            out["avisos"].append(f"{fora} parcela(s) do voo aplicado têm medidas fora da faixa usada no ajuste: "
                                 "a previsão nelas é extrapolação.")
        if prev and trts:
            from .stats import analyze
            out["analise"] = analyze(plots, prev, trts, alvo, alpha, "scottknott")
    return _clean(out)
