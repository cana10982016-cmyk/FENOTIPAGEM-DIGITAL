"""Calibração drone → campo: estimar uma nota de campo (ex.: severidade de doença) a partir dos índices do drone.

1. Cada índice do voo é comparado com a nota de campo, parcela a parcela (r de Pearson e erro de validação cruzada).
2. Um modelo de regressão linear múltipla é montado por seleção progressiva (forward), entrando até 3 índices,
   e só entra um índice novo se ele reduzir o erro de validação cruzada (deixa-um-fora, PRESS) em pelo menos 3%.
3. O modelo estima a nota em todas as parcelas do voo, inclusive as que não foram avaliadas no campo.

A validação cruzada deixa-um-fora usa a fórmula exata do PRESS (resíduo / (1 − h_ii)), sem reajustar o modelo n vezes.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats

MAX_VARS = 3
GANHO_MIN = 0.03  # 3% a menos de erro para aceitar mais um índice


def _ajuste(X: np.ndarray, y: np.ndarray) -> dict | None:
    n, k = X.shape
    A = np.column_stack([np.ones(n), X])
    if n < k + 3 or np.linalg.matrix_rank(A) < k + 1:
        return None
    beta, *_ = np.linalg.lstsq(A, y, rcond=None)
    res = y - A @ beta
    H = A @ np.linalg.pinv(A.T @ A) @ A.T
    h = np.clip(np.diag(H), 0, 0.999999)
    press = float(np.sum((res / (1 - h)) ** 2))
    sse = float(res @ res)
    sst = float(np.sum((y - y.mean()) ** 2))
    if sst <= 0:
        return None
    df = n - k - 1
    F = ((sst - sse) / k) / (sse / df) if sse > 0 and df > 0 else math.inf
    return {"coef": [float(b) for b in beta], "R2": 1 - sse / sst, "R2a": 1 - (sse / df) / (sst / (n - 1)) if df > 0 else None,
            "R2cv": 1 - press / sst, "RMSE": math.sqrt(sse / n), "RMSEcv": math.sqrt(press / n),
            "P": float(stats.f.sf(F, k, df)) if math.isfinite(F) else 0.0, "n": n}


def calibrar(X: dict, Y: dict, alvo: str, candidatos: list[str], plots: list) -> dict:
    """X: {parcela: {índice: valor}} do voo; Y: {parcela: {var: valor}} do campo; alvo: variável de campo."""
    ids = [p.id for p in plots if p.id in X and p.id in Y and isinstance(Y[p.id].get(alvo), (int, float))]
    y_all = np.array([float(Y[i][alvo]) for i in ids])
    ranking = []
    for k in candidatos:
        sel = [j for j, i in enumerate(ids) if isinstance(X[i].get(k), (int, float)) and math.isfinite(X[i][k])]
        if len(sel) < 5:
            continue
        xs = np.array([float(X[ids[j]][k]) for j in sel])
        ys = y_all[sel]
        if np.ptp(xs) < 1e-12 or np.ptp(ys) < 1e-12:
            continue
        r, P = stats.pearsonr(xs, ys)
        a = _ajuste(xs[:, None], ys)
        if a:
            ranking.append({"var": k, "r": float(r), "P": float(P), "n": len(sel), "R2": a["R2"], "R2cv": a["R2cv"], "RMSEcv": a["RMSEcv"]})
    ranking.sort(key=lambda d: d["RMSEcv"])
    out = {"alvo": alvo, "n": len(ids), "ranking": ranking, "modelo": None, "estimativas": []}
    if not ranking:
        out["erro"] = "São necessárias ao menos 5 parcelas com a nota de campo e o voo processado."
        return out

    # parcelas com todos os índices candidatos bem colocados
    usar = [d["var"] for d in ranking[:10]]
    full = [j for j, i in enumerate(ids) if all(isinstance(X[i].get(k), (int, float)) and math.isfinite(X[i][k]) for k in usar)]
    escolhidos: list[str] = []
    melhor = None
    while len(escolhidos) < MAX_VARS:
        cand = None
        for k in usar:
            if k in escolhidos:
                continue
            vs = escolhidos + [k]
            Xm = np.array([[float(X[ids[j]][v]) for v in vs] for j in full])
            # índices quase iguais entre si (|r| > 0,95) não somam informação e deixam o modelo instável
            if escolhidos and max(abs(np.corrcoef(Xm[:, -1], Xm[:, c])[0, 1]) for c in range(len(escolhidos))) > 0.95:
                continue
            a = _ajuste(Xm, y_all[full])
            if a and (cand is None or a["RMSEcv"] < cand[1]["RMSEcv"]):
                cand = (k, a)
        if cand is None or (melhor is not None and cand[1]["RMSEcv"] > melhor["RMSEcv"] * (1 - GANHO_MIN)):
            break
        escolhidos.append(cand[0])
        melhor = cand[1]
    if not melhor:
        return out
    melhor["vars"] = escolhidos
    out["modelo"] = melhor

    # observado × estimado (ajuste) e estimativa em todas as parcelas do voo
    b = melhor["coef"]
    obs = {i: float(Y[i][alvo]) for i in ids}
    for p in plots:
        xv = X.get(p.id) or {}
        if not all(isinstance(xv.get(k), (int, float)) for k in escolhidos):
            continue
        est = b[0] + sum(c * float(xv[k]) for c, k in zip(b[1:], escolhidos))
        out["estimativas"].append({"id": p.id, "trt": (p.trt or {}).get("code"), "est": float(est), "obs": obs.get(p.id)})
    return out
