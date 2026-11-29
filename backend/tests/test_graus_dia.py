"""Graus-dia acumulados da ficha de clima como eixo de tempo."""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-gd-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from datetime import date, timedelta  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import clima  # noqa: E402
from app.main import app  # noqa: E402


def _clima(ini="2026-08-01", n=120, tx=30.0, tn=18.0, pular=()):
    d0 = date.fromisoformat(ini)
    return {"fonte": "teste", "dias": [{"d": (d0 + timedelta(days=i)).isoformat(), "chuva": 0, "tmax": tx, "tmin": tn}
                                       for i in range(n) if i not in pular]}


def test_soma_e_limites():
    cl = _clima()
    assert clima.graus_dia(cl, "2026-08-01", "2026-08-11") == pytest.approx(10 * (24 - 12))
    assert clima.graus_dia(cl, "2026-08-01", "2026-08-01") == 0
    assert clima.graus_dia(_clima(tx=40, tn=20), "2026-08-01", "2026-08-11") == pytest.approx(10 * ((35 + 20) / 2 - 12))
    assert clima.graus_dia(_clima(tx=14, tn=6), "2026-08-01", "2026-08-11") == 0  # frio: abaixo da base não soma
    # falta de 1 dia em 20 é compensada; faltando muito, não calcula
    assert clima.graus_dia(_clima(pular={5}), "2026-08-01", "2026-08-21") == pytest.approx(20 * 12)
    assert clima.graus_dia(_clima(pular=set(range(3, 10))), "2026-08-01", "2026-08-21") is None
    assert clima.graus_dia(cl, "2026-08-01", "2027-08-01") is None  # sem clima para a data
    assert clima.tbase({"tbase": "10,5"}) == 10.5 and clima.tbase({}) == clima.TB_PADRAO


def test_graus_dia_no_ensaio_e_no_laudo():
    from app import main as M
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        trts = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in range(1, 4)]
        cells = [[f"{t}{b}" for t in (1, 2, 3)] for b in "ABC"]
        tid = c.post("/api/ensaios", json={"nome": "GD", "tratamentos": trts,
                                           "croqui": {"kind": "frac", "rows": 3, "cols": 3, "cells": cells,
                                                      "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}}).json()["id"]
        with M.SessionLocal() as s:
            for d, k in (("2026-09-01", 0), ("2026-10-01", 10)):
                s.add(M.Flight(ensaio_id=tid, rotulo=d, data_voo=d, status="processado",
                               resultados={p: {"CC": 30 + 5 * int(p[0]) + k + (ord(p[1]) % 3)} for row in cells for p in row}))
            s.commit()
        t = c.put(f"/api/ensaios/{tid}", json={"ficha": {"data_instalacao": "2026-08-01", "clima": _clima()}}).json()
        g = t["graus_dia"]
        assert g["tb"] == 12 and sorted(g["voos"].values()) == [31 * 12, 61 * 12]
        h = c.get(f"/api/ensaios/{tid}/relatorio.html", params=[("vars", "CC")]).text
        assert "Graus-dia" in h and "372 GD" in h and "732 GD" in h and "temperatura base de 12 °C" in h
