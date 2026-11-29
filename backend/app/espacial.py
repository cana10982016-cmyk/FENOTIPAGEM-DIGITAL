"""Correção espacial do ensaio (experimental), no espírito do SpATS (Rodríguez-Álvarez et al., 2018).

Modelo: valor da parcela = efeito do tratamento + superfície espacial suave (linha × coluna do croqui) + erro.
A superfície é um produto tensorial de B-splines cúbicas com penalidade nas diferenças de 2ª ordem (P-splines,
Eilers & Marx, 1996). O quanto ela pode ondular (λ) sai da validação cruzada generalizada (GCV): se não houver
tendência no campo, λ fica alto e a superfície vira um plano (quase nada muda). A diferença para o SpATS completo:
aqui a suavização é uma só (isotrópica) e escolhida por GCV, não por REML com componentes separados por direção.

Saídas: médias ajustadas dos tratamentos, a tendência estimada em cada parcela, a variância residual antes e depois
(eficiência da correção) e a análise de variância refeita com os valores corrigidos (aproximação).
"""
from __future__ import annotations

import math

import numpy as np

AVISO = ("Experimental: a correção é aproximada e só compensa quando o campo tem manchas de solo ou gradientes. "
         "Use junto com a análise normal, não no lugar dela.")


def _bspline(x: np.ndarray, lo: float, hi: float, nseg: int, grau: int = 3) -> np.ndarray:
    dx = (hi - lo) / nseg
    nos = lo + dx * np.arange(-grau, nseg + grau + 1)
    xs = np.clip(x, lo, hi - 1e-9)
    B = np.zeros((len(x), len(nos) - 1))
    for j in range(len(nos) - 1):
        B[:, j] = (xs >= nos[j]) & (xs < nos[j + 1])
    for k in range(1, grau + 1):
        Bn = np.zeros((len(x), len(nos) - 1 - k))
        for j in range(len(nos) - 1 - k):
            a = (xs - nos[j]) / (nos[j + k] - nos[j]) * B[:, j]
            b = (nos[j + k + 1] - xs) / (nos[j + k + 1] - nos[j + 1]) * B[:, j + 1]
            Bn[:, j] = a + b
        B = Bn
    return B


def _pen(q: int) -> np.ndarray:
    D = np.diff(np.eye(q), n=2, axis=0) if q > 2 else np.zeros((0, q))
    return D.T @ D


def analisar(plots, vals: dict, trts: list, k: str, alpha: float = 0.05, teste: str = "scottknott") -> dict:
    from .stats import analyze
    out: dict = {"var": k, "erro": None, "aviso": AVISO,
                 "referencias": ["Rodríguez-Álvarez et al. (2018), Spatial Statistics 23: 52-71",
                                 "Eilers & Marx (1996), Statistical Science 11(2): 89-121"]}
    pp = [p for p in plots if p.trt and isinstance((vals.get(p.id) or {}).get(k), (int, float))
          and math.isfinite(vals[p.id][k])]
    codes = [str(t.get("code")) for t in trts if any(str(p.trt.get("code")) == str(t.get("code")) for p in pp)]
    if len(pp) < 12 or len(codes) < 2:
        out["erro"] = "São necessárias ao menos 12 parcelas com dados e 2 tratamentos."
        return out
    rows = np.array([p.r for p in pp], float)
    cols = np.array([p.c for p in pp], float)
    nr, nc = len(set(rows)), len(set(cols))
    if nr < 2 or nc < 2:
        out["erro"] = "O croqui precisa ter ao menos 2 linhas e 2 colunas de parcelas."
        return out
    y = np.array([float(vals[p.id][k]) for p in pp])
    n = len(y)
    X = np.zeros((n, len(codes)))
    for i, p in enumerate(pp):
        X[i, codes.index(str(p.trt.get("code")))] = 1
    sr, sc = max(1, min(nr - 1, 4)), max(1, min(nc - 1, 4))
    Br = _bspline(rows, rows.min() - 0.5, rows.max() + 0.5, sr)
    Bc = _bspline(cols, cols.min() - 0.5, cols.max() + 0.5, sc)
    B = np.einsum("ij,ik->ijk", Br, Bc).reshape(n, -1)
    qr_, qc = Br.shape[1], Bc.shape[1]
    P = np.kron(_pen(qr_), np.eye(qc)) + np.kron(np.eye(qr_), _pen(qc))
    C = np.hstack([X, B])
    nb = X.shape[1]

    def ajustar(lam: float):
        Pf = np.zeros((C.shape[1], C.shape[1]))
        Pf[nb:, nb:] = lam * P + 1e-6 * np.eye(B.shape[1])  # ridge mínimo: o plano constante não briga com os tratamentos
        A = C.T @ C + Pf
        Ai = np.linalg.pinv(A)
        coef = Ai @ C.T @ y
        H = C @ Ai @ C.T
        ed = float(np.trace(H))
        res = y - C @ coef
        return coef, res, ed

    melhor = None
    for lam in np.logspace(-3, 5, 33):
        coef, res, ed = ajustar(lam)
        if n - ed < 2:
            continue
        gcv = n * float(res @ res) / (n - ed) ** 2
        if melhor is None or gcv < melhor[0]:
            melhor = (gcv, lam, coef, res, ed)
    if melhor is None:
        out["erro"] = "Poucas parcelas para ajustar a superfície espacial."
        return out
    _, lam, coef, res, ed = melhor
    tend = B @ coef[nb:]
    tc = tend - tend.mean()
    ed_esp = ed - len(codes)
    s2_esp = float(res @ res) / (n - ed)
    base = analyze(plots, vals, trts, k, alpha, teste)
    corr = {p.id: {k: float(y[i] - tc[i])} for i, p in enumerate(pp)}
    adj = analyze(plots, corr, trts, k, alpha, teste)
    qmr0 = base.get("QMres")
    by = {str(t.get("code")): t for t in trts}
    medias_aj = {c: float(coef[j] + tend.mean()) for j, c in enumerate(codes)}
    g0 = {str(g["code"]): g for g in base.get("grupos") or []}
    g1 = {str(g["code"]): g for g in adj.get("grupos") or []}
    out["tratamentos"] = [{"code": c, "sigla": by[c].get("sigla"), "nome": by[c].get("nome"), "ctrl": bool(by[c].get("ctrl")),
                           "media": (g0.get(c) or {}).get("media"), "letras": (g0.get(c) or {}).get("letras"),
                           "media_aj": medias_aj[c], "letras_aj": (g1.get(c) or {}).get("letras")} for c in codes]
    out["tendencia"] = [{"id": p.id, "r": p.r, "c": p.c, "valor": float(tc[i])} for i, p in enumerate(pp)]
    out["lambda"] = float(lam)
    out["gl_espacial"] = round(float(ed_esp), 2)
    out["var_residual"] = s2_esp
    out["var_residual_anova"] = qmr0
    out["eficiencia"] = float(qmr0 / s2_esp) if qmr0 and s2_esp > 0 else None
    out["amplitude"] = float(tc.max() - tc.min())
    out["P"], out["P_aj"] = base.get("P"), adj.get("P")
    out["CV"], out["CV_aj"] = base.get("CV"), adj.get("CV")
    out["significativo_aj"] = adj.get("P") is not None and adj["P"] < alpha
    if out["eficiencia"] is not None and out["eficiencia"] < 1.05:
        out["conclusao"] = "Não há tendência espacial que valha corrigir: fique com a análise normal."
    else:
        out["conclusao"] = (f"A correção reduziu a variância residual em {100 * (1 - 1 / out['eficiencia']):.0f}%"
                            .replace(".", ",") + ": o campo tem manchas ou gradientes que a análise normal deixava no erro.")
    return out
