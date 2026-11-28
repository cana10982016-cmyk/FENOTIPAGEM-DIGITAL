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
        assert "IR (%)" in h and "CV (%)" in h and "Scott-Knott" in h and "Fulano" in h
        assert "Correlação entre drone e campo" in h and "Conclusões" in h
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
