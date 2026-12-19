"""Relatório do cliente: tabelas no formato do laudo (m + letras, CV, Médias, IR %), em laudo e em slides."""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-rel-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def test_relatorio_laudo_e_slides():
    from app import main as M

    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        trts = [{"code": str(i), "sigla": f"T{i}", "nome": f"Produto {i}", "ctrl": i == 1} for i in range(1, 5)]
        cells = [[f"{t}{b}" for t in (1, 2, 3, 4)] for b in "ABCD"]
        tid = c.post("/api/ensaios", json={"nome": "Laudo <teste>", "tratamentos": trts,
                                           "croqui": {"kind": "frac", "rows": 4, "cols": 4, "cells": cells,
                                                      "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}}).json()["id"]
        cc = {f"{t}{b}": 30 + 5 * t + i % 3 for i, (t, b) in enumerate((t, b) for t in (1, 2, 3, 4) for b in "ABCD")}
        with M.SessionLocal() as s:
            for d, k in (("2026-10-01", 0), ("2026-11-05", 10)):
                s.add(M.Flight(ensaio_id=tid, rotulo=d, data_voo=d, status="processado",
                               resultados={p: {"CC": v + k, "cells": []} for p, v in cc.items()}))
            s.commit()
        campo = [{"id": "h", "rotulo": "Colheita", "data": "2026-12-01", "vars": ["TCH", "ATR"],
                  "valores": {p: {"TCH": 2 * v + 10, "ATR": 130 + (v % 4)} for p, v in cc.items()}}]
        c.put(f"/api/ensaios/{tid}", json={"campo": campo, "ficha": {"data_instalacao": "2026-08-02", "responsavel": "Fulano"}})
        o = c.get(f"/api/ensaios/{tid}/relatorio/opcoes").json()
        assert {"CC", "TCH", "ATR", "TAH"} <= {v["k"] for v in o["disponiveis"]}
        r = c.get(f"/api/ensaios/{tid}/relatorio.html", params=[("vars", "CC"), ("vars", "TCH"), ("vars", "TAH"), ("teste", "scottknott")])
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        h = r.text
        assert "Laudo &lt;teste&gt;" in h and "<teste>" not in h
        assert "60 DA1A" in h and "95 DA1A" in h  # dias após a instalação
        assert "Siglas usadas neste relatório" in h and "Toneladas de cana por hectare" in h
        assert "IR (%)" in h and "CV (%)" in h and "Scott-Knott" in h and "Fulano" in h
        assert "Correlação entre drone e campo" in h and "Conclusões" in h
        assert "Escreva aqui" not in h and "T2 – Produto 2" in h and "houve diferença entre os tratamentos" in h
        s = c.get(f"/api/ensaios/{tid}/relatorio.html", params={"formato": "slides"}).text
        assert 'class="slides"' in s and "landscape" in s
        vazio = c.post("/api/ensaios", json={"nome": "Vazio"}).json()["id"]
        assert "Ainda não há voos" in c.get(f"/api/ensaios/{vazio}/relatorio.html").text


def test_link_publico():
    from fastapi.testclient import TestClient as TC

    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        tid = c.post("/api/ensaios", json={"nome": "Público", "ficha": {"responsavel": "Fulano"}}).json()["id"]
        assert c.get(f"/api/ensaios/{tid}/publico").json()["link"] is None
        r = c.post(f"/api/ensaios/{tid}/publico", json={"vars": ["CC"], "teste": "tukey", "alpha": 0.1}).json()
        link = r["link"]
        assert link["caminho"].startswith("/p/") and r["ficha"]["responsavel"] == "Fulano"
        anon = TC(app)
        h = anon.get(link["caminho"] + "/relatorio")
        assert h.status_code == 200 and "Público" in h.text and " contenteditable>" not in h.text and "noindex" in h.text
        # o link abre o mapa interativo (o visualizador do sistema em modo cliente), com os dados pela API pública
        m = anon.get(link["caminho"])
        assert m.status_code == 200 and "window.FD_PUB" in m.text and '<base href="/">' in m.text
        tok_p = link["caminho"].split("/")[-1]
        d = anon.get(f"/api/p/{tok_p}/ensaio").json()
        assert d["nome"] == "Público" and "publico" not in d["ficha"]
        assert anon.get(f"/api/p/{tok_p}/voos/999999/previa.png").status_code == 404
        assert anon.get(f"/api/p/{'y' * 24}/ensaio").status_code == 404
        assert anon.get("/p/" + "x" * 24).status_code == 404 and anon.get("/p/curto").status_code == 404
        # atualizar as opções mantém o mesmo endereço
        assert c.post(f"/api/ensaios/{tid}/publico", json={"vars": ["CC", "NDVI"]}).json()["link"]["caminho"] == link["caminho"]
        c.delete(f"/api/ensaios/{tid}/publico")
        assert anon.get(link["caminho"]).status_code == 404
        # o link exige login para ser criado
        assert anon.post(f"/api/ensaios/{tid}/publico", json={}).status_code == 401


def test_analises_avancadas_no_relatorio_e_no_link():
    """Previsão de TCH, ranking, todos os índices juntos e severidade estimada aparecem no laudo e no link do cliente."""
    import random

    from app import main as M

    rnd = random.Random(3)
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        trts = [{"code": str(i), "sigla": f"T{i}", "nome": f"Produto {i}", "ctrl": i == 1} for i in range(1, 7)]
        cells = [[f"{t}{b}" for t in range(1, 7)] for b in "ABCD"]
        tid = c.post("/api/ensaios", json={"nome": "Avançadas", "tratamentos": trts,
                                           "croqui": {"kind": "frac", "rows": 4, "cols": 6, "cells": cells,
                                                      "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}}).json()["id"]
        res, tch, sev = {}, {}, {}
        for t in range(1, 7):
            for b in "ABCD":
                g = t + rnd.gauss(0, 0.4)
                res[f"{t}{b}"] = {"CC": 50 + 5 * g, "ALT": 1.5 + 0.1 * g + rnd.gauss(0, 0.03), "NDVI": 0.6 + 0.02 * g + rnd.gauss(0, 0.005),
                                  "SINT": 0.2 - 0.02 * g + rnd.gauss(0, 0.003), "cells": []}
                tch[f"{t}{b}"] = {"TCH": 70 + 6 * g + rnd.gauss(0, 1.5), "ATR": 130 + rnd.gauss(0, 2)}
                sev[f"{t}{b}"] = {"SEV": max(0.0, 30 - 4 * g + rnd.gauss(0, 1))}
        with M.SessionLocal() as s:
            s.add(M.Flight(ensaio_id=tid, rotulo="Voo 1", data_voo="2026-10-01", status="processado", resultados=res))
            s.commit()
        campo = [{"id": "d", "rotulo": "Estria vermelha", "data": "2026-10-03", "vars": ["SEV"], "valores": sev},
                 {"id": "h", "rotulo": "Colheita", "data": "2026-12-01", "vars": ["TCH", "ATR"], "valores": tch}]
        c.put(f"/api/ensaios/{tid}", json={"campo": campo})
        h = c.get(f"/api/ensaios/{tid}/relatorio.html", params=[("vars", "CC")]).text
        for txt in ("Previsão de produtividade pelo drone", "Ranking dos tratamentos", "Todos os índices juntos", "Biplot tratamento",
                    "Severidade de doença estimada pelo drone", "Conclusões"):
            assert txt in h, txt
        link = c.post(f"/api/ensaios/{tid}/publico", json={"vars": ["CC"]}).json()["link"]
        anon = TestClient(app)
        d = anon.get(f"/api/p/{link['token']}/ensaio").json()
        assert {a["k"] for a in d["publico"]["analises"]} == {"previsao", "selecao", "multivariada", "biplot", "calibracao"}
        a = anon.get(f"{link['caminho']}/analises")
        assert a.status_code == 200 and "Severidade de doença estimada" in a.text and "Tabela 1." in a.text
        assert "Conclusões" not in a.text and "Ficha do ensaio" not in a.text
        # o relatório do link mostra a severidade de campo mesmo com o link criado só com CC
        r = anon.get(f"{link['caminho']}/relatorio").text
        assert "everidade" in r and "Severidade de doença estimada pelo drone" in r
        # ensaio sem dados: nenhuma análise, e a página explica
        vazio = c.post("/api/ensaios", json={"nome": "Vazio"}).json()["id"]
        lv = c.post(f"/api/ensaios/{vazio}/publico", json={"vars": ["CC"]}).json()["link"]
        assert anon.get(f"/api/p/{lv['token']}/ensaio").json()["publico"]["analises"] == []
        assert "Ainda não há dados suficientes" in anon.get(f"{lv['caminho']}/analises").text


def test_laudo_em_pdf():
    from app import main as M

    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        trts = [{"code": str(i), "sigla": f"T{i}", "nome": f"Produto {i}", "ctrl": i == 1} for i in range(1, 4)]
        cells = [[f"{t}{b}" for t in (1, 2, 3)] for b in "ABC"]
        tid = c.post("/api/ensaios", json={"nome": "Laudo PDF ção", "tratamentos": trts,
                                           "croqui": {"kind": "frac", "rows": 3, "cols": 3, "cells": cells,
                                                      "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}}).json()["id"]
        with M.SessionLocal() as s:
            s.add(M.Flight(ensaio_id=tid, rotulo="v", data_voo="2026-10-01", status="processado",
                           resultados={p: {"CC": 30 + 5 * int(p[0]) + (ord(p[1]) % 3)} for row in cells for p in row}))
            s.commit()
        r = c.get(f"/api/ensaios/{tid}/relatorio.pdf", params=[("vars", "CC")])
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-"
        assert "Laudo - Laudo PDF cao.pdf" in r.headers["content-disposition"]
        link = c.post(f"/api/ensaios/{tid}/publico", json={"vars": ["CC"]}).json()["link"]
        anon = TestClient(app)
        assert 'href="relatorio.pdf"' in anon.get(f"{link['caminho']}/relatorio").text
        rp = anon.get(f"{link['caminho']}/relatorio.pdf")
        assert rp.status_code == 200 and rp.content[:5] == b"%PDF-"
        c.delete(f"/api/ensaios/{tid}/publico")
        assert anon.get(f"{link['caminho']}/relatorio.pdf").status_code == 404


def test_nomes_curtos_e_quase_constante():
    from app.relatorio import nomes_curtos, quase_constante, trt_txt
    b = "Fipronil 250 g/ha + Opera 500 mL/ha"
    trts = [{"code": "1", "nome": f"TESTEMUNHA: {b}", "ctrl": True}, {"code": "2", "nome": f"ICL: {b} + Longevus 5.000 mL/ha"},
            {"code": "3", "nome": f"CAR BIO: {b} + Condiciona 5.000 mL/ha"}]
    c = nomes_curtos(trts)
    assert c == {"1": "Testemunha", "2": "Longevus", "3": "Condiciona"}
    assert trt_txt({"code": "2", "sigla": "T2"}, c) == "T2 – Longevus"
    assert quase_constante([0] * 17 + [0.7, 1.4, 2.6]) and not quase_constante([1, 2, 3, 4, 5, 0, 0])


def test_sem_diferenca_sem_ranking():
    """Nada significativo: sem ranking/biplot (a ordem seria acaso), correlação resumida e conclusão sem rascunho."""
    from app import main as M

    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        trts = [{"code": str(i), "sigla": f"T{i}", "nome": f"Base + Produto {i}", "ctrl": i == 1} for i in range(1, 5)]
        cells = [[f"{t}{b}" for t in (1, 2, 3, 4)] for b in "ABCD"]
        tid = c.post("/api/ensaios", json={"nome": "Sem diferença", "tratamentos": trts,
                                           "croqui": {"kind": "frac", "rows": 4, "cols": 4, "cells": cells,
                                                      "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}}).json()["id"]
        ruido = [3, -2, 5, -4, 1, 4, -3, -1, 2, -5, 0, 3, -2, 1, -4, 2]
        ps = [f"{t}{b}" for t in (1, 2, 3, 4) for b in "ABCD"]
        with M.SessionLocal() as s:
            s.add(M.Flight(ensaio_id=tid, rotulo="v", data_voo="2026-11-05", status="processado",
                           resultados={p: {"CC": 50 + ruido[i], "ExGveg": 0.33 + ruido[(i * 7) % 16] / 1000,
                                           "FALHA": 2.0 if i == 5 else 0.0, "cells": []} for i, p in enumerate(ps)}))
            s.commit()
        campo = [{"id": "a", "rotulo": "30 DAP", "data": "2026-10-01", "vars": ["PERF"],
                  "valores": {p: {"PERF": 10 + ruido[(i * 5) % 16] / 3} for i, p in enumerate(ps)}}]
        c.put(f"/api/ensaios/{tid}", json={"campo": campo, "ficha": {"data_instalacao": "2026-09-01"}})
        h = c.get(f"/api/ensaios/{tid}/relatorio.html", params={"teste": "scottknott", "alpha": 0.05}).text
        assert "Ranking dos tratamentos" not in h and "Biplot" not in h and "Ajuste dos modelos" not in h
        assert ("Nenhuma foi significativa" in h or "Ela não foi significativa" in h) and "não diferiram entre si nem da testemunha" in h
        assert "Escreva aqui" not in h and "Foi realizado 1 voo" in h
