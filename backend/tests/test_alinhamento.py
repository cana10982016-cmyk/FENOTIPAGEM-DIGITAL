"""Alinhamento entre datas: mede o deslocamento do GPS entre dois ortomosaicos e corrige a georreferência."""
import os
import tempfile
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as warp_transform
from scipy import ndimage

TMP = Path(tempfile.mkdtemp(prefix="fenotipagem-alinha-"))
os.environ.setdefault("DATA_DIR", str(TMP / "dados"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")
os.environ.setdefault("SECRET_KEY", "chave-de-teste-com-mais-de-32-caracteres")

from fastapi.testclient import TestClient  # noqa: E402

from app import alinhamento  # noqa: E402
from app.main import app  # noqa: E402

GSD = 0.05
X0, Y0 = 243000.0, 7531000.0  # UTM 22S
W = H = 1200  # 60 m × 60 m


def _cena(seed=3):
    """Solo com manchas, carreador e linhas de cana (1,5 m), igual nas duas datas."""
    rng = np.random.default_rng(seed)
    base = ndimage.gaussian_filter(rng.random((H, W)), 6)
    base = (base - base.min()) / (base.max() - base.min())
    yy, xx = np.mgrid[0:H, 0:W]
    linhas = (np.sin(2 * np.pi * (xx * GSD) / 1.5) > 0.3) & (yy > 150) & (yy < 1050)
    linhas &= rng.random((H, W)) > 0.15
    carreador = (np.abs(yy - 100) < 30) | (np.abs(xx - 80) < 25)
    return base, linhas, carreador


def make_tif(path, dx=0.0, dy=0.0, cresceu=False, seed_ruido=0):
    base, linhas, carreador = _cena()
    rng = np.random.default_rng(seed_ruido)
    img = np.zeros((3, H, W), "float32")
    for b, (s0, s1) in enumerate(((120, 180), (90, 130), (60, 100))):
        img[b] = s0 + (s1 - s0) * base
    veg = ndimage.binary_dilation(linhas, iterations=4 if cresceu else 0) if cresceu else linhas
    for b, v in enumerate((60, 150 if not cresceu else 135, 50)):
        img[b][veg] = v
    for b, v in enumerate((200, 190, 170)):
        img[b][carreador] = v
    img += rng.normal(0, 6, img.shape)
    with rasterio.open(path, "w", driver="GTiff", width=W, height=H, count=3, dtype="uint8", crs="EPSG:32722",
                       transform=from_origin(X0 + dx, Y0 + dy, GSD, GSD)) as d:
        d.write(np.clip(img, 0, 255).astype("uint8"))


def corners_lonlat():
    xs = [X0 + 10, X0 + 50, X0 + 50, X0 + 10]
    ys = [Y0 - 10, Y0 - 10, Y0 - 50, Y0 - 50]
    lon, lat = warp_transform("EPSG:32722", "EPSG:4326", xs, ys)
    return [[a, b] for a, b in zip(lon, lat)]


def test_estimar_deslocamento():
    ref, mov = TMP / "ref.tif", TMP / "mov.tif"
    make_tif(ref)
    make_tif(mov, dx=2.4, dy=-1.1, cresceu=True, seed_ruido=1)
    r = alinhamento.estimar(ref, mov)
    assert abs(r["dx_m"] + 2.4) < 0.1 and abs(r["dy_m"] - 1.1) < 0.1, r
    assert r["confianca"] >= alinhamento.CONF_MIN
    alinhamento.deslocar(mov, r["dx_m"], r["dy_m"])
    with rasterio.open(mov) as s:
        assert abs(s.transform.c - X0) < 0.1 and abs(s.transform.f - Y0) < 0.1


def test_ruido_nao_alinha():
    ref, ruido = TMP / "ref2.tif", TMP / "ruido.tif"
    make_tif(ref)
    with rasterio.open(ruido, "w", driver="GTiff", width=W, height=H, count=3, dtype="uint8", crs="EPSG:32722",
                       transform=from_origin(X0, Y0, GSD, GSD)) as d:
        d.write(np.random.default_rng(9).integers(0, 255, (3, H, W)).astype("uint8"))
    r = alinhamento.estimar(ref, ruido)
    assert r["confianca"] < alinhamento.CONF_MIN or max(abs(r["dx_m"]), abs(r["dy_m"])) > alinhamento.MAX_DESLOC_M


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={"email": "admin@teste.com", "senha": "senha-teste"})
        assert r.status_code == 200, r.text
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        yield c


def _envia(client, tid, path, rot):
    with path.open("rb") as fh:
        r = client.post(f"/api/ensaios/{tid}/voos", files={"arquivo": (path.name, fh, "image/tiff")}, data={"rotulo": rot})
    assert r.status_code == 201, r.text
    return client.get(f"/api/voos/{r.json()['id']}").json()


def test_fluxo_alinhamento(client):
    trts = [{"code": "1", "sigla": "A", "nome": "A", "ctrl": True}, {"code": "2", "sigla": "B", "nome": "B"}]
    tid = client.post("/api/ensaios", json={"nome": "Alinhar", "tratamentos": trts}).json()["id"]
    croqui = {"kind": "lonlat", "corners": corners_lonlat(), "rows": 2, "cols": 2, "margin": 0, "gx": 1, "gy": 1,
              "cells": [["1A", "2A"], ["2B", "1B"]]}
    assert client.put(f"/api/ensaios/{tid}", json={"croqui": croqui}).status_code == 200
    p1, p2, p3 = TMP / "d1.tif", TMP / "d2.tif", TMP / "d3.tif"
    make_tif(p1)
    make_tif(p2, dx=-3.0, dy=1.6, cresceu=True, seed_ruido=2)
    f1 = _envia(client, tid, p1, "30 DAP")
    f2 = _envia(client, tid, p2, "60 DAP")
    assert f1["status"] == "processado" and f2["status"] == "processado"
    lim_antes = f2["limites"]

    # sem referência: o voo novo fica onde o GPS mandou
    assert f2["alinhamento"] is None
    r = client.post(f"/api/ensaios/{tid}/alinhar", json={"ref": f1["id"]})
    assert r.status_code == 200, r.text
    f2 = client.get(f"/api/voos/{f2['id']}").json()
    a = f2["alinhamento"]
    assert abs(a["dx_m"] - 3.0) < 0.1 and abs(a["dy_m"] + 1.6) < 0.1, a
    assert f2["status"] == "processado" and f2["limites"] != lim_antes
    assert client.get(f"/api/ensaios/{tid}").json()["ajustes"]["voo_ref"] == f1["id"]

    # voo novo depois da referência escolhida: alinha sozinho
    make_tif(p3, dx=1.2, dy=2.2, cresceu=True, seed_ruido=3)
    f3 = _envia(client, tid, p3, "90 DAP")
    a3 = f3["alinhamento"]
    assert a3 and abs(a3["dx_m"] + 1.2) < 0.1 and abs(a3["dy_m"] + 2.2) < 0.1, a3
    assert f3["status"] == "processado"

    # ajuste manual soma; desfazer volta para o GPS original
    r = client.post(f"/api/voos/{f3['id']}/deslocar", json={"dx_m": 0.5, "dy_m": 0})
    assert r.status_code == 200, r.text
    a3 = client.get(f"/api/voos/{f3['id']}").json()["alinhamento"]
    assert abs(a3["dx_m"] + 0.7) < 0.1 and a3["metodo"] == "manual"
    assert client.delete(f"/api/voos/{f3['id']}/alinhamento").status_code == 200
    f3 = client.get(f"/api/voos/{f3['id']}").json()
    assert f3["alinhamento"]["metodo"] == "desfeito"
    caminho = next(f for f in client.get(f"/api/ensaios/{tid}").json()["voos"] if f["id"] == f3["id"])
    assert caminho["status"] == "processado"


def test_pontos_controle_giro_escala(client):
    from rasterio.transform import Affine
    trts = [{"code": "1", "sigla": "A", "nome": "A", "ctrl": True}, {"code": "2", "sigla": "B", "nome": "B"}]
    tid = client.post("/api/ensaios", json={"nome": "Pontos", "tratamentos": trts}).json()["id"]
    croqui = {"kind": "lonlat", "corners": corners_lonlat(), "rows": 2, "cols": 2, "margin": 0, "gx": 1, "gy": 1,
              "cells": [["1A", "2A"], ["2B", "1B"]]}
    client.put(f"/api/ensaios/{tid}", json={"croqui": croqui})
    p1, p2 = TMP / "pc1.tif", TMP / "pc2.tif"
    make_tif(p1)
    make_tif(p2, cresceu=True, seed_ruido=4)
    ref_tr = from_origin(X0, Y0, GSD, GSD)
    # 2ª data girada 1,5°, esticada 0,6 % e deslocada (como um ODM sem pontos de controle)
    mov_tr = Affine.translation(1.8, -0.9) * Affine.translation(X0 + 30, Y0 - 30) * Affine.rotation(1.5) * Affine.scale(1.006) \
        * Affine.translation(-X0 - 30, -Y0 + 30) * ref_tr
    with rasterio.open(p2, "r+") as d:
        d.transform = mov_tr
    f1 = _envia(client, tid, p1, "ref")
    f2 = _envia(client, tid, p2, "data 2")
    # pontos marcados na referência (cantos de carreador, árvore...): 4 pixels espalhados
    pix = [(100, 100), (1100, 120), (150, 1100), (1050, 1080)]
    pcs, cliques = [], {}
    for i, (c, r) in enumerate(pix):
        x, y = ref_tr * (c, r)
        lon, lat = warp_transform("EPSG:32722", "EPSG:4326", [x], [y])
        pcs.append({"id": f"p{i}", "nome": f"P{i + 1}", "lon": lon[0], "lat": lat[0], "medido": False})
        xm, ym = mov_tr * (c, r)
        lo, la = warp_transform("EPSG:32722", "EPSG:4326", [xm], [ym])
        cliques[f"p{i}"] = [lo[0], la[0]]
    client.put(f"/api/ensaios/{tid}", json={"ajustes": {"voo_ref": f1["id"], "pontos_controle": pcs}})
    # na referência, pontos que não foram medidos no campo não valem
    assert client.post(f"/api/voos/{f1['id']}/pontos", json={"pontos": cliques}).status_code == 400
    r = client.post(f"/api/voos/{f2['id']}/pontos", json={"pontos": cliques})
    assert r.status_code == 200, r.text
    fit = r.json()
    assert fit["modelo"] == "similar" and fit["rmse_m"] < 0.02 and abs(fit["giro_graus"] + 1.5) < 0.05, fit
    f2 = client.get(f"/api/voos/{f2['id']}").json()
    assert f2["status"] == "processado" and f2["alinhamento"]["metodo"] == "pontos"
    caminho = None
    from app.db import Flight, SessionLocal
    with SessionLocal() as s:
        caminho = s.get(Flight, f2["id"]).caminho
    with rasterio.open(caminho) as d:
        for c, rr in pix:
            a, b = d.transform * (c, rr), ref_tr * (c, rr)
            assert abs(a[0] - b[0]) < 0.03 and abs(a[1] - b[1]) < 0.03
    # desfazer volta exatamente para a posição do GPS
    assert client.delete(f"/api/voos/{f2['id']}/alinhamento").status_code == 200
    with rasterio.open(caminho) as d:
        assert all(abs(u - v) < 1e-6 for u, v in zip(d.transform, mov_tr))
    # pontos medidos no campo (RTK): corrigem também a referência, e o croqui vai junto
    med, cl = [], {}
    for i, (c, rr) in enumerate(pix[:2]):
        x, y = ref_tr * (c, rr)
        lo, la = warp_transform("EPSG:32722", "EPSG:4326", [x + 0.5], [y])  # a referência está 0,5 m a oeste
        med.append({"id": f"m{i}", "nome": f"M{i + 1}", "lon": lo[0], "lat": la[0], "medido": True})
        lo, la = warp_transform("EPSG:32722", "EPSG:4326", [x], [y])
        cl[f"m{i}"] = [lo[0], la[0]]
    client.put(f"/api/ensaios/{tid}", json={"ajustes": {"voo_ref": f1["id"], "pontos_controle": pcs + med}})
    antes = client.get(f"/api/ensaios/{tid}").json()["croqui"]["corners"]
    r = client.post(f"/api/voos/{f1['id']}/pontos", json={"pontos": cl, "modelo": "desloc"})
    assert r.status_code == 200 and r.json()["referencia"], r.text
    t = client.get(f"/api/ensaios/{tid}").json()
    depois = t["croqui"]["corners"]
    x0, _ = warp_transform("EPSG:4326", "EPSG:32722", [antes[0][0]], [antes[0][1]])
    x1, _ = warp_transform("EPSG:4326", "EPSG:32722", [depois[0][0]], [depois[0][1]])
    assert abs((x1[0] - x0[0]) - 0.5) < 0.02
    p0 = next(p for p in t["ajustes"]["pontos_controle"] if p["id"] == "p0")
    assert abs(warp_transform("EPSG:4326", "EPSG:32722", [p0["lon"]], [p0["lat"]])[0][0] - (ref_tr * pix[0])[0] - 0.5) < 0.02
