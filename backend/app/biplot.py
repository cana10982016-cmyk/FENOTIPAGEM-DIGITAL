"""Biplot tratamento × variável: componentes principais das médias dos tratamentos (variáveis padronizadas).

Os tratamentos são pontos e as variáveis são setas no mesmo gráfico (biplot de Gabriel, 1971, escala simétrica).
Tratamento perto da ponta de uma seta tem média alta naquela variável; setas na mesma direção são variáveis que
andam juntas entre os tratamentos; setas opostas, variáveis que se opõem.
"""
from __future__ import annotations

import math

import numpy as np


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def analisar(plots, vals: dict, trts: list, variaveis: list[str]) -> dict:
    out: dict = {"trts": [], "vars": [], "explicada": [], "erro": None,
                 "referencia": "Gabriel (1971), Biometrika 58(3): 453-467"}
    by = {str(t.get("code")): t for t in trts}
    medias: dict = {}
    for p in plots:
        if not p.trt:
            continue
        v = vals.get(p.id) or {}
        for k in variaveis:
            x = _num(v.get(k))
            if x is not None:
                medias.setdefault(str(p.trt.get("code")), {}).setdefault(k, []).append(x)
    codes = [str(t.get("code")) for t in trts if str(t.get("code")) in medias]
    vs = [k for k in dict.fromkeys(variaveis) if all(medias[c].get(k) for c in codes)]
    if len(codes) < 3:
        out["erro"] = "São necessários ao menos 3 tratamentos com dados."
        return out
    M = np.array([[float(np.mean(medias[c][k])) for k in vs] for c in codes]) if vs else np.zeros((len(codes), 0))
    sd = M.std(axis=0, ddof=1) if vs else np.array([])
    keep = [j for j in range(len(vs)) if sd[j] > 1e-12]
    vs, M, sd = [vs[j] for j in keep], M[:, keep], sd[keep]
    if len(vs) < 2:
        out["erro"] = "São necessárias ao menos 2 variáveis que variem entre os tratamentos."
        return out
    Z = (M - M.mean(axis=0)) / sd
    U, S, Vt = np.linalg.svd(Z, full_matrices=False)
    # sinal estável: a maior carga de cada componente fica positiva
    for i in range(min(2, len(S))):
        if Vt[i, np.argmax(np.abs(Vt[i]))] < 0:
            Vt[i] *= -1
            U[:, i] *= -1
    tot = float((S ** 2).sum()) or 1.0
    out["explicada"] = [float(s * s / tot * 100) for s in S[:2]]
    F = U[:, :2] * np.sqrt(S[:2])
    G = Vt[:2].T * np.sqrt(S[:2])
    if F.shape[1] < 2:
        F = np.c_[F, np.zeros(len(F))]
        G = np.c_[G, np.zeros(len(G))]
    for i, c in enumerate(codes):
        t = by[c]
        out["trts"].append({"code": c, "sigla": t.get("sigla"), "nome": t.get("nome"), "ctrl": bool(t.get("ctrl")),
                            "x": float(F[i, 0]), "y": float(F[i, 1])})
    # correlação de cada variável com os eixos (qualidade da representação)
    for j, k in enumerate(vs):
        out["vars"].append({"k": k, "x": float(G[j, 0]), "y": float(G[j, 1]),
                            "r1": float(np.corrcoef(Z[:, j], U[:, 0])[0, 1]) if len(codes) > 2 else None})
    if len(codes) < len(vs):
        out["aviso"] = "Há mais variáveis que tratamentos: o gráfico resume bem, mas não separa todas as variáveis."
    return out


def afastar(labs: list, gap: float = 13.0) -> None:
    """Afasta na vertical os rótulos do mesmo lado que ficariam um sobre o outro ([x, y, lado, texto], no lugar)."""
    for lado in (True, False):
        grupo = sorted([l for l in labs if l[2] == lado], key=lambda l: l[1])
        for i in range(1, len(grupo)):
            if abs(grupo[i][0] - grupo[i - 1][0]) < 120 and grupo[i][1] - grupo[i - 1][1] < gap:
                grupo[i][1] = grupo[i - 1][1] + gap


def svg(r: dict, nome_var=lambda k: k, rotulo_trt=lambda t: t.get("sigla") or t["code"], cores: list | None = None, W: int = 640, H: int = 460) -> str:
    """SVG do biplot (o mesmo desenho no laudo; o site usa o JSON)."""
    import html
    e = lambda s: html.escape(str(s), quote=True)  # noqa: E731
    cores = cores or ["#1d8a3a"]
    pts = [(t["x"], t["y"]) for t in r["trts"]] + [(v["x"], v["y"]) for v in r["vars"]]
    m = max(1e-9, max(max(abs(a), abs(b)) for a, b in pts)) * 1.18
    L, R, T, B = 56, W - 20, 20, H - 46
    cx, cy = (L + R) / 2, (T + B) / 2
    sc = min((R - L) / 2, (B - T) / 2) / m
    X = lambda v: cx + v * sc  # noqa: E731
    Y = lambda v: cy - v * sc  # noqa: E731
    ex = r.get("explicada") or [0, 0]
    o = [f'<svg viewBox="0 0 {W} {H}" class="chart biplot" role="img" aria-label="Biplot tratamento × variável">',
         f'<defs><marker id="bp-seta" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
         f'<path d="M0,0 L10,5 L0,10 z" fill="#5b6675"/></marker></defs>',
         f'<rect x="{cx - m * sc:.1f}" y="{cy - m * sc:.1f}" width="{2 * m * sc:.1f}" height="{2 * m * sc:.1f}" fill="none" stroke="#1c2430"/>',
         f'<line x1="{cx - m * sc:.1f}" x2="{cx + m * sc:.1f}" y1="{cy}" y2="{cy}" stroke="#d5dbe3"/>',
         f'<line y1="{cy - m * sc:.1f}" y2="{cy + m * sc:.1f}" x1="{cx}" x2="{cx}" stroke="#d5dbe3"/>']
    labs = []
    for v in r["vars"]:
        o.append(f'<line x1="{cx}" y1="{cy}" x2="{X(v["x"]):.1f}" y2="{Y(v["y"]):.1f}" stroke="#5b6675" stroke-width="1.4" marker-end="url(#bp-seta)"/>')
        labs.append([X(v["x"]) + (5 if v["x"] >= 0 else -5), Y(v["y"]) + 4, v["x"] >= 0, nome_var(v["k"])])
    afastar(labs)
    for lx, ly, dir_, txt in labs:
        o.append(f'<text x="{lx:.1f}" y="{ly:.1f}" class="ax" text-anchor="{"start" if dir_ else "end"}" fill="#5b6675">{e(txt)}</text>')
    for i, t in enumerate(r["trts"]):
        c = cores[i % len(cores)]
        o.append(f'<circle cx="{X(t["x"]):.1f}" cy="{Y(t["y"]):.1f}" r="5.5" fill="{c}" stroke="#fff" stroke-width="1.2"/>'
                 f'<text x="{X(t["x"]) + 8:.1f}" y="{Y(t["y"]) + 4:.1f}" class="val">{e(rotulo_trt(t))}</text>')
    pc = lambda i: f"{(ex[i] if len(ex) > i else 0):.1f}".replace(".", ",")  # noqa: E731
    o.append(f'<text x="{cx}" y="{H - 14}" class="axt" text-anchor="middle">Componente 1 ({pc(0)}% da variação)</text>')
    o.append(f'<text x="16" y="{cy}" class="axt" text-anchor="middle" transform="rotate(-90 16 {cy})">Componente 2 ({pc(1)}% da variação)</text>')
    return "".join(o) + "</svg>"
