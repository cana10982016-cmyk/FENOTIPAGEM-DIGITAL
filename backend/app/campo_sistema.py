"""Avaliações de campo vindas da planilha do sistema de ensaios (o .xls exportado, que é uma página HTML).

Cada tabela traz uma variável (perfilhos, altura, TCH...) com uma coluna por data. Para cada parcela
(tratamento × repetição) a planilha dá a média da parcela e as amostras; usamos a média. Cada data vira uma
avaliação do app, com as variáveis medidas nela.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime

# nome da variável no sistema (sem acento, minúsculo) -> chave do app (campo.VARS)
MAPA = [
    ("contagem de perfilhos", "PERF"), ("perfilho", "PERF"),
    ("altura de plantas", "ALT_CAMPO"), ("altura", "ALT_CAMPO"),
    ("diametro", "DIAM"), ("comprimento", "COMPR"), ("numero de colmos", "COLMOS"), ("contagem de colmos", "COLMOS"), ("colmos", "COLMOS"),
    ("toneladas de cana", "TCH"), ("tch", "TCH"),
    ("acucar total recuperavel", "ATR"), ("atr", "ATR"),
    ("toneladas de acucar", "TAH"), ("tah", "TAH"),
    ("brix", "BRIX"), ("pol", "POL"), ("fibra", "FIBRA"), ("pureza", "PUREZA"), ("acucares redutores", "AR"),
    ("severidade", "SEV"), ("incidencia", "INC"), ("nota", "NOTA"),
]


class PlanilhaErro(ValueError):
    pass


def _sem_acento(s: str) -> str:
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()


def _txt(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _num(s: str) -> float | None:
    s = (s or "").strip().replace(".", "").replace(",", ".") if "," in (s or "") else (s or "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _rowspan(attrs: str) -> int:
    m = re.search(r'rowspan="?(\d+)', attrs)
    return int(m.group(1)) if m else 0


def _var(titulo: str) -> tuple[str | None, str]:
    """'Tabela 1. Contagem de Perfilhos (m) - Geral - Geral' -> ('PERF', 'Contagem de Perfilhos (m)')."""
    nome = re.sub(r"^\s*Tabela\s+\d+\.\s*", "", titulo)
    nome = re.split(r"\s+-\s+", nome)[0].strip()
    base = _sem_acento(re.sub(r"\(.*?\)", "", nome)).strip()
    for chave, k in MAPA:
        if base.startswith(chave) or re.search(r"\b" + re.escape(chave) + r"\b", base):
            return k, nome
    return None, nome


def _data(rot: str) -> tuple[str, str]:
    """'30DAP04/06/2026' -> ('30 DAP', '2026-06-04')."""
    m = re.match(r"\s*(\d+)\s*([A-Za-z]+\d*[A-Za-z]*)\s*(\d{2}/\d{2}/\d{4})", rot)
    if not m:
        return rot.strip(), ""
    return f"{m.group(1)} {m.group(2).upper()}", datetime.strptime(m.group(3), "%d/%m/%Y").strftime("%Y-%m-%d")


def ler(dados: bytes) -> dict:
    """{variaveis: [...], datas: {rótulo: {data, valores: {(trat, rep): {var: média}}}}, ignoradas: [...]}"""
    if dados[:4] == b"PK\x03\x04" or dados[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise PlanilhaErro("Esta planilha é um Excel comum. Envie o arquivo .xls exportado direto do sistema de ensaios "
                           "(ou cole os valores pela opção Colar do Excel).")
    x = dados.decode("utf-8-sig", errors="replace")
    tabelas = re.findall(r"<table.*?</table>", x, re.S | re.I)
    if not tabelas:
        raise PlanilhaErro("Não encontrei tabelas na planilha. Envie o .xls exportado do sistema de ensaios.")
    datas: dict[str, dict] = {}
    variaveis, ignoradas = [], []
    for tb in tabelas:
        trs = re.findall(r"<tr.*?</tr>", tb, re.S | re.I)
        if len(trs) < 3:
            continue
        cel = [[(m.group(1), _txt(m.group(2))) for m in re.finditer(r"<t[dh]([^>]*)>(.*?)</t[dh]>", tr, re.S | re.I)] for tr in trs]
        titulo = cel[0][0][1] if cel[0] else ""
        cab = [c for _, c in cel[1]]
        if len(cab) < 4 or _sem_acento(cab[0]) != "produto" or not _sem_acento(cab[1]).startswith("tratamento"):
            continue  # ANOVA, tabelas de médias e cálculo acumulado
        k, nome = _var(titulo)
        if not k:
            ignoradas.append(nome)
            continue
        rots = []
        for c in cab[3:]:
            if c and not c.upper().startswith("E(") and c not in rots:
                rots.append(c)
        achou = False
        for linha in cel[2:]:
            if len(linha) < 4:
                continue  # linha só com as amostras da parcela
            trat, rep = linha[1][1], linha[2][1]
            if not (trat.isdigit() and rep.isdigit()):
                continue
            kspan = _rowspan(linha[0][0]) or 1
            medias = [c for a, c in linha[3:] if (_rowspan(a) or 1) == kspan and (_rowspan(a) or kspan == 1)]
            for rot, v in zip(rots, medias):
                n = _num(v)
                if n is None:
                    continue
                r_, d_ = _data(rot)
                dd = datas.setdefault(r_, {"data": d_, "valores": {}, "vars": []})
                dd["valores"].setdefault((int(trat), int(rep)), {})[k] = n
                if k not in dd["vars"]:
                    dd["vars"].append(k)
                achou = True
        if achou and k not in variaveis:
            variaveis.append(k)
    if not datas:
        raise PlanilhaErro("A planilha não tem valores preenchidos por parcela." if any(True for _ in tabelas) else "Planilha vazia.")
    return {"variaveis": variaveis, "datas": dict(sorted(datas.items(), key=lambda kv: (kv[1]["data"], kv[0]))), "ignoradas": ignoradas}


def para_avaliacoes(lido: dict, plots: list) -> dict:
    """Avaliações no formato do app, com as parcelas do croqui do ensaio (tratamento + bloco: rep 1 = bloco A)."""
    por_tb = {}
    for p in plots:
        if p.trt and p.bloco:
            por_tb[(str(p.trt.get("code")), p.bloco)] = p.id
    avs, fora = [], set()
    for rot, d in lido["datas"].items():
        val = {}
        for (t, r), vs in d["valores"].items():
            pid = por_tb.get((str(t), chr(64 + r) if 1 <= r <= 26 else ""))
            if not pid:
                fora.add(f"T{t}R{r}")
                continue
            val[pid] = {k: f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") for k, v in vs.items()}
        if val:
            avs.append({"rotulo": rot, "data": d["data"], "vars": d["vars"], "valores": val, "origem": "sistema"})
    return {"avaliacoes": avs, "fora": sorted(fora, key=lambda s: [int(x) for x in re.findall(r"\d+", s)]),
            "ignoradas": lido["ignoradas"]}
