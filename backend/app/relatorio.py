"""Relatório técnico do ensaio em HTML pronto para imprimir (salvar em PDF pelo navegador).

Segue o formato do laudo da INOVAAGRO: capa, ficha do ensaio, tratamentos, metodologia, tabelas de médias
com letras (m), CV (%) e Médias, incremento em relação à testemunha (IR %), gráficos, mapa e conclusões.
Os textos ficam editáveis na própria página antes de imprimir. formato="slides" gera páginas deitadas, uma
tabela ou gráfico por página, para apresentar ao cliente.
"""
from __future__ import annotations

import base64
import html
import io
import math
import re
from datetime import date, datetime
from pathlib import Path

from . import campo as campo_mod
from . import config, glossario, stats
from .geometry import plot_quad, plots_of
from .indices import INDICES
from .laudo_caderno.caderno import nome_responsavel

CORES = ["#1d8a3a", "#2563eb", "#d97706", "#9333ea", "#dc2626", "#0891b2", "#65a30d", "#db2777", "#475569", "#a16207",
         "#4f46e5", "#059669"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
FICHA_ROTULOS = [
    ("cliente", "Empresa requerente"), ("local", "Local"), ("fazenda", "Fazenda"), ("municipio", "Município"),
    ("latitude", "Latitude"), ("longitude", "Longitude"), ("altitude", "Altitude (m)"), ("solo", "Solo"),
    ("koppen", "Clima (Köppen)"), ("chuva_anual", "Pluviosidade média anual (mm)"), ("cultura", "Cultura"),
    ("variedade", "Variedade"), ("corte", "Corte"), ("espacamento", "Espaçamento (m)"), ("area_parcela", "Área da parcela (m²)"),
    ("data_instalacao", "Instalação / 1ª aplicação"), ("data_colheita", "Colheita"), ("producao_anterior", "Produção do corte anterior"),
    ("aplicacao", "Aplicação"), ("responsavel", "Responsável técnico"),
]


def e(x) -> str:
    return html.escape("" if x is None else str(x))


def num(x, d=1) -> str:
    if x is None or not isinstance(x, (int, float)) or not math.isfinite(x):
        return "–"
    s = f"{x:,.{d}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def dbr(d: str | None) -> str:
    try:
        return datetime.strptime(d or "", "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return d or ""


def _dias(d0: str | None, d1: str | None) -> int | None:
    try:
        return (datetime.strptime(d1 or "", "%Y-%m-%d") - datetime.strptime(d0 or "", "%Y-%m-%d")).days
    except ValueError:
        return None


# variáveis em que o menor valor é o melhor resultado (falhas, doença)
MENOR_MELHOR = {"FALHA", "FALHA_MHA", "FALHA_N", "MATO", "SOLO", "ALT_CV", "SINT", *campo_mod.DOENCA}


def var_info(k: str) -> tuple[str, str, int, str]:
    """(nome, unidade, casas, origem)"""
    if k in INDICES:
        i = INDICES[k]
        return i["nome"], i.get("unidade", ""), i.get("casas", 2), "drone"
    v = campo_mod.VARS.get(k)
    if v:
        return v[0], v[1], v[2], "campo"
    return k, "", 2, "campo"


def nome_min(k: str) -> str:
    """Nome no meio da frase: 'cobertura vegetal', mas siglas ficam como estão (VARI, ExG − ExR, NDVI)."""
    nome = var_info(k)[0]
    w = nome.split(" ")[0]
    return nome if any(c.isupper() for c in w[1:]) or w.isupper() else nome[:1].lower() + nome[1:]


def trt_label(t: dict) -> str:
    return str(t.get("sigla") or f"T{t.get('code')}")


_DOSE = re.compile(r"\s+[\d.,]+\s*(?:mL|ml|L|l|g|kg|Kg|t|%)\b.*$")


def nomes_curtos(trts: list) -> dict[str, str]:
    """Nome curto de cada tratamento para as tabelas: só o que o diferencia dos outros, sem dose e sem o nome da empresa
    (ex.: "ICL: Fipronil ... + Longevus 5.000 mL/ha" → "Longevus"). A testemunha vira "Testemunha"."""
    itens = {}
    for x in trts:
        nome = str(x.get("nome") or "").strip()
        sem_emp = re.sub(r"^[^:+]{1,40}:\s*", "", nome)
        itens[str(x.get("code"))] = [i.strip() for i in re.split(r"\s\+\s", sem_emp) if i.strip()]
    comuns = set.intersection(*(set(v) for v in itens.values())) if len(itens) > 1 else set()
    out = {}
    for x in trts:
        c = str(x.get("code"))
        resto = [_DOSE.sub("", i).strip() for i in itens[c] if i not in comuns]
        nome = " + ".join(r for r in resto if r)
        if x.get("ctrl") and (not resto or not nome):
            nome = "Testemunha"
        elif not nome:
            nome = str(x.get("nome") or "").split(":")[0].strip()
        if len(nome) > 34:
            nome = nome[:32].rstrip() + "…"
        out[c] = nome
    return out


def trt_txt(t: dict, curtos: dict[str, str] | None = None) -> str:
    """Rótulo da linha nas tabelas: "T2 – Longevus" (ou só T2 sem nome)."""
    lab = trt_label(t)
    n = (curtos or {}).get(str(t.get("code"))) or ("Testemunha" if t.get("ctrl") else "")
    return f"{lab} – {n}" if n and n != lab else lab


# ------------------------------------------------------------------ dados

def fontes(t, ficha: dict) -> list[dict]:
    """Épocas de avaliação: voos processados e avaliações de campo, em ordem de data."""
    out = []
    d0 = ficha.get("data_instalacao")
    sig = ficha.get("sigla_dias") or "DA1A"
    for f in t.voos:
        if f.resultados:
            vals = {k: {kk: vv for kk, vv in v.items() if kk != "cells"} for k, v in f.resultados.items()}
            out.append({"id": f"v{f.id}", "tipo": "drone", "rotulo": f.rotulo or dbr(f.data_voo), "data": f.data_voo or "",
                        "vals": vals, "voo": f})
    for a in t.campo or []:
        if a.get("valores"):
            out.append({"id": f"c{a.get('id')}", "tipo": "campo", "rotulo": a.get("rotulo") or "Avaliação",
                        "data": a.get("data") or "", "vals": campo_mod.valores(a, t.ficha), "vars": campo_mod.variaveis(a)})
    out.sort(key=lambda x: (x["data"] or "9999", x["id"]))
    from . import clima as clima_mod
    try:
        gd = clima_mod.graus_dia_ensaio(t) or {}
    except Exception:  # noqa: BLE001
        gd = {}
    for x in out:
        x["gd"] = ((gd.get("voos") if x["tipo"] == "drone" else gd.get("campo")) or {}).get(x["id"][1:]) if gd else None
    nv = 0
    for x in out:
        if x["tipo"] == "drone":
            nv += 1
            r = x["rotulo"] or ""
            # nome de arquivo exportado (ex.: Map1_ortho_export_Sat...) não serve de título de coluna
            if not r or (len(r) > 18 and " " not in r) or len(r) > 30:
                x["rotulo"] = f"Voo {nv}"
        elif len(x["rotulo"]) > 30:
            x["rotulo"] = x["rotulo"][:28] + "…"
        n = _dias(d0, x["data"])
        x["col"] = f"{n} {sig}" if n is not None and n >= 0 else (x["rotulo"] if not x["data"] else dbr(x["data"]))
        x["sub"] = dbr(x["data"]) if n is not None and n >= 0 else (x["rotulo"] if x["data"] else "")
    return out


def _desc_epoca(s: dict) -> str:
    """Coluna "Avaliação" da tabela de épocas: o que foi medido (o rótulo tipo "30 DAP" já está na coluna Época)."""
    if s["tipo"] == "drone":
        return "Voo de drone"
    ks = [k for k in (s.get("vars") or []) if k in campo_mod.VARS and tem_var(s, k)] or \
         [k for k in campo_mod.VARS if tem_var(s, k)]
    nomes = [nome_min(k) for k in ks][:4]
    txt = ", ".join(nomes[:-1]) + (" e " if len(nomes) > 1 else "") + nomes[-1] if nomes else ""
    return "Avaliação de campo" + (f": {txt}" if txt else "")


def _vars_campo_txt(avs: list[dict], n: int) -> str:
    """"número de perfilhos em todas e altura de plantas em 2" a partir das avaliações de campo."""
    cont: dict[str, int] = {}
    for a in avs:
        for k in campo_mod.VARS:
            if tem_var(a, k):
                cont[k] = cont.get(k, 0) + 1
    partes = [nome_min(k) + ("" if n == 1 else " em todas" if c == n else f" em {c}") for k, c in sorted(cont.items(), key=lambda kv: -kv[1])][:6]
    return ", ".join(partes[:-1]) + (" e " if len(partes) > 1 else "") + partes[-1] if partes else ""


def tem_var(src: dict, k: str) -> bool:
    return any(isinstance(v.get(k), (int, float)) for v in src["vals"].values())


def vars_disponiveis(t) -> list[str]:
    srcs = fontes(t, t.ficha or {})
    ks = []
    for k in list(INDICES) + list(campo_mod.VARS):
        if any(tem_var(s, k) for s in srcs):
            ks.append(k)
    return ks


def vars_padrao(disp: list[str]) -> list[str]:
    pref = ["CC", "ALT", "VOL", "FALHA", "MATO", "NDVI", "NDRE", "PERF", "COLMOS", "ALT_CAMPO", "COMPR", "DIAM", "TCH", "TCH_EST", "ATR", "TAH", "POL", "BRIX", "FIBRA",
            "PUREZA", "BAGACO", "PALHA", "ENERGIA", "AR", "SEV", "SEV_F1", "SEV_F2", "SEV_F3", "SEV_G", "NOTA", "INC"]
    return [k for k in pref if k in disp] or disp[:6]


# ------------------------------------------------------------------ gráficos (SVG)

def svg_barras(an: dict, k: str, trts: list) -> str:
    gs = an.get("grupos") or []
    if not gs:
        return ""
    nome, un, casas, _ = var_info(k)
    W, H, L, B, T = 640, 300, 56, 46, 24
    vals = [g["media"] for g in gs if g.get("media") is not None]
    top = max(vals + [0]) or 1
    bot = min(vals + [0])
    rng = (top - bot) or 1
    top += rng * 0.12
    y = lambda v: T + (top - v) / (top - bot) * (H - T - B)  # noqa: E731
    bw = (W - L - 10) / len(gs)
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="{e(nome)}">']
    for i in range(5):
        v = bot + (top - bot) * i / 4
        out.append(f'<line x1="{L}" x2="{W - 6}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{y(v) + 4:.1f}" class="ax" text-anchor="end">{num(v, casas if casas < 3 else 2)}</text>')
    idx = {str(t.get("code")): i for i, t in enumerate(trts)}
    for i, g in enumerate(gs):
        if g.get("media") is None:
            continue
        x = L + i * bw + bw * 0.18
        w = bw * 0.64
        y0, y1 = y(max(g["media"], 0) if bot >= 0 else g["media"]), y(0 if bot <= 0 <= top else bot)
        cor = CORES[idx.get(str(g["code"]), i) % len(CORES)]
        out.append(f'<rect x="{x:.1f}" y="{min(y0, y1):.1f}" width="{w:.1f}" height="{abs(y1 - y0):.1f}" rx="2" fill="{cor}"/>')
        out.append(f'<text x="{x + w / 2:.1f}" y="{min(y0, y1) - 6:.1f}" class="val" text-anchor="middle">{num(g["media"], casas)} '
                   f'{e(g.get("letras", ""))}</text>')
        out.append(f'<text x="{x + w / 2:.1f}" y="{H - B + 16:.1f}" class="ax" text-anchor="middle">{e(g.get("sigla") or "T" + str(g["code"]))}</text>')
    out.append(f'<text x="14" y="{(H - B + T) / 2:.0f}" class="ax" transform="rotate(-90 14 {(H - B + T) / 2:.0f})" text-anchor="middle">'
               f'{e(nome)}{(" (" + e(un) + ")") if un else ""}</text></svg>')
    return "".join(out)


def svg_linhas(series: list[dict], cols: list[str], k: str, trts: list, gds: list | None = None, tb: float | None = None) -> str:
    """series: [{trt, medias: [v|None por época]}]. Com `gds` (graus-dia de cada época), o eixo x fica proporcional
    aos graus-dia acumulados, o que permite comparar voos de safras diferentes."""
    nome, un, casas, _ = var_info(k)
    usa_gd = bool(gds) and len(gds) == len(cols) and len(cols) > 1 and all(g is not None for g in gds) and max(gds) > min(gds)
    W, H, L, B, T, R = 640, 300 + (18 if usa_gd else 0), 56, 40 + (18 if usa_gd else 0), 18, 120
    vals = [v for s in series for v in s["medias"] if v is not None]
    if not vals:
        return ""
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.1 or abs(hi) * 0.1 or 1
    lo, hi = lo - pad, hi + pad
    n = len(cols)
    if usa_gd:
        g0, g1 = min(gds), max(gds)
        x = lambda i: L + 40 + (gds[i] - g0) / (g1 - g0) * (W - L - R - 64)  # noqa: E731
    else:
        x = lambda i: L + (i + 0.5) * (W - L - R) / n  # noqa: E731
    # rótulos de épocas próximas (pelos graus-dia) se sobrepõem: alterna em duas linhas
    xs_ = [x(i) for i in range(n)]
    perto = any(b - a < 8.5 * max(len(c) for c in cols) for a, b in zip(xs_, xs_[1:]))
    dl = 13 if perto else 0
    H, B = H + dl * (2 if usa_gd else 1), B + dl * (2 if usa_gd else 1)
    y = lambda v: T + (hi - v) / (hi - lo) * (H - T - B)  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="{e(nome)}">']
    for i in range(5):
        v = lo + (hi - lo) * i / 4
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{y(v) + 4:.1f}" class="ax" text-anchor="end">{num(v, casas if casas < 3 else 2)}</text>')
    for i, c in enumerate(cols):
        dy = dl if i % 2 else 0
        out.append(f'<text x="{x(i):.1f}" y="{H - B + 16 + dy * (2 if usa_gd else 1)}" class="ax" text-anchor="middle">{e(c)}</text>')
        if usa_gd:
            out.append(f'<text x="{x(i):.1f}" y="{H - B + 30 + dy * 2}" class="ax" text-anchor="middle">{num(gds[i], 0)} GD</text>')
    if usa_gd:
        out.append(f'<text x="{(L + W - R) / 2:.0f}" y="{H - 4}" class="ax" text-anchor="middle">Graus-dia acumulados desde a instalação'
                   f'{" (Tb " + num(tb, 0) + " °C)" if tb is not None else ""}</text>')
    idx = {str(t.get("code")): i for i, t in enumerate(trts)}
    for j, s in enumerate(series):
        cor = CORES[idx.get(str(s["trt"].get("code")), j) % len(CORES)]
        pts = [(x(i), y(v)) for i, v in enumerate(s["medias"]) if v is not None]
        if len(pts) > 1:
            out.append(f'<polyline fill="none" stroke="{cor}" stroke-width="2.2" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}"/>')
        for a, b in pts:
            out.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="3.2" fill="{cor}"/>')
        ly = T + 6 + j * 17
        out.append(f'<rect x="{W - R + 14}" y="{ly - 8}" width="12" height="4" fill="{cor}"/>'
                   f'<text x="{W - R + 30}" y="{ly - 2}" class="ax">{e(trt_label(s["trt"]))}</text>')
    out.append(f'<text x="14" y="{(H - B + T) / 2:.0f}" class="ax" transform="rotate(-90 14 {(H - B + T) / 2:.0f})" text-anchor="middle">'
               f'{e(nome)}{(" (" + e(un) + ")") if un else ""}</text></svg>')
    return "".join(out)


def svg_clima(cl: dict) -> str:
    """Chuva em barras (mm) e temperaturas máxima e mínima em linhas (°C), por dia (até 62 dias) ou por mês."""
    from . import clima as clima_mod
    dias = (cl or {}).get("dias") or []
    if not dias:
        return ""
    if len(dias) <= 62:
        pts = [{"lab": dbr(x["d"])[:5], "chuva": x.get("chuva") or 0, "tmax": x.get("tmax"), "tmin": x.get("tmin")} for x in dias]
        rot = "Chuva diária (mm)"
    else:
        pts = [{"lab": f"{MESES[int(m['m'][5:7]) - 1][:3]}/{m['m'][2:4]}", "chuva": m["chuva"], "tmax": m["tmax"], "tmin": m["tmin"]}
               for m in clima_mod.mensal(cl)]
        rot = "Chuva mensal (mm)"
    W, H, L, R, T, B = 656, 280, 50, 590, 20, 236
    cmax = max([p["chuva"] for p in pts] + [1]) * 1.15
    ts = [v for p in pts for v in (p["tmax"], p["tmin"]) if isinstance(v, (int, float))]
    tlo, thi = (min(ts) - 2, max(ts) + 2) if ts else (0, 40)
    n = len(pts)
    bw = (R - L) / n
    yc = lambda v: B - v / cmax * (B - T)  # noqa: E731
    yt = lambda v: B - (v - tlo) / (thi - tlo) * (B - T)  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="Clima">']
    for i in range(5):
        v = cmax * i / 4
        out.append(f'<line x1="{L}" x2="{R}" y1="{yc(v):.1f}" y2="{yc(v):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{yc(v) + 4:.1f}" class="ax" text-anchor="end">{num(v, 0)}</text>'
                   f'<text x="{R + 6}" y="{yc(v) + 4:.1f}" class="ax">{num(tlo + (thi - tlo) * i / 4, 0)}</text>')
    step = max(1, n // 12)
    for i, p in enumerate(pts):
        x = L + i * bw
        out.append(f'<rect x="{x + bw * 0.15:.1f}" y="{yc(p["chuva"]):.1f}" width="{bw * 0.7:.1f}" height="{B - yc(p["chuva"]):.1f}" fill="#5b9bd5"/>')
        if i % step == 0:
            out.append(f'<text x="{x + bw / 2:.1f}" y="{B + 14}" class="ax" text-anchor="middle">{e(p["lab"])}</text>')
    for k, cor in (("tmax", "#dc2626"), ("tmin", "#d97706")):
        xy = [(L + (i + 0.5) * bw, yt(p[k])) for i, p in enumerate(pts) if isinstance(p[k], (int, float))]
        if xy:
            out.append(f'<polyline fill="none" stroke="{cor}" stroke-width="2" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in xy)}"/>')
    out.append(f'<text x="12" y="{(B + T) / 2:.0f}" class="ax" transform="rotate(-90 12 {(B + T) / 2:.0f})" text-anchor="middle">{rot}</text>'
               f'<text x="{W - 14}" y="{(B + T) / 2:.0f}" class="ax" transform="rotate(90 {W - 14} {(B + T) / 2:.0f})" text-anchor="middle">Temperatura (°C)</text>'
               f'<rect x="{L}" y="{H - 16}" width="12" height="8" fill="#5b9bd5"/><text x="{L + 16}" y="{H - 8}" class="ax">Chuva</text>'
               f'<rect x="{L + 80}" y="{H - 14}" width="12" height="3" fill="#dc2626"/><text x="{L + 96}" y="{H - 8}" class="ax">T. máxima</text>'
               f'<rect x="{L + 190}" y="{H - 14}" width="12" height="3" fill="#d97706"/><text x="{L + 206}" y="{H - 8}" class="ax">T. mínima</text></svg>')
    return "".join(out)


def _previa_b64(f) -> tuple[str, int, int] | None:
    from PIL import Image

    from .db import PreviewImage, SessionLocal
    data = None
    with SessionLocal() as s:
        row = s.get(PreviewImage, f.id)
        if row:
            data = row.dados
    try:
        im = Image.open(io.BytesIO(data)) if data else (Image.open(f.previa) if f.previa and Path(f.previa).exists() else None)
    except Exception:  # noqa: BLE001
        im = None
    if im is None:
        return None
    im = im.convert("RGBA")
    bg = Image.new("RGB", im.size, (255, 255, 255))
    bg.paste(im, mask=im.split()[3])
    bg.thumbnail((1400, 1400))
    buf = io.BytesIO()
    bg.save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode(), bg.width, bg.height


def svg_mapa(t, f, k: str | None, vals: dict | None, rng: tuple[float, float] | None = None, escala: bool = True) -> str:
    """Ortomosaico com as parcelas. Com k, pinta cada parcela pelo valor do índice (rng: mesma escala em vários voos)."""
    from .geometry import croqui_do_voo
    cq = croqui_do_voo(t.croqui, f.id)
    if not (cq.get("corners") and len(cq["corners"]) == 4 and cq.get("rows") and cq.get("cols")):
        return ""
    pv = _previa_b64(f)
    if not pv:
        return ""
    b64, W, H = pv
    lim = f.limites
    if cq.get("kind") == "lonlat":
        if not lim:
            return ""
        w0, s0, e0, n0 = lim
        P = lambda p: ((p[0] - w0) / (e0 - w0) * W, (n0 - p[1]) / (n0 - s0) * H)  # noqa: E731
    else:
        P = lambda p: (p[0] * W, p[1] * H)  # noqa: E731
    plots = plots_of(cq, t.tratamentos or [])
    vv = [vals[p.id][k] for p in plots if vals and k and isinstance((vals.get(p.id) or {}).get(k), (int, float))]
    lo, hi = rng if rng else ((min(vv), max(vv)) if vv else (0, 1))
    idx = {str(x.get("code")): i for i, x in enumerate(t.tratamentos or [])}
    out = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" class="mapa"><image href="data:image/jpeg;base64,{b64}" width="{W}" height="{H}"/>']
    for p in plots:
        q = [P(x) for x in plot_quad(cq, p.r, p.c)]
        pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in q)
        cx, cy = sum(a for a, _ in q) / 4, sum(b for _, b in q) / 4
        size = max(9, min(28, abs(q[1][0] - q[0][0]) / 4))
        if k:
            v = (vals.get(p.id) or {}).get(k) if vals else None
            if not isinstance(v, (int, float)):
                fill = "rgba(150,150,150,.5)"
            else:
                u = (v - lo) / (hi - lo) if hi > lo else 0.5
                # vermelho -> amarelo -> verde
                r_, g_ = (220, int(60 + 380 * u)) if u < 0.5 else (int(220 - 380 * (u - 0.5)), 200)
                fill = f"rgba({max(r_, 30)},{min(g_, 200)},50,.72)"
            label = num(v, var_info(k)[2]) if isinstance(v, (int, float)) else ""
        else:
            cor = CORES[idx.get(str((p.trt or {}).get("code")), 0) % len(CORES)]
            fill = cor + "40"
            label = p.id
        out.append(f'<polygon points="{pts}" fill="{fill}" stroke="#fff" stroke-width="{max(1, W / 600):.1f}"/>'
                   f'<text x="{cx:.1f}" y="{cy + size / 3:.1f}" font-size="{size:.0f}" class="plab" text-anchor="middle">{e(label)}</text>')
    out.append("</svg>")
    if k and vv and escala:
        nome, un, casas, _ = var_info(k)
        out.append(f'<div class="escala"><span>{num(lo, casas)}</span><i></i><span>{num(hi, casas)}</span><span class="nm">{e(nome)}{(" (" + e(un) + ")") if un else ""}</span></div>')
    return "".join(out)


# ------------------------------------------------------------------ correlação

def _coef(xs, ys, metodo: str):
    from scipy import stats as st
    r, P = (st.spearmanr(xs, ys) if metodo == "spearman" else st.pearsonr(xs, ys))
    return float(r), float(P)


def quase_constante(vs) -> bool:
    """Mais da metade dos valores iguais (ex.: falhas zeradas em 17 de 20 parcelas): correlação e curva ajustada nessa
    variável dependem de 2 ou 3 parcelas e não dizem nada."""
    vs = [round(v, 6) for v in vs if isinstance(v, (int, float)) and math.isfinite(v)]
    if len(vs) < 4:
        return True
    from collections import Counter
    return Counter(vs).most_common(1)[0][1] > len(vs) / 2


def correlacoes(t, srcs: list[dict], ks: list[str], metodo: str = "pearson") -> list[dict]:
    from scipy import stats as st
    plots = [p for p in plots_of(t.croqui or {}, t.tratamentos or []) if p.trt]
    voos = [s for s in srcs if s["tipo"] == "drone"]
    avs = [s for s in srcs if s["tipo"] == "campo"]
    out = []
    dk = [k for k in ks if k in INDICES]
    for a in avs:
        ck = [k for k in ks if k not in INDICES and tem_var(a, k)]
        for f in voos:
            for x in dk:
                if not tem_var(f, x):
                    continue
                for yk in ck:
                    xs, ys, tc = [], [], []
                    for p in plots:
                        vx, vy = (f["vals"].get(p.id) or {}).get(x), (a["vals"].get(p.id) or {}).get(yk)
                        if isinstance(vx, (int, float)) and isinstance(vy, (int, float)) and math.isfinite(vx) and math.isfinite(vy):
                            xs.append(vx)
                            ys.append(vy)
                            tc.append(str(p.trt.get("code")))
                    if len(xs) < 4 or quase_constante(xs) or quase_constante(ys):
                        continue
                    r, P = _coef(xs, ys, metodo)
                    out.append({"voo": f, "aval": a, "x": x, "y": yk, "n": len(xs), "r": r, "P": P, "xs": xs, "ys": ys, "tc": tc, "metodo": metodo})
    return out


def estrela(P) -> str:
    if P is None:
        return ""
    return "***" if P < 0.001 else "**" if P < 0.01 else "*" if P < 0.05 else "ns"


def _p_txt(P) -> str:
    return "P < 0,001" if P < 0.001 else f"P = {num(P, 3)}"


def svg_dispersao(c: dict, trts: list, modelo: str = "auto") -> tuple[str, dict | None, list[dict]]:
    """Dispersão por parcela com o modelo de regressão escolhido (ou o de menor AIC), faixa de confiança de 95% da média,
    equação, R², R² ajustado, P e n. Devolve (svg, modelo usado, todos os modelos ajustados)."""
    from . import modelos as md
    xs, ys, tc = c["xs"], c["ys"], c["tc"]
    n = len(xs)
    fits = md.todos(xs, ys)
    fit = next((f for f in fits if f["modelo"] == modelo), None) if modelo != "auto" else md.escolher(fits)
    fit = fit or next((f for f in fits if f["modelo"] == "linear"), None)
    x0, x1 = min(xs), max(xs)
    grid = [x0 + (x1 - x0) * i / 60 for i in range(61)]
    band = md.banda(fit, grid) if fit else []
    px = (x1 - x0) * 0.05 or 1
    x0, x1 = x0 - px, x1 + px
    lo = min(list(ys) + [b for _, b, _ in band])
    hi = max(list(ys) + [b for _, _, b in band])
    py = (hi - lo) * 0.06 or 1
    lo, hi = lo - py, hi + py
    W, H, L, R, T, B = 640, 340, 62, 568, 16, 290
    X = lambda v: L + (v - x0) / (x1 - x0) * (R - L)  # noqa: E731
    Y = lambda v: B - (v - lo) / (hi - lo) * (B - T)  # noqa: E731
    nx, ux, cx_, _ = var_info(c["x"])
    ny, uy, cy_, _ = var_info(c["y"])
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart disp" role="img" aria-label="{e(nx)} × {e(ny)}">',
           f'<rect x="{L}" y="{T}" width="{R - L}" height="{B - T}" fill="none" stroke="#1c2430" stroke-width="1"/>']
    for i in range(6):
        vx, vy = x0 + (x1 - x0) * i / 5, lo + (hi - lo) * i / 5
        out.append(f'<line x1="{X(vx):.1f}" x2="{X(vx):.1f}" y1="{B}" y2="{B + 4}" stroke="#1c2430"/>'
                   f'<text x="{X(vx):.1f}" y="{B + 16}" class="ax" text-anchor="middle">{num(vx, cx_ if cx_ < 3 else 3)}</text>'
                   f'<line x1="{L - 4}" x2="{L}" y1="{Y(vy):.1f}" y2="{Y(vy):.1f}" stroke="#1c2430"/>'
                   f'<text x="{L - 7}" y="{Y(vy) + 4:.1f}" class="ax" text-anchor="end">{num(vy, cy_ if cy_ < 3 else 3)}</text>')
    if fit:
        up = " ".join(f"{X(g):.1f},{Y(h):.1f}" for g, _, h in band)
        dn = " ".join(f"{X(g):.1f},{Y(lo_):.1f}" for g, lo_, _ in reversed(band))
        out.append(f'<polygon points="{up} {dn}" fill="#1d8a3a" fill-opacity=".14" stroke="none"/>')
        yy = md.prever(fit, grid)
        out.append(f'<polyline fill="none" stroke="#1d8a3a" stroke-width="2" points="{" ".join(f"{X(g):.1f},{Y(float(v)):.1f}" for g, v in zip(grid, yy))}"/>')
    idx = {str(t.get("code")): i for i, t in enumerate(trts)}
    for x, y, k in zip(xs, ys, tc):
        out.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="4.2" fill="{CORES[idx.get(k, 0) % len(CORES)]}" stroke="#fff" stroke-width="1"/>')
    if fit:
        out.append(f'<text x="{L + 10}" y="{T + 18}" class="eq">{e(md.equacao(fit))}  ({e(fit["nome"].lower())})</text>'
                   f'<text x="{L + 10}" y="{T + 36}" class="eq">R² = {num(fit["R2"], 3)} · R²aj = {num(fit["R2a"], 3)} · {_p_txt(fit["P"])} · n = {n}</text>'
                   f'<text x="{L + 10}" y="{T + 54}" class="eq">{"ρ" if c.get("metodo") == "spearman" else "r"} = {num(c["r"], 3)}'
                   f'{estrela(c["P"]) if c["P"] < 0.05 else " ns"}</text>')
    out.append(f'<text x="{(L + R) / 2:.0f}" y="{H - 6}" class="axt" text-anchor="middle">{e(nx)}{(" (" + e(ux) + ")") if ux else ""} – drone</text>'
               f'<text x="14" y="{(T + B) / 2:.0f}" class="axt" text-anchor="middle" transform="rotate(-90 14 {(T + B) / 2:.0f})">'
               f'{e(ny)}{(" (" + e(uy) + ")") if uy else ""}</text>')
    lx = R + 64
    for j, t in enumerate(trts):
        if str(t.get("code")) not in tc:
            continue
        out.append(f'<circle cx="{lx - 56}" cy="{T + 8 + j * 15}" r="4" fill="{CORES[j % len(CORES)]}"/>'
                   f'<text x="{lx - 48}" y="{T + 12 + j * 15}" class="ax">{e(trt_label(t))}</text>')
    out.append("</svg>")
    return "".join(out), fit, fits


def svg_matriz(nomes: list[str], M: list[list[tuple[float, float, int] | None]], rs: str = "r", met: str = "Pearson") -> str:
    """Matriz de correlação de Pearson (triângulo inferior): cor pelo r, valor e asteriscos de significância."""
    k = len(nomes)
    if k < 2:
        return ""
    cel = min(56, 520 / k)
    L, T = 96, 10
    W, H = max(L + cel * (k - 1) + 70, L + 330), T + cel * (k - 1) + 70
    out = [f'<svg viewBox="0 0 {W:.0f} {H:.0f}" class="chart matriz" role="img" aria-label="Matriz de correlação">']
    for i in range(1, k):
        for j in range(i):
            v = M[i][j]
            x, y = L + j * cel, T + (i - 1) * cel
            if not v:
                out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cel:.1f}" height="{cel:.1f}" fill="#f1f3f5" stroke="#fff"/>')
                continue
            r, P, _ = v
            u = abs(r)
            cor = f"rgb({int(255 - 225 * u)},{int(255 - 140 * u)},{int(255 - 60 * u)})" if r >= 0 else f"rgb({int(255 - 30 * u)},{int(255 - 170 * u)},{int(255 - 170 * u)})"
            tc = "#fff" if u > 0.6 else "#1c2430"
            fs = max(7, min(11, cel / 4.6))
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cel:.1f}" height="{cel:.1f}" fill="{cor}" stroke="#fff"/>'
                       f'<text x="{x + cel / 2:.1f}" y="{y + cel / 2 + fs / 3:.1f}" font-size="{fs:.1f}" fill="{tc}" text-anchor="middle">'
                       f'{num(r, 2)}{estrela(P) if P < 0.05 else ""}</text>')
        out.append(f'<text x="{L - 6}" y="{T + (i - 1) * cel + cel / 2 + 4:.1f}" class="ax" text-anchor="end">{e(nomes[i])}</text>')
        out.append(f'<text x="{L + (i - 1) * cel + cel / 2:.1f}" y="{T + (k - 1) * cel + 14:.1f}" class="ax" text-anchor="middle">{e(nomes[i - 1])}</text>')
    # escala de cores
    gy = T + (k - 1) * cel + 34
    for s_ in range(21):
        r = -1 + s_ / 10
        u = abs(r)
        cor = f"rgb({int(255 - 225 * u)},{int(255 - 140 * u)},{int(255 - 60 * u)})" if r >= 0 else f"rgb({int(255 - 30 * u)},{int(255 - 170 * u)},{int(255 - 170 * u)})"
        out.append(f'<rect x="{L + s_ * 10}" y="{gy}" width="10" height="10" fill="{cor}"/>')
    out.append(f'<text x="{L}" y="{gy + 24}" class="ax" text-anchor="middle">−1</text><text x="{L + 105}" y="{gy + 24}" class="ax" text-anchor="middle">0</text>'
               f'<text x="{L + 210}" y="{gy + 24}" class="ax" text-anchor="middle">+1</text><text x="{L + 226}" y="{gy + 9}" class="ax">{rs} de {met}</text></svg>')
    return "".join(out)


def matriz_dados(t, srcs: list[dict], ks: list[str], metodo: str = "pearson") -> tuple[list[str], list[list], str]:
    """Variáveis do último voo e da última avaliação de campo que tem cada variável, por parcela."""
    from scipy import stats as st
    plots = [p for p in plots_of(t.croqui or {}, t.tratamentos or []) if p.trt]
    voos = [s for s in srcs if s["tipo"] == "drone"]
    cols: list[tuple[str, dict]] = []
    origem = []
    if voos:
        f = voos[-1]
        for k in ks:
            vv = {p.id: (f["vals"].get(p.id) or {}).get(k) for p in plots}
            if k in INDICES and tem_var(f, k) and not quase_constante(list(vv.values())):
                cols.append((k, vv))
        origem.append(f"índices do drone no voo {f['col']}")
    usados = []
    for k in ks:
        if k in INDICES:
            continue
        a = next((s for s in reversed(srcs) if s["tipo"] == "campo" and tem_var(s, k)), None)
        vv = {p.id: (a["vals"].get(p.id) or {}).get(k) for p in plots} if a else {}
        if a and not quase_constante(list(vv.values())):
            cols.append((k if k != "ALT_CAMPO" else "ALT camp.", vv))
            if a["col"] not in usados:
                usados.append(a["col"])
    if usados:
        origem.append("variáveis de campo em " + ", ".join(usados))
    M = []
    for i, (_, ci) in enumerate(cols):
        row = []
        for j, (_, cj) in enumerate(cols):
            if j >= i:
                row.append(None)
                continue
            pares = [(ci[p.id], cj[p.id]) for p in plots if isinstance(ci.get(p.id), (int, float)) and isinstance(cj.get(p.id), (int, float))]
            xs, ys = [a for a, _ in pares], [b for _, b in pares]
            if len(pares) < 4 or max(xs) - min(xs) < 1e-12 or max(ys) - min(ys) < 1e-12:
                row.append(None)
                continue
            r, P = _coef(xs, ys, metodo)
            row.append((r, P, len(pares)))
        M.append(row)
    return [c[0] for c in cols], M, "; ".join(origem)


# ------------------------------------------------------------------ página

_LOGOS: dict = {}


def logo_branco() -> str:
    """Logo da INOVAAGRO em branco (base64 PNG) para a capa verde; o mesmo do laudo em Word."""
    if "branco" not in _LOGOS:
        _LOGOS["branco"] = ""
        try:
            import numpy as np
            from PIL import Image
            im = Image.open(Path(__file__).parent / "laudo_caderno" / "logos" / "_inovaagro_capa.png").convert("RGBA")
            a = np.asarray(im).astype(np.float32)
            lum = a[..., :3].mean(axis=2)
            alpha = np.clip((250 - lum) * 255 / 140, 0, 255) * (a[..., 3] > 0)
            out = np.zeros_like(a)
            out[..., :3] = 255
            out[..., 3] = alpha
            im2 = Image.fromarray(out.astype(np.uint8), "RGBA")
            im2 = im2.crop(im2.getbbox() or (0, 0, *im2.size))
            im2.thumbnail((700, 700))
            buf = io.BytesIO()
            im2.save(buf, "PNG")
            _LOGOS["branco"] = base64.b64encode(buf.getvalue()).decode()
        except Exception:  # noqa: BLE001 — sem o logo, a capa sai só com o texto
            pass
    return _LOGOS["branco"]


def logo_parceiro(alvo: str) -> str:
    """<img> do logo da empresa parceira (cadastro do gerador de laudos), se o nome dela aparece no ensaio."""
    import json
    pasta = Path(__file__).parent / "laudo_caderno"
    try:
        emp = json.loads((pasta / "empresas.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        return ""
    alvo = (alvo or "").upper()
    for k in emp:
        if k.upper() in alvo or k.upper().replace(" ", "") in alvo.replace(" ", ""):
            arq = next(iter(sorted((pasta / "logos").glob(k + ".*"))), None)
            if arq:
                mime = "image/jpeg" if arq.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                return f'<img class="parceiro" src="data:{mime};base64,{base64.b64encode(arq.read_bytes()).decode()}" alt="{e(k)}">'
    return ""


CSS = """
:root{--verde:#4e7a0b;--verde-esc:#24480c;--lima:#8cc63f;--zebra:#f3f7ec;--tinta:#1c2430;--cinza:#5b6675;--linha:#d5dbe3;--fundo:#ffffff}
*{box-sizing:border-box}
html,body{background:#eef1f4;margin:0;color:var(--tinta);font:10.5pt/1.45 Arial,"Liberation Sans",Helvetica,sans-serif;font-variant-numeric:tabular-nums}
.barra{position:sticky;top:0;z-index:5;background:var(--verde-esc);color:#fff;padding:10px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.barra button,.barra a.bt{text-decoration:none;background:var(--lima);color:var(--verde-esc);border:0;border-radius:6px;padding:8px 14px;font:inherit;font-weight:700;cursor:pointer}
.barra span{opacity:.85;font-size:10pt}
.pag{background:var(--fundo);width:210mm;min-height:297mm;margin:16px auto;padding:25mm 18mm 20mm;box-shadow:0 2px 10px rgba(0,0,0,.12);position:relative;overflow:hidden}
.cab{position:absolute;top:0;left:0;right:0;height:13mm;background:var(--verde-esc);color:#fff;font-size:8pt;padding:0 18mm;
  display:flex;align-items:center;justify-content:space-between;gap:10mm;border-bottom:1.2mm solid var(--lima)}
.cab span{letter-spacing:.04em;text-transform:uppercase;font-weight:700}
.cab b{font-weight:400;opacity:.9;text-align:right}
.rod{position:absolute;bottom:8mm;left:18mm;right:18mm;text-align:right;font-size:7.5pt;color:var(--verde);border-top:1.5px solid var(--verde);padding-top:3px}
.capa{background:linear-gradient(180deg,#24480c 0%,#2f5810 55%,#3a6a12 100%);color:#fff}
.capa .cab,.capa .rod{display:none}
.capa-in{padding-top:4mm}
.slides .capa-in{min-height:170mm}
.capa-in .logo{width:58mm;display:block}
.capa-in .sup{color:var(--lima);font-size:10pt;font-weight:700;letter-spacing:.08em;text-transform:uppercase;margin:40mm 0 4mm}
.capa-in h1{font-size:24pt;line-height:1.2;margin:0 0 6mm;color:#fff}
.capa-in .inst{font-size:11pt;opacity:.9}
.capa-card{background:#fff;color:var(--tinta);border-radius:4mm;padding:8mm 9mm;border-left:2.2mm solid var(--lima)}
.capa-card .parceiro{max-height:22mm;max-width:60mm;display:block;margin:0 0 6mm}
.capa-in dl{display:grid;grid-template-columns:44mm 1fr;gap:5px 12px;text-align:left;margin:0}
.capa-in dt{font-weight:700;color:var(--verde)}.capa-in dd{margin:0}
.capa-in .emissao{color:#fff;opacity:.9;text-align:left;margin:34mm 0 0}
.slides .capa-in .emissao{margin-top:14mm}
.capa-card{margin-top:30mm}
.slides .capa-in .sup{margin-top:16mm}.slides .capa-card{margin-top:14mm}
h2{font-size:12pt;margin:0 0 6px;color:var(--verde);text-transform:uppercase;font-weight:700;break-after:avoid}
h3{font-size:11pt;margin:14px 0 6px;color:var(--verde)}
p{margin:0 0 8px;text-align:justify}
[contenteditable]:hover{outline:1px dashed #9bb7a3;outline-offset:2px}
[contenteditable]:focus{outline:2px solid var(--verde);outline-offset:2px}
table{border-collapse:collapse;width:100%;max-width:100%;table-layout:fixed;margin:4px 0 4px;font-size:9pt}
thead tr:first-child th:first-child{width:24%}
colgroup+thead tr:first-child th:first-child{width:auto}
th small{display:block;font-weight:400;overflow-wrap:anywhere;opacity:.9}
td,th{overflow-wrap:break-word}
th,td{padding:3.5px 6px;text-align:center}
thead th{background:var(--verde);color:#fff;font-weight:700;border:0;border-right:1px solid rgba(255,255,255,.35)}
thead th:last-child{border-right:0}
thead tr+tr th{background:#5f8c1c}
tbody tr:nth-child(even) td{background:var(--zebra)}
tbody tr:last-child td{border-bottom:1.5px solid var(--verde)}
td:first-child,th:first-child{text-align:left}
tr.rodape td{font-weight:700;background:#fff !important}
tr.sep td{border-top:1.5px solid var(--verde)}
.cap{font-size:10pt;margin:12px 0 4px;break-after:avoid}
.cap b{color:var(--verde)}
.nota{font-size:7.5pt;color:var(--cinza);line-height:1.35;margin:2px 0 10px;text-align:justify}
.ficha td{text-align:left;border-bottom:1px solid var(--linha);background:#fff !important}
.ficha td:first-child{font-weight:700;width:40%;color:var(--verde)}
.chart{width:100%;height:auto;max-height:82mm;margin:4px 0}
.chart text{font-family:Arial,"Liberation Sans",Helvetica,sans-serif}
.chart .grid{stroke:#e3e7ec}
.chart .ax{font-size:11px;fill:#5b6675}
.chart .val{font-size:11px;font-weight:700;fill:#1c2430}
.chart .eq{font-size:12px;font-style:italic;fill:#1c2430}
.chart .axt{font-size:11.5px;fill:#1c2430}
.chart.biplot{max-height:120mm;max-width:170mm;display:block;margin:0 auto}
.chart.matriz{max-height:150mm;max-width:150mm;display:block;margin:0 auto}
.chart.disp{max-height:100mm}
table.modelos{font-size:8.5pt}
table.modelos td:nth-child(3){text-align:left}
table.modelos tr.esc td{font-weight:700;background:#e4efd3}
.mapa{max-width:100%;max-height:112mm;width:auto;height:auto;display:block;margin:4px auto}
.prancha{display:grid;grid-template-columns:1fr 1fr;gap:4mm 6mm;margin-top:4px}.prancha figure{margin:0}.prancha .mapa{max-height:66mm}
.prancha figcaption{text-align:center;font-size:9.5pt;font-weight:700;margin-top:1mm}
.slides .prancha .mapa{max-height:62mm}
.plab{fill:#fff;font-weight:700;paint-order:stroke;stroke:rgba(0,0,0,.55);stroke-width:3px;font-family:Arial,"Liberation Sans",sans-serif}
.escala{font-size:8.5pt;color:var(--cinza);margin:2mm auto 0;text-align:center}
.escala span,.escala i{display:inline-block;vertical-align:middle}
.escala i{width:120px;height:10px;background:linear-gradient(90deg,#dc3c32,#dcc832,#1ec832);border-radius:2px;margin:0 6px}
.escala .nm{margin-left:10px;color:var(--tinta)}
ul.concl li{margin-bottom:6px;text-align:justify}
.blk{break-inside:avoid}
.slides .pag{width:297mm;min-height:210mm;padding:22mm 16mm 16mm;font-size:13pt}
.slides table{font-size:12pt}.slides .chart{max-height:130mm}.slides .mapa{max-height:150mm}
.slides h2{font-size:17pt}
@media print{
  html,body{background:#fff}
  .barra{display:none}
  .pag{margin:0;box-shadow:none;break-after:page;width:auto;min-height:296mm}
  .slides .pag{min-height:209mm}
  [contenteditable]:hover,[contenteditable]:focus{outline:0}
  .so-tela{display:none}
}
@page{size:A4;margin:0}
@media screen and (max-width:860px){
  .pag,.slides .pag{width:auto;min-height:0;margin:10px 8px;padding:12px 16px;font-size:10.5pt}
  .cab{position:static;margin:-12px -16px 14px;padding:8px 16px;height:auto}.rod{position:static;margin-top:16px}
  .capa-in{min-height:0;gap:18px;padding:20px 0}
  table{display:block;overflow-x:auto;font-size:9pt}
  .barra{position:static}
}
"""


def gerar(t, vars_sel: list[str] | None = None, teste: str = "scottknott", alpha: float = 0.05, formato: str = "laudo",
          mapa_k: str | None = None, publico: bool = False, correl: str = "pearson", modelo: str = "auto", imagens: str = "todas", so: str = "") -> str:
    ficha = dict(t.ficha or {})
    trts = t.tratamentos or []
    plots = plots_of(t.croqui or {}, trts)
    srcs = fontes(t, ficha)
    disp = [k for k in list(INDICES) + list(campo_mod.VARS) if any(tem_var(s, k) for s in srcs)]
    ks = [k for k in (vars_sel or vars_padrao(disp)) if k in disp]
    if publico and vars_sel:  # avaliação de doença lançada depois de criar o link também aparece
        ks += [k for k in campo_mod.DOENCA if k in disp and k not in ks]
    teste = teste if teste in stats.TESTES else "scottknott"
    tnome = stats.TESTES[teste]
    pct = num(alpha * 100, 0) + "%"
    slides = formato == "slides"
    ctrl = next((x for x in trts if x.get("ctrl")), None)
    curtos = nomes_curtos(trts)
    blocos = sorted({p.bloco for p in plots if p.bloco})
    titulo = ficha.get("titulo") or t.nome
    hoje = date.today()
    cidade = ficha.get("cidade_emissao") or ""
    cab = e(ficha.get("cabecalho") or "INOVAAGRO · Relatório técnico de fenotipagem digital")
    rod = e(ficha.get("rodape") or "INOVAAGRO Consultoria e Experimentação Agrícola")
    legenda_trt = "; ".join(f"{trt_label(x)}. {x.get('nome') or ''}".strip() + (" (testemunha)" if x.get("ctrl") else "") for x in trts)

    pages: list[str] = []

    def page(body: str, cls: str = "") -> None:
        pages.append(f'<section class="pag {cls}"><div class="cab"><span>{cab}</span><b>{e(t.nome)}</b></div>{body}<div class="rod">{rod}</div></section>')

    # análise por variável e época
    analises: dict[str, list[tuple[dict, dict]]] = {}
    for k in ks:
        for s in srcs:
            if tem_var(s, k):
                analises.setdefault(k, []).append((s, stats.analyze(plots, s["vals"], trts, k, alpha, teste)))

    # capa: fundo verde em degradê, logo branco, cartão com os dados do ensaio (mesma identidade do laudo em Word)
    lb = logo_branco()
    logo = f'<img class="logo" src="data:image/png;base64,{lb}" alt="INOVAAGRO">' if lb else ""
    lpar = logo_parceiro(f"{t.nome} {ficha.get('cliente') or t.cliente or ''}")
    info = [("Ensaio", t.nome), ("Empresa requerente", ficha.get("cliente") or t.cliente), ("Local", ficha.get("local") or t.local),
            ("Cultura", t.cultura), ("Variedade", ficha.get("variedade") or t.variedade), ("Responsável técnico", nome_responsavel(ficha.get("responsavel")))]
    page(f'<div class="capa-in">{logo}<div><div class="sup">Relatório técnico de fenotipagem digital</div><h1 contenteditable>{e(titulo)}</h1>'
         f'<div class="inst" contenteditable>{e(ficha.get("instituicao") or "INOVAAGRO Consultoria e Experimentação Agrícola")}</div></div>'
         f'<div class="capa-card">{lpar}<dl>{"".join(f"<dt>{e(a)}</dt><dd contenteditable>{e(b)}</dd>" for a, b in info if b)}</dl></div>'
         f'<p class="emissao" contenteditable>Relatório emitido {("em " + e(cidade) + " ") if cidade else ""}em {hoje.day} de {MESES[hoje.month - 1]} de {hoje.year}.</p></div>',
         "capa")

    # ficha + tratamentos + metodologia
    ficha_rows = []
    base = {"cliente": t.cliente, "local": t.local, "cultura": t.cultura, "variedade": t.variedade}
    for key, rot in FICHA_ROTULOS:
        v = nome_responsavel(ficha.get(key)) if key == "responsavel" else ficha.get(key) or base.get(key)
        if key in ("data_instalacao", "data_colheita"):
            v = dbr(v)
        if v:
            ficha_rows.append((rot, v))
    from . import clima as clima_mod
    rc = clima_mod.resumo(ficha.get("clima"))
    if rc:
        ficha_rows.append(("Chuva no período (mm)", f"{num(rc['chuva_total'], 0)} ({dbr(rc['inicio'])} a {dbr(rc['fim'])})"))
        if rc.get("tmed") is not None:
            ficha_rows.append(("Temperatura média (°C)", f"{num(rc['tmed'], 1)} (máx. {num(rc['tmax_media'], 1)}; mín. {num(rc['tmin_media'], 1)})"))
    ficha_rows.append(("Delineamento", f"{'Blocos ao acaso' if len(blocos) > 1 else 'Inteiramente casualizado'}, "
                                       f"{len(trts)} tratamentos{f' e {len(blocos)} repetições' if len(blocos) > 1 else ''}"
                                       f" ({len([p for p in plots if p.trt])} parcelas)"))
    datas = [s for s in srcs]
    tem_gd = any(s.get("gd") is not None for s in datas)
    gd_tb = clima_mod.tbase(ficha)
    tab_ep = "".join(f"<tr><td>{e(dbr(s['data']) or '–')}</td><td>{e(s['col'])}</td>"
                     + (f"<td>{num(s['gd'], 0) if s.get('gd') is not None else '–'}</td>" if tem_gd else "")
                     + f"<td>{e(_desc_epoca(s))}</td></tr>" for s in datas)
    nvoo = sum(1 for s in srcs if s["tipo"] == "drone")
    ncampo = len(srcs) - nvoo
    met = ((f"Foi realizado 1 voo" if nvoo == 1 else f"Foram realizados {nvoo} voos") + " de drone sobre a área experimental. "
           "As imagens foram montadas em ortomosaicos e, em cada parcela do croqui, foram calculados os índices de vegetação, a "
           "cobertura vegetal (CC) e, quando havia modelo de superfície, a altura de plantas. ") if nvoo else ""
    if ncampo:
        met += (("Também foi feita 1 avaliação" if ncampo == 1 else f"Também foram feitas {ncampo} avaliações") + " de campo por parcela"
                + (f" ({_vars_campo_txt([s for s in srcs if s['tipo'] == 'campo'], ncampo)})" if ncampo else "") + ". ")
    if tem_gd:
        met += (f"O tempo de cada avaliação também foi expresso em graus-dia acumulados desde a instalação, pela temperatura média "
                f"diária acima da temperatura base de {num(gd_tb, 0)} °C (máxima limitada a 35 °C), o que permite comparar épocas e "
                "safras com clima diferente. ")
    met += (f"Os dados de cada época foram submetidos à análise de variância pelo teste F e as médias comparadas pelo teste de "
            f"{tnome} a {pct} de probabilidade.")
    body = ['<h2>Ficha do ensaio</h2><table class="ficha"><tbody>' +
            "".join(f"<tr><td>{e(a)}</td><td contenteditable>{e(b)}</td></tr>" for a, b in ficha_rows) + "</tbody></table>"]
    if slides:
        page("".join(body))
        body = []
    body.append('<p class="cap"><b>Tabela 1.</b> Tratamentos avaliados.</p><table><thead><tr><th>Trat.</th><th>Produto / dose</th></tr></thead><tbody>' +
                "".join(f"<tr><td>{e(trt_label(x))}{'. Testemunha' if x.get('ctrl') else ''}</td><td style='text-align:left' contenteditable>{e(x.get('nome'))}</td></tr>" for x in trts) +
                "</tbody></table>")
    page("".join(body))
    body = [f'<h2>Metodologia</h2><p contenteditable>{e(met)}</p>']
    if datas:
        body.append('<p class="cap"><b>Tabela 2.</b> Épocas de avaliação.</p><table><thead><tr><th>Data</th><th>Época</th>'
                    + ("<th>Graus-dia</th>" if tem_gd else "") + '<th>Avaliação</th></tr></thead>'
                    f"<tbody>{tab_ep}</tbody></table>")
    fig_n = 1
    cl = ficha.get("clima")
    gc = svg_clima(cl) if cl else ""
    if gc:
        fonte = cl.get("fonte") or ""
        fig_clima = (f'<h2 style="margin-top:14px">Dados climáticos</h2><p class="cap"><b>Figura {fig_n}.</b> Chuva e temperaturas máxima e mínima ao longo do '
                     f'estudo. Fonte: {e(fonte)}.</p>{gc}')
        fig_n += 1
        if slides:
            page("".join(body))
            body = [fig_clima]
        else:
            body.append(fig_clima)
    page("".join(body))

    # imagens do drone: ortomosaico e índice de cada voo (ou só do último) e, com 2 ou mais voos, a evolução na mesma escala
    voos = [s for s in srcs if s["tipo"] == "drone"]
    if voos:
        sel = voos[-1:] if imagens == "ultima" else voos
        ult = voos[-1]
        mk = mapa_k if mapa_k and tem_var(ult, mapa_k) else next((k for k in ("CC", "NDVI", "ALT") if tem_var(ult, k) and k in ks), None)
        quando = lambda v: dbr(v["data"]) + (f' ({v["col"]})' if v["col"] != dbr(v["data"]) else "") if v["data"] else v["col"]  # noqa: E731
        nimg = 0
        for i, v in enumerate(sel):
            m1 = svg_mapa(t, v["voo"], None, None)
            m2 = svg_mapa(t, v["voo"], mk, v["vals"]) if mk and tem_var(v, mk) else ""
            if not m1:
                continue
            nimg += 1
            tit = "Área experimental" if nimg == 1 else f"Imagens do drone: {e(quando(v))}"
            page(f'<h2>{tit}</h2><p class="cap"><b>Figura {fig_n}.</b> Ortomosaico de {e(quando(v))} com as parcelas do croqui.</p>{m1}'
                 + ("" if slides or not m2 else f'<p class="cap"><b>Figura {fig_n + 1}.</b> {e(var_info(mk)[0])} por parcela no voo de {e(quando(v))}.</p>{m2}'))
            if slides and m2:
                page(f'<h2>{e(var_info(mk)[0])} por parcela: {e(quando(v))}</h2>{m2}')
            fig_n += 2 if m2 else 1
        com = [v for v in sel if mk and tem_var(v, mk)]
        if mk and len(com) >= 2:
            vv = [x[mk] for v in com for x in v["vals"].values() if isinstance(x.get(mk), (int, float))]
            rng = (min(vv), max(vv)) if vv else None
            nome, un, casas, _ = var_info(mk)
            por = 4 if slides else 6
            for j in range(0, len(com), por):
                grupo = com[j:j + por]
                cel = "".join(f'<figure>{svg_mapa(t, v["voo"], mk, v["vals"], rng, escala=False)}<figcaption>{e(quando(v))}</figcaption></figure>' for v in grupo)
                esc = (f'<div class="escala"><span>{num(rng[0], casas)}</span><i></i><span>{num(rng[1], casas)}</span><span class="nm">{e(nome)}'
                       f'{(" (" + e(un) + ")") if un else ""}</span></div>') if rng else ""
                cont = "" if j == 0 else " (continuação)"
                page(f'<h2>Evolução de {e(nome_min(mk))} entre os voos{cont}</h2><p class="cap"><b>Figura {fig_n}.</b> {e(nome)} por parcela em cada voo, '
                     f'na mesma escala de cores para comparar as datas.</p><div class="prancha">{cel}</div>{esc}')
                fig_n += 1

    # resultados
    tab_n = 3
    multi = [k for k in ks if len(analises.get(k, [])) > 1]
    unica = [k for k in ks if len(analises.get(k, [])) == 1]
    blocos_res: list[tuple[str, float]] = []
    alt_tab = 34 + 5.6 * (len(trts) + 2)
    nota_sk = (f"Médias seguidas pela mesma letra não diferem entre si pelo teste de {tnome} ({pct}); dados não transformados; "
               f"m: média de {len(blocos) or 'n'} repetições; CV: coeficiente de variação.")
    for k in multi:
        nome, un, casas, origem = var_info(k)
        ans = analises[k]
        head = "".join(f"<th>{e(s['col'])}<br><small>{e(s['sub'])}</small></th>" for s, _ in ans)
        rows = []
        for x in trts:
            cells = []
            for _, an in ans:
                g = next((g for g in an.get("grupos") or [] if str(g["code"]) == str(x.get("code"))), None)
                cells.append(f"<td>{num(g['media'], casas)} {e(g.get('letras', ''))}</td>" if g else "<td>–</td>")
            rows.append(f"<tr><td>{e(trt_txt(x, curtos))}</td>{''.join(cells)}</tr>")
        rows.append('<tr class="rodape sep"><td>CV (%)</td>' + "".join(f"<td>{num(an.get('CV'), 1)}</td>" for _, an in ans) + "</tr>")
        rows.append('<tr class="rodape"><td>Médias</td>' + "".join(f"<td>{num(an.get('media_geral'), casas)}</td>" for _, an in ans) + "</tr>")
        series = [{"trt": x, "medias": [next((g["media"] for g in an.get("grupos") or [] if str(g["code"]) == str(x.get("code"))), None)
                                        for _, an in ans]} for x in trts]
        un_txt = f" ({e(un)})" if un else ""
        tb = (f'<div class="blk"><p class="cap"><b>Tabela {tab_n}.</b> {e(nome)}{un_txt} em função dos tratamentos avaliados, por época.</p>'
              f'<table><thead><tr><th>Tratamentos</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
              f'<p class="nota">{nota_sk}</p></div>')
        fg = (f'<div class="blk"><p class="cap"><b>Figura {fig_n}.</b> Evolução de {e(nome_min(k))}{un_txt} ao longo das avaliações.</p>'
              f'{svg_linhas(series, [s["col"] for s, _ in ans], k, trts, [s.get("gd") for s, _ in ans], gd_tb)}</div>')
        tab_n += 1
        fig_n += 1
        if slides:
            page(f"<h2>{e(nome)}</h2>{tb}")
            page(f"<h2>{e(nome)}</h2>{fg}")
        else:
            blocos_res += [(tb, alt_tab), (fg, 92)]
    if unica:
        # tabela no formato m | IR (%) — uma coluna por variável (componentes de produção e qualidade)
        for i in range(0, len(unica), 3):
            grupo = unica[i:i + 3]
            mesma = len({analises[k][0][0]["id"] for k in grupo}) == 1
            s0 = analises[grupo[0]][0][0]
            quando = f' ({e(s0["col"])}{(" – " + e(s0["sub"])) if s0.get("sub") else ""})' if mesma else ""
            head1 = "".join(f'<th colspan="2">{e(var_info(k)[0])}{(" (" + e(var_info(k)[1]) + ")") if var_info(k)[1] else ""}'
                            + ("" if mesma else f'<br><small>{e(analises[k][0][0]["col"])}</small>') + "</th>" for k in grupo)
            head2 = "".join("<th>m</th><th>IR (%)</th>" for _ in grupo)
            rows = []
            for x in trts:
                cells = []
                for k in grupo:
                    an = analises[k][0][1]
                    g = next((g for g in an.get("grupos") or [] if str(g["code"]) == str(x.get("code"))), None)
                    if not g:
                        cells.append("<td>–</td><td>–</td>")
                        continue
                    ir = "-" if g.get("ctrl") or g.get("ganho_pct") is None else num(g["ganho_pct"], 1)
                    cells.append(f"<td>{num(g['media'], var_info(k)[2])} {e(g.get('letras', ''))}</td><td>{ir}</td>")
                rows.append(f"<tr><td>{e(trt_txt(x, curtos))}</td>{''.join(cells)}</tr>")
            rows.append('<tr class="rodape sep"><td>CV (%)</td>' + "".join(f"<td>{num(analises[k][0][1].get('CV'), 1)}</td><td>-</td>" for k in grupo) + "</tr>")
            rows.append('<tr class="rodape"><td>Médias</td>' + "".join(f"<td>{num(analises[k][0][1].get('media_geral'), var_info(k)[2])}</td><td>-</td>" for k in grupo) + "</tr>")
            nomes = ", ".join(nome_min(k) for k in grupo)
            tb = (f'<div class="blk"><p class="cap"><b>Tabela {tab_n}.</b> {e(nomes[:1].upper() + nomes[1:])} em função dos tratamentos avaliados{quando}.</p>'
                  f'<table><thead><tr><th rowspan="2">Tratamentos</th>{head1}</tr><tr>{head2}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
                  f'<p class="nota">{nota_sk} IR (%): incremento de rendimento em relação à testemunha'
                  f'{(" (" + e(trt_label(ctrl)) + ")") if ctrl else ""}.</p></div>')
            tab_n += 1
            if slides:
                page(f"<h2>Resultados</h2>{tb}")
            else:
                blocos_res.append((tb, alt_tab + 6))
        for k in unica:
            nome, un, _, _ = var_info(k)
            fg = (f'<div class="blk"><p class="cap"><b>Figura {fig_n}.</b> {e(nome)}{(" (" + e(un) + ")") if un else ""} por tratamento'
                  f' ({e(analises[k][0][0]["col"])}). {e(tnome)} {pct}.</p>{svg_barras(analises[k][0][1], k, trts)}</div>')
            fig_n += 1
            if slides:
                page(f"<h2>{e(nome)}</h2>{fg}")
            else:
                blocos_res.append((fg, 92))
    # correlação drone × campo: calculada aqui para, quando nada for significativo, entrar como um parágrafo curto no fim dos resultados
    sp = correl == "spearman"
    rs = "ρ" if sp else "r"
    met_nome = "Spearman" if sp else "Pearson"
    met_teste = "teste t para o coeficiente de Spearman" if sp else "teste t para o coeficiente de Pearson"
    cs = correlacoes(t, srcs, ks, "spearman" if sp else "pearson")
    cs.sort(key=lambda c: -abs(c["r"]))
    cs_sig = [c for c in cs if c["P"] < 0.05]

    def tab_cor(lista: list[dict], n_tab_: int, cap_extra: str = "") -> str:
        linhas = "".join(f"<tr><td>{e(var_info(c['x'])[0])}</td><td>{e(c['voo']['col'])}</td><td>{e(var_info(c['y'])[0])}</td>"
                         f"<td>{e(c['aval']['col'])}</td><td>{c['n']}</td><td>{num(c['r'], 3)} {estrela(c['P'])}</td><td>{num(c['r'] ** 2, 3)}</td></tr>"
                         for c in lista)
        return (f'<p class="cap"><b>Tabela {n_tab_}.</b> Coeficientes de correlação de {met_nome} ({rs}) entre drone e campo{cap_extra}.</p>'
                f'<table><colgroup><col style="width:22%"><col style="width:11%"><col style="width:27%"><col style="width:14%"><col style="width:6%"><col style="width:12%"><col style="width:8%"></colgroup><thead><tr><th>Índice (drone)</th><th>Voo</th><th>Variável (campo)</th><th>Avaliação</th><th>n</th><th>{rs}</th><th>{rs}²</th></tr></thead>'
                f'<tbody>{linhas}</tbody></table><p class="nota">*** significativo a 0,1%; ** significativo a 1%; * significativo a 5%; ns: não significativo '
                f'({met_teste}). n: número de parcelas.</p>')

    def resumo_cor_ns(n_tab_: int) -> str:
        c0 = cs[0]
        return (f'<div class="blk"><h2 style="margin-top:14px">Correlação entre drone e campo</h2><p contenteditable>'
                + (f'Foi calculada 1 correlação de {met_nome}' if len(cs) == 1 else f'Foram calculadas {len(cs)} correlações de {met_nome}')
                + ', parcela a parcela, entre os índices do drone e as variáveis medidas no campo. '
                + ('Ela não foi significativa a 5% ' if len(cs) == 1 else 'Nenhuma foi significativa a 5% ')
                + ('(' if len(cs) == 1 else '(a maior foi ') + f'{rs} = {num(c0["r"], 3)}, entre {e(nome_min(c0["x"]))} e {e(nome_min(c0["y"]))} aos {e(c0["aval"]["col"])}). '
                'Por isso, não foram ajustados modelos de regressão nem apresentada a matriz de correlação. Variáveis com a maioria das '
                'parcelas iguais (por exemplo, falhas zeradas) ficaram de fora do cálculo.</p>'
                + tab_cor(cs[:5], n_tab_, ", as cinco maiores" if len(cs) > 5 else "") + "</div>")
    cor_nos_resultados = bool(cs) and not cs_sig and so != "correlacoes" and not slides
    if cor_nos_resultados:
        blocos_res.append((resumo_cor_ns(tab_n), 30 + 5.6 * 6 + 30))
        tab_n += 1
    if blocos_res:
        # preenche cada página do laudo até a altura útil (estimada em mm)
        pg: list[str] = []
        first, usado = True, 8.0
        for b, alt in blocos_res:
            if pg and usado + alt > 244:
                page(("<h2>Resultados e discussão</h2>" if first else "") + "".join(pg))
                pg, first, usado = [], False, 0.0
            pg.append(b)
            usado += alt
        if pg:
            page(("<h2>Resultados e discussão</h2>" if first else "") + "".join(pg))
    if not ks:
        page("<h2>Resultados</h2><p>Ainda não há voos processados nem avaliações de campo neste ensaio.</p>")

    # correlação drone × campo
    i_cor = len(pages)
    from . import modelos as md
    if cs and not cs_sig and not cor_nos_resultados:
        page(resumo_cor_ns(tab_n))
        tab_n += 1
    elif cs_sig:
        expl = ("Correlação de Spearman (ρ, por postos) entre os índices medidos pelo drone e as variáveis medidas no campo, parcela a parcela. "
                "Ela mede se as duas variáveis sobem ou descem juntas, mesmo quando a relação não é uma reta.") if sp else \
               ("Correlação de Pearson (r) entre os índices medidos pelo drone e as variáveis medidas no campo, parcela a parcela. "
                "Valores próximos de 1 ou −1 indicam que o índice acompanha a variável de campo.")
        page(f'<h2>Correlação entre drone e campo</h2><p contenteditable>{expl}</p>' + tab_cor(cs_sig[:12] if len(cs_sig) >= 3 else cs[:12], tab_n, ", do maior para o menor"))
        tab_n += 1
        # dispersões: para cada variável de campo, o índice do drone com maior |r|
        melhores, vistos = [], set()
        for c in cs_sig:
            if c["y"] not in vistos:
                vistos.add(c["y"])
                melhores.append(c)
        figs, ajustes = [], []
        crit = ("Modelo escolhido pelo menor critério de informação de Akaike (AIC) entre linear, quadrático, exponencial, logarítmico e potência, "
                "considerando só os modelos com coeficientes significativos a 5%; com diferença de AIC menor que 2, ficou o mais simples, com preferência pelo linear")
        for c in melhores[:6]:
            svg, fit, fits = svg_dispersao(c, trts, modelo)
            ajustes.append((c, fit, fits))
            desc = (f"Modelo {e(fit['nome'].lower())}" + (" (menor AIC)" if modelo == "auto" else "")) if fit else "Sem ajuste"
            figs.append(f'<div class="blk"><p class="cap"><b>Figura {fig_n}.</b> Relação entre {e(nome_min(c["x"]))} (drone, {e(c["voo"]["col"])}) '
                        f'e {e(nome_min(c["y"]))} (campo, {e(c["aval"]["col"])}), por parcela. {desc}; faixa de confiança de 95% para a média.</p>{svg}</div>')
            fig_n += 1
        intro = (f'<p class="nota" contenteditable>Para cada variável de campo, foi usado o índice do drone com maior |{rs}|. '
                 + (f'{crit}. ' if modelo == "auto" else "")
                 + 'Os modelos foram ajustados por mínimos quadrados; a faixa sombreada é o intervalo de confiança de 95% da média estimada; '
                 'as cores dos pontos indicam os tratamentos. A comparação completa dos modelos está na tabela seguinte.</p>')
        for i in range(0, len(figs), 1 if slides else 2):
            page(("<h2>Correlação entre drone e campo</h2>" + intro if i == 0 else "") + "".join(figs[i:i + (1 if slides else 2)]))
        # comparação dos modelos ajustados
        linhas_m = []
        for c, fit, fits in ajustes:
            par = f"{e(c['x'])} × {e(c['y'])}"
            for j, f in enumerate(fits):
                b0 = ' class="esc"' if fit and f["modelo"] == fit["modelo"] else ""
                linhas_m.append(f"<tr{b0}><td>{par if j == 0 else ''}</td><td>{e(f['nome'])}</td><td>{e(md.equacao(f))}</td><td>{num(f['R2'], 3)}</td>"
                                f"<td>{num(f['R2a'], 3)}</td><td>{num(f['AIC'], 1)}</td><td>{_p_txt(f['P']).replace('P ', '').replace('= ', '')}</td>"
                                f"<td>{'sim' if f['sig'] else 'não'}</td></tr>")
        if linhas_m:
            cap_m = (f'<p class="cap"><b>Tabela {tab_n}.</b> Modelos de regressão ajustados para cada relação drone × campo. '
                     f'Em destaque, o modelo usado na figura.</p>')
            head_m = ('<table class="modelos"><colgroup><col style="width:15%"><col style="width:13%"><col style="width:30%"><col style="width:8%">'
                      '<col style="width:8%"><col style="width:9%"><col style="width:9%"><col style="width:8%"></colgroup><thead><tr><th>Relação</th>'
                      '<th>Modelo</th><th>Equação</th><th>R²</th><th>R²aj</th><th>AIC</th><th>P (F)</th><th>Coef. sig.</th></tr></thead><tbody>')
            nota_m = ('<p class="nota">R²aj: coeficiente de determinação ajustado pelo número de parâmetros; AIC: critério de informação de Akaike '
                      '(menor é melhor); P (F): significância do modelo pelo teste F; Coef. sig.: todos os coeficientes, exceto o intercepto, '
                      'significativos a 5% pelo teste t.</p>')
            tab_n += 1
            per = 2 if slides else 4  # relações por página (até 5 modelos cada)
            for i in range(0, len(ajustes), per):
                ini = sum(len(fs) for _, _, fs in ajustes[:i])
                fim = sum(len(fs) for _, _, fs in ajustes[:i + per])
                page(("<h2>Ajuste dos modelos de regressão</h2>" + cap_m if i == 0 else "") + head_m + "".join(linhas_m[ini:fim])
                     + "</tbody></table>" + (nota_m if fim >= len(linhas_m) else ""))
    nm, Mx, origem = matriz_dados(t, srcs, ks, "spearman" if sp else "pearson")
    if cs_sig and len(nm) >= 3 and "variáveis de campo" in origem and any(v for row in Mx for v in row):
        nn = max((v[2] for row in Mx for v in row if v), default=0)
        leg = "; ".join(f"{k}: {var_info(k)[0]}" for k in nm if k in INDICES or k in campo_mod.VARS)
        page(f'<h2>Matriz de correlação</h2><p class="cap"><b>Figura {fig_n}.</b> Coeficientes de correlação {"por postos de Spearman (ρ)" if sp else "linear de Pearson (r)"} entre as '
             f'variáveis avaliadas, por parcela (n = {nn}); {e(origem)}.</p>{svg_matriz(nm, Mx, rs, met_nome)}'
             f'<p class="nota">*** significativo a 0,1%; ** a 1%; * a 5% de probabilidade pelo teste t; valores sem asterisco não são significativos. '
             f'Azul: correlação positiva; vermelho: negativa; quanto mais forte a cor, maior |{rs}|. {e(leg)}.</p>')
        fig_n += 1

    f_cor = len(pages)
    if so == "correlacoes":  # só as correlações (aba do link do cliente)
        pages = pages[i_cor:f_cor] or []
        if not pages:
            page("<h2>Correlação entre drone e campo</h2><p>Ainda não há avaliações de campo suficientes neste ensaio para calcular as correlações.</p>")

    # análises avançadas: previsão de TCH, ranking, todos os índices juntos e severidade estimada pelo drone
    if so in ("", "analises"):
        from . import avancadas
        i_av = len(pages)
        try:
            calc = avancadas.calcular(t, alpha, teste)
        except Exception:  # noqa: BLE001 — opcional: sem elas o relatório sai igual
            calc = {}
        for corpo in avancadas.paginas(t, calc, *((1, 1) if so == "analises" else (tab_n, fig_n)), alpha=alpha):
            page(corpo)
        if so == "analises":
            pages = pages[i_av:]
            if not pages:
                page("<h2>Análises avançadas</h2><p>Ainda não há dados suficientes neste ensaio para as análises avançadas.</p>")

    # conclusões: o que cada variável mostrou na última época e uma frase geral (editáveis na página antes de imprimir)
    itens, com_dif, sem_dif, ult_data = [], [], [], ""
    for k in ks:
        ans = analises.get(k)
        if not ans:
            continue
        s, an = ans[-1]
        gs = [g for g in an.get("grupos") or [] if g.get("media") is not None]
        if len(gs) < 2:
            continue
        ult_data = max(ult_data, s.get("data") or "")
        nome, un, casas, _ = var_info(k)
        u = (" " + un if un and un != "%" else un or "")
        menor = k in MENOR_MELHOR
        best = min(gs, key=lambda g: g["media"]) if menor else max(gs, key=lambda g: g["media"])
        sig = an.get("P") is not None and an["P"] < alpha
        bt = next((x for x in trts if str(x.get("code")) == str(best["code"])), {"code": best["code"]})
        if sig:
            com_dif.append(nome_min(k))
            txt = (f"Para {nome_min(k)} ({s['col']}), houve diferença entre os tratamentos "
                   f"({'P < 0,0001' if an['P'] < 0.0001 else 'P = ' + num(an['P'], 4)}): {trt_txt(bt, curtos)} teve "
                   f"{'a menor' if menor else 'a maior'} média ({num(best['media'], casas)}{u})")
            if ctrl and not best.get("ctrl") and best.get("ganho") is not None:
                txt += f", {num(abs(best.get('ganho_pct') or 0), 1)}% {'acima' if best['ganho'] >= 0 else 'abaixo'} da testemunha"
            iguais = [g for g in gs if g is not best and (set(str(g.get("letras") or "")) & set(str(best.get("letras") or "")))]
            if iguais:
                txt += (", sem diferir de " + ", ".join(trt_label(next((x for x in trts if str(x.get("code")) == str(g["code"])), {"code": g["code"]}))
                                                       for g in iguais))
            txt += "."
        else:
            sem_dif.append(nome_min(k))
            lo, hi = min(g["media"] for g in gs), max(g["media"] for g in gs)
            txt = (f"Para {nome_min(k)} ({s['col']}), não houve diferença significativa entre os tratamentos "
                   f"(médias de {num(lo, casas)} a {num(hi, casas)}{u}" + (f"; CV = {num(an.get('CV'), 1)}%" if an.get("CV") is not None else "") + ").")
        itens.append(f"<li contenteditable>{e(txt)}</li>")
    quando_txt = f" e até a última avaliação ({dbr(ult_data)})" if ult_data else ""
    if itens and not com_dif:
        geral = (f"Nas condições deste ensaio{quando_txt}, os tratamentos não diferiram entre si nem da testemunha em nenhuma das "
                 "variáveis avaliadas pelo drone e no campo.")
    elif itens:
        def lista(xs):
            return ", ".join(xs[:-1]) + (" e " if len(xs) > 1 else "") + xs[-1]
        geral = (f"Nas condições deste ensaio{quando_txt}, houve diferença entre os tratamentos em {lista(com_dif)}"
                 + (f"; em {lista(sem_dif)}, os tratamentos não diferiram" if sem_dif else "") + ".")
    else:
        geral = ""
    tem_colheita = any(tem_var(x, "TCH") for x in srcs)
    consid = ("A produtividade (TCH) e a qualidade (ATR) da colheita ainda não foram avaliadas neste ensaio; elas são necessárias "
              "para concluir sobre o efeito dos produtos na produção.") if not tem_colheita else ""
    if so in ("correlacoes", "analises"):
        pass
    elif itens and publico:
        page(f'<h2>Resumo dos resultados</h2><p>{e(geral)}</p><ul class="concl">{"".join(itens)}</ul>'
             + (f"<p>{e(consid)}</p>" if consid else "")
             + f'<p class="nota" style="margin-top:14px">Tratamentos: {e(legenda_trt)}.</p>')
    elif itens:
        page('<h2>Conclusões</h2><p class="nota so-tela">Texto montado a partir das análises: clique para editar antes de imprimir.</p>'
             f'<p contenteditable>{e(geral)}</p><ul class="concl">{"".join(itens)}</ul>'
             + (f"<p contenteditable>{e(consid)}</p>" if consid else "")
             + f'<p class="nota" style="margin-top:14px">Tratamentos: {e(legenda_trt)}.</p>')

    gl = glossario.pagina("".join(pages))
    if gl:
        page(gl)

    cls = "slides" if slides else ""
    page_css = "@page{size:A4 landscape;margin:0}" if slides else ""
    if publico:
        from zoneinfo import ZoneInfo
        agora = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")
        barra = (f'<div class="barra"><b>{e(t.nome)}</b><span>Resultados atualizados automaticamente · consultado em {agora}</span>'
                 + ('<a class="bt" href="relatorio.pdf" download>Baixar laudo em PDF</a>' if not so else
                    '<button onclick="window.print()">Salvar em PDF</button>') + '</div>')
    else:
        barra = ('<div class="barra"><button onclick="window.print()">Imprimir / salvar em PDF</button>'
                 '<span>Clique em qualquer texto para editar. No PDF, escolha "Salvar como PDF" e desmarque cabeçalhos e rodapés do navegador.</span></div>')
    out = (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           + ('<meta name="robots" content="noindex,nofollow">' if publico else "")
           + f'<title>Relatório · {e(t.nome)}</title><style>{CSS}{page_css}</style></head><body class="{cls}">{barra}'
           + "".join(pages) + "</body></html>")
    return out.replace(" contenteditable", "") if publico else out


class PDFIndisponivel(RuntimeError):
    pass


def pdf(html_: str) -> bytes:
    """Laudo em PDF a partir do HTML (WeasyPrint). Usa a versão de impressão da página (sem a barra de cima)."""
    try:
        import weasyprint
    except Exception as ex:  # noqa: BLE001 — sem as bibliotecas do sistema (pango), o navegador ainda imprime
        raise PDFIndisponivel("Gerar PDF no servidor não está disponível nesta instalação. Abra o relatório e use Imprimir > Salvar como PDF.") from ex
    return weasyprint.HTML(string=html_, base_url=str(config.FRONTEND_DIR)).write_pdf()


def nome_pdf(t) -> str:
    import re
    import unicodedata
    n = unicodedata.normalize("NFKD", t.nome or "ensaio").encode("ascii", "ignore").decode()
    n = re.sub(r"[^A-Za-z0-9 ._-]+", "", n).strip()[:60] or "ensaio"
    return f"Laudo - {n}.pdf"
