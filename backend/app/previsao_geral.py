"""Previsão de TCH com o que os outros ensaios ensinaram: ajusta o modelo nos ensaios já colhidos e aplica num ensaio novo.

O acerto é medido deixando um ENSAIO inteiro de fora por vez, que é a situação real de uso (local, variedade e safra que o
modelo nunca viu). Khuimphukhieo et al. (2025) mostram que o erro sobe nesse caso, por isso a referência é dura: o modelo só é
usado se errar menos do que simplesmente repetir a média dos outros ensaios. Local, variedade, ciclo e chuva também mudam o
resultado (Vasconcelos et al., 2026, Sugar Tech); com poucos ensaios eles não dão para separar, então ficam fora do modelo.
A textura também fica fora: ela depende da altura do voo, que muda entre ensaios.
"""
from __future__ import annotations

from datetime import date

import numpy as np

from .previsao import _clean, _metricas, _modelo, _num

MIN_ENSAIOS = 3        # com o ensaio atual fora da conta
MIN_PARCELAS = 8
MEDIDAS = ("CC", "ALT", "VOL", "ExGveg", "NDVI", "NDRE")
DIAS_MAX = 45
REFERENCIAS = ["Khuimphukhieo et al. (2025), Computers and Electronics in Agriculture 237: 110658",
               "Vasconcelos et al. (2026), Sugar Tech"]


def _d(s) -> date | None:
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def idade(ficha: dict | None, data_voo: str) -> int | None:
    """Dias entre a instalação do ensaio e o voo."""
    a, b = _d((ficha or {}).get("data_instalacao")), _d(data_voo)
    return (b - a).days if a and b and b >= a else None


def escolher_voo(voos: list, ficha: dict | None, idade_alvo: int | None, colheita: str = ""):
    """Voo usado no treino: antes da colheita e, quando se sabe a idade, o mais parecido com o voo a prever; senão, o último."""
    dc = _d(colheita)
    voos = [f for f in voos if not (dc and _d(f.data_voo) and _d(f.data_voo) > dc)]
    if not voos:
        return None, None
    if idade_alvo is not None:
        com = [(abs(i - idade_alvo), f) for f in voos if (i := idade(ficha, f.data_voo)) is not None]
        if com:
            dif, f = min(com, key=lambda x: x[0])
            return f, dif
    return sorted(voos, key=lambda f: (f.data_voo or "", f.id))[-1], None


def linhas(plots, X: dict, Y: dict, alvo: str) -> list[tuple[dict, float]]:
    """Parcelas com tratamento, medidas do drone e o alvo medido no campo."""
    return [(X[p.id], y) for p in plots if p.trt and p.id in X and (y := _num((Y.get(p.id) or {}).get(alvo))) is not None]


def prever(treino: list[dict], novo: dict, plots, trts: list, alvo: str = "TCH", obs: dict | None = None,
           alpha: float = 0.05) -> dict:
    """treino: [{id, nome, linhas: [(medidas, alvo)], dif}]; novo: {parcela: medidas} do voo a prever."""
    out: dict = {"alvo": alvo, "erro": None, "avisos": [], "modelos": [], "referencias": REFERENCIAS, "min_ensaios": MIN_ENSAIOS,
                 "n_ensaios": len(treino)}
    if len(treino) < MIN_ENSAIOS:
        out["erro"] = (f"Ainda não dá para prever com os outros ensaios: são necessários pelo menos {MIN_ENSAIOS} já colhidos, com voo "
                       f"processado e {alvo} por parcela, e há {len(treino)}.")
        return out
    ids = [p.id for p in plots if p.trt and p.id in novo]
    tem = lambda rows, k: all(_num(r.get(k)) is not None for r in rows)  # noqa: E731
    vs = [k for k in MEDIDAS if ids and tem([novo[i] for i in ids], k) and all(tem([m for m, _ in t["linhas"]], k) for t in treino)]
    if not vs:
        out["erro"] = "Este voo e os outros ensaios não têm nenhuma medida do drone em comum. Calcule os índices (e a altura) de novo."
        return out
    X = np.array([[_num(m[k]) for k in vs] for t in treino for m, _ in t["linhas"]])
    y = np.array([v for t in treino for _, v in t["linhas"]])
    g = np.array([i for i, t in enumerate(treino) for _ in t["linhas"]])
    peso = 1 / np.bincount(g)[g]  # cada ensaio pesa igual, tenha 20 ou 60 parcelas
    ng = len(treino)
    out["variaveis"], out["n"] = vs, len(y)

    def media(m):
        return float(np.mean([y[g == i].mean() for i in np.unique(g[m])]))
    ref = np.array([media(g != gi) for gi in g])
    ref_rmse = _metricas(y, ref)["RMSE"]
    out["referencia"] = {"nome": "Média dos outros ensaios", "RMSE": ref_rmse, "RMSE_pct": 100 * ref_rmse / float(y.mean())}
    cand = [("linear1", f"Linear com {k}", [j]) for j, k in enumerate(vs) if k == "CC"] or [("linear1", f"Linear com {vs[0]}", [0])]
    if len(vs) > 1:
        cand += [("linear", "Linear múltipla", list(range(len(vs)))), ("rf", "Random Forest", list(range(len(vs))))]
    for chave, nome, cols in cand:
        tipo = "rf" if chave == "rf" else "lin"
        p = np.empty(len(y))
        for i in range(ng):
            tr = g != i
            p[~tr] = _modelo(tipo, i).fit(X[tr][:, cols], y[tr], sample_weight=peso[tr]).predict(X[~tr][:, cols])
        rs = [float(np.corrcoef(y[g == i], p[g == i])[0, 1]) for i in range(ng) if np.std(p[g == i]) > 0 and np.std(y[g == i]) > 0]
        out["modelos"].append({"modelo": chave, "nome": nome, "vars": [vs[j] for j in cols], **_metricas(y, p),
                               "r_dentro": float(np.mean(rs)) if rs else None, "_pred": p, "_cols": cols})
    best = min(out["modelos"], key=lambda m: m["RMSE"])
    best = next(m for m in out["modelos"] if m["RMSE"] <= best["RMSE"] * 1.02)  # empate: o mais simples
    out["escolhido"] = best["modelo"]
    pred, cols = best["_pred"], best["_cols"]
    out["ensaios"] = [{"id": t["id"], "nome": t["nome"], "n": int((g == i).sum()), "obs": float(y[g == i].mean()),
                       "prev": float(pred[g == i].mean())} for i, t in enumerate(treino)]
    for m in out["modelos"]:
        m.pop("_pred"), m.pop("_cols")
    out["util"] = best["RMSE"] < ref_rmse
    if ng < 6:
        out["avisos"].append(f"Só {ng} ensaios no ajuste: use como indicação. A previsão melhora a cada ensaio colhido.")
    if any((t.get("dif") or 0) > DIAS_MAX for t in treino):
        out["avisos"].append(f"Em algum ensaio o voo usado tem idade mais de {DIAS_MAX} dias diferente da deste voo.")
    if not out["util"]:
        out["avisos"].append("Em ensaios que não viu, o modelo ainda erra tanto quanto repetir a média dos outros ensaios; por isso a "
                             "previsão não é mostrada.")
        return _clean(out)
    full = _modelo("rf" if best["modelo"] == "rf" else "lin").fit(X[:, cols], y, sample_weight=peso)
    Xn = np.array([[_num(novo[i][vs[j]]) for j in cols] for i in ids])
    lo, hi = X[:, cols].min(axis=0), X[:, cols].max(axis=0)
    fora = int(np.any((Xn < lo - 0.1 * (hi - lo)) | (Xn > hi + 0.1 * (hi - lo)), axis=1).sum())
    if fora:
        out["avisos"].append(f"{fora} de {len(ids)} parcelas têm medidas fora da faixa vista nos outros ensaios: nelas a previsão é "
                             "extrapolação.")
    vals = full.predict(Xn)
    out["previsto"] = {i: float(v) for i, v in zip(ids, vals)}
    out["media_prevista"] = float(vals.mean())
    if obs:
        pares = [(o, out["previsto"][i]) for i in ids if (o := _num((obs.get(i) or {}).get(alvo))) is not None]
        if len(pares) >= 3:
            out["conferencia"] = {**_metricas(*zip(*pares)), "obs": float(np.mean([a for a, _ in pares]))}
    if trts:
        from .stats import analyze
        out["analise"] = analyze(plots, {k: {alvo: v} for k, v in out["previsto"].items()}, trts, alvo, alpha, "scottknott")
    return _clean(out)
