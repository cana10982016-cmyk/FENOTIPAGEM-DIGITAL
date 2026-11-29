"""Falhas por hectare, nº de falhas, estande, classes de Stolf e aviso de resolução grossa."""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-falhas-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import avancadas, raster  # noqa: E402
from app.main import app  # noqa: E402

from test_avaliacoes import INFO, TRTS, _run  # noqa: E402


@pytest.fixture(scope="module")
def res():
    return _run()[1]


def test_metricas_de_falha(res):
    for pid, v in res.items():
        assert v["FALHA_MHA"] == pytest.approx(v["FALHA"] / 100 * 10000 / 1.5, rel=1e-6)
        assert v["ESTANDE"] + v["FALHA_MHA"] == pytest.approx(10000 / 1.5, rel=1e-6)
        assert v["FALHA_N"] == pytest.approx(v["n_falhas"] / v["linha_m"] * 100)
        assert sum(v["falha_classes"].values()) == pytest.approx(v["falha_m"], abs=0.05)
        assert v["stolf"] == next(r for lim, r in raster.STOLF if v["FALHA"] <= lim)
    # o exemplo sorteia falhas de 0,6 a 1,5 m (algumas se juntam): no conjunto, a maior parte cai nas classes curtas
    curtas = sum(v["falha_classes"]["0,5–1 m"] + v["falha_classes"]["1–2 m"] for v in res.values())
    assert curtas >= 0.6 * sum(v["falha_m"] for v in res.values())


def test_aviso_de_resolucao():
    assert avancadas.aviso_gsd_falhas(0.015) == ""
    assert "1,5 m" in avancadas.aviso_gsd_falhas(0.03)


def test_pagina_de_falhas_no_laudo(res):
    from app import main as M
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        cells = INFO["layout"]
        tid = c.post("/api/ensaios", json={"nome": "Falhas", "tratamentos": TRTS, "ajustes": {"espac_m": 1.5, "falha_min_m": 0.5},
                                           "croqui": {"kind": "frac", "rows": 4, "cols": 6, "cells": cells,
                                                      "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}}).json()["id"]
        with M.SessionLocal() as s:
            s.add(M.Flight(ensaio_id=tid, rotulo="Voo 1", data_voo="2026-10-01", status="processado", gsd_m=0.03, resultados=res))
            s.commit()
        h = c.get(f"/api/ensaios/{tid}/relatorio.html").text
        assert "Falhas de plantio e estande" in h and "Plantio (Stolf)" in h and "podem não ser detectadas" in h
        link = c.post(f"/api/ensaios/{tid}/publico", json={"vars": ["FALHA"]}).json()["link"]
        d = TestClient(app).get(f"/api/p/{link['token']}/ensaio").json()
        assert "falhas" in {a["k"] for a in d["publico"]["analises"]}
