"""Avaliações de campo vindas da planilha do sistema de ensaios (o .xls exportado: página HTML ou Excel antigo).

Cada tabela traz uma variável (perfilhos, altura, TCH...) com uma coluna por data. Para cada parcela
(tratamento × repetição) a planilha dá a média da parcela e as amostras; usamos a média. Cada data vira uma
avaliação do app, com as variáveis medidas nela.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime

from .campo import FOLHAS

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

# nestas variáveis zero é célula sem medida; em severidade, incidência e nota, zero é um valor real
SEM_ZERO = {"PERF", "ALT_CAMPO", "DIAM", "COMPR", "COLMOS", "TCH", "ATR", "TAH", "BRIX", "POL", "FIBRA", "PUREZA", "AR"}
NOMES = {"PERF": "Perfilhos", "ALT_CAMPO": "Altura", "DIAM": "Diâmetro", "COMPR": "Comprimento", "COLMOS": "Colmos", "SEV": "Severidade", "SEV_G": "Severidade geral (folha +3)", "INC": "Incidência", "NOTA": "Nota"}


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


def _inteiro(v) -> int | None:
    n = v if isinstance(v, float) else _num(str(v))
    return int(n) if n is not None and n == int(n) else None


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


def _pronto(variaveis: list, datas: dict, ignoradas: list, avisos: list) -> dict:
    datas = dict(sorted(datas.items(), key=lambda kv: (kv[1]["data"], kv[0])))
    return {"variaveis": variaveis, "datas": datas, "ignoradas": ignoradas, "avisos": avisos + _avisos_parcelas(datas)}


def _f(v: float) -> str:
    return f"{v:.{2 if abs(v) < 10 else 1}f}".replace(".", ",")


def _avisos_parcelas(datas: dict) -> list[str]:
    """Parcela sem valor ou que destoa das outras (resíduo do modelo de blocos, t estudentizado com Bonferroni a 5%)."""
    import numpy as np
    from scipy import stats as sst
    out = []
    for rot, d in datas.items():
        parc = sorted(d["valores"])
        for k in d["vars"]:
            if k not in SEM_ZERO:
                continue
            nome = NOMES.get(k, k)
            tem = [p for p in parc if d["valores"][p].get(k) is not None]
            trats, reps = {t for t, _ in parc}, {r for _, r in parc}
            falta = [f"T{t}R{r}" for t in sorted(trats) for r in sorted(reps) if d["valores"].get((t, r), {}).get(k) is None]
            if tem and 0 < len(falta) <= len(trats) * len(reps) / 2:
                out.append(f"{nome}, {rot}: sem valor em {', '.join(falta)}. A média desses tratamentos usa menos repetições.")
            tt, rr = sorted({t for t, _ in tem}), sorted({r for _, r in tem})
            n, p = len(tem), len(tt) + len(rr) - 1
            if n - p - 1 < 4:
                continue
            y = np.array([d["valores"][q][k] for q in tem], float)
            X = np.array([[1.0] + [float(t == a) for a in tt[1:]] + [float(r == b) for b in rr[1:]] for t, r in tem])
            H = X @ np.linalg.pinv(X)
            e, h = y - H @ y, np.clip(np.diag(H), 0, 1 - 1e-9)
            s2 = (float(e @ e) - e ** 2 / (1 - h)) / (n - p - 1)
            tst = np.abs(e) / np.sqrt(np.maximum(s2, 1e-12) * (1 - h))
            i = int(np.argmax(tst))
            if tst[i] > sst.t.ppf(1 - 0.05 / (2 * n), n - p - 1) and abs(e[i]) > 0.1 * abs(y.mean()):
                t, r = tem[i]
                resto = [d["valores"][q][k] for q in tem if q[0] == t and q != tem[i]]
                if resto:
                    out.append(f"{nome}, {rot}: T{t}R{r} = {_f(y[i])} destoa das outras parcelas. As demais do T{t} vão de "
                               f"{_f(min(resto))} a {_f(max(resto))}; sem ela, a média do T{t} passa de "
                               f"{_f((sum(resto) + y[i]) / (len(resto) + 1))} para {_f(sum(resto) / len(resto))}.")
    return out


def _avisos_amostras(k: str, linhas: list, rots: list[str]) -> list[str]:
    """Planta com medida fora de lugar: menos da metade ou quase o dobro da mediana da data, ou que encolheu entre as datas."""
    from statistics import median
    out = []
    for j, rot in enumerate(rots):
        vs = [a[j] for _, _, a in linhas if a[j]]
        if len(vs) < 10:
            continue
        med = median(vs)
        for t, r, a in linhas:
            v = a[j]
            if not v:
                continue
            antes = next((x for x in reversed(a[:j]) if x), None)
            if v < 0.5 * med or v > 1.8 * med:
                out.append(f"{NOMES[k]}, {_data(rot)[0]}: T{t}R{r} tem uma planta com {_f(v)}, longe do comum nessa data ({_f(med)})"
                           + (f"; na avaliação anterior ela tinha {_f(antes)}." if antes else "."))
            elif antes and v < 0.7 * antes:
                out.append(f"{NOMES[k]}, {_data(rot)[0]}: T{t}R{r} tem uma planta que passou de {_f(antes)} para {_f(v)}.")
    return out


def _ler_xls(dados: bytes, plano: list | None = None) -> dict:
    """Exportação em Excel antigo (.xls binário): uma linha por amostra. Zero é célula sem medida nas variáveis de SEM_ZERO."""
    import io

    import xlrd
    try:
        # o sistema grava o índice interno do arquivo com defeito; o conteúdo abre normalmente ignorando isso
        livro = xlrd.open_workbook(file_contents=dados, ignore_workbook_corruption=True, logfile=io.StringIO())
        folhas = [[f.row_values(i) for i in range(f.nrows)] for f in livro.sheets()]
    except Exception as ex:  # noqa: BLE001 — arquivo de fora: qualquer falha vira aviso para a pessoa
        raise PlanilhaErro("Não consegui abrir este .xls. Exporte de novo do sistema de ensaios.") from ex
    return _ler_linhas(folhas, plano)


def _folhas(titulo: str, rots: list[str], plano: list | None) -> list[int | None]:
    """Folha (+1, +2, +3) de cada coluna da severidade. Vem da descrição no planejamento do Avalia ("15 DAA +2"); sem ele, a
    planilha não diz a folha, e avaliações repetidas na mesma data são tomadas na ordem das colunas."""
    base = _sem_acento(titulo)
    for p in plano or []:
        av = p.get("av") or []
        tipo, alvo = _sem_acento(str(p.get("tipo") or "")).strip(), _sem_acento(str(p.get("alvo") or "")).strip()
        if not tipo or not base.startswith(tipo) or not re.search(r"\s-\s+" + re.escape(alvo) + r"(\s|$)", base[len(tipo):]) or len(av) != len(rots):
            continue
        dias = [re.match(r"\d+", r) for r in rots]
        if all(d and str(a.get("dias")) == d.group() for d, a in zip(dias, av)):
            ms = [re.search(r"\+\s*(\d+)\s*$", str(a.get("descricao") or "")) for a in av]
            return [int(m.group(1)) if m else None for m in ms]
    return [rots[:j].count(r) + 1 if 1 < rots.count(r) <= len(FOLHAS) else None for j, r in enumerate(rots)]


def _ler_linhas(folhas: list, plano: list | None = None) -> dict:
    """Tabelas com uma linha por amostra (colunas Nº de Tratamentos e Repetições), do .xls binário ou da página HTML."""
    datas: dict[str, dict] = {}
    variaveis, ignoradas, avisos = [], [], []
    lidas: list[dict] = []
    for linhas in folhas:
        i = 0
        while i < len(linhas):
            titulo = str(linhas[i][0]) if linhas[i] else ""
            i += 1
            if not re.match(r"\s*Tabela\s+\d+\.", titulo) or i >= len(linhas):
                continue
            if "calculo acumulado" in _sem_acento(titulo):
                continue  # soma das datas, não é medida
            cab = [str(c) for c in linhas[i]]
            pos = {_sem_acento(c).strip(): j for j, c in enumerate(cab)}
            jt, jr = pos.get("no de tratamentos", pos.get("n de tratamentos")), pos.get("repeticoes")
            cols = [j for j, c in enumerate(cab) if re.search(r"\d{2}/\d{2}/\d{4}", c)]
            if jt is None or jr is None or not cols:
                continue
            k, nome = _var(titulo)
            corpo = []
            i += 1
            while i < len(linhas) and len(linhas[i]) > max(jt, jr):
                t, r = _inteiro(linhas[i][jt]), _inteiro(linhas[i][jr])
                if t is None or r is None:
                    break
                a = [v if isinstance(v, float) else _num(str(v)) for v in (linhas[i][j] if j < len(linhas[i]) else "" for j in cols)]
                corpo.append((t, r, [None if v == 0 and k in SEM_ZERO else v for v in a]))
                i += 1
            if not k:
                ignoradas.append(nome)
                continue
            alvo = re.sub(r"^\s*Tabela\s+\d+\.\s*", "", titulo).strip()
            lidas.append({"k": k, "nome": alvo, "rots": [re.sub(r"\s+", "", cab[j]) for j in cols], "corpo": corpo,
                          "tem": any(v is not None for _, _, a in corpo for v in a),
                          "geral": all(_sem_acento(x).strip() == "geral" for x in re.split(r"\s+-\s+", alvo)[1:])})
    # severidade geral (avaliada só na folha +3) junto com a de uma doença: são medidas diferentes, cada uma na sua variável. Vale pela estrutura da
    # planilha, mesmo sem valores ainda, para a variável não mudar de uma sincronização para outra
    if any(tb["k"] == "SEV" and not tb["geral"] for tb in lidas):
        for tb in lidas:
            if tb["k"] == "SEV" and tb["geral"]:
                tb["k"] = "SEV_G"
    # outras tabelas repetidas da mesma variável: misturar trocaria os valores de uma pelos da outra, então fica a do alvo
    # específico (ou a primeira) e a outra é avisada
    usar: dict[str, dict] = {}
    for tb in lidas:
        if tb["tem"] and (tb["k"] not in usar or (usar[tb["k"]]["geral"] and not tb["geral"])):
            usar[tb["k"]] = tb
    for tb in lidas:
        k = tb["k"]
        if usar.get(k) is not tb:
            if tb["tem"]:
                ignoradas.append(tb["nome"])
                avisos.append(f"A planilha tem mais de uma tabela de {NOMES.get(k, k)}. Entrou “{usar[k]['nome']}”; “{tb['nome']}” ficou de fora.")
            continue
        rots, corpo = tb["rots"], tb["corpo"]
        fls = _folhas(tb["nome"], rots, plano) if k == "SEV" else [None] * len(rots)
        colunas: dict = {}
        for j, rot in enumerate(rots):
            colunas.setdefault((rot, FOLHAS.get(fls[j], k)), []).append(j)
        for (rot, kv), js in colunas.items():
            r_, d_ = _data(rot)
            por: dict = {}
            for t, r, a in corpo:
                por.setdefault((t, r), [[] for _ in js])
                for q, j in enumerate(js):
                    if a[j] is not None:
                        por[t, r][q].append(a[j])
            com = [q for q in range(len(js)) if any(vs[q] for vs in por.values())]
            if not com:
                continue
            if len(com) > 1:
                avisos.append(f"{NOMES.get(k, k)}, {r_}: a planilha tem {len(com)} avaliações nesta data. "
                              "Entrou a média delas em cada parcela.")
            dd = datas.setdefault(r_, {"data": d_, "valores": {}, "vars": []})
            for par, grupos in por.items():
                alvo_ = dd["valores"].setdefault(par, {})
                ms = [sum(vs) / len(vs) for vs in grupos if vs]
                if ms:
                    alvo_[kv] = sum(ms) / len(ms)
            if kv not in dd["vars"]:
                dd["vars"].append(kv)
            if kv not in variaveis:
                variaveis.append(kv)
        if k in ("ALT_CAMPO", "DIAM", "COMPR"):
            avisos += _avisos_amostras(k, corpo, rots)
    if not datas:
        raise PlanilhaErro("Não encontrei valores por parcela nesta planilha. Envie o .xls exportado direto do sistema de ensaios "
                           "(ou cole os valores pela opção Colar do Excel).")
    return _pronto(variaveis, datas, ignoradas, avisos)


def ler(dados: bytes, plano: list | None = None) -> dict:
    """{variaveis: [...], datas: {rótulo: {data, valores: {(trat, rep): {var: média}}}}, ignoradas: [...]}"""
    if dados[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return _ler_xls(dados, plano)
    if dados[:4] == b"PK\x03\x04":
        raise PlanilhaErro("Esta planilha é um Excel comum. Envie o arquivo .xls exportado direto do sistema de ensaios "
                           "(ou cole os valores pela opção Colar do Excel).")
    x = dados.decode("utf-8-sig", errors="replace")
    tabelas = re.findall(r"<table.*?</table>", x, re.S | re.I)
    if not tabelas:
        raise PlanilhaErro("Não encontrei tabelas na planilha. Envie o .xls exportado do sistema de ensaios.")
    grade = [[[_txt(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)] for tr in re.findall(r"<tr.*?</tr>", tb, re.S | re.I)]
             for tb in tabelas]
    if any(len(g) > 1 and any(_sem_acento(c) in ("no de tratamentos", "n de tratamentos") for c in g[1]) for g in grade):
        return _ler_linhas(grade, plano)  # exportação "Dados Brutos": mesmas colunas do .xls binário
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
    return _pronto(variaveis, datas, ignoradas, [])


def para_avaliacoes(lido: dict, plots: list) -> dict:
    """Avaliações no formato do app, com as parcelas do croqui do ensaio (tratamento + bloco: rep 1 = bloco A)."""
    por_tb, rep = {}, set()
    for p in plots:
        if p.trt and p.bloco:
            k = (str(p.trt.get("code")), p.bloco)
            if k in por_tb:
                rep.add(k)
            por_tb[k] = p.id
    for k in rep:  # duas parcelas do mesmo tratamento no mesmo bloco: não dá para saber de qual é o valor
        del por_tb[k]
    avs, fora, repetidas = [], set(), set()
    for rot, d in lido["datas"].items():
        val = {}
        for (t, r), vs in d["valores"].items():
            k_ = (str(t), chr(64 + r) if 1 <= r <= 26 else "")
            pid = por_tb.get(k_)
            if not pid:
                (repetidas if k_ in rep else fora).add(f"T{t}R{r}")
                continue
            val[pid] = {k: f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") for k, v in vs.items()}
        if val:
            avs.append({"rotulo": rot, "data": d["data"], "vars": d["vars"], "valores": val, "origem": "sistema"})
    ordem = lambda s: [int(x) for x in re.findall(r"\d+", s)]  # noqa: E731
    return {"avaliacoes": avs, "fora": sorted(fora, key=ordem), "repetidas": sorted(repetidas, key=ordem),
            "ignoradas": lido["ignoradas"], "avisos": lido.get("avisos", [])}
