"""Croqui próprio de uma data (croqui["por_voo"]): só aquela data usa os cantos ajustados; as outras usam o padrão."""
import numpy as np
from rasterio.warp import transform as warp_transform

from app.geometry import croqui_do_voo
from tests.test_alinhamento import TMP, X0, Y0, _envia, client, make_tif  # noqa: F401 - client é fixture


def _cantos(dx=0.0):
    xs = [X0 + 10 + dx, X0 + 50 + dx, X0 + 50 + dx, X0 + 10 + dx]
    ys = [Y0 - 10, Y0 - 10, Y0 - 50, Y0 - 50]
    lon, lat = warp_transform("EPSG:32722", "EPSG:4326", xs, ys)
    return [[a, b] for a, b in zip(lon, lat)]


def test_croqui_do_voo():
    cq = {"corners": [[0, 0], [1, 0], [1, 1], [0, 1]], "rows": 1, "cols": 1, "por_voo": {"7": [[2, 2], [3, 2], [3, 3], [2, 3]]}}
    assert croqui_do_voo(cq, 7)["corners"][0] == [2.0, 2.0]
    assert croqui_do_voo(cq, 8)["corners"] == cq["corners"]
    assert cq["corners"][0] == [0, 0]  # não altera o croqui salvo
    assert croqui_do_voo({**cq, "por_voo": {"7": [[1, 2]]}}, 7)["corners"] == cq["corners"]  # inválido: usa o padrão


def _medias(client, fid, k):
    res = client.get(f"/api/voos/{fid}").json().get("resultados") or {}
    return {pid: v[k] for pid, v in res.items() if isinstance(v, dict) and v.get(k) is not None}


def test_processa_com_croqui_da_data(client):
    trts = [{"code": "1", "sigla": "A", "nome": "A", "ctrl": True}, {"code": "2", "sigla": "B", "nome": "B"}]
    tid = client.post("/api/ensaios", json={"nome": "Croqui por data", "tratamentos": trts}).json()["id"]
    croqui = {"kind": "lonlat", "corners": _cantos(), "rows": 2, "cols": 2, "margin": 0, "gx": 1, "gy": 1,
              "cells": [["1A", "2A"], ["2B", "1B"]]}
    assert client.put(f"/api/ensaios/{tid}", json={"croqui": croqui}).status_code == 200
    p1, p2 = TMP / "cd1.tif", TMP / "cd2.tif"
    make_tif(p1)
    make_tif(p2, dx=7.0)  # a 2ª data saiu 7 m para leste (GPS)
    f1, f2 = _envia(client, tid, p1, "30 DAP"), _envia(client, tid, p2, "60 DAP")
    for f in (f1, f2):
        assert client.post(f"/api/ensaios/{tid}/processar?voo={f['id']}").status_code in (200, 202)
    m1 = _medias(client, f1["id"], "ExG")
    errado = _medias(client, f2["id"], "ExG")
    assert m1 and errado

    # croqui próprio só na 2ª data, movido junto com a imagem
    croqui["por_voo"] = {str(f2["id"]): _cantos(7.0)}
    assert client.put(f"/api/ensaios/{tid}", json={"croqui": croqui}).status_code == 200
    assert client.post(f"/api/ensaios/{tid}/processar?voo={f2['id']}").status_code in (200, 202)
    certo = _medias(client, f2["id"], "ExG")
    d_errado = np.mean([abs(errado[k] - m1[k]) for k in m1])
    d_certo = np.mean([abs(certo[k] - m1[k]) for k in m1])
    assert d_certo < d_errado / 3, (d_certo, d_errado)
    # a 1ª data continua com o croqui padrão
    assert client.post(f"/api/ensaios/{tid}/processar?voo={f1['id']}").status_code in (200, 202)
    assert _medias(client, f1["id"], "ExG") == m1


def test_qualidade_usa_o_croqui_da_data(client):
    """A cobertura é medida na área do croqui próprio da data, não na do padrão."""
    trts = [{"code": "1", "sigla": "A", "nome": "A", "ctrl": True}, {"code": "2", "sigla": "B", "nome": "B"}]
    tid = client.post("/api/ensaios", json={"nome": "Qualidade por data", "tratamentos": trts}).json()["id"]
    p = TMP / "cq1.tif"
    make_tif(p)
    f = _envia(client, tid, p, "30 DAP")
    croqui = {"kind": "lonlat", "corners": _cantos(500.0), "rows": 2, "cols": 2, "margin": 0, "gx": 1, "gy": 1,
              "cells": [["1A", "2A"], ["2B", "1B"]], "por_voo": {str(f["id"]): _cantos()}}
    assert client.put(f"/api/ensaios/{tid}", json={"croqui": croqui}).status_code == 200
    assert client.post(f"/api/ensaios/{tid}/processar?voo={f['id']}").status_code in (200, 202)
    q = client.get(f"/api/voos/{f['id']}").json()["qualidade"]
    assert q["cobertura_pct"] and q["cobertura_pct"] > 95, q
