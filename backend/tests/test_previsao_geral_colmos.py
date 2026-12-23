"""Textura na previsão, número de colmos pelo drone e previsão de TCH com todos os ensaios."""
import os
import tempfile
from types import SimpleNamespace

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-pg-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import colmos, previsao, previsao_geral as pg  # noqa: E402
from app import main as M  # noqa: E402

T = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in range(1, 6)]
PLOTS = [SimpleNamespace(id=f"{t['code']}{b}", bloco=b, trt=t) for t in T for b in "ABCD"]
MB = ["CC", "ALT"]


def _parcelas(rng, peso_tex=0.0, desvio=0.0, ruido=2.0):
    X, Y = {}, {}
    for p in PLOTS:
        cc, alt, tex = rng.uniform(50, 90) + desvio, rng.uniform(1.5, 3.0), rng.uniform(5, 30)
        X[p.id] = {"CC": cc, "ALT": alt, "VOL": cc / 100 * alt, "ExGveg": .2 + rng.normal(0, .01), "TEX_CON": tex, "ESTANDE": 6600.0}
        Y[p.id] = {"TCH": 10 + 0.8 * cc + 10 * alt + peso_tex * tex + rng.normal(0, ruido), "COLMOS": 2 + 0.12 * cc + rng.normal(0, .3)}
    return X, Y


def test_textura_entra_so_quando_ajuda():
    X, Y = _parcelas(np.random.default_rng(1), peso_tex=1.5)
    r = previsao.prever(PLOTS, X, Y, [*MB, "TEX_CON"], "TCH")
    assert r["escolhido"].endswith("_tex") and r["textura"]["usada"] and r["textura"]["RMSE_com"] < r["textura"]["RMSE_sem"]
    X, Y = _parcelas(np.random.default_rng(1))
    r = previsao.prever(PLOTS, X, Y, [*MB, "TEX_CON"], "TCH")
    sem = previsao.prever(PLOTS, X, Y, MB, "TCH")
    assert not r["textura"]["usada"] and "textura" not in sem
    # os modelos sem textura não mudam porque ela foi marcada
    assert {m["modelo"]: m["RMSE"] for m in sem["modelos"]}.items() <= {m["modelo"]: m["RMSE"] for m in r["modelos"]}.items()


def test_colmos_estima_parcelas_nao_contadas():
    X, Y = _parcelas(np.random.default_rng(2))
    contadas = {k: v for k, v in Y.items() if k[1] in "ABC"}
    r = colmos.estimar(PLOTS, X, contadas, "COLMOS", T, {"espacamento": "1,5"}, 3)
    assert r["confiavel"] and r["contadas"] == 15 and len(r["previsto"]) == 20
    assert abs(r["por_ha"] - 10000 / 1.5) < 1e-6
    assert np.mean([abs(r["previsto"][k] - Y[k]["COLMOS"]) for k in Y if k[1] == "D"]) < 1
    rng = np.random.default_rng(3)
    ruim = {k: {"COLMOS": rng.uniform(8, 14)} for k in X}
    r = colmos.estimar(PLOTS, X, ruim, "COLMOS", T, None, 40)
    assert not r["confiavel"] and "previsto" not in r and "analise" not in r
    assert any("40 dias" in a for a in r["avisos"])


def _treino(rng, n, **k):
    out = []
    for i in range(n):
        X, Y = _parcelas(rng, desvio=rng.uniform(-15, 5), **k)
        out.append({"id": i, "nome": f"E{i}", "linhas": pg.linhas(PLOTS, X, Y, "TCH"), "dif": None})
    return out


def test_previsao_geral():
    rng = np.random.default_rng(5)
    novo, obs = _parcelas(rng)
    r = pg.prever(_treino(rng, 2), novo, PLOTS, T)
    assert "pelo menos 3" in r["erro"]
    r = pg.prever(_treino(rng, 5), novo, PLOTS, T, obs=obs)
    assert r["erro"] is None and r["util"] and len(r["previsto"]) == 20 and len(r["ensaios"]) == 5
    assert r["conferencia"]["RMSE"] < 5 and "TEX_CON" not in r["variaveis"]
    # TCH sem relação com o drone: não mostra previsão
    tr = _treino(rng, 5)
    for t in tr:
        t["linhas"] = [(m, float(rng.normal(90, 12))) for m, _ in t["linhas"]]
    r = pg.prever(tr, novo, PLOTS, T)
    if not r["util"]:
        assert "previsto" not in r


def test_escolher_voo():
    F = lambda i, d: SimpleNamespace(id=i, data_voo=d)  # noqa: E731
    voos, ficha = [F(1, "2026-03-01"), F(2, "2026-08-01"), F(3, "2026-12-20")], {"data_instalacao": "2026-01-01"}
    assert pg.escolher_voo(voos, ficha, 65, "2026-12-01")[0].id == 1
    assert pg.escolher_voo(voos, {}, 65, "2026-12-01")[0].id == 2  # sem idade: último antes da colheita
    assert pg.escolher_voo(voos[2:], ficha, None, "2026-12-01") == (None, None)


def test_rotas():
    rng = np.random.default_rng(7)
    cells = [[f"{t}{b}" for t in range(1, 6)] for b in "ABCD"]
    cq = {"rows": 4, "cols": 5, "cells": cells, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}
    with TestClient(M.app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        ens = []
        for i in range(5):
            X, Y = _parcelas(rng, desvio=-3 * i)
            campo = [] if i == 4 else [{"id": "a1", "rotulo": "Colheita", "data": "2026-10-01", "vars": ["TCH", "COLMOS"], "valores": Y}]
            tid = c.post("/api/ensaios", json={"nome": f"PG{i}", "tratamentos": T, "croqui": cq}).json()["id"]
            assert c.put(f"/api/ensaios/{tid}", json={"campo": campo}).status_code == 200
            with M.SessionLocal() as s:
                f = M.Flight(ensaio_id=tid, rotulo="200 DAP", data_voo="2026-09-28", status="processado", resultados=X)
                s.add(f)
                s.commit()
                ens.append((tid, f.id))
        novo, voo = ens[4]
        r = c.get(f"/api/ensaios/{novo}/previsao-geral", params={"voo": voo}).json()
        meus = {x["id"]: x for x in r["lista"]}
        assert r["erro"] is None and all(meus[t]["usado"] for t, _ in ens[:4]) and len(r["previsto"]) == 20
        r = c.get(f"/api/ensaios/{novo}/previsao-geral", params={"voo": voo, "fora": [ens[0][0]]}).json()
        assert next(x for x in r["lista"] if x["id"] == ens[0][0])["motivo"] == "desmarcado"
        assert c.get(f"/api/ensaios/{novo}/previsao-geral", params={"voo": ens[0][1]}).status_code == 404
        r = c.get(f"/api/ensaios/{ens[0][0]}/colmos", params={"aval": "a1"}).json()
        assert r["confiavel"] and r["dias"] == 3 and r["voo"]["id"] == ens[0][1]
        assert c.get(f"/api/ensaios/{ens[0][0]}/colmos", params={"aval": "a1", "alvo": "TCH"}).status_code == 400
