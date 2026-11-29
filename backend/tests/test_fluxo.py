"""Fluxo completo: login, ensaio, upload de GeoTIFF sintético, croqui, processamento e estatística."""
import os
import tempfile
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as warp_transform

TMP = Path(tempfile.mkdtemp(prefix="fenotipagem-teste-"))
os.environ["DATA_DIR"] = str(TMP / "dados")
os.environ["ADMIN_EMAIL"] = "admin@teste.com"
os.environ["ADMIN_PASSWORD"] = "senha-teste"
os.environ["SECRET_KEY"] = "chave-de-teste-com-mais-de-32-caracteres"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

GSD = 0.05
X0, Y0 = 243000.0, 7531000.0  # UTM 22S
ROWS, COLS, PW, PH = 2, 3, 100, 120  # parcelas de 5 m × 6 m (em pixels de 5 cm)
# cobertura verde por parcela (fração) — linha a linha
COVER = [[0.2, 0.5, 0.8], [0.3, 0.6, 0.9]]


def make_tif(path: Path, cover=COVER):
    W, H = COLS * PW + 100, ROWS * PH + 100
    rng = np.random.default_rng(1)
    img = np.zeros((3, H, W), dtype="uint8")
    img[0], img[1], img[2] = 150, 110, 80  # solo
    for r in range(ROWS):
        for c in range(COLS):
            y0, x0 = 50 + r * PH, 50 + c * PW
            block = rng.random((PH, PW)) < cover[r][c]
            for b, v in enumerate((60, 160, 50)):  # planta
                sub = img[b, y0:y0 + PH, x0:x0 + PW]
                sub[block] = v
    with rasterio.open(path, "w", driver="GTiff", width=W, height=H, count=3, dtype="uint8", crs="EPSG:32722",
                       transform=from_origin(X0, Y0, GSD, GSD)) as dst:
        dst.write(img)
    return W, H


def corners_lonlat():
    xs = [X0 + 50 * GSD, X0 + (50 + COLS * PW) * GSD, X0 + (50 + COLS * PW) * GSD, X0 + 50 * GSD]
    ys = [Y0 - 50 * GSD, Y0 - 50 * GSD, Y0 - (50 + ROWS * PH) * GSD, Y0 - (50 + ROWS * PH) * GSD]
    lon, lat = warp_transform("EPSG:32722", "EPSG:4326", xs, ys)
    return [[a, b] for a, b in zip(lon, lat)]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={"email": "admin@teste.com", "senha": "senha-teste"})
        assert r.status_code == 200, r.text
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        yield c


def test_login_errado():
    with TestClient(app) as c:
        assert c.post("/api/auth/login", json={"email": "admin@teste.com", "senha": "x"}).status_code == 401
        assert c.get("/api/ensaios").status_code == 401


def test_fluxo_completo(client):
    tif = TMP / "voo1.tif"
    make_tif(tif)
    trts = [{"code": "1", "sigla": "C", "nome": "Controle", "ctrl": True}, {"code": "2", "sigla": "S", "nome": "Suiker"},
            {"code": "3", "sigla": "M", "nome": "Moddus"}]
    r = client.post("/api/ensaios", json={"nome": "Teste", "tratamentos": trts})
    assert r.status_code == 201
    tid = r.json()["id"]

    with tif.open("rb") as fh:
        r = client.post(f"/api/ensaios/{tid}/voos", files={"arquivo": ("voo1.tif", fh, "image/tiff")}, data={"rotulo": "45 DAP"})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    f = client.get(f"/api/voos/{fid}").json()
    assert f["status"] == "pronto", f
    assert f["georref"] and abs(f["gsd_m"] - GSD) < 1e-6
    r = client.get(f"/api/voos/{fid}/previa.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"  # vem do banco

    croqui = {"kind": "lonlat", "corners": corners_lonlat(), "rows": ROWS, "cols": COLS, "margin": 0, "gx": 2, "gy": 2,
              "cells": [["1A", "2A", "3A"], ["1B", "2B", "3B"]]}
    assert client.put(f"/api/ensaios/{tid}", json={"croqui": croqui}).status_code == 200

    r = client.post(f"/api/ensaios/{tid}/processar")
    assert r.status_code == 200, r.text
    f = client.get(f"/api/voos/{fid}").json()
    assert f["status"] == "processado", f
    res = f["resultados"]
    assert set(res) == {"1A", "2A", "3A", "1B", "2B", "3B"}
    expected = {"1A": 20, "2A": 50, "3A": 80, "1B": 30, "2B": 60, "3B": 90}
    for pid, cc in expected.items():
        assert abs(res[pid]["CC"] - cc) < 3, (pid, res[pid]["CC"])
        assert len(res[pid]["cells"]) == 4
        assert abs(res[pid]["area"] - PW * PH * GSD * GSD) < 1.5  # ~30 m²

    st = client.get(f"/api/ensaios/{tid}/estatistica", params={"voo": fid, "indice": "CC", "alpha": 0.05}).json()
    assert st["delineamento"] == "DBC"
    means = {g["sigla"]: g["media"] for g in st["grupos"]}
    assert means["M"] > means["S"] > means["C"]
    assert st["P"] < 0.05
    ganho = next(g for g in st["grupos"] if g["sigla"] == "M")["ganho"]
    assert abs(ganho - 60) < 4

    assert client.get(f"/api/ensaios/{tid}/parcelas.csv").status_code == 200
    assert client.get(f"/api/ensaios/{tid}/exportar.xlsx").status_code == 200
    gj = client.get(f"/api/ensaios/{tid}/parcelas.geojson").json()
    assert len(gj["features"]) == 6


def test_imagem_sem_georref(client):
    from PIL import Image
    p = TMP / "foto.png"
    arr = np.zeros((200, 300, 3), dtype="uint8")
    arr[:] = (150, 110, 80)
    arr[:, 150:] = (60, 160, 50)
    Image.fromarray(arr).save(p)
    tid = client.post("/api/ensaios", json={"nome": "Foto", "tratamentos": [{"code": "1", "nome": "A", "ctrl": True}, {"code": "2", "nome": "B"}]}).json()["id"]
    with p.open("rb") as fh:
        fid = client.post(f"/api/ensaios/{tid}/voos", files={"arquivo": ("foto.png", fh, "image/png")}).json()["id"]
    croqui = {"kind": "frac", "corners": [[0, 0], [1, 0], [1, 1], [0, 1]], "rows": 1, "cols": 2, "margin": 0, "gx": 1, "gy": 1,
              "cells": [["1A", "2A"]]}
    client.put(f"/api/ensaios/{tid}", json={"croqui": croqui})
    assert client.post(f"/api/ensaios/{tid}/processar").status_code == 200
    res = client.get(f"/api/voos/{fid}").json()["resultados"]
    assert res["1A"]["CC"] < 2 and res["2A"]["CC"] > 98


def test_processar_sem_croqui(client):
    tid = client.post("/api/ensaios", json={"nome": "Vazio"}).json()["id"]
    r = client.post(f"/api/ensaios/{tid}/processar")
    assert r.status_code == 400


def test_trocar_senha(client):
    r = client.put("/api/auth/senha", json={"atual": "errada", "nova": "nova-senha-123"})
    assert r.status_code == 400
    r = client.put("/api/auth/senha", json={"atual": "senha-teste", "nova": "nova-senha-123"})
    assert r.status_code == 200
    assert client.post("/api/auth/login", json={"email": "admin@teste.com", "senha": "nova-senha-123"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "admin@teste.com", "senha": "senha-teste"}).status_code == 401
    client.put("/api/auth/senha", json={"atual": "nova-senha-123", "nova": "senha-teste"})


def test_modo_consulta(client, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "PERMITIR_ENVIO", False)
    sd = client.get("/api/saude").json()
    assert sd["envio"] is False and sd["ocupado"] is False and sd["motivos"] == []
    t = client.post("/api/ensaios", json={"nome": "Consulta"}).json()
    r = client.post(f"/api/ensaios/{t['id']}/voos", files={"arquivo": ("a.png", b"x", "image/png")})
    assert r.status_code == 409
    assert client.post(f"/api/ensaios/{t['id']}/processar").status_code in (400, 409)


def test_recorte_pelo_croqui(client):
    """Recorta o ortomosaico no croqui (margem em m), reprocessa com os mesmos resultados e desfaz."""
    tif = TMP / "voo_rec.tif"
    W, H = make_tif(tif)
    trts = [{"code": "1", "sigla": "C", "nome": "Controle", "ctrl": True}, {"code": "2", "nome": "B"}, {"code": "3", "nome": "C3"}]
    tid = client.post("/api/ensaios", json={"nome": "Recorte", "tratamentos": trts}).json()["id"]
    with tif.open("rb") as fh:
        fid = client.post(f"/api/ensaios/{tid}/voos", files={"arquivo": ("voo_rec.tif", fh, "image/tiff")}).json()["id"]
    croqui = {"kind": "lonlat", "corners": corners_lonlat(), "rows": ROWS, "cols": COLS, "margin": 0, "gx": 2, "gy": 2,
              "cells": [["1A", "2A", "3A"], ["1B", "2B", "3B"]]}
    client.put(f"/api/ensaios/{tid}", json={"croqui": croqui})
    client.post(f"/api/ensaios/{tid}/processar")
    antes = client.get(f"/api/voos/{fid}").json()["resultados"]

    r = client.post(f"/api/ensaios/{tid}/recorte", json={"margem_m": 1.0})
    assert r.status_code == 200, r.text
    f = client.get(f"/api/voos/{fid}").json()
    assert f["recortado"] and f["status"] == "processado", f
    # croqui de 300 × 240 px (5 cm) + 1 m de cada lado = 20 px: ~340 × 280
    assert abs(f["largura"] - 340) <= 3 and abs(f["altura"] - 280) <= 3 and f["largura"] < W
    for pid, v in antes.items():
        assert abs(f["resultados"][pid]["CC"] - v["CC"]) < 0.5
    from app import config
    origs = list(config.UPLOAD_DIR.glob(f"{tid}_*.tif.original"))
    assert len(origs) == 1
    with rasterio.open(str(origs[0])[:-len(".original")]) as src:
        assert src.nodata == 0 and src.crs.to_epsg() == 32722
    assert client.post(f"/api/ensaios/{tid}/recorte", json={"margem_m": 2.0}).status_code == 200  # de novo, a partir do original
    assert abs(client.get(f"/api/voos/{fid}").json()["largura"] - 380) <= 3

    assert client.delete(f"/api/ensaios/{tid}/recorte").status_code == 200
    f = client.get(f"/api/voos/{fid}").json()
    assert not f["recortado"] and f["largura"] == W and f["altura"] == H


def test_recorte_sem_georref(client):
    tid = client.post("/api/ensaios", json={"nome": "SemGeo"}).json()["id"]
    client.put(f"/api/ensaios/{tid}", json={"croqui": {"kind": "frac", "corners": [[0, 0], [1, 0], [1, 1], [0, 1]], "rows": 1, "cols": 1}})
    assert client.post(f"/api/ensaios/{tid}/recorte", json={"margem_m": 1}).status_code == 400


def test_fontes_do_fundo(client, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "MAPBOX_TOKEN", "")
    r = client.get("/api/fundo").json()
    assert [f["id"] for f in r["fontes"]] == ["esri"] and r["mapbox_token"] is None
    monkeypatch.setattr(config, "MAPBOX_TOKEN", "pk.teste")
    r = client.get("/api/fundo").json()
    assert [f["id"] for f in r["fontes"]] == ["mapbox", "esri"] and r["mapbox_token"] == "pk.teste"
    assert client.get("/api/fundo", headers={"Authorization": ""}).status_code == 401


def test_fundo_google_pelo_servidor(client, monkeypatch):
    import requests
    from app import config, main
    monkeypatch.setattr(config, "GOOGLE_MAPS_KEY", "chave-teste")
    main._GSESS.clear()
    chamadas = []

    class R:
        def __init__(self, code, js=None, content=b"", headers=None):
            self.status_code, self._js, self.content, self.headers, self.text = code, js, content, headers or {}, ""
        def json(self):
            return self._js

    def post(url, json=None, timeout=None):
        chamadas.append(url); return R(200, {"session": "sess1", "expiry": "9999999999"})

    def get(url, params=None, timeout=None):
        chamadas.append(url)
        if "viewport" in url:
            return R(200, {"copyright": "Imagens ©2025 Airbus"})
        return R(404) if "/21/" in url else R(200, content=b"\xff\xd8jpg", headers={"content-type": "image/jpeg"})

    monkeypatch.setattr(requests, "post", post); monkeypatch.setattr(requests, "get", get)
    r = client.get("/api/fundo").json()
    assert r["fontes"][0]["id"] == "google" and r["google"]
    k = r["google"]
    t = client.get(f"/api/fundo/google/18/95693/145759?k={k}")
    assert t.status_code == 200 and t.content == b"\xff\xd8jpg"
    assert "chave-teste" not in t.text
    assert client.get(f"/api/fundo/google/21/1/1?k={k}").status_code == 404
    assert client.get("/api/fundo/google/18/1/1?k=errado").status_code == 401
    assert client.get(f"/api/fundo/google/credito?k={k}&zoom=18").json()["texto"] == "Imagens ©2025 Airbus"
    assert sum("createSession" in c for c in chamadas) == 1  # a sessão do Google é reaproveitada


def test_caminhos_de_outro_computador(client):
    from app import config, main
    (config.UPLOAD_DIR / "9_abc.tif").write_bytes(b"x")
    assert main._local_path(r"C:\Users\inova\fenotipagem-digital\dados\voos\9_abc.tif") == str(config.UPLOAD_DIR / "9_abc.tif")
    assert main._local_path("/dados/voos/9_abc.tif") == str(config.UPLOAD_DIR / "9_abc.tif")
    assert main._local_path(r"C:\x\voos\nao_existe.tif") == r"C:\x\voos\nao_existe.tif"
    assert main._local_path("") == ""


def test_copia_do_banco(client):
    import gzip, json
    from app import copia
    out = copia.fazer()
    d = json.load(gzip.open(out, "rt", encoding="utf-8"))
    assert {"usuarios", "ensaios", "voos"} <= set(d["tabelas"])
    assert any(u["email"] == "admin@teste.com" for u in d["tabelas"]["usuarios"])


def test_recalcula_voos_antigos_sozinho(client):
    """Voo calculado antes dos índices novos (sem TGI): ao iniciar, o servidor recalcula sem reenviar nada, uma vez só."""
    from app import main as M
    tif = TMP / "voo_antigo.tif"
    make_tif(tif)
    trts = [{"code": "1", "sigla": "C", "nome": "Controle", "ctrl": True}, {"code": "2", "sigla": "S", "nome": "S"},
            {"code": "3", "sigla": "M", "nome": "M"}]
    tid = client.post("/api/ensaios", json={"nome": "Antigo", "tratamentos": trts}).json()["id"]
    with tif.open("rb") as fh:
        fid = client.post(f"/api/ensaios/{tid}/voos", files={"arquivo": ("voo_antigo.tif", fh, "image/tiff")}).json()["id"]
    croqui = {"kind": "lonlat", "corners": corners_lonlat(), "rows": ROWS, "cols": COLS, "margin": 0, "gx": 2, "gy": 2,
              "cells": [["1A", "2A", "3A"], ["1B", "2B", "3B"]]}
    client.put(f"/api/ensaios/{tid}", json={"croqui": croqui})
    client.post(f"/api/ensaios/{tid}/processar")
    with M.SessionLocal() as s:  # simula um voo da versão anterior: só CC e ExG
        f = s.get(M.Flight, fid)
        f.resultados = {p: {"CC": v["CC"], "ExG": v["ExG"], "area": v["area"]} for p, v in f.resultados.items()}
        s.commit()
        assert M._desatualizado(f)
    reg = M.config.DATA_DIR / "recalculo.json"
    reg.unlink(missing_ok=True)
    M._recalcular_antigos()
    res = client.get(f"/api/voos/{fid}").json()["resultados"]
    assert all("TGI" in v and "LAB_L" in v and "cells" in v for v in res.values())
    assert fid in __import__("json").loads(reg.read_text())[M.MARCA_CALC]
    assert "recalculando" not in " ".join(M._ocupado())
