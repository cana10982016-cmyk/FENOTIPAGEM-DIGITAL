"""Sincronização com o Avalia (sistema de ensaios), pelo navegador da pessoa.

O login do Avalia tem proteção contra robôs, então o servidor não entra lá. Uma extensão do Chrome, com a pessoa já logada
no Avalia, manda a lista de estudos; aqui se decide quais interessam e a extensão envia o Caderno e a planilha deles.

Regras: estudo ativo na etapa "Implantado" sem ensaio no app vira ensaio novo. Os que já estavam implantados quando a
sincronização foi ligada só entram se a pessoa pedir. Em ensaio que já existe só entram avaliações, clima do Caderno e campos
vazios da ficha: nome, tratamentos, croqui, voos e o que foi digitado no app ficam como estão.
"""
from __future__ import annotations

import io
import json
import re
import secrets
import threading
import zipfile
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import campo_sistema, config
from .auth import current_user, make_sync_token, sync_user
from .db import Trial, User, get_session
from .geometry import plots_of

rotas = APIRouter()
_trava = threading.RLock()
IMPLANTADO = "implantado"
REVER = timedelta(hours=6)    # de quanto em quanto tempo um estudo já trazido é conferido de novo
REPETIR = timedelta(hours=1)  # depois de um erro
POR_VEZ = 5                   # estudos por conferência, para não pesar no Avalia


def _arq():
    return config.DATA_DIR / "avalia.json"


def _ler() -> dict:
    try:
        d = json.loads(_arq().read_text(encoding="utf8"))
    except (OSError, ValueError):
        d = {}
    return {"versao": None, "antigos": None, "pedidos": [], "estudos": {}, "ultima": None, **d}


def _gravar(d: dict) -> None:
    tmp = _arq().with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf8")
    tmp.replace(_arq())


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def numero(nome: str) -> str | None:
    """Número do estudo, que é o do nome: '213 - CLIENTE' -> '213', '208/1 - OUTRO' -> '208/1', 'Cliente - 198' -> '198'."""
    n = nome or ""
    m = re.match(r"\s*(\d+(?:\s*/\s*\d+)?)", n) or re.search(r"-\s*(\d+(?:\s*/\s*\d+)?)\s*$", n)
    return "/".join(str(int(x)) for x in m.group(1).split("/")) if m else None


def _da_extensao(authorization: str = Header(""), s: Session = Depends(get_session)) -> User:
    return sync_user(authorization.removeprefix("Bearer ").strip(), _ler()["versao"], s)


# ------------------------------------------------------------------ tela do app

@rotas.post("/api/avalia/chave")
def ligar(u: User = Depends(current_user)):
    """Liga a sincronização neste navegador. A chave só serve para as rotas da extensão."""
    with _trava:
        d = _ler()
        if not d["versao"]:
            d["versao"] = secrets.token_hex(8)
            _gravar(d)
    return {"chave": make_sync_token(u, d["versao"])}


@rotas.delete("/api/avalia/chave")
def desligar(_: User = Depends(current_user)):
    """Desliga em todos os navegadores: as chaves entregues deixam de valer."""
    with _trava:
        d = _ler()
        d["versao"] = None
        _gravar(d)
    return {"ok": True}


@rotas.get("/api/avalia/estado")
def estado(_: User = Depends(current_user), s: Session = Depends(get_session)):
    d = _ler()
    existe = set(s.scalars(select(Trial.id)))
    itens = [{"id": k, "nome": v.get("nome", ""), "tid": v.get("tid") if v.get("tid") in existe else None, "em": v.get("em"), "erro": v.get("erro", ""),
              "avisos": v.get("avisos", []), "feito": v.get("feito", ""), "antigo": bool(v.get("oferta")), "pedido": k in d["pedidos"]}
             for k, v in d["estudos"].items()]
    return {"ligado": bool(d["versao"]), "ultima": d["ultima"], "estudos": itens, "endereco": config.LINK_BASE.rstrip("/")}


class PedidoIn(BaseModel):
    ids: list[str] = Field(max_length=500)


@rotas.post("/api/avalia/trazer")
def trazer(body: PedidoIn, _: User = Depends(current_user)):
    """A pessoa pediu para criar no app estudos que já estavam implantados (ou cujo ensaio foi excluído aqui)."""
    with _trava:
        d = _ler()
        d["pedidos"] = sorted(set(d["pedidos"]) | {i for i in body.ids if i in d["estudos"]})
        _gravar(d)
    return {"ok": True}


# ------------------------------------------------------------------ extensão

class EstudoIn(BaseModel):
    id: str = Field(pattern=r"^\d{1,12}$")
    nome: str = Field(default="", max_length=300)
    etapa: str = Field(default="", max_length=60)
    ativo: bool = True


class ListaIn(BaseModel):
    estudos: list[EstudoIn] = Field(max_length=5000)


def _do_numero(s: Session, nome: str) -> list[int]:
    n = numero(nome)
    return [i for i, x in s.execute(select(Trial.id, Trial.nome)) if n and numero(x) == n]


def _passou(v: dict, prazo: timedelta) -> bool:
    return not v.get("em") or _agora() - datetime.fromisoformat(v["em"]) >= prazo


@rotas.post("/api/avalia/lista")
def lista(body: ListaIn, _: User = Depends(_da_extensao), s: Session = Depends(get_session)):
    """Recebe os estudos do Avalia e devolve os que a extensão deve enviar agora."""
    if not body.estudos:
        raise HTTPException(422, "Lista de estudos vazia.")
    with _trava:
        d = _ler()
        impl = [e for e in body.estudos if e.ativo and e.etapa.strip().lower() == IMPLANTADO]
        if d["antigos"] is None:
            d["antigos"] = [e.id for e in impl]
        antigos, pedidos = set(d["antigos"]), set(d["pedidos"])
        existe = set(s.scalars(select(Trial.id)))
        novos, velhos = [], []
        for e in body.estudos:
            v = d["estudos"].get(e.id)
            implantado = e in impl
            if not implantado and not (v and v.get("tid") in existe and v.get("etapa") != e.etapa):
                continue  # depois de implantado, ainda vem uma vez a cada mudança de etapa (ex.: Finalizado)
            v = d["estudos"].setdefault(e.id, {})
            v["nome"], v["oferta"] = e.nome, False
            if v.get("tid") in existe:
                # estudos trazidos antes de o app guardar a planilha vêm mais uma vez
                sem_planilha = "planilha" not in v and not v.get("erro")
                if sem_planilha or v.get("etapa") != e.etapa or _passou(v, REPETIR if v.get("erro") else REVER):
                    velhos.append((v.get("em") or "", e.id))
                continue
            iguais = _do_numero(s, e.nome)
            if len(iguais) > 1:
                v["erro"] = f"Há {len(iguais)} ensaios com o número {numero(e.nome)} no app. Deixe só um com esse número."
                continue
            if not iguais and (e.id in antigos or v.get("tid")) and e.id not in pedidos:
                v["oferta"], v["erro"] = True, ""  # já estava implantado, ou o ensaio foi excluído no app: só se pedirem
                continue
            if e.id in pedidos or _passou(v, REPETIR):
                novos.append((v.get("em") or "", e.id))
        d["ultima"] = _agora().isoformat()
        _gravar(d)
        return {"enviar": [i for _, i in (sorted(novos) + sorted(velhos))[:POR_VEZ]]}


class FalhaIn(BaseModel):
    erro: str = Field(max_length=500)


@rotas.post("/api/avalia/estudo/{eid}/falha")
def falha(eid: str, body: FalhaIn, _: User = Depends(_da_extensao)):
    _anota(eid, erro=body.erro)
    return {"ok": True}


def _anota(eid: str, **kv) -> None:
    with _trava:
        d = _ler()
        if eid in d["estudos"]:
            d["estudos"][eid].update({"em": _agora().isoformat(), **kv})
            _gravar(d)


def _junta_campo(atual: list, novas: list) -> list:
    """Avaliação que veio do sistema recebe os valores novos; na digitada no app só entram as células vazias."""
    L = json.loads(json.dumps(atual or []))
    for n in novas:
        old = next((a for a in L if a.get("rotulo") == n["rotulo"] and (a.get("origem") == "sistema" or (a.get("data") or "") == (n["data"] or ""))), None)
        if old is None:
            L.append({"id": "a" + secrets.token_hex(5), **{k: n[k] for k in ("rotulo", "data", "vars", "valores")}, "origem": "sistema"})
            continue
        manual = old.get("origem") != "sistema"
        if not manual:
            old["data"] = n["data"] or old.get("data")
        old["vars"] = list(dict.fromkeys([*(old.get("vars") or []), *n["vars"]]))
        vals = old.setdefault("valores", {})
        for p, v in n["valores"].items():
            tem = vals.setdefault(p, {})
            tem.update({k: x for k, x in v.items() if not manual or tem.get(k) in (None, "")})
    return sorted(L, key=lambda a: a.get("data") or "9")


def _avaliacoes(t: Trial, planilha: bytes | None, avisos: list, plano: list | None = None) -> list:
    if not planilha:
        return []
    try:
        r = campo_sistema.para_avaliacoes(campo_sistema.ler(planilha, plano), plots_of(t.croqui or {}, t.tratamentos or []))
    except campo_sistema.PlanilhaErro:
        return []  # estudo recém-instalado: a planilha ainda não tem valores
    fora = r["fora"] + r["repetidas"]
    if fora:
        avisos.append(f"Parcelas da planilha que não batem com o croqui do ensaio: {', '.join(fora[:12])}{'…' if len(fora) > 12 else ''}.")
    avisos += r["avisos"][:20]
    return r["avaliacoes"]


@rotas.post("/api/avalia/estudo/{eid}")
def estudo(eid: str, caderno: UploadFile = File(...), planilha: UploadFile | None = File(None), plano: str = Form("", max_length=200_000), etapa: str = Header("", alias="X-Etapa"),
           u: User = Depends(_da_extensao), s: Session = Depends(get_session)):
    """Cria ou atualiza o ensaio com o Caderno e a planilha do estudo."""
    from . import laudo_word, main
    cad = main._ler_upload(caderno, main._CADERNO_MAX, "Caderno")
    xls = main._ler_upload(planilha, main._CADERNO_MAX, "Planilha") if planilha is not None else None
    try:
        pl = [p for p in json.loads(plano or "[]") if isinstance(p, dict) and all(isinstance(a, dict) for a in p.get("av") or [])]
    except (ValueError, TypeError):
        pl = []
    with _trava:
        d = _ler()
        v = d["estudos"].get(eid)
        if v is None:
            raise HTTPException(404, "Estudo fora da lista.")
        try:
            lido = laudo_word.ensaio_do_caderno(cad)
        except ValueError as ex:
            _anota(eid, erro=str(ex))
            raise HTTPException(422, str(ex))
        E, avisos = lido["ensaio"], list(lido["avisos"])
        t = s.get(Trial, v["tid"]) if v.get("tid") else None
        if t is None:
            iguais = _do_numero(s, v["nome"])
            if len(iguais) > 1:
                _anota(eid, erro="Há mais de um ensaio com este número no app.")
                raise HTTPException(409, "Há mais de um ensaio com este número no app.")
            t = s.get(Trial, iguais[0]) if iguais else None
        if t is None:
            if eid in set(d["antigos"] or []) and eid not in d["pedidos"]:
                raise HTTPException(409, "Este estudo já estava implantado e não foi pedido no app.")
            t = Trial(criado_por=u.id, nome=(v["nome"] or E["nome"]).strip(), ajustes={"thr_mode": "otsu", "thr_value": 0.05},
                      croqui={"kind": None, "corners": None, "rows": 4, "cols": 6, "margin": 8, "gx": 4, "gy": 5, "cells": [], **(E.get("croqui") or {})},
                      **{k: E.get(k) or "" for k in ("cliente", "local", "cultura", "variedade", "observacoes")},
                      tratamentos=E["tratamentos"], ficha=E["ficha"])
            t.campo = _junta_campo([], _avaliacoes(t, xls, avisos, pl))
            s.add(t)
            feito = "criado"
        else:
            avs = _avaliacoes(t, xls, avisos, pl)
            campo = _junta_campo(t.campo or [], avs)
            ficha = dict(t.ficha or {})
            for k, x in E["ficha"].items():
                if k == "clima":
                    if (ficha.get("clima") or {}).get("fonte", x["fonte"]) == x["fonte"]:
                        ficha["clima"] = x
                elif ficha.get(k) in (None, ""):
                    ficha[k] = x
            mudou = campo != (t.campo or []) or ficha != (t.ficha or {})
            if mudou:
                t.campo, t.ficha, t.atualizado_em = campo, ficha, _agora()
            so = [x["sigla"] for x in E["tratamentos"] if x["code"] not in {str(y.get("code")) for y in t.tratamentos or []}]
            if so:
                avisos.append(f"Tratamentos do Avalia que não estão no ensaio: {', '.join(so)}. Use Atualizar pelo Caderno de campo para incluir.")
            feito = "atualizado" if mudou else "sem mudança"
        s.commit()
        main._caderno_salvar(t.id, cad, f"Caderno {re.sub(r'[^\w .()-]+', ' ', t.nome)[:120].strip()}.docx", "Avalia")
        if xls:
            main._planilha_salvar(t.id, xls, f"Planilha {re.sub(r'[^\w .()-]+', ' ', t.nome)[:120].strip()}.xls", pl, "Avalia")
        d["pedidos"] = [i for i in d["pedidos"] if i != eid]
        _gravar(d)
        _anota(eid, tid=t.id, etapa=etapa or v.get("etapa"), erro="", avisos=avisos, feito=feito, oferta=False, planilha=bool(xls))
        return {"ensaio": t.id, "feito": feito}


@rotas.get("/avalia-extensao.zip")
def extensao():
    """Extensão do Chrome pronta para instalar, já com o endereço deste app."""
    pasta, app_url = config.FRONTEND_DIR / "avalia-extensao", config.LINK_BASE.rstrip("/")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(pasta.iterdir()):
            z.writestr(f"avalia-fenotipagem/{f.name}", f.read_text(encoding="utf8").replace("__APP__", app_url))
    return Response(b.getvalue(), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="avalia-fenotipagem.zip"'})
