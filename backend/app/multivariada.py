"""Comparação de tratamentos com vários índices ao mesmo tempo (análise multivariada).

Ideia tirada de Peternelli & Andrade (2023, PLOS ONE 18(7): e0288508): a distância de Mahalanobis (D²) mede o quanto
dois materiais diferem considerando todas as variáveis juntas, descontando a variação natural e a correlação entre elas,
e o p-valor diz se a diferença é maior do que o acaso explicaria.

Aqui, com as parcelas do ensaio:
- a variação natural vem dos resíduos do modelo (DBC: tratamento + bloco; DIC: tratamento), como na ANOVA;
- D² entre dois tratamentos = d' S⁻¹ d, com d = diferença das médias e S = matriz de covariância residual;
- teste de Hotelling: T² = D² / (1/nᵢ + 1/nⱼ), F = (glr − p + 1) / (p·glr) · T², com (p, glr − p + 1) graus de liberdade;
- teste geral (há diferença entre algum par?): Λ de Wilks com a aproximação F de Rao (igual à MANOVA do R);
- agrupamento hierárquico (UPGMA) sobre a distância √D² para ordenar o mapa de semelhança.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as st
from scipy.cluster import hierarchy

from .stats import _clean

# variáveis quase iguais (correlação residual acima disso) entram uma vez só
LIMITE_CORR = 0.98


def _residuos(Y: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, int]:
    beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    R = Y - X @ beta
    return R.T @ R, int(np.linalg.matrix_rank(X))


def _wilks(E: np.ndarray, H: np.ndarray, p: int, q: int, dfe: int) -> dict:
    """Λ de Wilks e F de Rao. q = gl de tratamentos."""
    lam = float(np.linalg.det(E) / np.linalg.det(E + H))
    lam = min(max(lam, 1e-300), 1.0)
    if p * p + q * q - 5 > 0:
        t = math.sqrt((p * p * q * q - 4) / (p * p + q * q - 5))
    else:
        t = 1.0
    df1 = p * q
    df2 = (dfe + q - (p + q + 1) / 2) * t - (p * q - 2) / 2
    y = lam ** (1 / t)
    F = (1 - y) / y * df2 / df1
    P = float(st.f.sf(F, df1, df2)) if df2 > 0 else None
    return {"wilks": lam, "F": F, "gl1": df1, "gl2": df2, "P": P}


def analisar(plots, results: dict, trts: list, variaveis: list[str], alpha: float = 0.05) -> dict:
    out: dict = {"variaveis": [], "removidas": [], "alpha": alpha, "grupos": [], "pares": [], "erro": None,
                 "referencia": "Peternelli & Andrade (2023), PLOS ONE 18(7): e0288508"}

    def num(pid, v):
        x = (results.get(pid) or {}).get(v)
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        return x if math.isfinite(x) else None

    # variáveis com valor em ao menos metade das parcelas com tratamento
    pp0 = [p for p in plots if p.trt and p.id in results]
    vs = [v for v in dict.fromkeys(variaveis) if sum(num(p.id, v) is not None for p in pp0) >= max(3, len(pp0) / 2)]
    pp = [p for p in pp0 if all(num(p.id, v) is not None for v in vs)]
    codes = [t.get("code") for t in trts if any(p.trt.get("code") == t.get("code") for p in pp)]
    if len(vs) < 2:
        out["erro"] = "Escolha ao menos 2 variáveis com valores nas parcelas."
        return out
    if len(codes) < 2:
        out["erro"] = "São necessários ao menos 2 tratamentos com parcelas completas."
        return out

    Y = np.array([[num(p.id, v) for v in vs] for p in pp])
    ti = [codes.index(p.trt.get("code")) for p in pp]
    blocks = sorted({p.bloco for p in pp if p.bloco})
    n_t = {c: sum(1 for i in ti if i == k) for k, c in enumerate(codes)}
    balanced = len(blocks) > 1 and all(
        n_t[c] == len(blocks) and len({p.bloco for p in pp if p.trt.get("code") == c}) == len(blocks) for c in codes)
    N, k = len(pp), len(codes)
    Xt = np.zeros((N, k))
    Xt[np.arange(N), ti] = 1
    Xb = np.zeros((N, max(0, len(blocks) - 1)))
    if balanced:
        for r, p in enumerate(pp):
            j = blocks.index(p.bloco)
            if j:
                Xb[r, j - 1] = 1
    X_full = np.hstack([Xt, Xb]) if balanced else Xt
    X_red = np.hstack([np.ones((N, 1)), Xb]) if balanced else np.ones((N, 1))

    # escala: cada variável dividida pelo desvio padrão (não muda D², só evita problema numérico)
    sd = Y.std(axis=0, ddof=1)
    sd[sd == 0] = 1
    Z = Y / sd
    E, rk = _residuos(Z, X_full)
    dfe = N - rk

    # tira variáveis redundantes (correlação residual muito alta) ou sem variação residual
    keep = []
    dE = np.sqrt(np.clip(np.diag(E), 0, None))
    for j in range(len(vs)):
        if dE[j] < 1e-9:
            out["removidas"].append({"var": vs[j], "motivo": "sem variação entre repetições"})
            continue
        par = next((i for i in keep if abs(E[i, j] / (dE[i] * dE[j])) > LIMITE_CORR), None)
        if par is not None:
            out["removidas"].append({"var": vs[j], "motivo": f"quase igual a {vs[par]}"})
            continue
        keep.append(j)
    # p precisa ser menor que os graus de liberdade do resíduo
    while len(keep) > 1 and dfe - len(keep) + 1 < 2:
        j = keep.pop()
        out["removidas"].append({"var": vs[j], "motivo": "repetições insuficientes para tantas variáveis"})
    vs = [vs[j] for j in keep]
    out["variaveis"] = vs
    out["delineamento"] = "DBC" if balanced else "DIC"
    out["gl_res"] = dfe
    if len(vs) < 2:
        out["erro"] = "Sobrou menos de 2 variáveis independentes (as outras são quase iguais ou faltam repetições)."
        return out
    Y, Z, sd = Y[:, keep], Z[:, keep], sd[keep]
    E = E[np.ix_(keep, keep)]
    p = len(vs)
    S = E / dfe
    Si = np.linalg.pinv(S)

    Ered, _ = _residuos(Z, X_red)
    out["geral"] = _wilks(E, Ered - E, p, k - 1, dfe)
    out["geral"]["significativo"] = out["geral"]["P"] is not None and out["geral"]["P"] < alpha

    M = np.array([Z[[r for r in range(N) if ti[r] == j]].mean(axis=0) for j in range(k)])
    ns = [n_t[c] for c in codes]
    by = {t.get("code"): t for t in trts}
    for j, c in enumerate(codes):
        t = by[c]
        out["grupos"].append({"code": c, "sigla": t.get("sigla"), "nome": t.get("nome"), "ctrl": bool(t.get("ctrl")), "n": ns[j],
                              "medias": {v: float(M[j, i] * sd[i]) for i, v in enumerate(vs)}})
    df2 = dfe - p + 1
    D2 = np.zeros((k, k))
    Pm = np.ones((k, k))
    for i in range(k):
        for j in range(i + 1, k):
            d = M[i] - M[j]
            d2 = float(d @ Si @ d)
            T2 = d2 / (1 / ns[i] + 1 / ns[j])
            F = df2 / (p * dfe) * T2
            P = float(st.f.sf(F, p, df2))
            D2[i, j] = D2[j, i] = d2
            Pm[i, j] = Pm[j, i] = P
            # diferença de cada variável em desvios-padrão residuais (quanto cada uma pesou)
            dp = {v: float(d[q] / math.sqrt(S[q, q])) for q, v in enumerate(vs)}
            out["pares"].append({"a": codes[i], "b": codes[j], "D2": d2, "T2": T2, "F": F, "gl1": p, "gl2": df2, "P": P,
                                 "dif_dp": dp})
    out["D2"] = D2.tolist()
    out["P"] = Pm.tolist()
    out["codes"] = codes
    # ordem do agrupamento (tratamentos parecidos ficam lado a lado)
    if k > 2:
        Lk = hierarchy.linkage(np.sqrt(D2[np.triu_indices(k, 1)]), method="average")
        order = hierarchy.leaves_list(hierarchy.optimal_leaf_ordering(Lk, np.sqrt(D2[np.triu_indices(k, 1)]))).tolist()
        out["ordem"] = [codes[i] for i in order]
        out["arvore"] = [[int(a), int(b), float(h), int(n)] for a, b, h, n in Lk.tolist()]
    else:
        out["ordem"] = codes
        out["arvore"] = []
    return _clean(out)
