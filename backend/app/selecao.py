"""Herdabilidade (repetibilidade) das medidas e índice de seleção para ranquear tratamentos ou clones.

Base: Natarajan et al. (2019, Remote Sensing 11(24): 2952), que estimaram a herdabilidade e a correlação genética
de medidas do drone com a produção em ensaios de melhoramento de cana e montaram um índice de seleção com elas.

Com as parcelas do ensaio (DBC: tratamento + bloco; DIC: tratamento) e r repetições:
- variância entre tratamentos (genética, para clones): σ²g = (QMt − QMr) / r;
- herdabilidade na média dos tratamentos: H² = σ²g / (σ²g + σ²e / r) = 1 − QMr / QMt. Em ensaio de produtos,
  é a repetibilidade: quanto da diferença entre as médias é do tratamento e não do acaso;
- CVg (%) = 100·σg / média; CVe (%) = 100·√QMr / média; CVg/CVe > 1 favorece a seleção;
- covariâncias pelas somas de produtos da MANOVA (mesmo modelo): G = (Mt − Me) / r, P = Mt / r;
  correlação genética rg = Gij / √(Gii·Gjj);
- índice de Smith-Hazel: b = P⁻¹·G·a, com o peso a de cada característica dado em desvios-padrão genéticos;
- índice de Mulamba & Mock: soma das posições (rank) de cada tratamento em cada característica, vezes o peso;
- ganho esperado com a seleção dos n melhores: GS = (média dos selecionados − média geral) × H²;
- eficiência da seleção indireta (selecionar pela medida do drone x em vez de medir y no campo): rg·hx / hy.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as st

from .multivariada import _residuos
from .stats import _clean


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _pesos_smith(P: np.ndarray, G: np.ndarray, a: np.ndarray, gl_trat: int) -> tuple[np.ndarray, bool]:
    """Pesos b = P⁻¹·G·a de Smith-Hazel, com uma checagem de bom senso.

    Com poucos tratamentos (gl de tratamento ≤ nº de medidas), P fica quase singular e G pode sair com autovalores
    negativos: os pesos explodem e trocam de sinal (ex.: falha passa a ser premiada). Nesses casos usa o índice
    sem as covariâncias, b_j = a_j·σ²g_j / σ²p_j (cada medida pesa pelo peso dado × herdabilidade), que nunca
    inverte o sentido de uma medida. Devolve (b, usou_o_completo).
    """
    p = len(a)
    dP = np.diag(P)
    diag = np.where(dP > 0, a * np.clip(np.diag(G), 0, None) / np.where(dP > 0, dP, 1), 0.0)
    if p == 1:
        return diag, True
    if gl_trat <= p or np.linalg.eigvalsh(G).min() <= 0 or np.linalg.cond(P) > 1e8:
        return diag, False
    b = np.linalg.solve(P, G @ a)
    if np.any((a != 0) & (np.sign(b) != np.sign(a))):
        return diag, False
    return b, True


def analisar(plots, results: dict, trts: list, variaveis: list[str], pesos: dict | None = None, metodo: str = "smith",
             n_sel: int = 3, alvo: str | None = None) -> dict:
    out: dict = {"variaveis": [], "parametros": [], "ranking": [], "erro": None, "metodo": metodo, "avisos": [],
                 "referencia": "Natarajan et al. (2019), Remote Sensing 11(24): 2952"}
    pp0 = [p for p in plots if p.trt and p.id in results]
    vs = [v for v in dict.fromkeys(variaveis) if sum(_num((results.get(p.id) or {}).get(v)) is not None for p in pp0) >= max(3, len(pp0) / 2)]
    pp = [p for p in pp0 if all(_num(results[p.id].get(v)) is not None for v in vs)]
    codes = [t.get("code") for t in trts if any(p.trt.get("code") == t.get("code") for p in pp)]
    if not vs:
        out["erro"] = "Escolha ao menos 1 variável com valores nas parcelas."
        return out
    if len(codes) < 3:
        out["erro"] = "São necessários ao menos 3 tratamentos com parcelas completas."
        return out
    Y = np.array([[_num(results[p.id][v]) for v in vs] for p in pp])
    ti = [codes.index(p.trt.get("code")) for p in pp]
    N, k = len(pp), len(codes)
    blocks = sorted({p.bloco for p in pp if p.bloco})
    n_t = [sum(1 for i in ti if i == j) for j in range(k)]
    balanced = len(blocks) > 1 and all(
        n_t[j] == len(blocks) and len({p.bloco for p in pp if p.trt.get("code") == c}) == len(blocks) for j, c in enumerate(codes))
    if min(n_t) < 2:
        out["erro"] = "Cada tratamento precisa de ao menos 2 repetições."
        return out
    Xt = np.zeros((N, k))
    Xt[np.arange(N), ti] = 1
    Xb = np.zeros((N, max(0, len(blocks) - 1)))
    if balanced:
        for r_, p in enumerate(pp):
            j = blocks.index(p.bloco)
            if j:
                Xb[r_, j - 1] = 1
    X_full = np.hstack([Xt, Xb]) if balanced else Xt
    X_red = np.hstack([np.ones((N, 1)), Xb]) if balanced else np.ones((N, 1))
    E, rk = _residuos(Y, X_full)
    Ered, _ = _residuos(Y, X_red)
    H = Ered - E
    dfe, dft = N - rk, k - 1
    r = k / sum(1 / n for n in n_t)  # média harmônica das repetições
    Me, Mt = E / dfe, H / dft
    G = (Mt - Me) / r
    P = Mt / r
    media = Y.mean(axis=0)
    M = np.array([Y[[i for i in range(N) if ti[i] == j]].mean(axis=0) for j in range(k)])
    out["delineamento"] = "DBC" if balanced else "DIC"
    out["repeticoes"] = r
    out["variaveis"] = vs

    h2 = []
    for j, v in enumerate(vs):
        qmt, qmr = float(Mt[j, j]), float(Me[j, j])
        F = qmt / qmr if qmr > 0 else None
        s2g = max(0.0, (qmt - qmr) / r)
        H2 = max(0.0, 1 - qmr / qmt) if qmt > 0 else 0.0
        mu = float(media[j])
        cvg = 100 * math.sqrt(s2g) / abs(mu) if mu else None
        cve = 100 * math.sqrt(qmr) / abs(mu) if mu and qmr >= 0 else None
        h2.append(H2)
        out["parametros"].append({"var": v, "media": mu, "QMt": qmt, "QMr": qmr, "F": F,
                                  "P": float(st.f.sf(F, dft, dfe)) if F is not None else None, "s2g": s2g, "s2e": qmr,
                                  "H2": H2, "CVg": cvg, "CVe": cve, "razao": cvg / cve if cvg is not None and cve else None})
    h2 = np.array(h2)

    # correlação genética e eficiência da seleção indireta em relação ao alvo (ex.: TCH)
    dg = np.sqrt(np.clip(np.diag(G), 0, None))
    rg = np.full((len(vs), len(vs)), np.nan)
    for i in range(len(vs)):
        for j in range(len(vs)):
            if dg[i] > 0 and dg[j] > 0:
                rg[i, j] = float(np.clip(G[i, j] / (dg[i] * dg[j]), -1, 1))
    out["rg"] = [[None if not np.isfinite(x) else float(x) for x in row] for row in rg]
    if alvo and alvo in vs:
        ja = vs.index(alvo)
        for j, v in enumerate(vs):
            par = out["parametros"][j]
            if np.isfinite(rg[j, ja]):
                par["rg_alvo"] = float(rg[j, ja])
                if j != ja and h2[ja] > 0:
                    par["ef_indireta"] = float(rg[j, ja] * math.sqrt(h2[j]) / math.sqrt(h2[ja]))
        out["alvo"] = alvo

    # pesos: padrão 1 (falhas: −1, menos é melhor)
    w = np.array([float((pesos or {}).get(v, -1.0 if v in ("FALHA", "FALHA_MHA", "FALHA_N", "MATO", "SOLO", "ALT_CV") else 1.0)) for v in vs])
    out["pesos"] = {v: float(w[j]) for j, v in enumerate(vs)}
    if not np.any(w):
        out["erro"] = "Dê peso diferente de zero a ao menos uma variável."
        return out
    if metodo == "mulamba":
        idx = np.zeros(k)
        for j in range(len(vs)):
            if w[j] == 0:
                continue
            ordem = st.rankdata(-np.sign(w[j]) * M[:, j])  # 1 = melhor
            idx += abs(w[j]) * ordem
        score, maior_melhor = idx, False
    else:
        if np.any(dg[w != 0] <= 0):
            semvar = [vs[j] for j in range(len(vs)) if w[j] != 0 and dg[j] <= 0]
            out["avisos"].append("Sem variação entre tratamentos além do acaso (σ²g = 0) em " + ", ".join(semvar) +
                                 ": essas medidas não ajudam a separar os tratamentos e ficaram com peso zero no índice.")
        a = np.where(dg > 0, w / np.where(dg > 0, dg, 1), 0.0)
        b, completo = _pesos_smith(P, G, a, k - 1)
        out["smith_completo"] = completo
        if not completo:
            out["avisos"].append(
                f"Com {k} tratamentos e {len(vs)} medidas, as correlações entre as medidas não dão para estimar com segurança "
                "(o índice completo trocava o sinal de alguma medida, por exemplo premiando mais falha). O índice usou cada "
                "medida pelo seu peso e herdabilidade, sem as correlações entre elas.")
        score = (M - media) @ b
        sI = float(math.sqrt(max(b @ P @ b, 0)))
        out["coef_indice"] = {v: float(b[j]) for j, v in enumerate(vs)}
        if sI > 0:
            # acurácia do índice: correlação entre o índice e o valor genético agregado
            sH = float(math.sqrt(max(a @ G @ a, 0)))
            out["acuracia"] = float(min(1.0, b @ G @ a / (sI * sH))) if sH > 0 else None
        maior_melhor = True
    ordem = np.argsort(-score if maior_melhor else score, kind="stable")
    n_sel = min(max(1, n_sel), k - 1)
    sel = ordem[:n_sel]
    by = {t.get("code"): t for t in trts}
    for pos, j in enumerate(ordem):
        t = by[codes[j]]
        out["ranking"].append({"pos": pos + 1, "code": codes[j], "sigla": t.get("sigla"), "nome": t.get("nome"), "ctrl": bool(t.get("ctrl")),
                               "indice": float(score[j]), "selecionado": bool(pos < n_sel),
                               "medias": {v: float(M[j, q]) for q, v in enumerate(vs)}})
    ms = M[sel].mean(axis=0)
    out["n_sel"] = n_sel
    out["ganho"] = [{"var": v, "media": float(media[q]), "media_sel": float(ms[q]), "ds": float(ms[q] - media[q]),
                     "gs": float((ms[q] - media[q]) * h2[q]), "gs_pct": float((ms[q] - media[q]) * h2[q] / media[q] * 100) if media[q] else None}
                    for q, v in enumerate(vs)]
    if r < 3:
        out["avisos"].append("Com menos de 3 repetições, a herdabilidade fica pouco precisa.")
    return _clean(out)
