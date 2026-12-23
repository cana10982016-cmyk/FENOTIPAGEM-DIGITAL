"""Textos do laudo escritos pela IA: pedido montado a partir do Caderno, resposta convertida para o gerador,
cache por Caderno, chave colada pelo administrador e queda para os textos automáticos quando a IA falha.
Não chama a API de verdade (cliente falso).

Precisa de um Caderno real (.docx exportado do sistema de ensaios), que não fica no repositório:
CADERNO_EXEMPLO=/caminho/Caderno.docx python -m pytest tests/test_textos_ia.py
"""
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-ia-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app import laudo_word  # noqa: E402
from app.main import app  # noqa: E402

laudo_word._gerador()  # põe a pasta do gerador no caminho (textos_auto, caderno, gerar_relatorio)

CAD = os.environ.get("CADERNO_EXEMPLO", "")
pytestmark = pytest.mark.skipif(not (CAD and Path(CAD).exists()), reason="defina CADERNO_EXEMPLO com um Caderno .docx")


class _Stream:
    def __init__(self, resp):
        self.resp = resp

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.resp


class ClienteFalso:
    """Imita client.beta.messages.stream(...) e guarda o pedido."""

    def __init__(self, resposta: dict, stop="end_turn"):
        self.pedidos = []
        self.resposta, self.stop = resposta, stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kw):
        self.pedidos.append(kw)
        bloco = SimpleNamespace(type="text", text=json.dumps(self.resposta, ensure_ascii=False))
        return _Stream(SimpleNamespace(stop_reason=self.stop, content=[bloco]))


def _ensaio():
    laudo_word._gerador()
    from caderno import ler_caderno
    import gerar_relatorio as g
    return g, g.Ensaio(ler_caderno(CAD), {})


def _resposta(chaves):
    return {
        "titulo": "EFICIÊNCIA AGRONÔMICA DE TESTE (Saccharum officinarum L.)",
        "objetivo": "Avaliar a eficiência e praticabilidade de um produto de teste.",
        "introducao": ["Parágrafo um da introdução.", "Parágrafo dois."],
        "discussao": [{"chave": k, "paragrafos": [f"Na Tabela {{TAB}}, discussão de {k} pela IA (Figura {{FIG}})."]} for k in chaves]
        + [{"chave": "inexistente", "paragrafos": ["não entra"]}],
        "conclusoes": ["a) Primeira conclusão;", "b) Segunda conclusão."],
        "referencias_extra": ["AUTOR, A. Obra de teste. 2010."],
    }


def test_pedido_e_conversao():
    import textos_auto as ta
    g, E = _ensaio()
    chaves = [k for k, _ in ta.chaves_blocos(E)]
    assert chaves
    cli = ClienteFalso(_resposta(chaves))
    tx = ta.escrever(E, "Scott-Knott", "10", client=cli)
    kw = cli.pedidos[0]
    assert kw["model"] == ta.MODELO and kw["output_config"]["format"]["schema"] == ta.SCHEMA
    msg = kw["messages"][0]["content"]
    assert "<dados_do_ensaio>" in msg and "Scott-Knott a 10%" in msg
    for t in E.T:
        assert f"T{t}:" in msg
    assert all(f'"{k}"' in msg for k in chaves)
    assert tx["textos_ia"] and list(tx["discussao_blocos"]) == chaves  # a chave inexistente é descartada
    assert tx["conclusoes"][-1].endswith(".") and tx["introducao"] and tx["referencias_extra"]


def test_recusa_vira_erro():
    import textos_auto as ta
    _, E = _ensaio()
    with pytest.raises(RuntimeError):
        ta.escrever(E, "Scott-Knott", "10", client=ClienteFalso({}, stop="refusal"))


def _texto(docx: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        return z.read("word/document.xml").decode("utf8")


def test_laudo_com_textos_da_ia(monkeypatch):
    import textos_auto as ta
    _, E = _ensaio()
    chaves = [k for k, _ in ta.chaves_blocos(E)]
    cad = Path(CAD).read_bytes()
    chamadas = []

    def escrever_falso(E_, teste, nivel, client=None, **kw):
        chamadas.append((teste, nivel))
        return ta.converter(E_, _resposta(chaves))

    monkeypatch.setattr(ta, "escrever", escrever_falso)
    monkeypatch.setattr(laudo_word, "textos_ensaio", lambda mapa: {})  # como um ensaio sem textos preparados
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        tid = c.post("/api/ensaios", json={"nome": "Laudo IA"}).json()["id"]
        # sem chave: a IA não aparece e o laudo sai com os textos automáticos
        laudo_word.salvar_chave_ia("")
        assert c.get("/api/laudo-ia").json()["ativa"] is False
        info = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler", files={"caderno": ("c.docx", cad)}).json()
        assert info["ia"] is False
        assert c.put("/api/laudo-ia", json={"chave": "não é chave"}).status_code == 422
        r = c.put("/api/laudo-ia", json={"chave": "sk-ant-api03-" + "x" * 40})
        assert r.status_code == 200 and r.json()["ativa"] is True
        assert laudo_word.chave_ia().startswith("sk-ant-")
        info = c.post(f"/api/ensaios/{tid}/laudo-caderno/ler", files={"caderno": ("c.docx", cad)}).json()
        assert info["ia"] is True

        sem = c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", files={"caderno": ("c.docx", cad)}, data={"teste": "scottknott", "alpha": "0.1"})
        assert sem.status_code == 200 and "pela IA" not in _texto(sem.content) and not chamadas

        com = c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", files={"caderno": ("c.docx", cad)},
                     data={"teste": "scottknott", "alpha": "0.1", "ia": "true"})
        assert com.status_code == 200, com.text
        xml = _texto(com.content)
        assert f"discussão de {chaves[0]} pela IA" in xml and "Primeira conclusão" in xml and "{TAB}" not in xml
        pend = json.loads(unquote(com.headers["x-pendencias"]))
        assert "escritos pela IA" in pend[0]
        assert not any("Conclusões geradas automaticamente" in p for p in pend)

        # mesmo Caderno de novo: vem do cache, sem chamar a IA
        c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", files={"caderno": ("c.docx", cad)},
               data={"teste": "scottknott", "alpha": "0.1", "ia": "true"})
        assert len(chamadas) == 1

        # IA com erro (outro teste de médias, sem cache): o laudo sai assim mesmo, com aviso
        def falha(*a, **k):
            raise RuntimeError("sem conexão")
        monkeypatch.setattr(ta, "escrever", falha)
        r = c.post(f"/api/ensaios/{tid}/laudo-caderno.docx", files={"caderno": ("c.docx", cad)},
                   data={"teste": "tukey", "alpha": "0.05", "ia": "true"})
        assert r.status_code == 200
        assert "não conseguiu" in json.loads(unquote(r.headers["x-pendencias"]))[0]
        laudo_word.salvar_chave_ia("")


def test_exemplos_do_banco_entram_no_pedido(monkeypatch):
    import anthropic
    from app.db import SessionLocal, WritingSample
    import textos_auto as ta
    _, E = _ensaio()
    cli = ClienteFalso(_resposta([k for k, _ in ta.chaves_blocos(E)]))
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: cli)
    with TestClient(app):  # cria as tabelas
        with SessionLocal() as s:
            s.query(WritingSample).delete()
            s.commit()
        cad = Path(CAD).read_bytes()
        laudo_word.textos_ia(cad, "Tukey", "5")
        assert "TRECHO DE TESTE" not in cli.pedidos[-1]["messages"][0]["content"]
        with SessionLocal() as s:
            s.add(WritingSample(tipo="fungicida", ano=2026, dados={"objetivo": "TRECHO DE TESTE", "discussao": [], "conclusoes": []}))
            s.commit()
        laudo_word.textos_ia(cad, "Tukey", "5")  # exemplo novo: o texto guardado antes não é reaproveitado
        assert len(cli.pedidos) == 2 and "TRECHO DE TESTE" in cli.pedidos[-1]["messages"][0]["content"]
        laudo_word.textos_ia(cad, "Tukey", "5")
        assert len(cli.pedidos) == 2


def test_exemplos_de_estilo_sem_avisos_ao_revisor():
    import textos_auto as ta
    _, E = _ensaio()
    exs = ta.exemplos(E, "fertilizante")
    assert exs and "[XX" not in json.dumps(exs, ensure_ascii=False)
