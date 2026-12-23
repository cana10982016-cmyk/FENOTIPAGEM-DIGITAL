"""Laudo em Word a partir do Caderno de campo, com e sem a seção de fenotipagem.

Precisa de um Caderno real (.docx exportado do sistema de ensaios), que não fica no repositório:
CADERNO_EXEMPLO=/caminho/Caderno.docx python -m pytest tests/test_laudo_caderno.py
"""
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-laudo-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

CAD = os.environ.get("CADERNO_EXEMPLO", "")
pytestmark = pytest.mark.skipif(not (CAD and Path(CAD).exists()), reason="defina CADERNO_EXEMPLO com um Caderno .docx")


def _texto(docx: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        return z.read("word/document.xml").decode("utf8")


def test_laudo_com_e_sem_fenotipagem():
    from PIL import Image

    from app import main as M

    cad = Path(CAD).read_bytes()
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        tid = c.post("/api/ensaios", json={"nome": "Laudo do Caderno"}).json()["id"]
        info = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler", files={"caderno": ("c.docx", cad)}).json()
        assert info["trats"] and info["aviso_trats"] and info["voos"] == []
        nt, nr = len(info["trats"]), int(info["n_rep"] or 4)

        # sem fenotipagem: só o Caderno
        r = c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", files={"caderno": ("c.docx", cad)},
                   data={"teste": "scottknott", "alpha": "0.1"})
        assert r.status_code == 200, r.text
        assert "Fenotipagem digital" not in _texto(r.content)
        assert isinstance(json.loads(unquote(r.headers["x-pendencias"])), list)
        assert isinstance(json.loads(unquote(r.headers["x-conferir"])), list)

        # com fenotipagem: ensaio com os mesmos tratamentos do Caderno, croqui e dois voos
        trts = [{"code": str(x["t"]), "sigla": f"T{x['t']}", "nome": x["nome"], "ctrl": x["t"] == info["t_test"]} for x in info["trats"]]
        letras = "ABCDEFGH"[:nr]
        cells = [[f"{x['t']}{b}" for x in info["trats"]] for b in letras]
        c.put(f"/api/ensaios/{tid}", json={"tratamentos": trts, "croqui": {"kind": "frac", "rows": nr, "cols": nt, "cells": cells,
                                                                           "corners": [[.05, .05], [.95, .05], [.95, .95], [.05, .95]]}})
        prev = Path(os.environ["DATA_DIR"]) / "previa-laudo.png"
        Image.new("RGB", (600, 400), (90, 140, 60)).save(prev)
        with M.SessionLocal() as s:
            for d, k in (("2026-10-01", 0), ("2026-11-05", 8)):
                res = {f"{x['t']}{b}": {"CC": 40 + 3 * x["t"] + k + i, "VARI": 0.1 + 0.01 * x["t"], "cells": []}
                       for i, b in enumerate(letras) for x in info["trats"]}
                s.add(M.Flight(ensaio_id=tid, rotulo=d, data_voo=d, status="processado", resultados=res, previa=str(prev),
                               previa_w=600, previa_h=400, gsd_m=0.021))
            s.commit()
        info = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler", files={"caderno": ("c.docx", cad)}).json()
        assert info["aviso_trats"] is None and len(info["voos"]) == 2 and "CC" in info["voos"][0]["vars"]
        r = c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", files={"caderno": ("c.docx", cad)},
                   data={"teste": "tukey", "alpha": "0.05", "fenotipagem": "true", "vars": ["CC", "VARI"], "mapa": "CC",
                         "emissao": "2026-12-15", "empresa": ["EMPRESA TESTE LTDA.", "Rua A, 1", "", ""]})
        assert r.status_code == 200, r.text
        x = _texto(r.content)
        assert "Fenotipagem digital por imagens de drone" in x and "Tukey" in x and "EMPRESA TESTE LTDA." in x
        assert "01/10/2026" in x and "05/11/2026" in x
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            assert sum(n.startswith("word/media/") for n in z.namelist()) >= 3  # gráfico + 2 mapas (além dos logos)
        assert "com fenotipagem" in unquote(r.headers["x-nome"])

        # tratamentos que não batem com o Caderno: avisa em vez de gerar um laudo errado
        c.put(f"/api/ensaios/{tid}", json={"tratamentos": [{**t, "code": "9" + t["code"]} for t in trts]})
        r = c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", files={"caderno": ("c.docx", cad)}, data={"fenotipagem": "true", "vars": ["CC"]})
        assert r.status_code == 422 and "não batem" in r.json()["detail"]
        # arquivo que não é Caderno
        r = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler", files={"caderno": ("x.docx", b"nada")})
        assert r.status_code == 422


def test_novo_ensaio_pelo_caderno():
    """O ensaio criado pelo Caderno já sai com os códigos T, o croqui em blocos e serve para o laudo com fenotipagem."""
    from app.geometry import plots_of

    cad = Path(CAD).read_bytes()
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        r = c.post("/api/ensaios/caderno/ler", files={"caderno": ("c.docx", cad)})
        assert r.status_code == 200, r.text
        info = r.json()
        E = info["ensaio"]
        assert E["nome"] and E["tratamentos"] and sum(1 for t in E["tratamentos"] if t.get("ctrl")) == 1
        assert all(t["code"].isdigit() and t["sigla"] == "T" + t["code"] for t in E["tratamentos"])
        nr = int(info["n_rep"])
        if E.get("croqui"):
            plots = plots_of(E["croqui"], E["tratamentos"])
            assert len(plots) == len(E["tratamentos"]) * nr and all(p.trt for p in plots)
            assert len({p.bloco for p in plots}) == nr and len({p.id for p in plots}) == len(plots)
        if E["ficha"].get("latitude"):
            from app.clima import coord
            assert coord(E["ficha"]["latitude"]) is not None
        tid = c.post("/api/ensaios", json=E).json()["id"]
        info2 = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler", files={"caderno": ("c.docx", cad)}).json()
        assert info2["aviso_trats"] is None
        again = c.post("/api/ensaios/caderno/ler", files={"caderno": ("c.docx", cad)}).json()
        assert again["existente"]["id"] == tid
        assert c.post("/api/ensaios/caderno/ler", files={"caderno": ("c.docx", b"nao e docx")}).status_code == 422


def test_caderno_guardado_no_ensaio():
    """Depois de importado, o Caderno fica no ensaio: o laudo sai sem enviar o arquivo de novo."""
    cad = Path(CAD).read_bytes()
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        tid = c.post("/api/ensaios", json={"nome": "Caderno guardado"}).json()["id"]
        assert c.get(f"/api/ensaios/{tid}/caderno").json()["caderno"] is None
        r = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler")
        assert r.status_code == 422 and "Envie" in r.json()["detail"]
        assert c.post(f"/api/ensaios/{tid}/caderno", files={"caderno": ("x.docx", b"nada")}).status_code == 422
        assert c.get(f"/api/ensaios/{tid}/caderno").json()["caderno"] is None
        g = c.post(f"/api/ensaios/{tid}/caderno", files={"caderno": ("Caderno 194.docx", cad)}).json()["caderno"]
        assert g["nome"] == "Caderno 194.docx" and g["em"]
        info = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler").json()
        assert info["trats"] and info["guardado"]["nome"] == "Caderno 194.docx"
        r = c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", data={"teste": "scottknott", "alpha": "0.1"})
        assert r.status_code == 200, r.text
        c.delete(f"/api/ensaios/{tid}")
        from app import config
        assert not (config.DATA_DIR / "cadernos" / f"{tid}.docx").exists()


def test_nome_do_responsavel_com_titulo():
    from app.laudo_caderno.caderno import RESPONSAVEL, nome_responsavel
    for nome in (None, "", "Leandro Nascimento", "Eng. Agr. Leandro nascimento", "Eng. Agrônomo Leandro Nascimento", RESPONSAVEL):
        assert nome_responsavel(nome) == "MSc. Eng. Agr. Leandro Nascimento"
    assert nome_responsavel("Maria Silva") == "Eng. Agr. Maria Silva"
    assert nome_responsavel("Dra. Maria Silva") == "Dra. Maria Silva"
    assert nome_responsavel("Agripino Souza") == "Eng. Agr. Agripino Souza"


def _caso(letras, trats, conc, disc=()):
    """Ensaio mínimo: letras/valores de TCH por tratamento."""
    from app.laudo_caderno.conferir import pontos
    r = {"variavel": "TCH", "periodos": [{}], "cv": [{"v": 8.0}],
         "linhas": [{"t": t, "vals": [{"v": v, "letra": le}]} for t, (v, le) in letras.items()]}
    return " | ".join(pontos({"resultados": [r]}, trats, 1, list(disc), list(conc)))


def test_pontos_a_conferir():
    T = {1: [{"produto": "Testemunha", "dose": "-"}], 2: [{"produto": "NPK", "dose": "600"}],
         3: [{"produto": "NPK", "dose": "600"}, {"produto": "Bio", "dose": "11"}],
         4: [{"produto": "NPK", "dose": "600"}, {"produto": "Bio", "dose": "15"}]}
    iguais = {1: (88.4, "a"), 2: (92.0, "a"), 3: (87.5, "a"), 4: (90.2, "a")}
    ruim = _caso(iguais, T, ["Houve sinergia dos produtos com o formulado.", "Conclui-se ser vantajoso o aumento da dosagem de Bio."])
    assert "sinergia" in ruim and "isolado de Bio" in ruim and "T3 e T4" in ruim and "88,4 contra 87,5 a 92,0" in ruim
    bom = _caso(iguais, T, ["Os tratamentos foram estatisticamente semelhantes à testemunha para o TCH.",
                            "A maior dose apresentou tendência numérica de ganho."])
    assert bom == ""
    # com o produto isolado no ensaio, sinergia não é apontada; diferença estatística precisa constar na conclusão
    difere = {1: (88.4, "b"), 2: (92.0, "b"), 3: (87.5, "b"), 4: (110.2, "a"), 5: (90.0, "b")}
    x = _caso(difere, {**T, 5: [{"produto": "Bio", "dose": "11"}]}, ["Houve sinergia dos produtos."])
    assert "sinergia" not in x and "TCH teve diferença estatística" in x and "T4 (110,2)" in x


def test_altura_que_diminui():
    from app.laudo_caderno.conferir import pontos
    r = {"variavel": "Altura de plantas", "periodos": [{"rotulo": "150 DA1A"}, {"rotulo": "180 DA1A"}], "cv": [],
         "linhas": [{"t": 1, "vals": [{"v": 220.3, "letra": "a"}, {"v": 218.0, "letra": "a"}]},
                    {"t": 3, "vals": [{"v": 222.6, "letra": "a"}, {"v": 207.1, "letra": "a"}]}]}
    x = " | ".join(pontos({"resultados": [r]}, {1: [{"produto": "Testemunha"}], 3: [{"produto": "Bio", "dose": "11"}]}, 1, [], []))
    assert "T3 (222,6 para 207,1, 150 DA1A para 180 DA1A)" in x and "T1 (" not in x


def test_diferenca_minima():
    from app.laudo_caderno.conferir import dif_minima
    # t(12 gl; 5%) = 2,1788: DBC com 5 tratamentos e 4 repetições
    assert abs(dif_minima(10, '4', 5) - 2.1788 * 10 * (2 / 4) ** 0.5) < 0.01
    assert dif_minima(None, 4, 5) is None and dif_minima(10, 'XX', 5) is None and dif_minima(10, 2, 2) is None
