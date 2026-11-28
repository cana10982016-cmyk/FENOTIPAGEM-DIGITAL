"""Modelos de regressão para a relação drone × campo: linear, quadrático, exponencial, logarítmico e potência.

Cada modelo é ajustado por mínimos quadrados na escala original de y. A escolha automática usa o critério de
informação de Akaike (AIC) entre os modelos cujos coeficientes (exceto o intercepto) são significativos a 5%;
entre modelos com diferença de AIC menor que 2, fica o mais simples (menos parâmetros; com o mesmo número, o linear).
"""
from __future__ import annotations

import math
import warnings

import numpy as np
from scipy import optimize, stats

NOMES = {"linear": "Linear", "quadratico": "Quadrático", "exponencial": "Exponencial", "logaritmico": "Logarítmico", "potencia": "Potência"}
FORMA = {"linear": "ŷ = a + bx", "quadratico": "ŷ = a + bx + cx²", "exponencial": "ŷ = a·e^(bx)", "logaritmico": "ŷ = a + b·ln(x)",
         "potencia": "ŷ = a·x^b"}


def _f(m: str):
    return {
        "linear": lambda x, a, b: a + b * x,
        "quadratico": lambda x, a, b, c: a + b * x + c * x * x,
        "exponencial": lambda x, a, b: a * np.exp(b * x),
        "logaritmico": lambda x, a, b: a + b * np.log(x),
        "potencia": lambda x, a, b: a * np.power(x, b),
    }[m]


def _p0(m: str, x: np.ndarray, y: np.ndarray):
    if m == "exponencial":
        b, la = np.polyfit(x, np.log(y), 1)
        return [math.exp(la), b]
    if m == "potencia":
        b, la = np.polyfit(np.log(x), np.log(y), 1)
        return [math.exp(la), b]
    return None


def ajustar(m: str, xs, ys) -> dict | None:
    x, y = np.asarray(xs, float), np.asarray(ys, float)
    n = len(x)
    k = 3 if m == "quadratico" else 2
    if n < k + 2:
        return None
    if m in ("logaritmico", "potencia") and np.any(x <= 0):
        return None
    if m in ("exponencial", "potencia") and np.any(y <= 0):
        return None
    f = _f(m)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if m in ("linear", "quadratico", "logaritmico"):
                X = np.column_stack([np.ones(n), np.log(x) if m == "logaritmico" else x] + ([x * x] if m == "quadratico" else []))
                beta, *_ = np.linalg.lstsq(X, y, rcond=None)
                res = y - X @ beta
                sse = float(res @ res)
                cov = sse / (n - k) * np.linalg.inv(X.T @ X)
            else:
                beta, cov = optimize.curve_fit(f, x, y, p0=_p0(m, x, y), maxfev=20000)
                sse = float(np.sum((y - f(x, *beta)) ** 2))
    except (RuntimeError, ValueError, np.linalg.LinAlgError, OverflowError):
        return None
    if not np.all(np.isfinite(beta)) or not np.all(np.isfinite(cov)):
        return None
    sst = float(np.sum((y - y.mean()) ** 2))
    if sst <= 0:
        return None
    r2 = 1 - sse / sst
    r2a = 1 - (1 - r2) * (n - 1) / (n - k)
    # mesmo AIC do R (lm/nls): inclui a variância do erro como parâmetro
    aic = n * math.log(2 * math.pi) + n * math.log(sse / n) + n + 2 * (k + 1) if sse > 0 else -math.inf
    se = np.sqrt(np.clip(np.diag(cov), 0, None))
    tv = np.where(se > 0, beta / np.where(se > 0, se, 1), np.inf)
    pcoef = [float(2 * stats.t.sf(abs(t), n - k)) for t in tv]
    F = ((sst - sse) / (k - 1)) / (sse / (n - k)) if sse > 0 else math.inf
    P = float(stats.f.sf(F, k - 1, n - k)) if math.isfinite(F) else 0.0
    return {"modelo": m, "nome": NOMES[m], "forma": FORMA[m], "coef": [float(b) for b in beta], "p_coef": pcoef, "k": k, "n": n,
            "R2": r2, "R2a": r2a, "AIC": aic, "F": F, "P": P, "sig": all(p < 0.05 for p in pcoef[1:]), "_cov": cov}


def todos(xs, ys) -> list[dict]:
    return [a for a in (ajustar(m, xs, ys) for m in NOMES) if a]


def escolher(fits: list[dict]) -> dict | None:
    """Menor AIC entre os modelos com coeficientes significativos; com ΔAIC < 2, o mais simples."""
    ok = [f for f in fits if f["sig"]] or [f for f in fits if f["modelo"] == "linear"] or fits
    if not ok:
        return None
    best = min(f["AIC"] for f in ok)
    perto = [f for f in ok if f["AIC"] - best < 2]
    # parcimônia: menos parâmetros; entre modelos equivalentes, o linear (mais simples de interpretar)
    return sorted(perto, key=lambda f: (f["k"], f["modelo"] != "linear", f["AIC"]))[0]


def prever(fit: dict, xs) -> np.ndarray:
    return _f(fit["modelo"])(np.asarray(xs, float), *fit["coef"])


def banda(fit: dict, xs, nivel: float = 0.95) -> list[tuple[float, float, float]]:
    """(x, inferior, superior) do intervalo de confiança da média estimada (método delta)."""
    xs = np.asarray(xs, float)
    f, b = _f(fit["modelo"]), np.asarray(fit["coef"], float)
    tq = float(stats.t.ppf(0.5 + nivel / 2, fit["n"] - fit["k"]))
    out = []
    for x in xs:
        y0 = float(f(x, *b))
        J = np.zeros(len(b))
        for i in range(len(b)):
            h = 1e-6 * max(1.0, abs(b[i]))
            bb = b.copy()
            bb[i] += h
            J[i] = (float(f(x, *bb)) - y0) / h
        v = float(J @ fit["_cov"] @ J)
        d = tq * math.sqrt(max(v, 0))
        out.append((float(x), y0 - d, y0 + d))
    return out


def _n(v: float, casas: int = 4) -> str:
    s = f"{abs(v):.{casas}g}" if abs(v) < 1e-3 or abs(v) >= 1e5 else f"{abs(v):,.{casas}f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def equacao(fit: dict) -> str:
    c = fit["coef"]
    sg = lambda v: "+" if v >= 0 else "−"  # noqa: E731
    m = fit["modelo"]
    a = ("−" if c[0] < 0 else "") + _n(c[0])
    if m == "linear":
        return f"ŷ = {a} {sg(c[1])} {_n(c[1])}x"
    if m == "quadratico":
        return f"ŷ = {a} {sg(c[1])} {_n(c[1])}x {sg(c[2])} {_n(c[2])}x²"
    if m == "exponencial":
        return f"ŷ = {a}·e^({'−' if c[1] < 0 else ''}{_n(c[1])}x)"
    if m == "logaritmico":
        return f"ŷ = {a} {sg(c[1])} {_n(c[1])}·ln(x)"
    return f"ŷ = {a}·x^{'−' if c[1] < 0 else ''}{_n(c[1])}"


def publico(fit: dict) -> dict:
    return {k: v for k, v in fit.items() if not k.startswith("_")} | {"equacao": equacao(fit)}
