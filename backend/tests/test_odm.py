"""Montagem pelas fotos: o sistema conversa com um NodeODM de mentira que devolve o ortomosaico e o DSM do exemplo."""
import importlib.util
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-odm-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app import config, odm  # noqa: E402
from app.main import _prepare, app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("gerar", ROOT / "exemplos" / "gerar_ortomosaico.py")
gerar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gerar)
EX = Path(tempfile.mkdtemp(prefix="odm-exemplo-"))
INFO = gerar.gerar(EX)

fake = FastAPI()
TASKS: dict = {}


@fake.get("/info")
def f_info():
    return {"version": "teste", "taskQueueCount": len(TASKS), "maxImages": None}


@fake.post("/task/new/init")
def f_init(name: str = Form(""), options: str = Form("[]")):
    uid = f"t{len(TASKS) + 1}"
    TASKS[uid] = {"name": name, "options": options, "imgs": [], "polls": 0, "committed": False}
    return {"uuid": uid}


@fake.post("/task/new/upload/{uid}")
async def f_upload(uid: str, images: list[UploadFile] = File(...)):
    TASKS[uid]["imgs"] += [i.filename for i in images]
    return {"success": True}


@fake.post("/task/new/commit/{uid}")
def f_commit(uid: str):
    TASKS[uid]["committed"] = True
    return {"uuid": uid}


@fake.get("/task/{uid}/info")
def f_tinfo(uid: str):
    t = TASKS.get(uid)
    if not t:
        return JSONResponse({"error": "not found"}, 404)
    t["polls"] += 1
    done = t["polls"] >= 3
    return {"uuid": uid, "status": {"code": 40 if done else 20}, "progress": 100 if done else 30 * t["polls"], "imagesCount": len(t["imgs"])}


@fake.get("/task/{uid}/download/{asset}")
def f_down(uid: str, asset: str):
    m = {"orthophoto.tif": EX / "ortomosaico_exemplo_cana.tif", "dsm.tif": EX / "dsm_exemplo_cana.tif"}
    return FileResponse(m[asset]) if asset in m else JSONResponse({"error": "no asset"}, 404)


@fake.post("/task/remove")
@fake.post("/task/cancel")
async def f_remove(request: Request):
    return {"success": True}


def _free_port():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


@pytest.fixture(scope="module")
def client():
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(50):
        if srv.started:
            break
        time.sleep(0.1)
    old = config.ODM_URL
    config.ODM_URL = f"http://127.0.0.1:{port}"
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]})
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        yield c
    config.ODM_URL = old
    srv.should_exit = True


def test_montagem_pelas_fotos(client):
    import app.main as M
    M._ODM_CACHE["t"] = 0
    assert client.get("/api/saude").json()["odm"] is True
    from rasterio.warp import transform as warp_transform
    xs, ys = zip(*INFO["cantos_utm"])
    lon, lat = warp_transform(INFO["crs"], "EPSG:4326", list(xs), list(ys))
    cro = {"kind": "lonlat", "corners": [[a, b] for a, b in zip(lon, lat)], "rows": 4, "cols": 6, "margin": 15,
           "gx": 2, "gy": 3, "cells": INFO["layout"]}
    trts = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in range(1, 7)]
    tid = client.post("/api/ensaios", json={"nome": "ODM", "tratamentos": trts, "croqui": cro}).json()["id"]
    f = client.post(f"/api/ensaios/{tid}/fotos", json={"rotulo": "60 DAP", "data_voo": "2026-10-01", "qualidade": "completo"}).json()
    assert f["status"] == "fotos"
    sd = client.get("/api/saude").json()  # fotos chegando: a atualização automática espera
    assert sd["ocupado"] is True and any("fotos chegando" in m for m in sd["motivos"])
    assert client.post(f"/api/voos/{f['id']}/montar").status_code == 409  # sem fotos ainda
    fotos = [("fotos", (f"DJI_{i:04d}.JPG", b"\xff\xd8 foto falsa", "image/jpeg")) for i in range(26)]
    fotos.append(("fotos", ("leia-me.txt", b"x", "text/plain")))  # ignorado
    for i in range(0, len(fotos), 10):
        r = client.post(f"/api/voos/{f['id']}/fotos", files=fotos[i:i + 10])
        assert r.status_code == 200, r.text
    assert r.json()["odm_fotos"] == 26
    assert client.post(f"/api/voos/{f['id']}/montar").json()["status"] == "montando"
    for _ in range(8):
        odm.step(_prepare)
        v = client.get(f"/api/voos/{f['id']}").json()
        if v["status"] not in ("montando",):
            break
    ts = [t for t in TASKS.values() if "60 DAP" in t["name"]]
    orto = [t for t in ts if '"fast-orthophoto"' in t["options"]]
    alt = [t for t in ts if '"dsm"' in t["options"] and '"skip-orthophoto"' in t["options"]]
    assert len(ts) == 2 and len(orto) == 1 and len(alt) == 1  # ortomosaico direto das fotos + tarefa só da altura
    assert all(t["committed"] and len(t["imgs"]) == 26 for t in ts)
    # com o croqui pronto, o voo montado já sai processado, com a altura das plantas pelo DSM
    assert v["status"] == "processado", v["erro"]
    assert v["georref"] and v["dsm_arquivo"] and v["previa_w"] > 0
    r = client.get(f"/api/voos/{f['id']}").json()
    alts = [p["ALT"] for p in (r.get("resultados") or {}).values() if isinstance(p, dict) and "ALT" in p]
    assert len(alts) == 24 and all(a > 0 for a in alts)
    assert not odm.fotos_dir(f["id"]).exists()  # fotos apagadas depois de montar


def test_odm_fora_do_ar(client):
    tid = client.post("/api/ensaios", json={"nome": "ODM 2"}).json()["id"]
    f = client.post(f"/api/ensaios/{tid}/fotos", json={"qualidade": "rapido"}).json()
    client.post(f"/api/voos/{f['id']}/fotos", files=[("fotos", (f"a{i}.jpg", b"x", "image/jpeg")) for i in range(6)])
    client.post(f"/api/voos/{f['id']}/montar")
    old = config.ODM_URL
    config.ODM_URL = "http://127.0.0.1:9"  # nada escutando
    try:
        odm.step(_prepare)
    finally:
        config.ODM_URL = old
    v = client.get(f"/api/voos/{f['id']}").json()
    assert v["status"] == "montando" and "não está acessível" in v["erro"]
    assert client.delete(f"/api/voos/{f['id']}").status_code == 200


# ---------------------------------------------------------------- servidor sob demanda (Hetzner de mentira)
hz = FastAPI()
HZ = {"servers": [], "deleted": [], "creates": []}


@hz.get("/servers")
def hz_list(label_selector: str = ""):
    return {"servers": HZ["servers"]}


@hz.post("/servers", status_code=201)
async def hz_create(request: Request):
    body = await request.json()
    HZ["creates"].append(body)
    if body["server_type"] == "cpx62":
        return JSONResponse({"error": {"code": "resource_unavailable", "message": "sem estoque"}}, 412)
    s = {"id": 77, "status": "running", "created": "2026-11-28T00:00:00+00:00", "labels": body["labels"],
         "public_net": {"ipv4": {"ip": "127.0.0.1"}}}
    HZ["servers"].append(s)
    return {"server": s}


@hz.delete("/servers/{sid}")
def hz_delete(sid: int):
    HZ["deleted"].append(sid)
    HZ["servers"] = [s for s in HZ["servers"] if s["id"] != sid]
    return {"action": {"id": 1}}


def test_servidor_sob_demanda(client, monkeypatch):
    from datetime import datetime, timezone

    from app import nuvem
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(hz, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(50):
        if srv.started:
            break
        time.sleep(0.1)
    odm_port = int(config.ODM_URL.rsplit(":", 1)[1])
    monkeypatch.setattr(nuvem, "API", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(nuvem, "PORTA", odm_port)
    monkeypatch.setattr(config, "HCLOUD_TOKEN", "x")
    monkeypatch.setattr(config, "ODM_URL", "http://127.0.0.1:9")  # sem nó fixo: só o da nuvem
    monkeypatch.setattr(nuvem, "_idade_h", lambda s: 0.2)
    try:
        tid = client.post("/api/ensaios", json={"nome": "Nuvem"}).json()["id"]
        f = client.post(f"/api/ensaios/{tid}/fotos", json={"qualidade": "completo"}).json()
        client.post(f"/api/voos/{f['id']}/fotos", files=[("fotos", (f"a{i}.jpg", b"x", "image/jpeg")) for i in range(6)])
        client.post(f"/api/voos/{f['id']}/montar")
        for _ in range(10):
            odm.step(_prepare)
            v = client.get(f"/api/voos/{f['id']}").json()
            if v["status"] != "montando":
                break
        assert v["status"] == "pronto", v["erro"]
        assert [c["server_type"] for c in HZ["creates"]][:2] == ["cpx62", "cpx62"] or HZ["creates"][-1]["server_type"] != "cpx62"
        assert "--token" in HZ["creates"][-1]["user_data"]
        odm.step(_prepare)  # nada mais para montar: apaga o servidor
        assert HZ["deleted"] == [77] and not HZ["servers"]
    finally:
        odm._node.update(url="", token="")
        srv.should_exit = True


def test_baixar_ortomosaico_e_dsm(client):
    from fastapi.testclient import TestClient as TC
    from app.main import app as A
    v = [f for t in client.get("/api/ensaios").json() for f in client.get(f"/api/ensaios/{t['id']}").json()["voos"] if f.get("dsm_arquivo")][0]
    for tipo in ("orto", "dsm"):
        url = client.post(f"/api/voos/{v['id']}/baixar?tipo={tipo}").json()["url"]
        r = TC(A).get(url)  # sem login: o link curto basta
        assert r.status_code == 200 and len(r.content) > 1000 and "attachment" in r.headers["content-disposition"]
        assert (tipo == "dsm") == ("dsm" in r.headers["content-disposition"])
    assert TC(A).get(f"/api/voos/{v['id']}/arquivo?k=errado").status_code == 401


def _foto(p, pitch, alt):
    p.write_bytes(b"\xff\xd8" + f'<x drone-dji:GimbalPitchDegree="{pitch}" drone-dji:RelativeAltitude="+{alt}"/>'.encode())
    return p


def test_escolher_fotos_tira_inclinadas_e_baixas(tmp_path):
    from app import odm
    boas = [_foto(tmp_path / f"b{i}.JPG", "-90.0", 40.1) for i in range(8)]
    torta = _foto(tmp_path / "t.JPG", "-12.5", 40.0)
    baixa = _foto(tmp_path / "d.JPG", "-90.0", 3.0)
    usar, tortas, baixas = odm.escolher_fotos(boas + [torta, baixa])
    assert usar == boas and tortas == 1 and baixas == 1


def test_escolher_fotos_sem_metadados_manda_tudo(tmp_path):
    from app import odm
    fotos = []
    for i in range(6):
        p = tmp_path / f"{i}.jpg"
        p.write_bytes(b"\xff\xd8")
        fotos.append(p)
    assert odm.escolher_fotos(fotos) == (fotos, 0, 0)


def test_tarefas_por_qualidade():
    from app import odm
    assert [t for t, _ in odm.tarefas("rapido")] == ["orto"]
    for q in ("completo", "maxima"):
        ts = dict(odm.tarefas(q))
        o = {x["name"]: x["value"] for x in ts["orto"]}
        d = {x["name"]: x["value"] for x in ts["dsm"]}
        assert o["fast-orthophoto"] is True and o["orthophoto-resolution"] <= 0.5
        assert d["dsm"] is True and d["skip-orthophoto"] is True


def test_recorte_na_area_do_plano(tmp_path):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from app import recorte
    # mosaico de 400 x 400 m em UTM 23S, 1 m/px, RGBA
    p = tmp_path / "o.tif"
    tr = from_origin(200000, 7800400, 1, 1)
    with rasterio.open(p, "w", driver="GTiff", width=400, height=400, count=4, dtype="uint8", crs="EPSG:31983", transform=tr) as d:
        d.write(np.full((4, 400, 400), 200, "uint8"))
        d.colorinterp = [rasterio.enums.ColorInterp.red, rasterio.enums.ColorInterp.green, rasterio.enums.ColorInterp.blue, rasterio.enums.ColorInterp.alpha]
    from rasterio.warp import transform
    xs, ys = [200150, 200250, 200250, 200150], [7800150, 7800150, 7800250, 7800250]
    lon, lat = transform("EPSG:31983", "EPSG:4326", xs, ys)
    area = [[la, lo] for lo, la in zip(lon, lat)]
    assert recorte.recortar_voo(str(p), None, {"plano_voo": {"area": area}}, None) == "ok"
    with rasterio.open(p) as d:
        assert 125 <= d.width <= 135 and 125 <= d.height <= 135  # 100 m + 15 m de cada lado
        a = d.read(4)
        assert a[d.height // 2, d.width // 2] == 200 and a[3, 3] == 200 and a[d.height // 2, 1] == 200  # margem de 15 m mantida
    assert recorte.marca(p).exists()
    assert recorte.recortar_voo(str(p), None, {"plano_voo": {"area": area}}, None) == "já recortado antes"


def test_recorte_em_faixas_rgb_e_dsm(tmp_path, monkeypatch):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import transform
    from app import recorte
    monkeypatch.setattr(recorte, "FAIXA", 37)  # várias faixas
    tr = from_origin(200000, 7800400, 1, 1)
    o, d = tmp_path / "o.tif", tmp_path / "d.tif"
    with rasterio.open(o, "w", driver="GTiff", width=400, height=400, count=3, dtype="uint8", crs="EPSG:31983", transform=tr) as f:
        f.write(np.full((3, 400, 400), 90, "uint8"))
    with rasterio.open(d, "w", driver="GTiff", width=400, height=400, count=1, dtype="float32", crs="EPSG:31983", transform=tr, nodata=-9999) as f:
        f.write(np.full((1, 400, 400), 600.5, "float32"))
    # triângulo: o canto fora do triângulo vira sem dado
    lon, lat = transform("EPSG:31983", "EPSG:4326", [200100, 200300, 200100], [7800100, 7800100, 7800300])
    area = [[la, lo] for lo, la in zip(lon, lat)]
    assert recorte.recortar_voo(str(o), str(d), {"plano_voo": {"area": area}}, None) == "ok"
    with rasterio.open(o) as f:
        a = f.read(1)
        assert 225 <= f.width <= 260 and a[a.shape[0] - 20, 20] == 90 and a[5, f.width - 5] == 0
    with rasterio.open(d) as f:
        z = f.read(1)
        assert f.width < 260 and z[z.shape[0] - 20, 20] == np.float32(600.5) and z[5, f.width - 5] == -9999


def test_recorte_sem_area(tmp_path):
    from app import recorte
    p = tmp_path / "o.tif"
    p.write_bytes(b"x")
    assert "sem área" in recorte.recortar_voo(str(p), None, {}, None)
