"""Severidade de doença: índices de sintoma avermelhado e textura do dossel, e calibração drone → campo."""
import os
import tempfile

import numpy as np

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-doenca-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app import calibracao, raster  # noqa: E402
from app.main import app  # noqa: E402


def _parcela(sev: float, seed: int = 0):
    """Faixas de folha verde (40 px) separadas por solo avermelhado (20 px); estrias vermelhas de 1 px na folha."""
    rng = np.random.default_rng(seed)
    H, W = 120, 120
    R = np.full((H, W), 150.0)
    G = np.full((H, W), 100.0)
    B = np.full((H, W), 70.0)  # solo (latossolo, avermelhado)
    folha = (np.arange(W) % 60) < 40
    folha = np.broadcast_to(folha, (H, W)).copy()
    R[folha], G[folha], B[folha] = 60, 140, 45
    estria = folha & (rng.random((H // 10 + 1, W)) < sev).repeat(10, axis=0)[:H]
    estria &= np.roll(folha, 2, axis=1) & np.roll(folha, -2, axis=1)  # dentro da folha, não na borda
    R[estria], G[estria], B[estria] = 130, 70, 45
    return R, G, B, estria


def test_sintoma_ignora_solo_e_cresce_com_a_doenca():
    out = []
    for sev in (0.0, 0.05, 0.15):
        R, G, B, estria = _parcela(sev)
        can, les = raster.symptom_masks(R, G, B, 0.05, 5)
        r = raster.pixel_indices(R.ravel(), G.ravel(), B.ravel(), 0.05, can=can.ravel(), les=les.ravel())
        tx = raster.glcm_textura(G, can)
        out.append((r, tx, estria.sum() / can.sum() * 100))
    sadia = out[0][0]
    assert sadia["SINT"] < 0.5  # o solo entre as linhas não conta como sintoma
    assert out[0][0]["SINT"] < out[1][0]["SINT"] < out[2][0]["SINT"]
    assert abs(out[2][0]["SINT"] - out[2][2]) < 2  # estima bem a área com estria quando ela é visível
    assert out[0][0]["GRVI"] > out[1][0]["GRVI"] > out[2][0]["GRVI"]
    assert out[0][0]["ExR"] < out[2][0]["ExR"]
    assert out[0][1]["TEX_CON"] < out[2][1]["TEX_CON"] and out[0][1]["TEX_HOM"] > out[2][1]["TEX_HOM"]
    # média ponderada pelos pixels do dossel ao juntar as células da grade
    m = raster._merge([out[0][0], out[2][0]])
    assert abs(m["SINT"] - (out[0][0]["SINT"] + out[2][0]["SINT"]) / 2) < 0.5


class _P:
    def __init__(self, i, t):
        self.id, self.trt = i, {"code": str(t)}


def test_calibracao_escolhe_indice_e_estima_parcelas_sem_nota():
    rng = np.random.default_rng(3)
    plots = [_P(f"{t}{b}", t) for t in range(1, 7) for b in "ABCD"]
    sev = {p.id: 2 + 3 * int(p.trt["code"]) + rng.normal(0, 1) for p in plots}
    X = {p.id: {"GRVI": 0.40 - 0.01 * sev[p.id] + rng.normal(0, 0.005), "CC": 60 + rng.normal(0, 5)} for p in plots}
    Y = {p.id: {"SEV": sev[p.id]} for p in plots[:18]}  # 6 parcelas sem nota de campo
    out = calibracao.calibrar(X, Y, "SEV", ["GRVI", "CC"], plots)
    assert out["ranking"][0]["var"] == "GRVI" and out["ranking"][0]["r"] < -0.9
    assert out["modelo"]["vars"] == ["GRVI"] and out["modelo"]["R2cv"] > 0.8
    assert len(out["estimativas"]) == 24 and sum(e["obs"] is None for e in out["estimativas"]) == 6
    erro = [abs(e["est"] - sev[e["id"]]) for e in out["estimativas"] if e["obs"] is None]
    assert max(erro) < 3


def test_endpoint_calibracao():
    from app import main as M

    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        trts = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in range(1, 5)]
        cells = [[f"{t}{b}" for t in (1, 2, 3, 4)] for b in "ABCD"]
        tid = c.post("/api/ensaios", json={"nome": "Estria", "tratamentos": trts,
                                           "croqui": {"rows": 4, "cols": 4, "cells": cells, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}}).json()["id"]
        sint = {f"{t}{b}": 12 - 2 * t + 0.3 * i for i, (t, b) in enumerate((t, b) for t in (1, 2, 3, 4) for b in "ABCD")}
        with M.SessionLocal() as s:
            f = M.Flight(ensaio_id=tid, rotulo="Doença", status="processado", gsd_m=0.03,
                         resultados={k: {"SINT": v, "GRVI": 0.3 - v / 100, "cells": []} for k, v in sint.items()})
            s.add(f)
            s.commit()
            fid = f.id
        campo = [{"id": "d", "rotulo": "Estria", "doenca": "Estria vermelha", "vars": ["SEV"],
                  "valores": {k: {"SEV": str(1.5 * v + 1).replace(".", ",")} for k, v in sint.items()}}]
        assert c.put(f"/api/ensaios/{tid}", json={"campo": campo}).json()["campo"][0]["doenca"] == "Estria vermelha"
        D = c.get(f"/api/ensaios/{tid}/calibracao", params={"fx": f"v{fid}", "fy": "cd", "alvo": "SEV"}).json()
        assert D["gsd_m"] == 0.03 and D["modelo"]["R2cv"] > 0.99 and len(D["estimativas"]) == 16
        A = c.get(f"/api/ensaios/{tid}/estatistica", params={"aval": "d", "indice": "SEV"}).json()
        assert A["P"] < 0.01
        h = c.get(f"/api/ensaios/{tid}/relatorio.html").text
        assert "Severidade de doença" in h and "a menor média" in h
