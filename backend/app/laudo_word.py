"""Laudo em Word (modelo InovaAgro) a partir do Caderno de campo, com ou sem a fenotipagem do ensaio.

O Caderno (.docx exportado do sistema de ensaios) traz tratamentos, aplicações, clima e as médias com letras das
avaliações de campo. O gerador em laudo_caderno/ monta o Relatório com esses dados. Com fenotipagem, este módulo
junta as médias dos índices dos voos do ensaio (mesmo teste de médias e nível do laudo) numa seção a mais:
tabelas por data, gráfico, mapa colorido do ortomosaico e uma conclusão.
"""
from __future__ import annotations

import base64
import hashlib
import importlib
import io
import json
import logging
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

from . import config, stats
from .geometry import plot_quad, plots_of
from .indices import INDICES
from .laudo_caderno.caderno import nome_responsavel

log = logging.getLogger("fenotipagem")

GERADOR = Path(__file__).parent / "laudo_caderno"
TESTES_LAUDO = {"scottknott": "Scott-Knott", "tukey": "Tukey", "duncan": "Duncan", "snk": "SNK", "dms": "DMS"}
# como cada variável foi obtida (vai na metodologia do laudo)
FORMULAS = {
    "ALT": "altura média do dossel pelo modelo digital de superfície",
    "ALT_P50": "mediana da altura do dossel pelo modelo digital de superfície",
    "ALT_CV": "coeficiente de variação da altura dentro da parcela",
    "VOL": "cobertura vegetal × altura média do dossel",
    "FALHA": "porcentagem do comprimento das linhas de plantio sem cana",
    "FALHA_MHA": "metros de falha por hectare",
    "ESTANDE": "metros de linha com cana por hectare",
    "MATO": "porcentagem da parcela com plantas fora das linhas de plantio",
    "SOLO": "porcentagem de pixels de solo exposto",
    "NDVI": "NDVI = (NIR − R) / (NIR + R)",
    "NDRE": "NDRE = (NIR − RE) / (NIR + RE)",
    "GNDVI": "GNDVI = (NIR − G) / (NIR + G)",
    "TGI": "TGI = G − 0,39R − 0,61B",
    "NGBDI": "NGBDI = (G − B) / (G + B)",
}
SIGLAS = {"ExGveg": "ExG-veg", "ExGR": "ExGR", "ALT_P50": "ALT50", "FALHA_MHA": "FALHA", "LAB_L": "L*", "LAB_A": "a*", "LAB_B": "b*"}


def _gerador():
    """Importa o gerador (ele importa caderno.py e fenotipagem.py da própria pasta)."""
    if str(GERADOR) not in sys.path:
        sys.path.insert(0, str(GERADOR))
    return importlib.import_module("gerar_relatorio")


def textos_ensaio(mapa: str) -> dict:
    """Textos escritos para o ensaio (introdução, discussão, conclusões, empresa...): laudo_caderno/textos_ensaios/<nº>.json."""
    m = re.match(r"\s*(\d+)", mapa or "")
    p = GERADOR / "textos_ensaios" / f"{m.group(1)}.json" if m else None
    if not p or not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def _arq_chave() -> Path:
    return config.DATA_DIR / "chave_anthropic.txt"


def chave_ia() -> str:
    """Chave da API da Anthropic: ANTHROPIC_API_KEY do .env ou a colada pelo administrador no app (fica em DATA_DIR)."""
    if config.ANTHROPIC_API_KEY:
        return config.ANTHROPIC_API_KEY
    try:
        return _arq_chave().read_text(encoding="utf8").strip()
    except OSError:
        return ""


def salvar_chave_ia(chave: str) -> None:
    """Guarda (ou apaga, com chave vazia) a chave colada no app, legível só pelo servidor."""
    p = _arq_chave()
    chave = chave.strip()
    if not chave:
        p.unlink(missing_ok=True)
        return
    if not re.fullmatch(r"sk-ant-[\w-]{20,}", chave):
        raise ValueError("Isso não parece uma chave da Anthropic (começa com sk-ant-).")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(chave, encoding="utf8")
    p.chmod(0o600)


def ia_disponivel() -> bool:
    """A IA escreve os textos só se o servidor tiver a chave da API da Anthropic."""
    return bool(chave_ia())


def exemplos_escrita() -> list[dict]:
    """Laudos assinados guardados no banco (tabela exemplos_escrita), como referência de escrita para a IA."""
    from sqlalchemy import select  # noqa: PLC0415
    from .db import SessionLocal, WritingSample  # noqa: PLC0415
    try:
        with SessionLocal() as s:
            return [{**r.dados, "tipo": r.tipo, "ano": r.ano} for r in s.scalars(select(WritingSample).order_by(WritingSample.id))]
    except Exception:  # noqa: BLE001 — sem os exemplos, a IA escreve só com as regras
        log.warning("exemplos de escrita indisponíveis", exc_info=True)
        return []


def textos_ia(dados: bytes, teste: str, nivel: str) -> dict:
    """Título, objetivo, introdução, discussão e conclusões escritos pela IA a partir do Caderno.
    Guardados em DATA_DIR/textos_ia/<hash>.json: o mesmo Caderno não é escrito (nem cobrado) duas vezes."""
    g = _gerador()
    from caderno import ler_caderno  # noqa: PLC0415
    import textos_auto  # noqa: PLC0415 — pasta do gerador
    exs = exemplos_escrita()
    base = f"|{teste}|{nivel}|{textos_auto.MODELO}|{textos_auto.VERSAO_PROMPT}|{json.dumps(exs, sort_keys=True)}"
    chave = hashlib.sha256(dados + base.encode()).hexdigest()[:32]
    pasta = config.DATA_DIR / "textos_ia"
    arq = pasta / f"{chave}.json"
    if arq.exists():
        try:
            return json.loads(arq.read_text(encoding="utf8"))
        except (OSError, ValueError):
            pass
    with tempfile.TemporaryDirectory() as d:
        E = g.Ensaio(ler_caderno(_tmp_docx(dados, d)), {})
    import anthropic  # noqa: PLC0415
    tx = textos_auto.escrever(E, teste, nivel, client=anthropic.Anthropic(api_key=chave_ia()), assinados=exs)
    pasta.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(tx, ensure_ascii=False, indent=1), encoding="utf8")
    return tx


def _tmp_docx(dados: bytes, pasta: str) -> str:
    p = Path(pasta) / "caderno.docx"
    p.write_bytes(dados)
    return str(p)


def ler(dados: bytes) -> dict:
    """Resumo do Caderno para a tela: ensaio, empresa, tratamentos, avaliações e o teste de médias que ele informa."""
    g = _gerador()
    from caderno import ler_caderno  # noqa: PLC0415 — vem da pasta do gerador
    with tempfile.TemporaryDirectory() as d:
        try:
            c = ler_caderno(_tmp_docx(dados, d))
            E = g.Ensaio(c, {})
        except Exception as ex:  # noqa: BLE001 — arquivo que não é Caderno
            raise ValueError("Não consegui ler este arquivo como Caderno de campo (.docx exportado do sistema de ensaios).") from ex
    leg = " ".join(r["legenda"] for r in c["resultados"])
    m = re.search(r"teste de ([A-Z][\w-]+(?:-[A-Z]\w+)?) a (\d+)%", leg)
    emp = g.carregar_json("empresas.json")
    alvo = (c["mapa"] + " " + c["protocolo"].get("Nº DO PROTOCOLO", "")).upper()
    ek = next((k for k in emp if k in alvo), None)
    tx = textos_ensaio(c["mapa"])
    if tx.get("empresa"):
        ek = next((k for k in emp if emp[k][0] == tx["empresa"][0]), ek)
    teste = None
    if m:
        nome = m.group(1).lower().replace("-", "")
        teste = {"k": next((k for k in TESTES_LAUDO if k == nome or TESTES_LAUDO[k].lower() == m.group(1).lower()), None),
                 "nome": m.group(1), "nivel": int(m.group(2))}
    return {"mapa": c["mapa"], "cultura": c["cultura"], "cultivar": c["cultivar"], "local": c["local"], "municipio": c["municipio"],
            "n_rep": c["n_rep"], "delineamento": c["delineamento"], "parcela": c["tamanho_parcela"], "teste": teste,
            "empresa": tx.get("empresa") or (emp.get(ek) if ek else None), "textos": bool(tx), "ia": ia_disponivel(), "logo": bool(ek and any((GERADOR / "logos").glob(ek + ".*"))),
            "t_test": E.t_test, "trats": [{"t": t, "nome": d_["nome"], "dose": d_["dose"]} for t, d_ in E.T.items()],
            "aval": [r["variavel"] for r in c["resultados"]], "clima": len(c["clima"])}


# ------------------------------------------------------------------ fenotipagem

def voos_drone(t) -> list[dict]:
    from . import relatorio
    out = []
    for s in relatorio.fontes(t, t.ficha or {}):
        if s["tipo"] == "drone":
            ks = [k for k in INDICES if relatorio.tem_var(s, k)]
            out.append({"id": s["voo"].id, "rotulo": _rotulo(s), "vars": ks})
    return out


def _rotulo(s: dict) -> str:
    from . import relatorio
    return relatorio.dbr(s["data"]) if s.get("data") else (s.get("rotulo") or "voo")


def conferir_tratamentos(t, trats_caderno: list[dict]) -> str | None:
    """Os códigos dos tratamentos do ensaio precisam ser os números T do Caderno (1, 2, 3...)."""
    app = {str(x.get("code")) for x in (t.tratamentos or [])}
    cad = {str(x["t"]) for x in trats_caderno}
    if not app:
        return "O ensaio não tem tratamentos cadastrados."
    if app != cad:
        fora = sorted(app - cad, key=lambda v: (len(v), v))
        falta = sorted(cad - app, key=lambda v: (len(v), v))
        partes = []
        if fora:
            partes.append("no ensaio e não no Caderno: " + ", ".join(fora))
        if falta:
            partes.append("no Caderno e não no ensaio: " + ", ".join("T" + x for x in falta))
        return ("Os tratamentos do ensaio não batem com os do Caderno (" + "; ".join(partes) + "). "
                "Ajuste os códigos dos tratamentos no ensaio para os números T do Caderno.")
    return None


def _cor(u: float) -> tuple[int, int, int]:
    """vermelho -> amarelo -> verde, como no mapa do relatório do cliente"""
    r_, g_ = (220, int(60 + 380 * u)) if u < 0.5 else (int(220 - 380 * (u - 0.5)), 200)
    return max(r_, 30), min(g_, 200), 50


_FONTES_ARIAL = ("/usr/share/fonts/truetype/liberation/LiberationSans-{}.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-{}.ttf",
                 "/usr/share/fonts/truetype/msttcorefonts/Arial{}.ttf")


def _fonte(size: float, negrito: bool = False):
    """Fonte dos rótulos do mapa: a mesma família do texto do laudo (Arial / Liberation Sans), se o servidor tiver."""
    from PIL import ImageFont
    for c in _FONTES_ARIAL:
        nome = c.format(("Bold" if negrito else "Regular") if "Liberation" in c else ("_Bold" if negrito else ""))
        try:
            return ImageFont.truetype(nome, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def mapa_png(t, f, k: str, vals: dict) -> tuple[str, str] | None:
    """Ortomosaico recortado nas parcelas, cada uma pintada pelo valor do índice, com escala embaixo. (base64 JPEG, faixa)"""
    from PIL import Image, ImageDraw

    from . import relatorio
    from .geometry import croqui_do_voo
    cq = croqui_do_voo(t.croqui, f.id)
    if not (cq.get("corners") and len(cq["corners"]) == 4 and cq.get("rows") and cq.get("cols")):
        return None
    pv = relatorio._previa_b64(f)
    if not pv:
        return None
    b64, W, H = pv
    if cq.get("kind") == "lonlat":
        if not f.limites:
            return None
        w0, s0, e0, n0 = f.limites
        P = lambda p: ((p[0] - w0) / (e0 - w0) * W, (n0 - p[1]) / (n0 - s0) * H)  # noqa: E731
    else:
        P = lambda p: (p[0] * W, p[1] * H)  # noqa: E731
    plots = [p for p in plots_of(cq, t.tratamentos or []) if p.trt]
    qs = [(p, [P(x) for x in plot_quad(cq, p.r, p.c)], (vals.get(p.id) or {}).get(k)) for p in plots]
    vv = [v for _, _, v in qs if isinstance(v, (int, float))]
    if not vv:
        return None
    lo, hi = min(vv), max(vv)
    xs = [a for _, q, _ in qs for a, _ in q]
    ys = [b for _, q, _ in qs for _, b in q]
    mg = max(max(xs) - min(xs), max(ys) - min(ys)) * 0.04
    x0, y0, x1, y1 = max(0, min(xs) - mg), max(0, min(ys) - mg), min(W, max(xs) + mg), min(H, max(ys) + mg)
    if x1 - x0 < 5 or y1 - y0 < 5:
        return None
    im = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").crop((int(x0), int(y0), int(x1), int(y1)))
    sc = min(1800, max(900, im.width * 2)) / im.width
    im = im.resize((round(im.width * sc), round(im.height * sc)))
    Q = lambda p: ((p[0] - int(x0)) * sc, (p[1] - int(y0)) * sc)  # noqa: E731
    camada = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dr = ImageDraw.Draw(camada)
    casas = INDICES[k].get("casas", 2)
    fmt = lambda v: f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    for p, q, v in qs:
        pts = [Q(x) for x in q]
        cor = _cor((v - lo) / (hi - lo) if hi > lo else 0.5) + (150,) if isinstance(v, (int, float)) else (150, 150, 150, 110)
        dr.polygon(pts, fill=cor, outline=(255, 255, 255, 230), width=2)
    base = Image.alpha_composite(im.convert("RGBA"), camada)
    dr = ImageDraw.Draw(base)
    for p, q, v in qs:
        pts = [Q(x) for x in q]
        cx, cy = sum(a for a, _ in pts) / 4, sum(b for _, b in pts) / 4
        w = ((pts[1][0] - pts[0][0]) ** 2 + (pts[1][1] - pts[0][1]) ** 2) ** 0.5
        fs = max(12, min(30, w / 4.5))
        f1 = _fonte(fs, True)
        dr.text((cx, cy - fs * 0.55), "T" + str(p.trt.get("code")), font=f1, fill="white", anchor="mm", stroke_width=3, stroke_fill="black")
        if isinstance(v, (int, float)):
            dr.text((cx, cy + fs * 0.55), fmt(v), font=_fonte(fs * 0.8), fill="white", anchor="mm",
                    stroke_width=3, stroke_fill="black")
    # escala
    LH = 74
    out = Image.new("RGB", (base.width, base.height + LH), "white")
    out.paste(base.convert("RGB"), (0, 0))
    dr = ImageDraw.Draw(out)
    bx, bw, by = base.width * 0.25, base.width * 0.5, base.height + 20
    for i in range(int(bw)):
        dr.line([(bx + i, by), (bx + i, by + 16)], fill=_cor(i / max(1, bw - 1)))
    f2 = _fonte(20)
    dr.text((bx - 10, by + 8), fmt(lo), font=f2, fill="#222", anchor="rm")
    dr.text((bx + bw + 10, by + 8), fmt(hi), font=f2, fill="#222", anchor="lm")
    un = INDICES[k].get("unidade", "")
    dr.text((base.width / 2, by + 38), INDICES[k]["nome"] + (f" ({un})" if un else ""), font=_fonte(16),
            fill="#222", anchor="mm")
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode(), f"{fmt(lo)} a {fmt(hi)}{(' ' + un) if un else ''}"


def payload_fenotipagem(t, ks: list[str], voo_ids: list[int] | None, principal: str | None, teste: str, alpha: float,
                        mapas: bool = True) -> dict:
    """Seção de fenotipagem do gerador: médias e letras por tratamento (código = número T), CV e mapas."""
    from . import relatorio
    trts = t.tratamentos or []
    plots = plots_of(t.croqui or {}, trts)
    srcs = [s for s in relatorio.fontes(t, t.ficha or {}) if s["tipo"] == "drone" and (not voo_ids or s["voo"].id in voo_ids)]
    ks = [k for k in ks if k in INDICES and any(relatorio.tem_var(s, k) for s in srcs)]
    if not srcs:
        raise ValueError("Não há voo processado para a fenotipagem. Processe um voo ou gere sem fenotipagem.")
    if not ks:
        raise ValueError("Escolha ao menos um índice que tenha sido calculado nos voos escolhidos.")
    principal = principal if principal in ks else ks[0]
    datas, figs = [], []
    for s in srcs:
        d = {"rotulo": _rotulo(s), "trats": {}, "stats": {}}
        for k in ks:
            if not relatorio.tem_var(s, k):
                continue
            a = stats.analyze(plots, s["vals"], trts, k, alpha, teste)
            sig = a.get("P") is not None and a["P"] < alpha
            for gp in a.get("grupos", []):
                d["trats"].setdefault(str(gp["code"]), {})[k] = {
                    "m": gp.get("media"), "l": (gp.get("letras") or "a") if sig else ("a" if a.get("P") is not None else "")}
            d["stats"][k] = {"cv": a.get("CV"), "media": a.get("media_geral"), "p": a.get("P")}
        datas.append(d)
        if mapas and relatorio.tem_var(s, principal):
            m = mapa_png(t, s["voo"], principal, s["vals"])
            if m:
                figs.append({"rotulo": d["rotulo"], "png": m[0], "indice": f"{_info(principal)['nome']} ({_info(principal)['sigla']})",
                             "faixa": m[1]})
    voo = srcs[-1]["voo"]
    lim = None
    if voo.limiar_usado is not None and (voo.otsu is None or abs(voo.limiar_usado - voo.otsu) > 1e-6):
        lim = f"fixo de {voo.limiar_usado:.2f}".replace(".", ",")
    margem = (t.croqui or {}).get("margin")
    return {"teste": TESTES_LAUDO.get(teste, stats.TESTES.get(teste, teste)), "nivel": f"{alpha * 100:g}".replace(".", ","),
            "indices": [_info(k) for k in ks], "principal": principal, "datas": datas, "mapas": figs,
            "metodo": {"bordadura": float(margem) if margem else None, "gsd_cm": voo.gsd_m * 100 if voo.gsd_m else None,
                       "limiar": lim, "n_parcelas": len([p for p in plots if p.trt])}}


def _info(k: str) -> dict:
    i = INDICES[k]
    nome = i["nome"]
    sig = SIGLAS.get(k, k)
    out = {"k": k, "nome": nome, "sigla": sig, "unid": i.get("unidade", ""), "casas": i.get("casas", 2)}
    if k in FORMULAS:
        out["formula"] = FORMULAS[k]
    return out


# ------------------------------------------------------------------ geração

def gerar(t, caderno: bytes, teste: str, alpha: float, com_fen: bool, ks: list[str], voo_ids: list[int] | None,
          principal: str | None, emissao: date | None = None, empresa: list[str] | None = None,
          logo: tuple[bytes, str] | None = None, mapas: bool = True, ia: bool = False) -> tuple[bytes, list[str], list[str]]:
    """Relatório .docx, a lista de pendências (itens que ficaram XX em amarelo) e os pontos a conferir no texto.
    ia=True: a IA escreve título, objetivo, introdução, discussão e conclusões (no lugar dos textos preparados em
    textos_ensaios/<nº>.json, se houver); se ela falhar, saem os textos de sempre."""
    g = _gerador()
    teste = teste if teste in TESTES_LAUDO else "scottknott"
    info = ler(caderno)
    tx: dict = dict(textos_ensaio(info["mapa"]))
    tx["teste"] = [TESTES_LAUDO[teste], f"{alpha * 100:g}"]
    aviso_ia = None
    if ia and ia_disponivel():
        try:
            novo = textos_ia(caderno, *tx["teste"])
            for k in ("discussao_blocos", "introducao", "conclusoes", "referencias_extra", "referencias", "titulo", "objetivo"):
                tx.pop(k, None)  # nada do texto preparado se mistura com o da IA (empresa, produtos etc. ficam)
            tx.update(novo)
            aviso_ia = ("Título, objetivo, introdução, discussão e conclusões escritos pela IA a partir do Caderno: "
                        "revisar o texto e os trechos [XX] antes de enviar.")
        except Exception as ex:  # noqa: BLE001 — sem a IA, o laudo sai com os textos automáticos
            aviso_ia = (f"A IA não conseguiu escrever os textos ({type(ex).__name__}: {str(ex)[:120]}): saíram os textos "
                        + ("preparados para o ensaio." if info["textos"] else "automáticos."))
    if not com_fen:
        tx.pop("fenotipagem", None)  # seção montada à mão no texto do ensaio só entra quando a pessoa pede fenotipagem
    if com_fen:
        msg = conferir_tratamentos(t, info["trats"])
        if msg:
            raise ValueError(msg)
        tx["fenotipagem"] = payload_fenotipagem(t, ks, voo_ids, principal, teste, alpha, mapas)
    if empresa and empresa[0].strip():
        padrao = ["", "Endereço: XX", "CEP: XX – CIDADE/UF", "Tel.: XX"]
        tx["empresa"] = [(empresa[i] if i < len(empresa) else "").strip() or padrao[i] for i in range(4)]
    with tempfile.TemporaryDirectory() as d:
        cad = _tmp_docx(caderno, d)
        if logo:
            lp = Path(d) / ("logo" + logo[1])
            lp.write_bytes(logo[0])
            tx["logo_empresa"] = str(lp)
        saida = Path(d) / "relatorio.docx"
        E = g.gerar(cad, str(saida), tx, emissao)
        pend = list(E.pendencias)
        if aviso_ia:
            pend.insert(0, aviso_ia)
        try:
            import conferir
            conf = conferir.pontos_do_laudo(E, str(saida))
        except Exception:  # noqa: BLE001 — a conferência é só um aviso; o laudo sai de qualquer jeito
            log.exception("conferência do laudo")
            conf = []
        return saida.read_bytes(), pend, conf


def nome_arquivo(mapa: str, com_fen: bool) -> str:
    base = re.sub(r'[\\/:*?"<>|]+', " ", mapa or "ensaio").strip()[:80]
    return f"Relatorio {base}{' - com fenotipagem' if com_fen else ''} (RASCUNHO).docx"


def pendencias_header(p: list[str]) -> str:
    from urllib.parse import quote
    while p and len(quote(json.dumps(p, ensure_ascii=False))) > 12000:  # cabeçalho HTTP tem limite; corta itens inteiros
        p = p[:-1]
    return quote(json.dumps(p, ensure_ascii=False))


# ------------------------------------------------------------------ novo ensaio pelo Caderno

_PARCELA = re.compile(r"^\s*T?\s*(\d+)\s*[-_ ]?\s*R\s*(\d+)\s*$", re.I)


def _dose_ha(d: str) -> str:
    d = (d or "").strip()
    return "" if d in ("", "-") else re.sub(r"\s*\.\s*ha(?:\s*-\s*[¹1])?", "/ha", d)


def _iso(d: str) -> str:
    m = re.match(r"\s*(\d{2})/(\d{2})/(\d{4})", d or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def _coord_txt(v: str) -> str:
    """O Caderno escreve S19°45'59.532" (letra na frente); a ficha entende 19°45'59.532"S."""
    v = (v or "").strip()
    m = re.match(r"^([NSEWLO])\s*(.+)$", v, re.I)
    return f"{m.group(2)}{m.group(1).upper()}" if m else v


def _croqui_caderno(cro: list[list[str]], codigos: set[str]) -> tuple[dict | None, str | None]:
    """Croqui do Caderno ('T3R2' = tratamento 3, repetição 2) no formato do app ('3B' = tratamento 3, bloco B)."""
    grade = [[m if (m := _PARCELA.match(c or "")) and int(m.group(1)) and int(m.group(2)) else None for c in linha] for linha in cro or []]
    cols = [j for j in range(max((len(x) for x in grade), default=0)) if any(j < len(x) and x[j] for x in grade)]
    linhas = [x for x in grade if any(m for m in x)]
    if not linhas or not cols:
        return None, "O Caderno não traz o croqui preenchido (parcelas T1R1, T2R1...). Monte o croqui no app depois de criar o ensaio."
    cells, fora = [], set()
    for x in linhas:
        row = []
        for j in cols:
            m = x[j] if j < len(x) else None
            if not m:
                row.append("")
                continue
            t, r = str(int(m.group(1))), int(m.group(2))
            if t not in codigos:
                fora.add("T" + t)
            row.append(f"{t}{chr(64 + r)}" if 1 <= r <= 26 else t)
        cells.append(row)
    aviso = ("O croqui tem tratamentos que não estão na lista: " + ", ".join(sorted(fora)) + ".") if fora else None
    return {"kind": None, "corners": None, "rows": len(cells), "cols": len(cols), "margin": 8, "gx": 4, "gy": 5, "cells": cells}, aviso


def ensaio_do_caderno(dados: bytes) -> dict:
    """Ensaio novo montado a partir do Caderno: tratamentos com os números T como código, croqui, ficha e clima."""
    g = _gerador()
    from caderno import ler_caderno  # noqa: PLC0415 — vem da pasta do gerador
    with tempfile.TemporaryDirectory() as d:
        try:
            c = ler_caderno(_tmp_docx(dados, d))
            E = g.Ensaio(c, {})
        except Exception as ex:  # noqa: BLE001 — arquivo que não é Caderno
            raise ValueError("Não consegui ler este arquivo como Caderno de campo (.docx exportado do sistema de ensaios).") from ex
    if not E.T:
        raise ValueError("Não encontrei a tabela de tratamentos no Caderno.")
    info = ler(dados)
    trts = []
    for t, x in E.T.items():
        partes = [" ".join(p for p in (p_["produto"], _dose_ha(p_.get("dose", ""))) if p) for p_ in x["prods"]]
        rot = next((p_.get("rotulo") for p_ in x["prods"] if p_.get("rotulo")), "")
        nome = " + ".join(partes) or x["nome"]
        if rot and rot.lower() not in nome.lower():
            nome = f"{rot}: {nome}"
        trts.append({"code": str(t), "sigla": f"T{t}", "nome": nome, "ctrl": t == E.t_test})
    croqui, aviso_croqui = _croqui_caderno(c.get("croqui"), {x["code"] for x in trts})
    ap = c.get("aplicacoes") or []
    pr = c["protocolo"]
    aplic = "; ".join(f"{a.get('Aplicação Nº', '')} em {a.get('Data', '').split(' ')[0]}" for a in ap if a.get("Data"))
    equip = " · ".join(v for v in (pr.get("Equipamento", ""), f"{c['volume_calda']} L/ha" if c.get("volume_calda") else "",
                                    pr.get("Forma de Aplicação", "")) if v)
    ficha = {"titulo": c.get("titulo_caderno") or pr.get("TITULO", ""), "responsavel": nome_responsavel(pr.get("Resp. Técnico") or c.get("responsavel", "")),
             "fazenda": c.get("local", ""), "municipio": c.get("municipio", ""), "latitude": _coord_txt(c.get("lat", "")), "longitude": _coord_txt(c.get("long", "")),
             "altitude": re.sub(r"\s*m$", "", c.get("alt", "")), "area_parcela": re.sub(r"\s*m2$", "", c.get("area_parcela", "")),
             "data_instalacao": _iso(ap[0].get("Data", "")) if ap else _iso(c.get("data_inicio", "")), "sigla_dias": "DA1A",
             "espacamento": "1,5",  # sempre 1,5 m entre linhas nos ensaios da InovaAgro
             "aplicacao": " — ".join(v for v in (equip, aplic) if v), "caderno": c["mapa"]}
    dias = [{"d": _iso(x["data"]), "chuva": x["prec"], "tmax": x["tmax"], "tmin": x["tmin"], "ur": x["ur"]} for x in c.get("clima") or []]
    if dias:
        ficha["clima"] = {"fonte": "Caderno de campo", "dias": sorted((x for x in dias if x["d"]), key=lambda x: x["d"])}
    ficha = {k: v for k, v in ficha.items() if v}
    emp = info.get("empresa")
    obs = [f"Criado a partir do Caderno {c['mapa']}."]
    if c.get("delineamento") or c.get("n_rep"):
        obs.append(f"{c.get('delineamento') or 'Delineamento não informado'}, {c.get('n_rep') or '?'} repetições, parcela {c.get('tamanho_parcela') or '–'}.")
    avisos = [a for a in (aviso_croqui,) if a]
    if croqui and str(c.get("n_rep") or "").isdigit():
        n = sum(1 for r in croqui["cells"] for v in r if v)
        if n != len(trts) * int(c["n_rep"]):
            avisos.append(f"O croqui tem {n} parcelas, mas {len(trts)} tratamentos × {c['n_rep']} repetições dariam {len(trts) * int(c['n_rep'])}.")
    ensaio = {"nome": c["mapa"] or "Ensaio do Caderno", "cliente": emp[0] if emp else "", "local": ", ".join(v for v in (c.get("local"), c.get("municipio")) if v),
              "cultura": c.get("cultura", ""), "variedade": c.get("cultivar", ""), "observacoes": " ".join(obs), "tratamentos": trts, "ficha": ficha}
    if croqui:
        ensaio["croqui"] = croqui
    return {"ensaio": ensaio, "delineamento": c.get("delineamento", ""), "n_rep": c.get("n_rep", ""), "parcela": c.get("tamanho_parcela", ""),
            "aplicacoes": len(ap), "clima": len(dias), "aval": info["aval"], "avisos": avisos}
