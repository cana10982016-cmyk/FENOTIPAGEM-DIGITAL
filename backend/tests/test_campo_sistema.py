"""Importação das avaliações de campo pela planilha .xls (HTML) do sistema de ensaios."""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-sis-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app import campo_sistema  # noqa: E402
from app.main import app  # noqa: E402

TD = 'valign=center width="15px" scope="row"'


def _planilha(n_trat=3, n_rep=2) -> bytes:
    """Mesmo formato do sistema: perfilhos com 2 amostras por parcela (média + amostras + E%), TCH com 1 valor por parcela."""
    h = ['<table><thead><tr><td><b>Código: 999 - TESTE</b></td></tr></thead></table>']
    h.append('<table><thead><tr><th colspan="9">Tabela 1. Contagem de Perfilhos (m) - Geral - Geral</th></tr>'
             '<tr><th>Produto</th><th>Tratamento</th><th>Repetições</th><th>30DAP04/06/2026</th><th>30DAP04/06/2026</th>'
             '<th>E(%)</th><th>60DAP04/07/2026</th><th>60DAP04/07/2026</th><th>E(%)</th></tr></thead><tbody>')
    for t in range(1, n_trat + 1):
        for r in range(1, n_rep + 1):
            m1, m2 = 3 + t + r / 10, 8 + t
            e = f'<td scope="row" rowspan="{2 * n_rep}">0,00</td>' if r == 1 else ''
            h.append(f'<tr><td {TD} rowspan="2">TRAT {t}Produto</td><td {TD} rowspan="2">{t}</td><td {TD} rowspan="2">{r}</td>'
                     f'<td {TD} rowspan="2">{m1:.2f}'.replace(".", ",") + f'</td><td {TD}>1,00</td>{e}'
                     f'<td {TD} rowspan="2">{m2:.2f}'.replace(".", ",") + f'</td><td {TD}>2,00</td>{e}</tr>'
                     f'<tr><td {TD}>9,00</td><td {TD}>9,00</td></tr>')
    h.append('</tbody></table>')
    h.append('<table><thead><tr><th colspan="3">Tabela 2. Toneladas de Cana por ha (Kg) - Geral - Geral</th></tr>'
             '<tr><th>Produto</th><th>Tratamento</th><th>Repetições</th><th>330DAP31/03/2027</th><th>E(%)</th></tr></thead><tbody>')
    for t in range(1, n_trat + 1):
        for r in range(1, n_rep + 1):
            e = f'<td scope="row" rowspan="{n_rep}">0,00</td>' if r == 1 else ''
            h.append(f'<tr><td {TD} rowspan="1">TRAT {t}</td><td {TD} rowspan="1">{t}</td><td {TD} rowspan="1">{r}</td>'
                     f'<td {TD} rowspan="1"></td>{e}</tr>')  # ainda não colhido
    h.append('</tbody></table>')
    h.append('<table><tr><td>Tabela 3. Contagem de Perfilhos - Anova</td></tr><tr><td>Anova</td><td>30DAP</td></tr>'
             '<tr><td>S.Q. Blocos</td><td>1,0</td></tr></table>')
    return ("\ufeff" + "".join(h)).encode("utf-8")


def test_ler_planilha():
    L = campo_sistema.ler(_planilha())
    assert L["variaveis"] == ["PERF"]
    assert list(L["datas"]) == ["30 DAP", "60 DAP"]
    d = L["datas"]["30 DAP"]
    assert d["data"] == "2026-06-04" and len(d["valores"]) == 6
    assert d["valores"][(2, 1)]["PERF"] == 5.1  # a média da parcela, não as amostras
    assert L["datas"]["60 DAP"]["valores"][(3, 2)]["PERF"] == 11.0


def test_importar_no_ensaio():
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        trts = [{"code": str(t), "sigla": f"T{t}", "nome": f"Trat {t}"} for t in (1, 2, 3)]
        tid = c.post("/api/ensaios", json={"nome": "Sistema", "tratamentos": trts}).json()["id"]
        r = c.post(f"/api/ensaios/{tid}/campo/sistema", files={"planilha": ("p.xls", _planilha())})
        assert r.status_code == 422 and "croqui" in r.json()["detail"]
        c.put(f"/api/ensaios/{tid}", json={"croqui": {"rows": 2, "cols": 2, "cells": [["1A", "2A"], ["1B", "3B"]]}})
        r = c.post(f"/api/ensaios/{tid}/campo/sistema", files={"planilha": ("p.xls", _planilha())})
        assert r.status_code == 200, r.text
        out = r.json()
        assert [a["rotulo"] for a in out["avaliacoes"]] == ["30 DAP", "60 DAP"]
        assert set(out["avaliacoes"][0]["valores"]) == {"1A", "2A", "1B", "3B"}
        assert out["avaliacoes"][0]["valores"]["3B"]["PERF"] == "6,2"
        assert out["fora"] == ["T2R2", "T3R1"]
        assert c.post(f"/api/ensaios/{tid}/campo/sistema", files={"planilha": ("p.xlsx", b"PK\x03\x04xx")}).status_code == 422


def test_tch_estimado_pela_biometria():
    from app import campo
    a = {"vars": ["COLMOS", "ALT_CAMPO", "DIAM"], "valores": {"1A": {"COLMOS": "12", "ALT_CAMPO": "300", "DIAM": "2,8"}, "1B": {"COLMOS": "12"}}}
    v = campo.valores(a, {"espacamento": "1,5"})
    assert round(v["1A"]["TCH_EST"], 1) == 147.8  # 2,8² × 12 × 300 × 0,007854 / 1,5
    assert "TCH_EST" not in v["1B"]
    assert round(campo.valores(a)["1A"]["TCH_EST"], 1) == 147.8  # sem ficha: 1,5 m
    assert campo.variaveis(a)[-1] == "TCH_EST"
    assert campo.espacamento({"espacamento": "0,9 x 1,5"}) == 1.2
    L = campo_sistema._var("Tabela 9. Número de colmos (m) - Geral - Geral")
    assert L[0] == "COLMOS" and campo_sistema._var("Tabela 3. Diâmetro de colmo (cm) - Geral")[0] == "DIAM"


def test_avisos_de_valores_suspeitos(monkeypatch):
    """Excel antigo (.xls binário): planta digitada sem o último número, parcela sem valor e parcela que destoa."""
    import xlrd
    datas = ["150DA1A07/06/2026", "180DA1A07/07/2026"]
    alt = [["Tabela 1. Altura de plantas (cm) - Geral - Geral"], ["Produto", "Nº de Tratamentos", "Repetições", *datas]]
    tch = [["Tabela 2. Toneladas de Cana por ha (t) - Geral - Geral"], ["Produto", "Nº de Tratamentos", "Repetições", datas[1]]]
    for t in range(1, 5):
        for r in range(1, 6):
            base = 220.0 + t + (r * 7 + t * 3) % 5
            for i in range(4):
                alt.append(["P", float(t), float(r), base + i, 23.0 if (t, r, i) == (3, 2, 0) else base + 5 + i])
            v = 80.0 + t + (r * 7 + t * 3) % 5
            tch.append(["P", float(t), float(r), 0.0 if (t, r) == (1, 1) else 127.5 if (t, r) == (4, 4) else v])
    linhas = [ln + [""] * (5 - len(ln)) for ln in alt + [[""]] + tch]

    class Folha:
        nrows = len(linhas)

        def row_values(self, i):
            return linhas[i]

    class Livro:
        def sheets(self):
            return [Folha()]

    monkeypatch.setattr(xlrd, "open_workbook", lambda **k: Livro())
    L = campo_sistema.ler(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    av = "\n".join(L["avisos"])
    assert "T3R2 tem uma planta com 23,0" in av
    assert "sem valor em T1R1" in av and "TCH" not in L["datas"]["180 DA1A"]["valores"][(1, 1)]
    assert "T4R4 = 127,5 destoa" in av
    assert len(L["avisos"]) == 4  # os três acima e a média da parcela T3R2


def test_planilha_quebrada():
    import pytest
    with pytest.raises(campo_sistema.PlanilhaErro):
        campo_sistema.ler(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1lixo")


def test_previa_e_tratamento_repetido_no_bloco():
    """Atualização pelo Caderno: a planilha é lida com o croqui que vai ficar, sem salvar nada; parcela ambígua não recebe valor."""
    import json
    trts = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in (1, 2, 3)]
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        velho = {"rows": 2, "cols": 4, "cells": [["T1", "T2", "T3", "T1"], ["T1", "T2", "T3", ""]]}
        tid = c.post("/api/ensaios", json={"nome": "Prévia", "tratamentos": trts, "croqui": velho}).json()["id"]
        url, arq = f"/api/ensaios/{tid}/campo/sistema", {"planilha": ("p.xls", _planilha())}
        r = c.post(url, files=arq).json()
        assert r["repetidas"] == ["T1R1"] and r["fora"] == []
        assert all(not k.startswith("T1-L1") for a in r["avaliacoes"] for k in a["valores"])
        novo = {"rows": 2, "cols": 3, "cells": [["1A", "2A", "3A"], ["1B", "2B", "3B"]]}
        r = c.post(url, files=arq, data={"previa": json.dumps({"tratamentos": trts, "croqui": novo})}).json()
        assert r["repetidas"] == [] and set(r["avaliacoes"][0]["valores"]) == {"1A", "2A", "3A", "1B", "2B", "3B"}
        assert c.get(f"/api/ensaios/{tid}").json()["croqui"] == velho
        assert c.post(url, files=arq, data={"previa": "nada"}).status_code == 422
        assert c.post(f"/api/ensaios/{tid}/caderno/ler").status_code == 422  # sem arquivo e sem Caderno guardado


def _brutos() -> bytes:
    """Exportação "Dados Brutos" em HTML: uma linha por amostra, três avaliações por data (folhas +1, +2, +3) e duas severidades."""
    fixo = "<th>Tratamento</th><th>Dose</th><th>Nº de Tratamentos</th><th>Repetições</th><th>Titulo Parcela</th>"
    sev = "<th>15DA1A<br>21/11/2026 </th><th>E%</th>"
    h = ["<table><tr><td>Código: 999 - TESTE</td></tr></table>",
         f'<table><tr><th colspan="7">Tabela 1. Contagem de Perfilhos (m) - Saccharum officinarum - cana</th></tr><tr>{fixo}<th>0DA1A<br>06/11/2026</th><th>E%</th></tr>']
    linha = lambda t, r, *v: f"<tr><td>P{t}</td><td>300 g.ha</td><td>{t}</td><td>{r}</td><td></td>" + "".join(f"<td>{x}</td><td>0</td>" for x in v) + "</tr>"  # noqa: E731
    h += [linha(t, r, a) for t in (1, 2) for r in (1, 2) for a in ("17,375", "17,5")]
    h.append('</table><table><tr><th>Tabela 2. Cálculo Acumulado - Contagem de Perfilhos (m) - Saccharum officinarum - cana</th></tr>'
             '<tr><th>Produto</th><th>Dose</th><th>Nº de Tratamentos</th><th>Repetições</th><th>0DA1A06/11/2026</th></tr>'
             '<tr><td>P1</td><td></td><td>1</td><td>1</td><td>99</td></tr></table>')
    h.append(f"<table><tr><th>Tabela 3. Severidade - bactérias - Acidovorax avenae - Estria Vermelha</th></tr><tr>{fixo}{sev * 3}</tr>")
    h += [linha(t, r, "4", "5", "6") for t in (1, 2) for r in (1, 2)]
    h.append(f"</table><table><tr><th>Tabela 4. Severidade - Geral - Geral</th></tr><tr>{fixo}{sev}</tr>")
    h += [linha(t, r, "1") for t in (1, 2) for r in (1, 2)]
    h.append("</table>")
    return ("\ufeff" + "".join(h)).encode("utf-8")


def test_dados_brutos_html():
    L = campo_sistema.ler(_brutos())
    assert L["variaveis"] == ["PERF", "SEV_F1", "SEV_F2", "SEV_F3", "SEV_G"] and list(L["datas"]) == ["0 DA1A", "15 DA1A"]
    assert abs(L["datas"]["0 DA1A"]["valores"][(1, 1)]["PERF"] - 17.4375) < 1e-9  # média das amostras, sem o acumulado
    assert L["datas"]["15 DA1A"]["valores"][(2, 2)] == {"SEV_F1": 4, "SEV_F2": 5, "SEV_F3": 6, "SEV_G": 1}  # cada folha separada, e a geral à parte
    assert L["ignoradas"] == [] and not any("ficou de fora" in a for a in L["avisos"])
    duas = campo_sistema.ler(_brutos().replace("Severidade - Geral - Geral".encode(), "Severidade - Ferrugem - Marrom".encode()))
    assert duas["ignoradas"] == ["Severidade - Ferrugem - Marrom"] and any("ficou de fora" in a for a in duas["avisos"])
    so = campo_sistema.ler(_brutos().replace("Severidade - bactérias - Acidovorax avenae - Estria Vermelha".encode(), b"Outra coisa"))
    assert so["datas"]["15 DA1A"]["valores"][(1, 1)] == {"SEV": 1}  # sozinha, a geral é a severidade do ensaio


def test_folha_pela_descricao_do_avalia():
    av = lambda *d: [{"dias": "15", "descricao": x} for x in d]  # noqa: E731
    plano = [{"tipo": "Severidade", "alvo": "Geral", "av": av("15 DAA +3")}, {"tipo": "Severidade - bactérias", "alvo": "Acidovorax avenae", "av": av("15 DAA + 3", "15 DAA +1", "15 DAA")}]
    v = campo_sistema.ler(_brutos(), plano)["datas"]["15 DA1A"]["valores"][(1, 1)]
    assert v == {"SEV_F3": 4, "SEV_F1": 5, "SEV": 6, "SEV_G": 1}  # vale a descrição, não a ordem das colunas
    plano[1]["av"].pop()  # planejamento que não bate com as colunas: usa a ordem
    assert campo_sistema.ler(_brutos(), plano)["datas"]["15 DA1A"]["valores"][(1, 1)] == {"SEV_F1": 4, "SEV_F2": 5, "SEV_F3": 6, "SEV_G": 1}
