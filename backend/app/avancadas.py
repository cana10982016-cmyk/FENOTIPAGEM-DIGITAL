"""Análises avançadas para o link do cliente e para o laudo, montadas sozinhas a partir do que o ensaio tem.

- Previsão de TCH pelo drone (linear × Random Forest, validação por bloco)          → previsao.py
- Ranking de tratamentos: índice de seleção e herdabilidade                         → selecao.py
- Todos os índices juntos: D² de Mahalanobis e teste de Hotelling                   → multivariada.py
- Severidade de doença estimada pelo drone (calibração com a nota de campo)         → calibracao.py

Cada análise só aparece quando há dados para ela e quando o cálculo deu certo. As escolhas são as mesmas que a tela
Resultados faz por padrão: o último voo processado, a avaliação de campo com TCH e, para a doença, o voo mais
próximo da data da avaliação.
"""
from __future__ import annotations

import math
from datetime import date

from . import calibracao, multivariada, previsao, selecao
from . import campo as campo_mod
from .geometry import plots_of
from .indices import INDICES

PREF_DRONE = ["CC", "ALT", "VOL", "ExGveg", "NDVI", "NDRE", "GNDVI", "FALHA"]
PREF_CAMPO = ["TCH", "ATR", "TAH"]
NOMES = {
    "falhas": "Falhas de plantio e estande",
    "previsao": "Previsão de produtividade (TCH) pelo drone",
    "selecao": "Ranking dos tratamentos (índice de seleção)",
    "multivariada": "Todos os índices juntos (Mahalanobis)",
    "biplot": "Biplot tratamento × variável",
    "calibracao": "Severidade de doença estimada pelo drone",
}


def _d(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def _tem(src: dict, k: str) -> bool:
    return any(isinstance(v.get(k), (int, float)) and math.isfinite(v[k]) for v in src["vals"].values())


def calcular(t, alpha: float = 0.05, teste: str = "scottknott") -> dict:
    """{chave: {"res": resultado, "fontes": texto, ...}} só das análises que deram certo."""
    from .relatorio import fontes
    trts = t.tratamentos or []
    plots = plots_of(t.croqui or {}, trts)
    if not trts or not any(p.trt for p in plots):
        return {}
    srcs = fontes(t, t.ficha or {})
    voos = [s for s in srcs if s["tipo"] == "drone"]
    campos = [s for s in srcs if s["tipo"] == "campo"]
    if not voos:
        return {}
    out: dict = {}
    ult = voos[-1]
    # falhas: voo mais antigo com falhas medidas (antes de o dossel fechar, as linhas aparecem melhor)
    vf = next((s for s in voos if _tem(s, "FALHA")), None)
    if vf:
        try:
            from .stats import analyze
            an = {k: analyze(plots, vf["vals"], trts, k, alpha, teste) for k in ("FALHA", "FALHA_MHA", "FALHA_N", "ESTANDE")
                  if _tem(vf, k)}
            if an.get("FALHA", {}).get("grupos"):
                out["falhas"] = {"teste": teste, "alpha": alpha, "res": an, "fontes": f"{vf['rotulo']}, {vf['col']}", "gsd": getattr(vf.get("voo"), "gsd_m", None),
                                 "vals": vf["vals"], "falha_min": float(((t.ajustes or {}).get("falha_min_m")) or 0.5)}
        except Exception:  # noqa: BLE001
            pass
    dv = [k for k in PREF_DRONE if _tem(ult, k)] or [k for k in INDICES if _tem(ult, k)][:6]
    av_tch = next((a for a in reversed(campos) if _tem(a, "TCH")), None)

    def ok(r: dict) -> bool:
        return bool(r) and not r.get("erro")

    # todos os índices juntos (último voo)
    if len(dv) >= 2:
        try:
            r = multivariada.analisar(plots, ult["vals"], trts, dv, alpha)
            if ok(r) and r.get("pares"):
                out["multivariada"] = {"res": r, "fontes": f"{ult['rotulo']} ({ult['col']})"}
        except Exception:  # noqa: BLE001 — análise opcional: se falhar, só não aparece
            pass

    # biplot: mesmas medidas do ranking (drone do último voo + produção de campo)
    try:
        from . import biplot
        vb = list(dv) + ([k for k in PREF_CAMPO if _tem(av_tch, k)] if av_tch else [])
        vb_vals = {pid: dict(v) for pid, v in ult["vals"].items()}
        if av_tch:
            for pid, v in av_tch["vals"].items():
                vb_vals.setdefault(pid, {}).update(v)
        if len(vb) >= 2:
            r = biplot.analisar(plots, vb_vals, trts, vb)
            if ok(r) and r.get("trts"):
                out["biplot"] = {"res": r, "fontes": ult["rotulo"] + (f" + {av_tch['rotulo']}" if av_tch else "")}
    except Exception:  # noqa: BLE001
        pass

    # previsão de TCH: modelo ajustado no último voo com o TCH colhido
    if av_tch and dv:
        try:
            tex = [k for k in previsao.TEXTURA if _tem(ult, k)]
            r = previsao.prever(plots, ult["vals"], av_tch["vals"], dv + tex, "TCH", ult["vals"], trts, alpha)
            if ok(r) and r.get("modelos"):
                out["previsao"] = {"res": r, "fontes": f"{ult['rotulo']} ({ult['col']}) × {av_tch['rotulo']}"}
        except Exception:  # noqa: BLE001
            pass

    # ranking: medidas do drone + produção de campo (quando houver), mirando o TCH
    vals = {pid: dict(v) for pid, v in ult["vals"].items()}
    vs = list(dv)
    if av_tch:
        for pid, v in av_tch["vals"].items():
            vals.setdefault(pid, {}).update(v)
        vs += [k for k in PREF_CAMPO if _tem(av_tch, k)]
    if vs:
        try:
            n_sel = max(1, min(3, len(trts) // 3))
            r = selecao.analisar(plots, vals, trts, vs, None, "smith", n_sel, "TCH" if "TCH" in vs else None)
            if ok(r) and r.get("ranking"):
                fx = ult["rotulo"] + (f" + {av_tch['rotulo']}" if av_tch else "")
                out["selecao"] = {"res": r, "fontes": fx}
        except Exception:  # noqa: BLE001
            pass

    # severidade: avaliação de doença mais recente × voo mais próximo dela
    av_d = next((a for a in reversed(campos) if any(_tem(a, k) for k in campo_mod.DOENCA)), None)
    if av_d:
        alvo = next(k for k in campo_mod.DOENCA if _tem(av_d, k))
        da = _d(av_d["data"])
        voo = min(voos, key=lambda s: abs((_d(s["data"]) - da).days) if da and _d(s["data"]) else 10 ** 6) if da else ult
        cand = [k for k in INDICES if _tem(voo, k)]
        try:
            r = calibracao.calibrar(voo["vals"], av_d["vals"], alvo, cand, [p for p in plots if p.trt])
            if r.get("modelo"):
                out["calibracao"] = {"res": r, "fontes": f"{voo['rotulo']} ({voo['col']}) × {av_d['rotulo']}"}
        except Exception:  # noqa: BLE001
            pass
    return out


def disponiveis(t) -> list[dict]:
    """Lista curta para o painel do link: [{k, nome}] das análises que existem neste ensaio."""
    try:
        r = calcular(t)
    except Exception:  # noqa: BLE001
        return []
    return [{"k": k, "nome": NOMES[k]} for k in ("falhas", "previsao", "selecao", "multivariada", "biplot", "calibracao") if k in r]


# ---------------------------------------------------------------- HTML (estilo do laudo)

def _svg_obs_prev(pts: list[tuple[float, float, str]], trts: list, nx: str, ny: str, casas: int = 1) -> str:
    """Dispersão observado × estimado com a linha 1:1."""
    from .relatorio import CORES, e, num, trt_label
    if len(pts) < 2:
        return ""
    vs = [p[0] for p in pts] + [p[1] for p in pts]
    lo, hi = min(vs), max(vs)
    pad = (hi - lo) * 0.06 or 1
    lo, hi = lo - pad, hi + pad
    W, H, L, R, T, B = 640, 340, 62, 520, 16, 290
    X = lambda v: L + (v - lo) / (hi - lo) * (R - L)  # noqa: E731
    Y = lambda v: B - (v - lo) / (hi - lo) * (B - T)  # noqa: E731
    o = [f'<svg viewBox="0 0 {W} {H}" class="chart disp" role="img" aria-label="{e(nx)} × {e(ny)}">',
         f'<rect x="{L}" y="{T}" width="{R - L}" height="{B - T}" fill="none" stroke="#1c2430"/>',
         f'<line x1="{X(lo):.1f}" y1="{Y(lo):.1f}" x2="{X(hi):.1f}" y2="{Y(hi):.1f}" stroke="#5b6675" stroke-dasharray="5 4"/>',
         f'<text x="{X(hi) - 4:.1f}" y="{Y(hi) + 14:.1f}" class="ax" text-anchor="end">1:1</text>']
    for i in range(6):
        v = lo + (hi - lo) * i / 5
        o.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="{B}" y2="{B + 4}" stroke="#1c2430"/>'
                 f'<text x="{X(v):.1f}" y="{B + 16}" class="ax" text-anchor="middle">{num(v, casas)}</text>'
                 f'<line x1="{L - 4}" x2="{L}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#1c2430"/>'
                 f'<text x="{L - 7}" y="{Y(v) + 4:.1f}" class="ax" text-anchor="end">{num(v, casas)}</text>')
    idx = {str(t.get("code")): i for i, t in enumerate(trts)}
    for a, b, k in pts:
        o.append(f'<circle cx="{X(a):.1f}" cy="{Y(b):.1f}" r="4.2" fill="{CORES[idx.get(str(k), 0) % len(CORES)]}" stroke="#fff"/>')
    o.append(f'<text x="{(L + R) / 2:.0f}" y="{H - 6}" class="axt" text-anchor="middle">{e(nx)}</text>'
             f'<text x="14" y="{(T + B) / 2:.0f}" class="axt" text-anchor="middle" transform="rotate(-90 14 {(T + B) / 2:.0f})">{e(ny)}</text>')
    tem = {str(p[2]) for p in pts}
    j = 0
    for t in trts:
        if str(t.get("code")) not in tem:
            continue
        c = CORES[idx[str(t.get("code"))] % len(CORES)]
        o.append(f'<circle cx="{R + 20}" cy="{T + 8 + j * 15}" r="4" fill="{c}"/><text x="{R + 28}" y="{T + 12 + j * 15}" class="ax">{e(trt_label(t))}</text>')
        j += 1
    return "".join(o) + "</svg>"


def _trt(by: dict, code) -> str:
    from .relatorio import e, nomes_curtos, trt_txt
    t = by.get(str(code)) or {"code": code}
    txt = trt_txt(t, nomes_curtos(list(by.values())))
    return e(txt) + (" <small>(testemunha)</small>" if t.get("ctrl") and "Testemunha" not in txt else "")


def _p(P) -> str:
    from .relatorio import num
    if P is None:
        return "–"
    return "< 0,001" if P < 0.001 else num(P, 3)


def _nada_separa(calc: dict, alpha: float) -> tuple[bool, str]:
    """Se nenhuma medida do ranking separou os tratamentos (P do F ≥ alpha em todas): nesse caso a ordem do ranking, o
    biplot e as distâncias são obra do acaso e não entram no laudo. Devolve (sem_diferenca, texto explicando)."""
    from .relatorio import nome_min, num
    sel = (calc.get("selecao") or {}).get("res") or {}
    prm = [p for p in sel.get("parametros") or [] if p.get("P") is not None]
    mv = ((calc.get("multivariada") or {}).get("res") or {}).get("geral") or {}
    if not prm and not mv:
        return False, ""
    sig_uni = any(p["P"] < alpha for p in prm)
    sig_mv = bool(mv.get("significativo"))
    if sig_uni or sig_mv:
        return False, ""
    nomes = ", ".join(nome_min(p["var"]) for p in prm)
    h2 = [p.get("H2") for p in prm if p.get("H2") is not None]
    txt = (f"Nenhuma das medidas ({nomes}) diferiu entre os tratamentos (P &gt; {num(alpha * 100, 0)}% no teste F"
           + (f"; herdabilidade de {num(min(h2), 2)} a {num(max(h2), 2)}" if h2 else "")
           + (f"; análise conjunta: Wilks = {num(mv.get('wilks'), 3)}, P = {num(mv.get('P'), 3)}" if mv.get("P") is not None else "")
           + "). Com essa variação, qualquer ordem entre os tratamentos seria obra do acaso, por isso o ranking pelo índice de "
           "seleção, as distâncias entre tratamentos e o biplot não foram apresentados.")
    return True, txt


def paginas(t, calc: dict, n_tab: int = 1, n_fig: int = 1, alpha: float = 0.05) -> list[str]:
    """Corpo de cada página (sem cabeçalho/rodapé) das análises calculadas."""
    from .relatorio import e, num, var_info
    trts = t.tratamentos or []
    by = {str(x.get("code")): x for x in trts}
    out: list[str] = []

    def unid(k):
        n, u, c, _ = var_info(k)
        return n, u, c

    if "falhas" in calc:
        out.append(_pag_falhas(t, calc["falhas"], by, n_tab))
        n_tab += 1
    nada, txt_nada = _nada_separa(calc, alpha)
    if nada:
        calc = {k: v for k, v in calc.items() if k not in ("selecao", "multivariada", "biplot")}
        if out:
            out[-1] += f"<h2 style=\"margin-top:16px\">Comparação conjunta dos tratamentos</h2><p>{txt_nada}</p>"
        else:
            out.append(f"<h2>Comparação conjunta dos tratamentos</h2><p>{txt_nada}</p>")

    if "previsao" in calc:
        r, fx = calc["previsao"]["res"], calc["previsao"]["fontes"]
        esc = next((m for m in r["modelos"] if m["modelo"] == r.get("escolhido")), r["modelos"][0])
        val = "cada bloco previsto por um modelo ajustado só com os outros blocos" if r.get("validacao") == "bloco" else "validação cruzada em grupos de parcelas"
        txt = (f"Com as medidas do drone ({e(', '.join(var_info(k)[0] for k in esc['vars']))}), foi ajustado um modelo para estimar o TCH de "
               f"cada parcela ({e(fx)}). O acerto foi medido em parcelas que o modelo não viu ({val}). O modelo escolhido foi "
               f"<b>{e(esc['nome'])}</b>, com R² de validação de {num(esc.get('R2'), 2)} e erro médio de {num(esc.get('RMSE'), 1)} t/ha "
               f"({num(esc.get('RMSE_pct'), 1)}% da média).")
        linhas = "".join(f"<tr{' class=\"esc\"' if m['modelo'] == r.get('escolhido') else ''}><td>{e(m['nome'])}</td><td>{num(m.get('R2'), 3)}</td>"
                         f"<td>{num(m.get('RMSE'), 1)}</td><td>{num(m.get('RMSE_pct'), 1)}</td><td>{num(m.get('vies'), 1)}</td></tr>" for m in r["modelos"])
        pts = [(p["obs"], p["prev"], p["trt"]) for p in r.get("pontos") or []]
        corpo = (f"<h2>Previsão de produtividade pelo drone</h2><p>{txt}</p>"
                 f'<p class="cap"><b>Tabela {n_tab}.</b> Desempenho dos modelos na validação (n = {r.get("n")} parcelas). Em destaque, o modelo escolhido.</p>'
                 f'<table class="modelos"><thead><tr><th>Modelo</th><th>R²</th><th>Erro (t/ha)</th><th>Erro (%)</th><th>Viés (t/ha)</th></tr></thead><tbody>{linhas}</tbody></table>'
                 f'<p class="nota">Erro: raiz do erro quadrático médio (RMSE) nas parcelas deixadas de fora; viés: média de (previsto − observado). '
                 f'Referências: {e("; ".join(r.get("referencias") or []))}.</p>')
        n_tab += 1
        if pts:
            corpo += (f'<p class="cap"><b>Figura {n_fig}.</b> TCH observado na colheita × TCH previsto pelo drone em cada parcela (validação). '
                      f'Quanto mais perto da linha 1:1, melhor.</p>' + _svg_obs_prev(pts, trts, "TCH observado (t/ha)", "TCH previsto (t/ha)"))
            n_fig += 1
        out.append(corpo)
        an = r.get("analise") or {}
        gs = [g for g in an.get("grupos") or [] if g.get("media") is not None]
        if gs:
            gs = sorted(gs, key=lambda g: -g["media"])
            rows = "".join(f"<tr><td>{_trt(by, g['code'])}</td><td>{num(g['media'], 1)} {e(g.get('letras') or '')}</td>"
                           f"<td>{num(g.get('ganho_pct'), 1) if g.get('ganho_pct') is not None else '–'}</td></tr>" for g in gs)
            corpo = (f'<h3>TCH estimado por tratamento</h3><p class="cap"><b>Tabela {n_tab}.</b> TCH estimado pelo drone, média por tratamento. '
                     f'Médias seguidas da mesma letra não diferem pelo teste de Scott-Knott a {num(alpha * 100, 0)}%.</p>'
                     f'<table><thead><tr><th>Tratamento</th><th>TCH estimado (t/ha)</th><th>Ganho s/ testemunha (%)</th></tr></thead><tbody>{rows}</tbody></table>')
            n_tab += 1
            if r.get("avisos"):
                corpo += '<p class="nota">' + " ".join(e(a) for a in r["avisos"]) + "</p>"
            out.append(corpo)

    if "selecao" in calc:
        r, fx = calc["selecao"]["res"], calc["selecao"]["fontes"]
        vs = r["variaveis"]
        mostrar = vs[:6]
        cab = "".join(f"<th>{e(var_info(k)[0])}{(' <small>' + e(var_info(k)[1]) + '</small>') if var_info(k)[1] else ''}</th>" for k in mostrar)
        rows = "".join(f"<tr{' class=\"esc\"' if g['selecionado'] else ''}><td>{g['pos']}º</td><td>{_trt(by, g['code'])}</td>"
                       + "".join(f"<td>{num(g['medias'].get(k), var_info(k)[2])}</td>" for k in mostrar) + "</tr>" for g in r["ranking"])
        met = "Smith-Hazel" if r.get("metodo") == "smith" else "soma de postos de Mulamba-Mock"
        alvo = f", com o TCH como alvo principal" if r.get("alvo") == "TCH" else ""
        txt = (f"Os tratamentos foram ordenados por um índice de seleção ({met}) que junta as medidas do drone e de campo{alvo} ({e(fx)}). "
               f"Cada medida pesa conforme o quanto ela separa os tratamentos de verdade (herdabilidade). "
               + ("Em destaque, o melhor colocado." if r.get('n_sel') == 1 else f"Em destaque, os {r.get('n_sel')} melhores colocados."))
        corpo = (f"<h2>Ranking dos tratamentos</h2><p>{txt}</p>"
                 f'<p class="cap"><b>Tabela {n_tab}.</b> Ordem pelo índice de seleção e médias de cada tratamento.</p>'
                 f'<table class="modelos"><thead><tr><th style="width:8%">Pos.</th><th style="width:22%">Tratamento</th>{cab}</tr></thead><tbody>{rows}</tbody></table>')
        n_tab += 1
        prm = "".join(f"<tr><td>{e(var_info(p['var'])[0])}</td><td>{num(p.get('H2'), 2)}</td><td>{num(p.get('CVg'), 1)}</td><td>{num(p.get('CVe'), 1)}</td>"
                      f"<td>{num(p.get('razao'), 2)}</td><td>{_p(p.get('P'))}</td></tr>" for p in r["parametros"])
        corpo += (f'<p class="cap"><b>Tabela {n_tab}.</b> Herdabilidade (repetibilidade entre tratamentos) de cada medida.</p>'
                  f'<table><thead><tr><th>Medida</th><th>H²</th><th>CVg (%)</th><th>CVe (%)</th><th>CVg/CVe</th><th>P (F)</th></tr></thead><tbody>{prm}</tbody></table>'
                  f'<p class="nota">H²: fração da variação entre tratamentos que não é acaso (0 a 1; acima de 0,7 é alta). CVg: variação entre tratamentos; '
                  f'CVe: variação entre repetições; CVg/CVe acima de 1 indica boa chance de ganho com a seleção. '
                  f'Referência: {e(r.get("referencia") or "")}.</p>')
        n_tab += 1
        if r.get("avisos"):
            corpo += '<p class="nota">' + " ".join(e(a) for a in r["avisos"]) + "</p>"
        out.append(corpo)

    if "multivariada" in calc:
        r, fx = calc["multivariada"]["res"], calc["multivariada"]["fontes"]
        gr = r.get("geral") or {}
        nomes = ", ".join(var_info(k)[0] for k in r["variaveis"])
        sig = gr.get("significativo")
        txt = (f"Em vez de olhar um índice de cada vez, esta análise compara os tratamentos usando todas as medidas do drone juntas "
               f"({e(nomes)}; {e(fx)}). A distância D² de Mahalanobis mede o quanto dois tratamentos são diferentes no conjunto, "
               f"descontando o que as medidas têm em comum. No geral, {'houve' if sig else 'não houve'} diferença entre os tratamentos "
               f"(Wilks = {num(gr.get('wilks'), 3)}; P {_p(gr.get('P')) if (gr.get('P') or 1) < 0.001 else '= ' + _p(gr.get('P'))}).")
        codes = r.get("ordem") or r.get("codes") or []
        ci = {c: i for i, c in enumerate(r.get("codes") or [])}
        D, P = r.get("D2") or [], r.get("P") or []
        dmax = max((x for row in D for x in row), default=1) or 1
        head = "".join(f"<th>{_trt(by, c)}</th>" for c in codes)
        body = ""
        for a in codes:
            body += f"<tr><td>{_trt(by, a)}</td>"
            for b in codes:
                if a == b:
                    body += "<td>–</td>"
                    continue
                d, p = D[ci[a]][ci[b]], P[ci[a]][ci[b]]
                bg = f"rgba(29,138,58,{0.08 + 0.5 * d / dmax:.2f})"
                st = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else ""
                body += f'<td style="background:{bg}">{num(d, 1)}{st}</td>'
            body += "</tr>"
        corpo = (f"<h2>Todos os índices juntos</h2><p>{txt}</p>"
                 f'<p class="cap"><b>Tabela {n_tab}.</b> Distância D² de Mahalanobis entre tratamentos (quanto maior, mais diferentes). '
                 f'Tratamentos parecidos ficam lado a lado.</p><table class="modelos"><thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table>'
                 f'<p class="nota">*** P &lt; 0,001; ** P &lt; 0,01; * P &lt; 0,05 pelo teste T² de Hotelling; sem asterisco: não diferem. '
                 + (f"Ficaram de fora por serem redundantes: {e(', '.join(var_info(x['var'])[0] + ' (' + x['motivo'] + ')' for x in r['removidas']))}. " if r.get("removidas") else "")
                 + f'Referência: {e(r.get("referencia") or "")}.</p>')
        n_tab += 1
        out.append(corpo)

    if "biplot" in calc:
        from . import biplot
        from .relatorio import CORES
        r, fx = calc["biplot"]["res"], calc["biplot"]["fontes"]
        ex = r.get("explicada") or [0, 0]
        idx = {str(x.get("code")): i for i, x in enumerate(trts)}
        cores = [CORES[idx.get(t["code"], 0) % len(CORES)] for t in r["trts"]]
        g = biplot.svg(r, lambda k: k, lambda t: (by.get(t["code"]) or {}).get("sigla") or "T" + t["code"], cores)
        txt = (f"O biplot resume num só gráfico como os tratamentos se comportam em todas as medidas ({e(fx)}). Os dois eixos "
               f"juntos explicam {num(sum(ex[:2]), 1)}% da variação entre as médias dos tratamentos. Tratamento perto da ponta de uma seta "
               "tem média alta naquela medida; setas na mesma direção são medidas que andam juntas; setas opostas, medidas que se opõem.")
        out.append(f"<h2>Biplot tratamento × variável</h2><p>{txt}</p>"
                   f'<p class="cap"><b>Figura {n_fig}.</b> Biplot das médias dos tratamentos (variáveis padronizadas, componentes principais).</p>{g}'
                   f'<p class="nota">{e("; ".join(v["k"] + ": " + var_info(v["k"])[0] for v in r["vars"]))}. {e(r.get("aviso") or "")} '
                   f'Referência: {e(r.get("referencia") or "")}.</p>')
        n_fig += 1

    if "calibracao" in calc:
        r, fx = calc["calibracao"]["res"], calc["calibracao"]["fontes"]
        m = r["modelo"]
        nome, un, casas = unid(r["alvo"])
        b = m["coef"]
        eq = f"{nome} = {num(b[0], 3)}" + "".join(f" {'+' if c >= 0 else '−'} {num(abs(c), 3)}·{k}" for c, k in zip(b[1:], m["vars"]))
        txt = (f"A {e(nome.lower())} avaliada no campo foi comparada, parcela a parcela, com os índices do drone ({e(fx)}). "
               f"O melhor modelo usa {e(', '.join(var_info(k)[0] for k in m['vars']))} e acerta com R² de validação de {num(m.get('R2cv'), 2)} "
               f"e erro médio de {num(m.get('RMSEcv'), casas)}{('' if un == '%' else ' ') + e(un) if un else ''}. Com ele, a doença pode ser estimada em todas as parcelas "
               f"voadas, inclusive nas que não foram avaliadas no campo.")
        rk = "".join(f"<tr><td>{e(var_info(x['var'])[0])}</td><td>{num(x['r'], 2)}</td><td>{num(x.get('R2cv'), 2)}</td><td>{num(x['RMSEcv'], casas)}</td></tr>"
                     for x in r["ranking"][:6])
        pts = [(x["obs"], x["est"], x["trt"]) for x in r["estimativas"] if x.get("obs") is not None]
        corpo = (f"<h2>Severidade de doença estimada pelo drone</h2><p>{txt}</p><p><i>{e(eq)}</i></p>"
                 f'<p class="cap"><b>Tabela {n_tab}.</b> Índices do drone que mais acompanham a {e(nome.lower())}.</p>'
                 f'<table><thead><tr><th>Índice</th><th>r</th><th>R² validação</th><th>Erro{(" (" + e(un) + ")") if un else ""}</th></tr></thead><tbody>{rk}</tbody></table>')
        n_tab += 1
        if pts:
            corpo += (f'<p class="cap"><b>Figura {n_fig}.</b> {e(nome)} observada no campo × estimada pelo drone.</p>'
                      + _svg_obs_prev(pts, trts, f"Observada{(' (' + un + ')') if un else ''}", f"Estimada{(' (' + un + ')') if un else ''}", casas))
            n_fig += 1
        med: dict = {}
        for x in r["estimativas"]:
            if x.get("trt") is not None:
                med.setdefault(str(x["trt"]), []).append(x["est"])
        if med:
            rows = "".join(f"<tr><td>{_trt(by, c)}</td><td>{num(sum(v) / len(v), casas)}</td><td>{len(v)}</td></tr>"
                           for c, v in sorted(med.items(), key=lambda kv: sum(kv[1]) / len(kv[1])))
            corpo += (f'<p class="cap"><b>Tabela {n_tab}.</b> {e(nome)} estimada pelo drone, média por tratamento (da menor para a maior).</p>'
                      f'<table><thead><tr><th>Tratamento</th><th>{e(nome)}{(" (" + e(un) + ")") if un else ""}</th><th>Parcelas</th></tr></thead><tbody>{rows}</tbody></table>')
            n_tab += 1
        out.append(corpo)
    return out


def aviso_gsd_falhas(gsd: float | None) -> str:
    """Texto do aviso de resolução grossa para falhas ('' quando a resolução é boa)."""
    from .raster import GSD_FALHA
    from .relatorio import num
    if not gsd or gsd <= GSD_FALHA:
        return ""
    return (f"Voo com {num(gsd * 100, 1)} cm/pixel: nesta resolução (comum em voos a 60 m ou mais com câmera RGB), falhas curtas, "
            "abaixo de cerca de 1,5 m, podem não ser detectadas, e a % de falhas tende a sair menor que a real. "
            "Para avaliar falhas, voe mais baixo, a 2 cm/pixel ou menos.")


def _pag_falhas(t, d: dict, by: dict, n_tab: int) -> str:
    from .raster import CLASSES_FALHA, STOLF
    from .relatorio import e, num
    an, vals = d["res"], d["vals"]
    g0 = {g["code"]: g for g in an["FALHA"]["grupos"] if g.get("media") is not None}
    col = lambda k: {g["code"]: g for g in (an.get(k) or {}).get("grupos") or []}  # noqa: E731
    mha, nf, est = col("FALHA_MHA"), col("FALHA_N"), col("ESTANDE")
    plots = plots_of(t.croqui or {}, t.tratamentos or [])
    cls: dict = {}
    for p in plots:
        v = vals.get(p.id) or {}
        if not p.trt or not v.get("falha_classes") or not v.get("linha_m"):
            continue
        ha = v["linha_m"] * float(((t.ajustes or {}).get("espac_m")) or 1.5) / 10000
        acc = cls.setdefault(str(p.trt.get("code")), [])
        acc.append({k: x / ha for k, x in v["falha_classes"].items()})
    rows = ""
    for c, g in sorted(g0.items(), key=lambda kv: kv[1]["media"]):
        pct = g["media"]
        stolf = next(r for lim, r in STOLF if pct <= lim)
        cl = cls.get(str(c)) or []
        dist = "".join(f"<td>{num(sum(x.get(rot, 0) for x in cl) / len(cl), 0)}</td>" for rot, _, _ in CLASSES_FALHA) if cl else "<td>–</td>" * len(CLASSES_FALHA)
        gm, gn, ge = mha.get(c), nf.get(c), est.get(c)
        rows += (f"<tr><td>{_trt(by, c)}</td><td>{num(pct, 1)} {e(g.get('letras') or '')}</td>"
                 f"<td>{num(gm['media'], 0) if gm else '–'}</td><td>{num(gn['media'], 1) if gn else '–'}</td>"
                 f"<td>{num(ge['media'], 0) if ge else '–'}</td><td style=\"overflow-wrap:normal;font-size:8pt\">{e(stolf)}</td>{dist}</tr>")
    cv = an["FALHA"].get("CV")
    sig = an["FALHA"].get("P") is not None and an["FALHA"]["P"] < d.get("alpha", 0.05)
    from .stats import TESTES
    nome_teste = TESTES.get(d.get("teste") or "scottknott", "Scott-Knott")
    aviso = aviso_gsd_falhas(d.get("gsd"))
    txt = (f"As falhas foram medidas pelo drone ao longo de cada linha de plantio ({e(d['fontes'])}), contando os trechos sem cana de "
           f"{num(d['falha_min'], 1)} m ou mais (critério de Stolf, 1986). O mato não conta como cana. "
           f"{'Houve' if sig else 'Não houve'} diferença significativa entre os tratamentos na % de falhas"
           f"{' (CV = ' + num(cv, 1) + '%)' if cv is not None else ''}.")
    cab_cl = "".join(f"<th>{e(r)}</th>" for r, _, _ in CLASSES_FALHA)
    return (f"<h2>Falhas de plantio e estande</h2><p>{txt}</p>"
            f'<p class="cap"><b>Tabela {n_tab}.</b> Falhas e estande por tratamento, da menor para a maior % de falhas.</p>'
            f'<table class="modelos"><thead><tr><th rowspan="2" style="width:21%">Tratamento</th><th rowspan="2">Falhas (%)</th><th rowspan="2">Falhas (m/ha)</th>'
            f'<th rowspan="2">Nº de falhas / 100 m</th><th rowspan="2">Estande (m/ha)</th><th rowspan="2">Plantio (Stolf)</th>'
            f'<th colspan="{len(CLASSES_FALHA)}">Falhas por tamanho do trecho (m/ha)</th></tr><tr>{cab_cl}</tr></thead>'
            f"<tbody>{rows}</tbody></table>"
            f'<p class="nota">Médias de falhas (%) seguidas da mesma letra não diferem pelo teste de {e(nome_teste)} a {num(d.get("alpha", 0.05) * 100, 0)}%. '
            'Estande: metros de linha com cana por hectare. Classes de Stolf pela % de falhas: até 10% excelente; 10–20% normal; 20–35% subnormal; 35–50% ruim; acima de 50% péssimo.</p>'
            + (f'<p class="nota" style="color:#a15c00"><b>Atenção:</b> {e(aviso)}</p>' if aviso else ""))
