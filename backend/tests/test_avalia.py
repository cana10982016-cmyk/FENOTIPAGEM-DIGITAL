"""Sincronização com o Avalia: quais estudos entram, criação, atualização sem mexer no que é da pessoa, e a chave restrita."""
import io
import os
import tempfile
import zipfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-ava-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import avalia, laudo_word  # noqa: E402
from app.main import app  # noqa: E402
from test_campo_sistema import _brutos  # noqa: E402


def _caderno(_dados):
    return {"avisos": [], "ensaio": {"nome": "Do caderno", "cliente": "ACME", "local": "Campo", "cultura": "Cana", "variedade": "V1", "observacoes": "",
            "tratamentos": [{"code": "1", "sigla": "T1", "nome": "Testemunha", "ctrl": True}, {"code": "2", "sigla": "T2", "nome": "P2", "ctrl": False}],
            "croqui": {"rows": 2, "cols": 2, "cells": [["1A", "2A"], ["2B", "1B"]]},
            "ficha": {"fazenda": "Boa", "municipio": "Uberaba", "clima": {"fonte": "Caderno de campo", "dias": [{"d": "2026-11-06"}]}}}}


@pytest.fixture()
def c(monkeypatch):
    monkeypatch.setattr(laudo_word, "ensaio_do_caderno", _caderno)
    avalia._arq().unlink(missing_ok=True)
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        for t in c.get("/api/ensaios").json():
            c.delete(f"/api/ensaios/{t['id']}")
        yield c


def _ext(c):
    return {"Authorization": "Bearer " + c.post("/api/avalia/chave").json()["chave"]}


def _lista(c, h, *es):
    r = c.post("/api/avalia/lista", headers=h, json={"estudos": [{"id": i, "nome": n, "etapa": e, "ativo": a} for i, n, e, a in es]})
    assert r.status_code == 200, r.text
    return r.json()["enviar"]


def _envia(c, h, i, xls=True):
    f = {"caderno": ("c.docx", b"x")} | ({"planilha": ("p.xls", _brutos())} if xls else {})
    return c.post(f"/api/avalia/estudo/{i}", headers={**h, "X-Etapa": "Implantado"}, files=f)


def _vencer(i):
    d = avalia._ler()
    d["estudos"][i]["em"] = "2020-01-01T00:00:00+00:00"
    avalia._gravar(d)


def test_numero():
    assert [avalia.numero(x) for x in ("213 - CLIENTE", "208/1 - OUTRO", "208/2 - OUTRO", "195- TESTE", "Cliente - 198", "SEM NUMERO")] == ["213", "208/1", "208/2", "195", "198", None]


def test_chave_restrita(c):
    h = _ext(c)
    assert c.get("/api/ensaios", headers=h).status_code == 401  # a chave da extensão não abre o app
    assert c.post("/api/avalia/lista", json={"estudos": [{"id": "1"}]}).status_code == 401  # nem o login do app serve à extensão
    c.delete("/api/avalia/chave")
    assert c.post("/api/avalia/lista", headers=h, json={"estudos": [{"id": "1"}]}).status_code == 401


def test_cria_quando_implanta(c):
    h = _ext(c)
    antigo, novo = ("1", "100 - ANTIGO", "Implantado", True), ("2", "213 - CLIENTE", "Protocolo", True)
    assert _lista(c, h, antigo, novo) == []  # o que já estava implantado não entra sozinho; protocolo ainda não
    assert _envia(c, h, "1").status_code == 409
    novo = ("2", "213 - CLIENTE", "Implantado", True)
    inativo = ("3", "300 - X", "Implantado", False)
    assert _lista(c, h, antigo, novo, inativo) == ["2"]
    r = _envia(c, h, "2")
    assert r.json()["feito"] == "criado", r.text
    t = c.get(f"/api/ensaios/{r.json()['ensaio']}").json()
    assert t["nome"] == "213 - CLIENTE" and len(t["tratamentos"]) == 2 and t["ficha"]["fazenda"] == "Boa"
    assert {a["rotulo"]: a["valores"]["2B"] for a in t["campo"]} == {"0 DA1A": {"PERF": "17,44"}, "15 DA1A": {"SEV_F1": "4", "SEV_F2": "5", "SEV_F3": "6", "SEV_G": "1"}}
    assert _lista(c, h, antigo, novo) == []  # só confere de novo depois de algumas horas
    _vencer("2")
    assert _lista(c, h, antigo, novo) == ["2"]
    assert _envia(c, h, "2").json()["feito"] == "sem mudança"
    c.post("/api/avalia/trazer", json={"ids": ["1"]})
    assert _lista(c, h, antigo, novo) == ["1"] and _envia(c, h, "1", xls=False).json()["feito"] == "criado"
    # ensaio excluído no app não volta sozinho
    c.delete(f"/api/ensaios/{t['id']}")
    _vencer("2")
    assert _lista(c, h, antigo, novo) == []


def test_atualiza_sem_mexer_no_que_e_da_pessoa(c):
    campo = [{"id": "m", "rotulo": "0 DA1A", "data": "2026-11-06", "vars": ["PERF"], "valores": {"1A": {"PERF": "9"}}}]
    t = c.post("/api/ensaios", json={"nome": "213 - Meu nome", "local": "Meu local", "tratamentos": _caderno(0)["ensaio"]["tratamentos"][:1] + [{"code": "2", "sigla": "X", "nome": "Meu"}],
                                     "croqui": {"rows": 2, "cols": 2, "cells": [["1A", "2A"], ["2B", "1B"]]}, "campo": campo, "ficha": {"fazenda": "Minha"}}).json()
    h = _ext(c)
    assert _lista(c, h, ("2", "213 - CLIENTE", "Implantado", True)) == ["2"]
    assert _envia(c, h, "2").json() == {"ensaio": t["id"], "feito": "atualizado"}
    n = c.get(f"/api/ensaios/{t['id']}").json()
    assert (n["nome"], n["local"], n["tratamentos"][1]["nome"], n["ficha"]["fazenda"], n["ficha"]["municipio"]) == ("213 - Meu nome", "Meu local", "Meu", "Minha", "Uberaba")
    v = next(a for a in n["campo"] if a["rotulo"] == "0 DA1A")["valores"]
    assert v["1A"]["PERF"] == "9" and v["2A"]["PERF"] == "17,44"  # o digitado fica; a célula vazia é preenchida
    c.post("/api/ensaios", json={"nome": "213 - outro"})
    d = avalia._ler()
    d["estudos"] = {}
    avalia._gravar(d)
    assert _lista(c, h, ("2", "213 - CLIENTE", "Implantado", True)) == []
    assert "2 ensaios com o número 213" in c.get("/api/avalia/estado").json()["estudos"][0]["erro"]


def test_extensao_zip(c):
    z = zipfile.ZipFile(io.BytesIO(c.get("/avalia-extensao.zip").content))
    assert len(z.namelist()) == 4 and not any(b"__APP__" in z.read(n) for n in z.namelist())


def test_guarda_caderno_e_planilha(c):
    """O que chega do Avalia fica guardado: atualizar pelo Caderno lê os dois sem anexar de novo, com a folha de cada avaliação."""
    h, e = _ext(c), ("2", "213 - CLIENTE", "Implantado", True)
    c.post("/api/avalia/lista", headers=h, json={"estudos": [{"id": "9", "nome": "9 - X", "etapa": "Protocolo"}]})
    assert _lista(c, h, e) == ["2"]
    tid = _envia(c, h, "2").json()["ensaio"]
    g = c.get(f"/api/ensaios/{tid}/caderno").json()
    assert g["caderno"]["origem"] == g["planilha"]["origem"] == "Avalia" and g["caderno"]["em"] and g["planilha"]["em"]
    r = c.post(f"/api/ensaios/{tid}/caderno/ler")
    assert r.status_code == 200 and r.json()["guardado"]["nome"] == g["caderno"]["nome"]
    r = c.post(f"/api/ensaios/{tid}/campo/sistema")
    assert r.status_code == 200, r.text
    campo = c.get(f"/api/ensaios/{tid}").json()["campo"]
    assert {a["rotulo"]: a["valores"] for a in r.json()["avaliacoes"]} == {a["rotulo"]: a["valores"] for a in campo}
    # estudo trazido antes de a planilha ser guardada vem mais uma vez, e só uma
    d = avalia._ler()
    del d["estudos"]["2"]["planilha"]
    avalia._gravar(d)
    assert _lista(c, h, e) == ["2"]
    _envia(c, h, "2")
    assert _lista(c, h, e) == []
    # planilha enviada pela pessoa entra no lugar; excluir o ensaio apaga os arquivos
    assert c.post(f"/api/ensaios/{tid}/planilha", files={"planilha": ("x.xls", b"nada")}).status_code == 422
    assert c.post(f"/api/ensaios/{tid}/planilha", files={"planilha": ("nova.xls", _brutos())}).json()["planilha"]["nome"] == "nova.xls"
    c.delete(f"/api/ensaios/{tid}")
    from app import config
    assert not list((config.DATA_DIR / "cadernos").glob(f"{tid}.*"))
