"""Disco cheio: avisa antes, não deixa sobras, preserva as fotos e deixa montar de novo."""
import errno
import io
import os
import tempfile
from collections import namedtuple

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-espaco-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app import config, espaco, odm  # noqa: E402
from app.db import Flight, SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

Uso = namedtuple("Uso", "total used free")


@pytest.fixture()
def client():
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]})
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        yield c


@pytest.fixture()
def disco(monkeypatch):
    d = {"livre": 100 * 1024 ** 3}
    monkeypatch.setattr(espaco.shutil, "disk_usage", lambda p: Uso(0, 0, d["livre"]))
    return d


def _voo(client, n=6):
    tid = client.post("/api/ensaios", json={"nome": "Disco"}).json()["id"]
    f = client.post(f"/api/ensaios/{tid}/fotos", json={"tamanho": 1000}).json()
    client.post(f"/api/voos/{f['id']}/fotos", files=[("fotos", (f"a{i}.jpg", b"x", "image/jpeg")) for i in range(n)])
    return tid, f["id"]


def test_avisa_antes_do_envio(client, disco):
    tid = client.post("/api/ensaios", json={"nome": "Cheio"}).json()["id"]
    disco["livre"] = 3 * 1024 ** 3
    r = client.post(f"/api/ensaios/{tid}/fotos", json={"tamanho": 3 * 1024 ** 3})
    assert r.status_code == 507 and "Falta espaço" in r.json()["detail"] and "3,0 GB livres" in r.json()["detail"]
    assert client.get(f"/api/ensaios/{tid}").json()["voos"] == []  # nem cria o voo
    assert client.get(f"/api/espaco?tamanho={2 * 1024 ** 3}").status_code == 507
    assert client.get("/api/espaco?tamanho=1000").status_code == 200


def test_disco_cheio_na_montagem_preserva_fotos_e_monta_de_novo(client, disco, monkeypatch):
    tid, fid = _voo(client)
    assert client.post(f"/api/voos/{fid}/montar").status_code == 200
    odm._set(fid, odm_uuid="u1", odm_uuid_dsm="u2")
    monkeypatch.setattr(odm, "_nuvem", lambda ids: True)
    monkeypatch.setattr(odm, "_estado", lambda u: ("pronto", 100.0, ""))
    monkeypatch.setattr(odm, "remove_task", lambda u: None)

    def baixar(uid, asset, dest):
        dest.write_bytes(b"pedaco")
        if asset == "dsm.tif":
            raise OSError(errno.ENOSPC, "No space left on device")
        return True
    monkeypatch.setattr(odm, "_download", baixar)
    odm.step(lambda i: None)
    v = client.get(f"/api/voos/{fid}").json()
    assert v["status"] == "erro" and "disco do servidor encheu" in v["erro"] and v["pode_montar"] is True
    assert not list(config.UPLOAD_DIR.glob(f"{tid}_odm{fid}*"))
    assert len(list(odm.fotos_dir(fid).iterdir())) == 6
    disco["livre"] = 0  # ainda cheio: avisa e continua com erro, sem perder as fotos
    assert client.post(f"/api/voos/{fid}/montar").status_code == 507
    assert client.get(f"/api/voos/{fid}").json()["pode_montar"] is True
    disco["livre"] = 100 * 1024 ** 3
    r = client.post(f"/api/voos/{fid}/montar").json()
    assert r["status"] == "montando" and r["pode_montar"] is False
    disco["livre"] = 0  # encheu entre o pedido e a montagem: não chega a mandar para o ODM
    monkeypatch.setattr(odm, "info", lambda: {})
    monkeypatch.setattr(odm, "_submit", lambda f: pytest.fail("não devia enviar"))
    odm.step(lambda i: None)
    assert "Falta espaço" in client.get(f"/api/voos/{fid}").json()["erro"]


def test_limpeza_so_apaga_sobras(client, disco):
    tid, fid = _voo(client)
    up = config.UPLOAD_DIR
    usado = up / f"{tid}_odm{fid}.tif"
    with SessionLocal() as s:
        f = s.get(Flight, fid)
        f.status, f.caminho = "erro", str(usado)
        s.commit()
    manter = [usado, up / f"{usado.name}.original", up / f"{usado.name}.recortado", up / "2_29d3961d1c_dsm.tif", up / "9_abcdef0123.tif"]
    sobras = [up / "29_odm99999.tif", up / "29_odm99999_dsm.tif", up / "29_odm99999.tif.recortado", up / "1_abc.recorte.tif"]
    for p in manter + sobras:
        p.write_bytes(b"x")
    orfa = odm.fotos_dir(99999)
    orfa.mkdir(parents=True)
    (orfa / "a.jpg").write_bytes(b"x")
    assert espaco.limpar_sobras() == 5
    assert all(p.exists() for p in manter) and not any(p.exists() for p in sobras) and not orfa.exists()
    assert len(list(odm.fotos_dir(fid).iterdir())) == 6  # fotos de voo com erro ficam


def test_excluir_ensaio_apaga_as_fotos(client, disco):
    tid, fid = _voo(client)
    assert client.delete(f"/api/ensaios/{tid}").status_code == 200
    assert not odm.fotos_dir(fid).exists()


def test_envio_interrompido_por_disco_cheio_em_portugues(client, disco, monkeypatch):
    tid, fid = _voo(client)

    def cheio(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")
    with monkeypatch.context() as mp:  # ao copiar para a pasta do voo: não sobra foto pela metade
        mp.setattr("app.main.shutil.copyfileobj", cheio)
        r = client.post(f"/api/voos/{fid}/fotos", files=[("fotos", ("novo.jpg", b"x", "image/jpeg"))])
    assert r.status_code == 507 and "disco do servidor encheu" in r.json()["detail"]
    assert not (odm.fotos_dir(fid) / "novo.jpg").exists()
    import starlette.formparsers as fp  # ao receber: antes saía "There was an error parsing the body"
    monkeypatch.setattr(fp, "SpooledTemporaryFile", cheio)
    r = client.post(f"/api/voos/{fid}/fotos", files=[("fotos", ("novo.jpg", io.BytesIO(b"x"), "image/jpeg"))])
    assert r.status_code == 507 and "disco do servidor encheu" in r.json()["detail"]
