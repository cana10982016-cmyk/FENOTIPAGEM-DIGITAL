"""API do INOVAAGRO Fenotipagem."""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import shutil
import time
import uuid

import jwt
import numpy as np
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import config, espaco, stats
from .indices import INDICES, RasterError
from .auth import admin_user, bootstrap_admin, check_password, current_user, hash_password, make_token
from .db import Flight, PreviewImage, SessionLocal, Trial, User, get_session, init_db
from .geometry import croqui_do_voo, croqui_ready, plots_geojson, plots_of

log = logging.getLogger("fenotipagem")
DB_ERRO = ""


def _data_ok(d: str | None) -> str:
    """AAAA-MM-DD válida, ou vazio."""
    try:
        return datetime.strptime((d or "").strip(), "%Y-%m-%d").strftime("%Y-%m-%d") if d else ""
    except ValueError:
        return ""


def _fix_bad_dates(s: Session) -> None:
    """Voos gravados com data inválida (ex.: tirada errado do nome do arquivo) ficam sem data."""
    for f in s.scalars(select(Flight).where(Flight.data_voo != "")):
        if not _data_ok(f.data_voo):
            bad = "/".join(reversed(f.data_voo.split("-")))
            if f.rotulo in (bad, f.data_voo):
                f.rotulo = Path(f.arquivo or "voo").stem[:100]
            f.data_voo = ""
    s.commit()


def _local_path(p: str) -> str:
    """Caminho gravado em outro computador (ex.: C:\\...\\dados\\voos\\x.tif) -> o mesmo arquivo na pasta de dados daqui."""
    if not p or Path(p).exists():
        return p
    parts = [x for x in re.split(r"[\\/]", p) if x]
    if len(parts) >= 2:
        cand = config.DATA_DIR / parts[-2] / parts[-1]
        if cand.exists() or Path(str(cand).removesuffix(ORIG)).exists():
            return str(cand)
    return p


def _fix_paths(s: Session) -> None:
    """Depois de mudar o sistema de computador (ex.: do PC para o servidor), acerta os caminhos dos arquivos."""
    n = 0
    for f in s.scalars(select(Flight)):
        for k in ("caminho", "previa", "dsm_caminho"):
            v = getattr(f, k) or ""
            nv = _local_path(v)
            if nv != v:
                setattr(f, k, nv); n += 1
    if n:
        log.info("caminhos de %d arquivos acertados para a pasta %s", n, config.DATA_DIR)
    s.commit()


def _sem_senha(msg: str) -> str:
    return re.sub(r"(://[^:/@\s]+:)[^@\s]+@", r"\1***@", msg)[:500]


@asynccontextmanager
async def lifespan(app: FastAPI):
    global DB_ERRO
    try:
        init_db()
    except Exception as e:  # o site sobe mesmo assim e mostra o erro em /api/saude
        DB_ERRO = _sem_senha(str(e))
        log.error("não consegui conectar ao banco: %s", DB_ERRO)
        yield
        return
    with SessionLocal() as s:
        bootstrap_admin(s)
        _fix_bad_dates(s)
        if config.PERMITIR_ENVIO:
            _fix_paths(s)
            try:
                espaco.limpar_sobras()
            except Exception:  # noqa: BLE001 — a limpeza nunca impede o site de subir
                log.exception("falha na limpeza de sobras")
        if config.PERMITIR_ENVIO:
            # voos que estavam no meio do processamento quando o servidor parou
            for f in s.scalars(select(Flight).where(Flight.status.in_(["preparando", "calculando"]))):
                f.status, f.erro = "erro", "O servidor reiniciou durante o processamento. Processe de novo."
            s.commit()
            _store_missing_previews(s)
            for t in s.scalars(select(Trial)).all():  # crescimento em altura dos voos já processados
                _crescimento(s, t)
    if config.PERMITIR_ENVIO:
        from . import odm
        odm.start_worker(_prepare)
        import threading
        threading.Thread(target=_recortar_odm_antigos, name="recortar-odm", daemon=True).start()
        if config.COPIA_DIARIA:
            from . import copia
            copia.iniciar()
        if config.RECALCULAR_ANTIGOS:
            import threading
            threading.Thread(target=_recalcular_antigos, name="recalcular-antigos", daemon=True).start()
    yield


def _preview_bytes(png_path: str | Path) -> bytes:
    """Converte a pré-visualização em WebP (bem menor que o PNG) para guardar no banco."""
    buf = io.BytesIO()
    with Image.open(png_path) as im:
        im.save(buf, "WEBP", quality=85, method=4)
    return buf.getvalue()


def _store_preview(s: Session, f: Flight) -> None:
    if not f.previa or not Path(f.previa).exists():
        return
    row = s.get(PreviewImage, f.id) or PreviewImage(voo_id=f.id)
    row.tipo, row.dados = "image/webp", _preview_bytes(f.previa)
    s.add(row)


def _store_missing_previews(s: Session) -> None:
    """Voos preparados antes desta versão: copia a pré-visualização para o banco."""
    have = set(s.scalars(select(PreviewImage.voo_id)))
    for f in s.scalars(select(Flight).where(Flight.previa != "")):
        if f.id not in have:
            try:
                _store_preview(s, f)
                s.commit()
            except Exception:
                s.rollback()
                log.exception("falha ao guardar a pré-visualização do voo %s", f.id)


app = FastAPI(title="INOVAAGRO Fenotipagem", version="0.1.0", lifespan=lifespan)


# ------------------------------------------------------------------ esquemas

class LoginIn(BaseModel):
    email: str
    senha: str


class PasswordIn(BaseModel):
    atual: str
    nova: str = Field(min_length=8)


class UserIn(BaseModel):
    email: str
    nome: str = ""
    senha: str = Field(min_length=6)
    admin: bool = False


class TrialIn(BaseModel):
    nome: str | None = None
    cliente: str | None = None
    local: str | None = None
    cultura: str | None = None
    variedade: str | None = None
    observacoes: str | None = None
    tratamentos: list | None = None
    croqui: dict | None = None
    ajustes: dict | None = None
    campo: list | None = None
    ficha: dict | None = None


class FlightIn(BaseModel):
    rotulo: str | None = None
    data_voo: str | None = None
    bandas: dict | None = None


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "nome": u.nome, "admin": u.admin, "ativo": u.ativo}


def flight_out(f: Flight, with_results: bool = False) -> dict:
    d = {k: getattr(f, k) for k in ("id", "ensaio_id", "rotulo", "data_voo", "arquivo", "tamanho", "status", "erro", "crs", "georref",
                                     "largura", "altura", "gsd_m", "previa_w", "previa_h", "limites", "otsu", "limiar_usado",
                                     "bandas", "dsm_arquivo", "altura_info", "alinhamento", "qualidade", "odm_fotos", "odm_qualidade", "odm_progresso")}
    d["processado_em"] = f.processado_em.isoformat() if f.processado_em else None
    d["tem_resultados"] = bool(f.resultados)
    d["recortado"] = bool(f.caminho) and Path(f.caminho + ORIG).exists()
    d["pode_montar"] = _pode_montar(f)
    if with_results:
        d["resultados"] = f.resultados or {}
    return d


def _pode_montar(f: Flight) -> bool:
    """A montagem falhou e as fotos ainda estão no servidor: dá para montar de novo sem reenviar."""
    if f.status != "erro" or not f.odm_fotos or f.caminho or not config.PERMITIR_ENVIO:
        return False
    from . import odm
    return odm.fotos_guardadas(f) >= 5


def trial_out(t: Trial, with_results: bool = False) -> dict:
    return {"id": t.id, "nome": t.nome, "cliente": t.cliente, "local": t.local, "cultura": t.cultura, "variedade": t.variedade,
            "observacoes": t.observacoes, "tratamentos": t.tratamentos or [], "croqui": t.croqui or {}, "ajustes": t.ajustes or {},
            "campo": t.campo or [], "ficha": t.ficha or {},
            "criado_em": t.criado_em.isoformat() if t.criado_em else None,
            "atualizado_em": t.atualizado_em.isoformat() if t.atualizado_em else None,
            "voos": [flight_out(f, with_results) for f in t.voos], "graus_dia": _graus_dia(t)}


def _graus_dia(t: Trial) -> dict | None:
    from . import clima
    try:
        return clima.graus_dia_ensaio(t)
    except Exception:  # noqa: BLE001 — clima incompleto não pode derrubar a tela do ensaio
        return None


def get_trial(s: Session, tid: int) -> Trial:
    t = s.get(Trial, tid)
    if not t:
        raise HTTPException(404, "Ensaio não encontrado.")
    return t


def get_flight(s: Session, fid: int) -> Flight:
    f = s.get(Flight, fid)
    if not f:
        raise HTTPException(404, "Voo não encontrado.")
    return f


# ------------------------------------------------------------------ login e usuários

_ODM_CACHE = {"t": 0.0, "v": None}


def _odm_info():
    import time
    if not config.PERMITIR_ENVIO:
        return None
    if time.time() - _ODM_CACHE["t"] > 30:
        from . import odm
        _ODM_CACHE["v"], _ODM_CACHE["t"] = odm.info(), time.time()
    return _ODM_CACHE["v"]


_EM_ENVIO = {"n": 0}


@app.exception_handler(espaco.SemEspaco)
async def _sem_espaco(request, exc):
    return JSONResponse({"detail": str(exc)}, 507)


@app.exception_handler(StarletteHTTPException)
async def _erro_http(request, exc):
    """O FastAPI responde em inglês, sem o motivo, quando não consegue gravar o arquivo que está chegando."""
    if exc.detail == "There was an error parsing the body":
        if espaco.disco_cheio(exc.__cause__):
            return JSONResponse({"detail": "O disco do servidor encheu durante o envio. Exclua voos que não usa mais e envie de novo"}, 507)
        return JSONResponse({"detail": "O arquivo chegou incompleto ao servidor. Confira a internet e envie de novo"}, exc.status_code)
    return await http_exception_handler(request, exc)


@app.middleware("http")
async def _conta_envios(request, call_next):
    """Conta os envios de arquivos em andamento: a atualização automática do servidor espera eles terminarem."""
    envio = request.method in ("POST", "PUT") and "multipart" in request.headers.get("content-type", "")
    if envio:
        _EM_ENVIO["n"] += 1
    try:
        return await call_next(request)
    finally:
        if envio:
            _EM_ENVIO["n"] -= 1


def _ocupado() -> list[str]:
    """O que impede reiniciar o servidor agora: envios, montagens e processamentos em andamento."""
    motivos = []
    if _EM_ENVIO["n"] > 0:
        motivos.append(f"{_EM_ENVIO['n']} envio(s) de arquivo")
    try:
        with SessionLocal() as s:
            for st, n in s.execute(select(Flight.status, func.count()).where(
                    Flight.status.in_(["montando", "preparando", "calculando"])).group_by(Flight.status)):
                motivos.append(f"{n} voo(s) {st}")
            from . import odm
            agora = time.time()
            for fid in s.scalars(select(Flight.id).where(Flight.status == "fotos")):
                d = odm.fotos_dir(fid)
                if d.exists() and agora - d.stat().st_mtime < 1800:  # fotos chegando nos últimos 30 min
                    motivos.append(f"fotos chegando no voo {fid}")
    except Exception as e:  # noqa: BLE001
        motivos.append(f"não consegui conferir: {e}")
    if _RECALC["voo"]:
        motivos.append(f"recalculando o voo {_RECALC['voo']} com os índices novos")
    return motivos


def _recortes() -> dict:
    try:
        from . import recorte
        return {str(k): v for k, v in recorte.RESULTADOS.items()}
    except Exception:  # noqa: BLE001
        return {}


@app.get("/api/saude")
def health():
    if DB_ERRO:
        return {"ok": False, "erro_banco": DB_ERRO, "ocupado": False}
    i = _odm_info()
    motivos = _ocupado()
    return {"ok": True, "envio": config.PERMITIR_ENVIO, "odm": bool(i), "ocupado": bool(motivos), "motivos": motivos,
            "versao": config.VERSAO, "recortes": _recortes(),
            "odm_info": {k: i.get(k) for k in ("version", "engineVersion", "taskQueueCount", "maxImages")} if i else None}


@app.post("/api/auth/login")
def login(body: LoginIn, s: Session = Depends(get_session)):
    u = s.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not u or not u.ativo or not check_password(body.senha, u.senha_hash):
        raise HTTPException(401, "E-mail ou senha incorretos.")
    return {"token": make_token(u), "usuario": user_out(u)}


@app.get("/api/auth/eu")
def me(u: User = Depends(current_user)):
    return user_out(u)


@app.get("/api/fundo")
def fundo(_: User = Depends(current_user)):
    """Fontes de imagem de satélite para o fundo do mapa (a Esri sempre; Google e Mapbox se configurados)."""
    fontes = [{"id": "esri", "nome": "Esri"}]
    if config.MAPBOX_TOKEN:
        fontes.insert(0, {"id": "mapbox", "nome": "Mapbox (mais recente)"})
    out = {"fontes": fontes, "mapbox_token": config.MAPBOX_TOKEN or None, "google": None}
    if config.GOOGLE_MAPS_KEY:
        fontes.insert(0, {"id": "google", "nome": "Google (mais recente)"})
        # passe curto só para os ladrilhos (a tag <img> não manda o cabeçalho de login)
        out["google"] = jwt.encode({"fundo": 1, "exp": int(time.time()) + 12 * 3600}, config.SECRET_KEY, algorithm="HS256")
    return out


_GSESS: dict = {}


def _google_session() -> str:
    import requests
    if _GSESS.get("s") and _GSESS.get("exp", 0) > time.time() + 3600:
        return _GSESS["s"]
    r = requests.post(f"https://tile.googleapis.com/v1/createSession?key={config.GOOGLE_MAPS_KEY}",
                      json={"mapType": "satellite", "language": "pt-BR", "region": "BR"}, timeout=15)
    if r.status_code != 200:
        log.warning("Google Map Tiles: createSession %s %s", r.status_code, r.text[:300])
        raise HTTPException(502, "O Google recusou a chave do mapa (veja se a Map Tiles API está ativada).")
    d = r.json()
    _GSESS.update(s=d["session"], exp=float(d.get("expiry", time.time() + 86400)))
    return _GSESS["s"]


def _check_fundo(k: str) -> None:
    if not config.GOOGLE_MAPS_KEY:
        raise HTTPException(404, "Fundo do Google não configurado.")
    try:
        if not jwt.decode(k, config.SECRET_KEY, algorithms=["HS256"]).get("fundo"):
            raise HTTPException(401, "Passe inválido.")
    except jwt.PyJWTError:
        raise HTTPException(401, "Passe expirado.")


@app.get("/api/fundo/google/{z}/{x}/{y}")
def fundo_google(z: int, x: int, y: int, k: str = Query("")):
    import requests
    _check_fundo(k)
    url = f"https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?session={_google_session()}&key={config.GOOGLE_MAPS_KEY}"
    r = requests.get(url, timeout=15)
    if r.status_code != 200:
        if r.status_code in (401, 403):
            _GSESS.clear()
        raise HTTPException(404, "Sem imagem nesse zoom.")
    return Response(r.content, media_type=r.headers.get("content-type", "image/jpeg"),
                    headers={"Cache-Control": r.headers.get("cache-control", "private, max-age=86400")})


@app.get("/api/fundo/google/credito")
def fundo_google_credito(k: str = Query(""), zoom: int = 18, n: float = 0, s: float = 0, e: float = 0, w: float = 0):
    """Texto de direitos autorais que o Google exige mostrar para a área vista."""
    import requests
    _check_fundo(k)
    try:
        r = requests.get("https://tile.googleapis.com/tile/v1/viewport", timeout=15, params={
            "session": _google_session(), "key": config.GOOGLE_MAPS_KEY, "zoom": zoom, "north": n, "south": s, "east": e, "west": w})
        return {"texto": r.json().get("copyright", "") if r.status_code == 200 else ""}
    except Exception:
        return {"texto": ""}


@app.put("/api/auth/senha")
def change_password(body: PasswordIn, u: User = Depends(current_user), s: Session = Depends(get_session)):
    if not check_password(body.atual, u.senha_hash):
        raise HTTPException(400, "A senha atual está errada.")
    u = s.get(User, u.id)
    u.senha_hash = hash_password(body.nova)
    s.commit()
    return {"ok": True}


@app.get("/api/usuarios")
def list_users(_: User = Depends(admin_user), s: Session = Depends(get_session)):
    return [user_out(u) for u in s.scalars(select(User).order_by(User.nome))]


@app.post("/api/usuarios", status_code=201)
def create_user(body: UserIn, _: User = Depends(admin_user), s: Session = Depends(get_session)):
    email = body.email.strip().lower()
    if s.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Já existe um usuário com esse e-mail.")
    u = User(email=email, nome=body.nome, senha_hash=hash_password(body.senha), admin=body.admin)
    s.add(u)
    s.commit()
    return user_out(u)


@app.delete("/api/usuarios/{uid}")
def deactivate_user(uid: int, me_: User = Depends(admin_user), s: Session = Depends(get_session)):
    u = s.get(User, uid)
    if not u:
        raise HTTPException(404, "Usuário não encontrado.")
    if u.id == me_.id:
        raise HTTPException(400, "Você não pode desativar a própria conta.")
    u.ativo = False
    s.commit()
    return {"ok": True}


# ------------------------------------------------------------------ ensaios

@app.get("/api/indices")
def list_indices():
    return INDICES


@app.get("/api/ensaios")
def list_trials(_: User = Depends(current_user), s: Session = Depends(get_session)):
    rows = s.execute(select(Trial, func.count(Flight.id)).outerjoin(Flight).group_by(Trial.id).order_by(Trial.atualizado_em.desc())).all()
    lims: dict[int, list] = {}
    for tid, lim in s.execute(select(Flight.ensaio_id, Flight.limites).where(Flight.limites.is_not(None))).all():
        lims.setdefault(tid, []).append(lim)
    return [{"id": t.id, "nome": t.nome, "cliente": t.cliente, "local": t.local, "cultura": t.cultura,
             "tratamentos": len(t.tratamentos or []), "voos": n, "regiao": _regiao(t, lims.get(t.id, [])),
             "atualizado_em": t.atualizado_em.isoformat() if t.atualizado_em else None} for t, n in rows]


def _regiao(t: Trial, limites: list) -> list | None:
    """Retângulo [oeste, sul, leste, norte] do ensaio (plano de voo, croqui e voos), para reconhecer
    de qual ensaio são as fotos do drone pelo GPS."""
    pts: list = []
    try:
        pv = ((t.ajustes or {}).get("plano_voo") or {}).get("area") or []
        if len(pv) >= 3:
            pts += [(float(lo), float(la)) for la, lo in pv]
        c = t.croqui or {}
        if c.get("kind") == "lonlat" and c.get("corners"):
            pts += [(float(lo), float(la)) for lo, la in c["corners"]]
        for lim in limites:
            if lim and len(lim) == 4:
                pts += [(float(lim[0]), float(lim[1])), (float(lim[2]), float(lim[3]))]
    except (TypeError, ValueError):
        pass
    pts = [p for p in pts if -180 <= p[0] <= 180 and -90 <= p[1] <= 90]
    if not pts:
        return None
    return [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]


@app.post("/api/ensaios", status_code=201)
def create_trial(body: TrialIn, u: User = Depends(current_user), s: Session = Depends(get_session)):
    data = body.model_dump(exclude_none=True)
    data.setdefault("nome", "Novo ensaio")
    data.setdefault("croqui", {"kind": None, "corners": None, "rows": 4, "cols": 6, "margin": 8, "gx": 4, "gy": 5, "cells": []})
    data.setdefault("ajustes", {"thr_mode": "otsu", "thr_value": 0.05})
    t = Trial(criado_por=u.id, **data)
    s.add(t)
    s.commit()
    return trial_out(t)


@app.get("/api/ensaios/{tid}")
def read_trial(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    return trial_out(get_trial(s, tid), with_results=True)


@app.put("/api/ensaios/{tid}")
def update_trial(tid: int, body: TrialIn, _: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(t, k, v)
    t.atualizado_em = datetime.now(timezone.utc)
    s.commit()
    return trial_out(t)


@app.delete("/api/ensaios/{tid}")
def delete_trial(tid: int, u: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    if not (u.admin or t.criado_por == u.id):
        raise HTTPException(403, "Só quem criou o ensaio ou o administrador pode excluí-lo.")
    paths = [p for f in t.voos for p in (f.caminho, f.previa, f.dsm_caminho) if p]
    paths += [p + ORIG for f in t.voos for p in (f.caminho, f.dsm_caminho) if p]
    fids = [f.id for f in t.voos]
    from . import odm
    odm_res = [p for f in t.voos if f.odm_fotos for p in odm.resultados(f)]
    if fids:
        s.execute(delete(PreviewImage).where(PreviewImage.voo_id.in_(fids)))
    s.delete(t)
    s.commit()
    paths += [str(_caderno_path(tid)), str(_caderno_path(tid).with_suffix(".json")), str(_planilha_path(tid)), str(_planilha_path(tid).with_suffix(".xls.json"))]
    for p in paths:
        Path(p).unlink(missing_ok=True)
    for p in odm_res:
        espaco.apagar_resultado(p)
    for fid in fids:
        shutil.rmtree(odm.fotos_dir(fid), ignore_errors=True)
    return {"ok": True}


# ------------------------------------------------------------------ voos (ortomosaicos)

ALLOWED = re.compile(r"\.(tif|tiff|jpg|jpeg|png)$", re.I)


def _prepare(fid: int) -> None:
    from . import raster  # só no computador do servidor (o site de consulta não processa)
    with SessionLocal() as s:
        f = s.get(Flight, fid)
        if not f:
            return
        try:
            info = raster.inspect(f.caminho)
            f.largura, f.altura, f.crs, f.georref, f.gsd_m = info["width"], info["height"], info["crs"], info["georref"], info["gsd_m"]
            out = config.PREVIEW_DIR / f"{Path(f.caminho).stem}.png"
            pv = raster.make_preview(f.caminho, out, config.PREVIEW_MAX_PX, f.bandas)
            f.previa, f.previa_w, f.previa_h, f.limites, f.otsu = str(out), pv["previa_w"], pv["previa_h"], pv["limites"], pv["otsu"]
            f.qualidade = _qualidade(f, s.get(Trial, f.ensaio_id))
            _store_preview(s, f)
            f.status, f.erro = "pronto", ""
        except RasterError as e:
            f.status, f.erro = "erro", str(e)
        except Exception as e:  # arquivo corrompido ou formato não suportado
            log.exception("falha ao preparar voo %s", fid)
            f.status, f.erro = "erro", f"Não consegui ler a imagem: {e}"
        s.commit()
        pronto, tid = f.status == "pronto", f.ensaio_id
    if pronto and not _auto_alinhar(tid, fid):
        _auto_process(tid, fid)


def _recortar_odm_antigos() -> None:
    """Mosaicos montados pelo ODM antes do recorte automático: corta na área do ensaio e prepara de novo
    (pré-visualização, resolução e índices). Cada voo é recortado uma vez só."""
    from . import recorte
    try:
        with SessionLocal() as s:
            fila = []
            for f in s.scalars(select(Flight).where(Flight.status.in_(["pronto", "processado"]))):
                if not (f.arquivo or "").startswith("Ortomosaico ODM"):
                    continue
                t = s.get(Trial, f.ensaio_id)
                if not t:
                    continue
                res = recorte.recortar_voo(f.caminho, f.dsm_caminho, t.ajustes, t.croqui)
                if res != "já recortado antes":
                    recorte.registrar(f.id, res)
                if res == "ok":
                    fila.append(f.id)
        for fid in fila:
            log.info("voo %s: mosaico do ODM recortado na área do ensaio", fid)
            _prepare(fid)
    except Exception:  # noqa: BLE001
        log.exception("falha ao recortar mosaicos antigos do ODM")


def _qualidade(f: Flight, t: Trial | None) -> dict | None:
    """Confere resolução, cobertura do croqui, nitidez, sombra de nuvem e estouro. Nunca impede o voo de seguir."""
    from . import qualidade
    try:
        c = croqui_do_voo(t.croqui, f.id) if t else {}  # a data com croqui próprio é medida na área dela
        return qualidade.avaliar(f.caminho, c if croqui_ready(c) else None, f.bandas)
    except Exception:  # noqa: BLE001
        log.exception("não consegui avaliar a qualidade do voo %s", f.id)
        return f.qualidade


def _croqui_ok(t: Trial) -> bool:
    if not croqui_ready(t.croqui or {}):
        return False
    plots = plots_of(t.croqui, t.tratamentos or [])
    return bool(plots) and all(p.trt for p in plots)


# Índice que só existe nos voos calculados pela versão atual. Quando entrarem índices novos, troque por um deles:
# ao reiniciar, o servidor recalcula sozinho os voos antigos (sem reenviar nada).
MARCA_CALC = "TGI"
_RECALC: dict = {"voo": None}


def _desatualizado(f: Flight) -> bool:
    r = f.resultados or {}
    if f.status != "processado" or not r or not f.caminho or not Path(f.caminho).exists():
        return False
    return not any(MARCA_CALC in (v or {}) for v in r.values())


def _recalcular_antigos() -> None:
    """Recalcula, um por vez, os voos processados antes dos índices novos (TGI, CIELab, mato, falhas/ha, uniformidade...).
    Os resultados antigos continuam à vista até o novo cálculo terminar."""
    try:
        with SessionLocal() as s:
            fila = [(f.ensaio_id, f.id) for f in s.scalars(select(Flight).order_by(Flight.id)) if _desatualizado(f)]
            fila = [(tid, fid) for tid, fid in fila if (t := s.get(Trial, tid)) and _croqui_ok(t)]
        # cada voo é tentado uma vez por marca: se o servidor cair no meio (falta de memória), não entra em laço
        reg = config.DATA_DIR / "recalculo.json"
        try:
            feitos = json.loads(reg.read_text()) if reg.exists() else {}
        except Exception:  # noqa: BLE001
            feitos = {}
        tentados = set(feitos.get(MARCA_CALC, []))
        fila = [(tid, fid) for tid, fid in fila if fid not in tentados]
        if fila:
            log.info("recalculando %d voo(s) antigos com os índices novos", len(fila))
        for tid, fid in fila:
            tentados.add(fid)
            reg.write_text(json.dumps({MARCA_CALC: sorted(tentados)}))
            _RECALC["voo"] = fid
            try:
                _process(tid, [fid], recalculo=True)
            except Exception:  # noqa: BLE001
                log.exception("falha ao recalcular o voo %s", fid)
    finally:
        _RECALC["voo"] = None


def _auto_process(tid: int, fid: int) -> None:
    """Voo novo (ou DSM novo) num ensaio com croqui pronto: calcula os índices e a altura sem esperar o botão Processar."""
    with SessionLocal() as s:
        t = s.get(Trial, tid)
        if not t or not _croqui_ok(t):
            return
    _process(tid, [fid])


def _gravar(origem, dest: Path) -> None:
    """Grava o arquivo recebido; se não couber, não deixa um pedaço para trás."""
    try:
        with dest.open("wb") as out:
            shutil.copyfileobj(origem, out, length=8 * 1024 * 1024)
    except OSError as e:
        dest.unlink(missing_ok=True)
        if espaco.disco_cheio(e):
            raise espaco.SemEspaco("O disco do servidor encheu durante o envio. Exclua voos que não usa mais e envie de novo") from e
        raise


@app.get("/api/espaco")
def conferir_espaco(tamanho: int = Query(0, ge=0), _: User = Depends(current_user)):
    """A tela confere antes de enviar um arquivo grande (ele ocupa o dobro enquanto é recebido)."""
    espaco.exigir(tamanho * 2, "receber este arquivo")
    return {"ok": True, "livre": espaco.livre()}


@app.post("/api/ensaios/{tid}/voos", status_code=201)
def upload_flight(tid: int, bg: BackgroundTasks, arquivo: UploadFile = File(...), rotulo: str = Form(""), data_voo: str = Form(""),
                  _: User = Depends(current_user), s: Session = Depends(get_session)):
    if not config.PERMITIR_ENVIO:
        raise HTTPException(409, "Este endereço é só para consulta. Envie os ortomosaicos e processe pelo computador do servidor.")
    t = get_trial(s, tid)
    name = Path(arquivo.filename or "imagem.tif").name
    if not ALLOWED.search(name):
        raise HTTPException(400, "Envie um GeoTIFF (.tif) ou uma imagem JPG/PNG.")
    dest = config.UPLOAD_DIR / f"{tid}_{uuid.uuid4().hex[:10]}{Path(name).suffix.lower()}"
    _gravar(arquivo.file, dest)
    data_voo = _data_ok(data_voo)
    f = Flight(ensaio_id=t.id, rotulo=rotulo or data_voo or name, data_voo=data_voo, arquivo=name, caminho=str(dest),
               tamanho=dest.stat().st_size, status="preparando")
    s.add(f)
    s.commit()
    bg.add_task(_prepare, f.id)
    return flight_out(f)


class FotosIn(BaseModel):
    rotulo: str = ""
    data_voo: str = ""
    qualidade: str = "completo"
    tamanho: int = Field(0, ge=0)  # soma das fotos em bytes, para conferir o espaço antes do envio


def _need_envio():
    if not config.PERMITIR_ENVIO:
        raise HTTPException(409, "Este endereço é só para consulta. Envie as fotos pelo computador do servidor.")


@app.post("/api/ensaios/{tid}/fotos", status_code=201)
def start_photos(tid: int, body: FotosIn, _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Cria um voo que será montado pelo OpenDroneMap a partir das fotos (enviadas em lotes depois)."""
    _need_envio()
    t = get_trial(s, tid)
    if body.tamanho:
        espaco.exigir(body.tamanho * (1 + espaco.FATOR_MONTAGEM), "receber e montar estas fotos")
    q = body.qualidade if body.qualidade in ("rapido", "completo", "maxima") else "completo"
    f = Flight(ensaio_id=t.id, rotulo=body.rotulo or body.data_voo or "Fotos do drone", data_voo=_data_ok(body.data_voo),
               arquivo="Fotos do drone", status="fotos", odm_qualidade=q, odm_fotos=0, tamanho=0)
    s.add(f)
    s.commit()
    from . import odm
    odm.fotos_dir(f.id).mkdir(parents=True, exist_ok=True)
    return flight_out(f)


@app.post("/api/voos/{fid}/fotos")
def upload_photos(fid: int, fotos: list[UploadFile] = File(...), _: User = Depends(current_user), s: Session = Depends(get_session)):
    _need_envio()
    from . import odm
    f = get_flight(s, fid)
    if f.status != "fotos":
        raise HTTPException(409, "Este voo já foi enviado para a montagem.")
    d = odm.fotos_dir(f.id)
    d.mkdir(parents=True, exist_ok=True)
    n, tam = 0, 0
    for up in fotos:
        name = Path(up.filename or "").name
        if Path(name).suffix.lower() not in odm.FOTO_EXT:
            continue
        dest = d / name
        _gravar(up.file, dest)
        n, tam = n + 1, tam + dest.stat().st_size
    f.odm_fotos = sum(1 for p in d.iterdir() if p.suffix.lower() in odm.FOTO_EXT)
    f.tamanho = sum(p.stat().st_size for p in d.iterdir())
    f.arquivo = f"{f.odm_fotos} fotos do drone"
    s.commit()
    return flight_out(f)


@app.post("/api/voos/{fid}/montar")
def assemble(fid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    _need_envio()
    f = get_flight(s, fid)
    if f.status not in ("fotos", "erro") or not f.odm_fotos:
        raise HTTPException(409, "Envie as fotos antes de montar.")
    if f.odm_fotos < 5:
        raise HTTPException(400, "Envie pelo menos 5 fotos com sobreposição.")
    from . import odm
    if odm.fotos_guardadas(f) < 5:
        raise HTTPException(409, "As fotos deste voo não estão mais no servidor. Exclua o voo e envie de novo.")
    odm.apagar_parciais(f)
    odm.exigir_espaco(f)
    for u in {f.odm_uuid, f.odm_uuid_dsm} - {"", None}:
        odm.remove_task(u)
    f.status, f.erro, f.odm_uuid, f.odm_uuid_dsm, f.odm_progresso = "montando", "", "", "", None
    s.commit()
    return flight_out(f)


@app.put("/api/voos/{fid}")
def update_flight(fid: int, body: FlightIn, bg: BackgroundTasks, _: User = Depends(current_user), s: Session = Depends(get_session)):
    f = get_flight(s, fid)
    data = body.model_dump(exclude_none=True)
    if "data_voo" in data:
        data["data_voo"] = _data_ok(data["data_voo"])
    bandas = data.pop("bandas", None)
    for k, v in data.items():
        setattr(f, k, v)
    if bandas is not None and bandas != (f.bandas or {}):
        if not config.PERMITIR_ENVIO:
            raise HTTPException(409, "Troque as bandas pelo computador do servidor.")
        f.bandas = {k: int(bandas.get(k) or 0) for k in ("r", "g", "b", "re", "nir")}
        f.status, f.erro, f.resultados = "preparando", "", None
        s.commit()
        bg.add_task(_prepare, f.id)
        return flight_out(f)
    s.commit()
    if "data_voo" in data:
        _crescimento(s, f.ensaio)
    return flight_out(f)


@app.delete("/api/voos/{fid}")
def delete_flight(fid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    f = get_flight(s, fid)
    for p in (f.caminho, f.previa, f.dsm_caminho, f.caminho and f.caminho + ORIG, f.dsm_caminho and f.dsm_caminho + ORIG):
        if p:
            Path(p).unlink(missing_ok=True)
    if f.odm_uuid or f.odm_fotos:
        from . import odm
        if f.status == "montando":
            for u in {f.odm_uuid, f.odm_uuid_dsm} - {"", None}:
                odm.remove_task(u)
        shutil.rmtree(odm.fotos_dir(f.id), ignore_errors=True)
        for p in odm.resultados(f):
            espaco.apagar_resultado(p)
    s.execute(delete(PreviewImage).where(PreviewImage.voo_id == f.id))
    t = f.ensaio
    s.delete(f)
    s.commit()
    _crescimento(s, t)
    return {"ok": True}


@app.get("/api/voos/{fid}")
def read_flight(fid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    return flight_out(get_flight(s, fid), with_results=True)


@app.post("/api/voos/{fid}/dsm")
def upload_dsm(fid: int, bg: BackgroundTasks, arquivo: UploadFile = File(...), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Modelo digital de superfície (DSM) do mesmo voo, para a altura de plantas."""
    if not config.PERMITIR_ENVIO:
        raise HTTPException(409, "Este endereço é só para consulta. Envie os arquivos pelo computador do servidor.")
    f = get_flight(s, fid)
    name = Path(arquivo.filename or "dsm.tif").name
    if not re.search(r"\.(tif|tiff)$", name, re.I):
        raise HTTPException(400, "Envie o DSM em GeoTIFF (.tif).")
    dest = config.UPLOAD_DIR / f"{f.ensaio_id}_{uuid.uuid4().hex[:10]}_dsm.tif"
    _gravar(arquivo.file, dest)
    from . import raster
    try:
        raster.inspect_dsm(dest)
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(e) if isinstance(e, RasterError) else f"Não consegui ler o DSM: {e}")
    if f.dsm_caminho:
        Path(f.dsm_caminho).unlink(missing_ok=True)
        Path(f.dsm_caminho + ORIG).unlink(missing_ok=True)
    f.dsm_arquivo, f.dsm_caminho = name, str(dest)
    s.commit()
    if f.status in ("pronto", "processado") and f.previa:
        bg.add_task(_auto_process, f.ensaio_id, f.id)  # recalcula com a altura
    return flight_out(f)


@app.post("/api/voos/{fid}/baixar")
def download_link(fid: int, tipo: str = "orto", _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Endereço curto (30 min) para baixar o ortomosaico ou o DSM direto pelo navegador, sem passar o arquivo pela memória."""
    f = get_flight(s, fid)
    cam = f.dsm_caminho if tipo == "dsm" else f.caminho
    if not cam or not Path(cam).exists():
        raise HTTPException(404, "O arquivo deste voo não está no servidor.")
    k = jwt.encode({"baixar": fid, "tipo": tipo, "exp": int(time.time()) + 1800}, config.SECRET_KEY, algorithm="HS256")
    return {"url": f"/api/voos/{fid}/arquivo?k={k}"}


@app.get("/api/voos/{fid}/arquivo")
def download_file(fid: int, k: str, s: Session = Depends(get_session)):
    try:
        d = jwt.decode(k, config.SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Link expirado. Clique em baixar de novo.")
    if d.get("baixar") != fid:
        raise HTTPException(401, "Link inválido.")
    f = get_flight(s, fid)
    dsm = d.get("tipo") == "dsm"
    cam = f.dsm_caminho if dsm else f.caminho
    if not cam or not Path(cam).exists():
        raise HTTPException(404, "O arquivo deste voo não está no servidor.")
    base = re.sub(r"[^\w.-]+", "-", f"{f.rotulo or 'voo'}-{fid}").strip("-")
    return FileResponse(cam, filename=f"{base}-{'dsm' if dsm else 'ortomosaico'}{Path(cam).suffix}")


@app.delete("/api/voos/{fid}/dsm")
def delete_dsm(fid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    f = get_flight(s, fid)
    if f.dsm_caminho:
        Path(f.dsm_caminho).unlink(missing_ok=True)
        Path(f.dsm_caminho + ORIG).unlink(missing_ok=True)
    f.dsm_arquivo, f.dsm_caminho = "", ""
    s.commit()
    return flight_out(f)


# ------------------------------------------------------------------ recorte pelo croqui
# O recorte substitui o ortomosaico (e o DSM) do voo dentro da plataforma. O arquivo original fica guardado ao lado
# (<arquivo>.original) para desfazer ou recortar de novo com outra margem.
ORIG = ".original"


class RecorteIn(BaseModel):
    margem_m: float = Field(2.0, ge=0, le=200)


def _clip(tid: int, fids: list[int], margem: float | None) -> None:
    """Recorta (margem em metros) ou restaura o original (margem None); depois refaz a prévia e os índices."""
    from . import raster
    reproc = []
    with SessionLocal() as s:
        t = s.get(Trial, tid)
        croqui = dict(t.croqui or {}) if t else {}
        for fid in fids:
            f = s.get(Flight, fid)
            if not f:
                continue
            tinha = bool(f.resultados)
            try:
                for cam in (f.caminho, f.dsm_caminho):
                    if not cam:
                        continue
                    orig = Path(cam + ORIG)
                    if margem is None:
                        if orig.exists():
                            orig.replace(cam)
                        continue
                    if not orig.exists():
                        Path(cam).replace(orig)
                    tmp = Path(cam + ".tmp.tif")
                    try:
                        raster.clip_to_croqui(orig, croqui_do_voo(croqui, f.id), margem, tmp)
                        tmp.replace(cam)
                    except Exception:
                        tmp.unlink(missing_ok=True)
                        if not Path(cam).exists():
                            orig.replace(cam)
                        raise
                s.commit()
            except RasterError as e:
                f.status, f.erro = "erro", str(e)
                s.commit()
                continue
            except Exception as e:
                log.exception("falha ao recortar voo %s", fid)
                f.status, f.erro = "erro", f"Falha no recorte: {e}"
                s.commit()
                continue
            if tinha:
                reproc.append(fid)
    for fid in fids:
        _prepare(fid)
    if reproc:
        with SessionLocal() as s:
            for fid in reproc:
                f = s.get(Flight, fid)
                if f and f.status == "pronto":
                    f.status = "calculando"
            s.commit()
        _process(tid, reproc)


def _clip_flights(t: Trial, voo: int | None, restaurar: bool) -> list[Flight]:
    if not config.PERMITIR_ENVIO:
        raise HTTPException(409, "Este endereço é só para consulta. Recorte pelo computador do servidor.")
    fl = [f for f in t.voos if f.caminho and Path(f.caminho).exists() and (voo is None or f.id == voo)
          and f.status in ("pronto", "processado", "erro")]
    if restaurar:
        fl = [f for f in fl if Path(f.caminho + ORIG).exists()]
    if not fl:
        raise HTTPException(400, "Nenhum voo recortado para restaurar." if restaurar else "Nenhum voo pronto para recortar.")
    return fl


@app.post("/api/ensaios/{tid}/recorte")
def clip_trial(tid: int, body: RecorteIn, bg: BackgroundTasks, voo: int | None = None, _: User = Depends(current_user),
               s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    cq = t.croqui or {}
    if not cq.get("corners") or len(cq["corners"]) != 4:
        raise HTTPException(400, "Marque os 4 cantos do croqui antes de recortar.")
    if cq.get("kind") != "lonlat":
        raise HTTPException(400, "O recorte precisa de um ortomosaico georreferenciado (GeoTIFF com coordenadas).")
    fl = _clip_flights(t, voo, False)
    for f in fl:
        f.status, f.erro = "preparando", ""
    t.ajustes = {**(t.ajustes or {}), "recorte_m": body.margem_m}
    s.commit()
    bg.add_task(_clip, tid, [f.id for f in fl], body.margem_m)
    return trial_out(t)


@app.delete("/api/ensaios/{tid}/recorte")
def unclip_trial(tid: int, bg: BackgroundTasks, voo: int | None = None, _: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    fl = _clip_flights(t, voo, True)
    for f in fl:
        f.status, f.erro = "preparando", ""
    s.commit()
    bg.add_task(_clip, tid, [f.id for f in fl], None)
    return trial_out(t)


# ------------------------------------------------------------------ alinhamento entre datas

class AlinharIn(BaseModel):
    ref: int


class DeslocarIn(BaseModel):
    dx_m: float = Field(0, ge=-50, le=50)
    dy_m: float = Field(0, ge=-50, le=50)


def _area_croqui(t: Trial) -> list[float] | None:
    c = t.croqui or {}
    if c.get("kind") != "lonlat" or not croqui_ready(c):
        return None
    xs, ys = [p[0] for p in c["corners"]], [p[1] for p in c["corners"]]
    return [min(xs), min(ys), max(xs), max(ys)]


def _orig_ou(cam: str) -> str:
    return cam + ORIG if cam and Path(cam + ORIG).exists() else cam


def _mover_arquivos(t: Trial, f: Flight, dx: float = 0.0, dy: float = 0.0, T: list | None = None, ancora: list | None = None) -> None:
    """Move a georreferência do ortomosaico e do DSM (e dos originais guardados pelo recorte); refaz o recorte.
    Sem T: deslocamento dx (leste), dy (norte) em metros. Com T: correção afim em metros locais em volta da âncora."""
    from . import alinhamento, raster
    for cam in (f.caminho, f.dsm_caminho):
        if not cam:
            continue
        orig = Path(cam + ORIG)
        for p in ([cam, orig] if orig.exists() else [cam]):
            if T is None:
                alinhamento.deslocar(p, dx, dy)
            else:
                alinhamento.aplicar(p, T, ancora)
        if orig.exists():
            # o recorte foi feito com a imagem no lugar errado: recorta de novo do original já alinhado
            tmp = Path(cam + ".tmp.tif")
            try:
                raster.clip_to_croqui(orig, croqui_do_voo(t.croqui, f.id), float((t.ajustes or {}).get("recorte_m") or 2), tmp)
                tmp.replace(cam)
            except Exception:  # noqa: BLE001 - se não der para recortar, fica o recorte antigo (já movido)
                tmp.unlink(missing_ok=True)
                log.exception("não consegui recortar de novo o voo %s depois de alinhar", f.id)


def _T_atual(a: dict | None) -> tuple[list, list | None]:
    """Correção total já aplicada ao voo (alinhamentos antigos só têm o deslocamento)."""
    from .alinhamento import IDENT
    a = a or {}
    if a.get("T"):
        return list(a["T"]), a.get("ancora")
    dx, dy = float(a.get("dx_m") or 0), float(a.get("dy_m") or 0)
    return ([1.0, 0.0, dx, 0.0, 1.0, dy] if (dx or dy) else list(IDENT)), a.get("ancora")


def _soma(a: dict | None, dx: float, dy: float, T: list | None = None, ancora: list | None = None, **extra) -> dict:
    """Acumula a correção nova (deslocamento ou T) sobre a já aplicada."""
    import math as _m
    from .alinhamento import compor
    tot, anc = _T_atual(a)
    novo = T if T is not None else [1.0, 0.0, dx, 0.0, 1.0, dy]
    anc = anc or ancora  # o chamador calcula T com a âncora já guardada no voo, quando houver
    tot = compor(novo, tot)
    giro = _m.degrees(_m.atan2(tot[3] - tot[1], tot[0] + tot[4]))
    escala = _m.sqrt(abs(tot[0] * tot[4] - tot[1] * tot[3]))
    out = {"dx_m": round(tot[2], 3), "dy_m": round(tot[5], 3), "T": [round(v, 9) for v in tot], "ancora": anc,
           "em": datetime.now(timezone.utc).isoformat(timespec="seconds"), **extra}
    if abs(giro) > 1e-4 or abs(escala - 1) > 1e-6:
        out.update(giro_graus=round(giro, 3), escala=round(escala, 5))
    return out


def _alinhar(tid: int, fids: list[int], ref_id: int, antes: dict[int, str] | None = None) -> None:
    """Mede e corrige o deslocamento de cada voo em relação ao voo de referência (correlação de fase)."""
    from . import alinhamento
    from .raster import _bands, _rgb_ids
    mover = []
    with SessionLocal() as s:
        t, ref = s.get(Trial, tid), s.get(Flight, ref_id)
        if not t or not ref:
            return
        area = _area_croqui(t)
        for fid in fids:
            f = s.get(Flight, fid)
            if not f or f.id == ref.id:
                continue
            volta = (antes or {}).get(fid) or ("processado" if f.resultados else "pronto")
            try:
                r = alinhamento.estimar(_orig_ou(ref.caminho), _orig_ou(f.caminho), area,
                                        _rgb_ids(_bands(ref.bandas)), _rgb_ids(_bands(f.bandas)))
                d = math.hypot(r["dx_m"], r["dy_m"])
                if r["confianca"] < alinhamento.CONF_MIN or d > alinhamento.MAX_DESLOC_M:
                    f.alinhamento = {**(f.alinhamento or {"dx_m": 0, "dy_m": 0}), "ref": ref.id, "metodo": "auto",
                                     "aviso": "Não achei com segurança a mesma área na data de referência. Ajuste à mão com as setas."}
                    f.status = volta
                elif d < 0.03:
                    f.alinhamento = _soma(f.alinhamento, 0, 0, metodo="auto", ref=ref.id, confianca=r["confianca"])
                    f.status = volta
                else:
                    _mover_arquivos(t, f, r["dx_m"], r["dy_m"])
                    f.alinhamento = _soma(f.alinhamento, r["dx_m"], r["dy_m"], metodo="auto", ref=ref.id,
                                          confianca=r["confianca"], ultimo=[r["dx_m"], r["dy_m"]])
                    mover.append(fid)
            except Exception as e:  # noqa: BLE001
                log.exception("falha ao alinhar o voo %s", fid)
                f.alinhamento = {**(f.alinhamento or {"dx_m": 0, "dy_m": 0}), "ref": ref.id, "metodo": "auto",
                                 "aviso": f"Não consegui alinhar: {e}"}
                f.status = volta
            s.commit()
    for fid in mover:
        _prepare(fid)


def _auto_alinhar(tid: int, fid: int) -> bool:
    """Voo novo num ensaio com data de referência: alinha antes de calcular. True se cuidou do voo."""
    with SessionLocal() as s:
        t, f = s.get(Trial, tid), s.get(Flight, fid)
        ref_id = int((t.ajustes or {}).get("voo_ref") or 0) if t else 0
        ref = s.get(Flight, ref_id) if ref_id else None
        if not f or f.alinhamento is not None or not f.georref or not ref or ref.id == fid or not ref.caminho \
                or not Path(ref.caminho).exists() or not ref.georref:
            return False
        f.status = "preparando"
        s.commit()
    _alinhar(tid, [fid], ref_id, {fid: "pronto"})
    with SessionLocal() as s:
        f = s.get(Flight, fid)
        movido = f is not None and f.status != "pronto"  # quando moveu, o _prepare já calculou
    if not movido:
        _auto_process(tid, fid)
    return True


def _deslocar_bg(fid: int, dx: float, dy: float, metodo: str) -> None:
    from .alinhamento import inversa
    with SessionLocal() as s:
        f = s.get(Flight, fid)
        if not f:
            return
        t = s.get(Trial, f.ensaio_id)
        try:
            if metodo == "desfeito":
                tot, anc = _T_atual(f.alinhamento)
                _mover_arquivos(t, f, T=inversa(tot), ancora=anc or [0.0, 0.0])
                f.alinhamento = {"dx_m": 0, "dy_m": 0, "metodo": "desfeito",
                                 "em": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            else:
                _mover_arquivos(t, f, dx, dy)
                f.alinhamento = _soma(f.alinhamento, dx, dy, metodo=metodo, ref=(f.alinhamento or {}).get("ref"))
            s.commit()
        except Exception as e:  # noqa: BLE001
            log.exception("falha ao mover o voo %s", fid)
            f.status, f.erro = "erro", f"Não consegui mover a imagem: {e}"
            s.commit()
            return
    _prepare(fid)


def _voo_movel(s: Session, fid: int) -> Flight:
    if not config.PERMITIR_ENVIO:
        raise HTTPException(409, "Este endereço é só para consulta.")
    f = get_flight(s, fid)
    if f.status not in ("pronto", "processado", "erro") or not f.caminho or not Path(f.caminho).exists():
        raise HTTPException(409, "O voo precisa estar pronto para ser alinhado.")
    if not f.georref:
        raise HTTPException(400, "Esta imagem não é georreferenciada: não dá para alinhar.")
    return f


@app.post("/api/ensaios/{tid}/alinhar")
def align_trial(tid: int, body: AlinharIn, bg: BackgroundTasks, voo: int | None = None, _: User = Depends(current_user),
                s: Session = Depends(get_session)):
    """Alinha os voos (todos ou ?voo=) à data de referência e guarda a referência para os próximos voos."""
    if not config.PERMITIR_ENVIO:
        raise HTTPException(409, "Este endereço é só para consulta.")
    t = get_trial(s, tid)
    ref = next((f for f in t.voos if f.id == body.ref), None)
    if not ref or not ref.caminho or not Path(ref.caminho).exists() or not ref.georref:
        raise HTTPException(400, "Escolha como referência um voo georreferenciado e pronto.")
    t.ajustes = {**(t.ajustes or {}), "voo_ref": ref.id}
    fl = [f for f in t.voos if f.id != ref.id and f.georref and f.caminho and Path(f.caminho).exists()
          and f.status in ("pronto", "processado", "erro") and (voo is None or f.id == voo)]
    if not fl:
        s.commit()
        raise HTTPException(400, "Nenhum outro voo pronto para alinhar.")
    antes = {f.id: f.status if f.status != "erro" else ("processado" if f.resultados else "pronto") for f in fl}
    for f in fl:
        f.status, f.erro = "preparando", ""
    s.commit()
    bg.add_task(_alinhar, t.id, [f.id for f in fl], ref.id, antes)
    return {"voos": [f.id for f in fl], "ref": ref.id}


@app.post("/api/voos/{fid}/deslocar")
def shift_flight(fid: int, body: DeslocarIn, bg: BackgroundTasks, _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Ajuste manual: move a imagem dx_m para leste e dy_m para norte (soma ao que já foi aplicado)."""
    f = _voo_movel(s, fid)
    if abs(body.dx_m) < 0.005 and abs(body.dy_m) < 0.005:
        return flight_out(f)
    f.status, f.erro = "preparando", ""
    s.commit()
    bg.add_task(_deslocar_bg, f.id, body.dx_m, body.dy_m, "manual")
    return flight_out(f)


class PontosIn(BaseModel):
    # ponto de controle -> [lon, lat] de onde ele aparece na imagem desta data (como está agora)
    pontos: dict[str, list[float]]
    modelo: str = "auto"


def _pontos_bg(fid: int, T: list, ancora: list, info: dict, eh_ref: bool) -> None:
    from . import alinhamento
    with SessionLocal() as s:
        f = s.get(Flight, fid)
        if not f:
            return
        t = s.get(Trial, f.ensaio_id)
        try:
            _mover_arquivos(t, f, T=T, ancora=ancora)
            f.alinhamento = _soma(f.alinhamento, 0, 0, T=T, ancora=ancora, metodo="pontos",
                                  ref=(f.alinhamento or {}).get("ref"), pontos=info)
            if eh_ref:
                # a referência mudou de lugar: o croqui e os pontos marcados nela vão junto, para continuar em cima das plantas
                def mover(lon, lat):
                    e, n = alinhamento._en(lon, lat, ancora)
                    lo, la = alinhamento._lonlat(T[0] * e + T[1] * n + T[2], T[3] * e + T[4] * n + T[5], ancora)
                    return [float(lo), float(la)]
                c = dict(t.croqui or {})
                if c.get("kind") == "lonlat" and c.get("corners"):
                    c["corners"] = [mover(*p) for p in c["corners"]]
                    t.croqui = c
                aj = dict(t.ajustes or {})
                aj["pontos_controle"] = [p if p.get("medido") else {**p, **dict(zip(("lon", "lat"), mover(p["lon"], p["lat"])))}
                                         for p in aj.get("pontos_controle") or []]
                t.ajustes = aj
            s.commit()
        except Exception as e:  # noqa: BLE001
            log.exception("falha ao corrigir o voo %s pelos pontos", fid)
            f.status, f.erro = "erro", f"Não consegui corrigir pelos pontos: {e}"
            s.commit()
            return
    _prepare(fid)


@app.post("/api/voos/{fid}/pontos")
def control_points(fid: int, body: PontosIn, bg: BackgroundTasks, _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Corrige a imagem pelos pontos de controle: deslocamento (1 ponto), giro e escala (2+) ou deformação (3+, afim)."""
    from . import alinhamento
    f = _voo_movel(s, fid)
    t = get_trial(s, f.ensaio_id)
    pcs = {str(p.get("id")): p for p in (t.ajustes or {}).get("pontos_controle") or []}
    eh_ref = int((t.ajustes or {}).get("voo_ref") or 0) == f.id
    usados = {k: v for k, v in body.pontos.items() if k in pcs and len(v) == 2 and (pcs[k].get("medido") or not eh_ref)}
    if not usados:
        raise HTTPException(400, "Na data de referência só valem os pontos com coordenadas medidas no campo."
                            if eh_ref else "Marque nesta imagem onde estão os pontos de controle.")
    tot, anc = _T_atual(f.alinhamento)
    if not anc:
        anc = [float(np.mean([pcs[k]["lon"] for k in usados])), float(np.mean([pcs[k]["lat"] for k in usados]))]
    src = [alinhamento._en(v[0], v[1], anc) for v in usados.values()]
    dst = [alinhamento._en(pcs[k]["lon"], pcs[k]["lat"], anc) for k in usados]
    try:
        fit = alinhamento.ajustar([(float(e), float(n)) for e, n in src], [(float(e), float(n)) for e, n in dst], body.modelo)
    except RasterError as e:
        raise HTTPException(400, str(e))
    info = {"n": len(usados), "modelo": fit["modelo"], "rmse_m": fit["rmse_m"],
            "residuos": {k: r for k, r in zip(usados, fit["residuos_m"])}}
    f.status, f.erro = "preparando", ""
    s.commit()
    bg.add_task(_pontos_bg, f.id, fit["T"], anc, info, eh_ref)
    return {**fit, "voo": f.id, "referencia": eh_ref}


@app.delete("/api/voos/{fid}/alinhamento")
def unalign_flight(fid: int, bg: BackgroundTasks, _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Volta a imagem para a posição original do GPS."""
    f = _voo_movel(s, fid)
    from .alinhamento import IDENT
    tot, _anc = _T_atual(f.alinhamento)
    if all(abs(a - b) < 1e-9 for a, b in zip(tot, IDENT)):
        raise HTTPException(400, "Este voo não foi movido.")
    f.status, f.erro = "preparando", ""
    s.commit()
    bg.add_task(_deslocar_bg, f.id, 0, 0, "desfeito")
    return flight_out(f)


@app.get("/api/voos/{fid}/previa.png")
def flight_preview(fid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    f = get_flight(s, fid)
    row = s.get(PreviewImage, f.id)
    if row:
        return Response(row.dados, media_type=row.tipo, headers={"Cache-Control": "private, max-age=86400"})
    if not f.previa or not Path(f.previa).exists():
        raise HTTPException(404, "A pré-visualização ainda não está pronta.")
    return FileResponse(f.previa, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


# ------------------------------------------------------------------ processamento

def _threshold(t: Trial, f: Flight) -> float:
    aj = t.ajustes or {}
    if aj.get("thr_mode") == "fixed":
        return float(aj.get("thr_value", 0.05))
    return float(f.otsu if f.otsu is not None else 0.05)


def _dtm_path(s: Session, t: Trial) -> str | None:
    """DSM do voo de solo exposto marcado no ensaio (ajustes.dtm_voo), usado como terreno para a altura."""
    fid = (t.ajustes or {}).get("dtm_voo")
    if not fid:
        return None
    f = s.get(Flight, int(fid))
    if not f or f.ensaio_id != t.id or not f.dsm_caminho or not Path(f.dsm_caminho).exists():
        return None
    return f.dsm_caminho


def _process(tid: int, fids: list[int], recalculo: bool = False) -> None:
    from . import raster
    with SessionLocal() as s:
        t = s.get(Trial, tid)
        if not t:
            return
        plots = plots_of(t.croqui, t.tratamentos or [])
        dtm = _dtm_path(s, t)
        for fid in fids:
            f = s.get(Flight, fid)
            if not f:
                continue
            try:
                thr = _threshold(t, f)
                info: dict = {}
                f.resultados = raster.compute_flight(f.caminho, croqui_do_voo(t.croqui, f.id), plots, thr, f.bandas, f.dsm_caminho or None, t.ajustes,
                                                     dtm if dtm and fid != (t.ajustes or {}).get("dtm_voo") else None, info)
                f.altura_info = info or None
                f.qualidade = _qualidade(f, t)  # com o croqui pronto, a cobertura e a sombra olham só a área do ensaio
                f.limiar_usado = thr
                f.processado_em = datetime.now(timezone.utc)
                if recalculo and not f.resultados:
                    s.rollback()
                    continue
                f.status, f.erro = "processado", ""
                if not f.resultados:
                    f.erro = "Nenhuma parcela caiu dentro desta imagem. Confira os cantos do croqui."
            except Exception as e:
                if recalculo:  # recálculo automático: se der errado, fica o resultado antigo
                    log.exception("recálculo do voo %s falhou; mantendo o resultado anterior", fid)
                    s.rollback()
                    continue
                if isinstance(e, RasterError):
                    f.status, f.erro = "erro", str(e)
                else:
                    log.exception("falha ao processar voo %s", fid)
                    f.status, f.erro = "erro", f"Falha no cálculo: {e}"
            s.commit()
        _crescimento(s, t)


def _crescimento(s: Session, t: Trial) -> None:
    """Recalcula a taxa de crescimento em altura (CRESC) de todos os voos do ensaio, na ordem das datas."""
    from .altura import taxa_crescimento
    try:
        s.refresh(t)
        mud = taxa_crescimento([(f.id, f.data_voo, f.resultados) for f in t.voos if f.resultados])
        for f in t.voos:
            if f.id in mud:
                f.resultados = mud[f.id]
        s.commit()
    except Exception:  # noqa: BLE001
        log.exception("não consegui calcular o crescimento do ensaio %s", t.id)
        s.rollback()


@app.post("/api/ensaios/{tid}/processar")
def process_trial(tid: int, bg: BackgroundTasks, voo: int | None = None, _: User = Depends(current_user), s: Session = Depends(get_session)):
    if not config.PERMITIR_ENVIO:
        raise HTTPException(409, "Este endereço é só para consulta. Envie os ortomosaicos e processe pelo computador do servidor.")
    t = get_trial(s, tid)
    if not croqui_ready(t.croqui or {}):
        raise HTTPException(400, "Marque os 4 cantos e defina linhas e colunas do croqui.")
    plots = plots_of(t.croqui, t.tratamentos or [])
    if not plots:
        raise HTTPException(400, "Preencha a identificação das parcelas no croqui.")
    bad = [p.id for p in plots if not p.trt]
    if bad:
        raise HTTPException(400, f"Parcelas com tratamento não cadastrado: {', '.join(bad[:8])}.")
    flights = [f for f in t.voos if f.status in ("pronto", "processado", "erro") and f.previa and (voo is None or f.id == voo)]
    if not flights:
        raise HTTPException(400, "Nenhum voo pronto para processar.")
    for f in flights:
        f.status, f.erro = "calculando", ""
    s.commit()
    bg.add_task(_process, t.id, [f.id for f in flights])
    return {"voos": [f.id for f in flights]}


# ------------------------------------------------------------------ resultados

@app.get("/api/ensaios/{tid}/estatistica")
def trial_stats(tid: int, voo: int | None = None, indice: str = "CC", alpha: float = Query(0.1, gt=0, lt=1), teste: str = "tukey",
                aval: str | None = None, _: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    if aval:
        from . import campo
        a = next((x for x in (t.campo or []) if str(x.get("id")) == aval), None)
        if not a:
            raise HTTPException(404, "Avaliação de campo não encontrada.")
        return stats.analyze(plots_of(t.croqui, t.tratamentos or []), campo.valores(a, t.ficha), t.tratamentos or [], indice, alpha, teste)
    if voo is None:
        raise HTTPException(400, "Informe o voo ou a avaliação.")
    f = get_flight(s, voo)
    if f.ensaio_id != t.id:
        raise HTTPException(404, "Voo não pertence a este ensaio.")
    if indice not in INDICES:
        raise HTTPException(400, "Índice desconhecido.")
    return stats.analyze(plots_of(t.croqui, t.tratamentos or []), f.resultados or {}, t.tratamentos or [], indice, alpha, teste)


@app.get("/api/ensaios/{tid}/multivariada")
def trial_multivariate(tid: int, voo: int | None = None, aval: str | None = None, vars: list[str] | None = Query(None),
                       alpha: float = Query(0.05, gt=0, lt=1), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Todos os índices juntos: D² de Mahalanobis e teste de Hotelling entre tratamentos (voo e/ou avaliação de campo)."""
    from . import multivariada
    t = get_trial(s, tid)
    if voo is None and not aval:
        raise HTTPException(400, "Informe o voo ou a avaliação.")
    vals: dict = {}
    for src in ([f"v{voo}"] if voo is not None else []) + ([f"c{aval}"] if aval else []):
        for pid, v in _source_values(s, t, src)[1].items():
            vals.setdefault(pid, {}).update(v)
    if not vars:
        vars = sorted({k for v in vals.values() for k, x in v.items() if isinstance(x, (int, float))})
    return multivariada.analisar(plots_of(t.croqui or {}, t.tratamentos or []), vals, t.tratamentos or [], vars, alpha)


@app.get("/api/ensaios/{tid}/espacial")
def trial_spatial(tid: int, fonte: str, indice: str, alpha: float = Query(0.05, gt=0, lt=1), teste: str = "scottknott",
                  _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Correção espacial experimental (P-splines na linha × coluna do croqui, tipo SpATS). fonte: 'v<id>' ou 'c<id>'."""
    from . import espacial
    t = get_trial(s, tid)
    _, vals = _source_values(s, t, fonte)
    teste = teste if teste in stats.TESTES else "scottknott"
    return stats._clean(espacial.analisar(plots_of(t.croqui or {}, t.tratamentos or []), vals, t.tratamentos or [], indice, alpha, teste))


@app.get("/api/ensaios/{tid}/biplot")
def trial_biplot(tid: int, voo: int | None = None, aval: str | None = None, vars: list[str] | None = Query(None),
                 _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Biplot tratamento × variável (componentes principais das médias dos tratamentos)."""
    from . import biplot
    t = get_trial(s, tid)
    if voo is None and not aval:
        raise HTTPException(400, "Informe o voo ou a avaliação.")
    vals: dict = {}
    for src in ([f"v{voo}"] if voo is not None else []) + ([f"c{aval}"] if aval else []):
        for pid, v in _source_values(s, t, src)[1].items():
            vals.setdefault(pid, {}).update(v)
    if not vars:
        vars = sorted({k for v in vals.values() for k, x in v.items() if isinstance(x, (int, float))})
    return stats._clean(biplot.analisar(plots_of(t.croqui or {}, t.tratamentos or []), vals, t.tratamentos or [], vars))


@app.get("/api/ensaios/{tid}/previsao")
def trial_prediction(tid: int, voo: int, aval: str, alvo: str = "TCH", vars: list[str] | None = Query(None), aplicar: int | None = None,
                     alpha: float = Query(0.05, gt=0, lt=1), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Previsão de TCH (ou outra variável de campo) pelas medidas de um voo: linear × Random Forest, validação por bloco."""
    from . import previsao
    t = get_trial(s, tid)
    _, X = _source_values(s, t, f"v{voo}")
    _, Y = _source_values(s, t, f"c{aval}")
    if not vars:
        have = {k for v in X.values() for k, x in v.items() if isinstance(x, (int, float)) and k in INDICES}
        vars = [k for k in ("CC", "ALT", "VOL", "ExGveg", "NDVI", "NDRE") if k in have] or sorted(have)
    A = _source_values(s, t, f"v{aplicar}")[1] if aplicar is not None else X
    return previsao.prever(plots_of(t.croqui or {}, t.tratamentos or []), X, Y, vars, alvo, A, t.tratamentos or [], alpha)


def _voos_calculados(t: Trial) -> list[Flight]:
    return [f for f in t.voos if isinstance(f.resultados, dict) and f.resultados]


@app.get("/api/ensaios/{tid}/colmos")
def stalk_count(tid: int, aval: str, alvo: str = "COLMOS", voo: int | None = None, alpha: float = Query(0.05, gt=0, lt=1),
                _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Colmos (ou perfilhos) por parcela estimados pelo drone, calibrados com a contagem de campo do próprio ensaio."""
    from . import colmos
    if alvo not in colmos.ALVOS:
        raise HTTPException(400, "Escolha colmos ou perfilhos.")
    t = get_trial(s, tid)
    _, Y = _source_values(s, t, f"c{aval}")
    voos = _voos_calculados(t)
    if not voos:
        raise HTTPException(400, "Este ensaio ainda não tem voo processado.")
    data = next((a.get("data") for a in t.campo or [] if str(a.get("id")) == aval), "")
    if voo is None:
        f, dias = colmos.voo_mais_proximo(voos, data)
    else:
        f = next((x for x in voos if x.id == voo), None)
        if not f:
            raise HTTPException(404, "Voo não encontrado neste ensaio.")
        dias = colmos.voo_mais_proximo([f], data)[1]
    _, X = _source_values(s, t, f"v{f.id}")
    out = colmos.estimar(plots_of(t.croqui or {}, t.tratamentos or []), X, Y, alvo, t.tratamentos or [], t.ficha, dias, alpha)
    return {**out, "voo": {"id": f.id, "rotulo": f.rotulo}}


@app.get("/api/ensaios/{tid}/previsao-geral")
def general_prediction(tid: int, voo: int, alvo: str = "TCH", fora: list[int] | None = Query(None),
                       alpha: float = Query(0.05, gt=0, lt=1), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Previsão de TCH deste ensaio com um modelo ajustado nos outros ensaios já colhidos (validação: um ensaio de fora por vez)."""
    from . import campo, previsao_geral as pg
    t = get_trial(s, tid)
    _, novo = _source_values(s, t, f"v{voo}")
    dias = pg.idade(t.ficha, get_flight(s, voo).data_voo)

    def colheita(x: Trial):
        """Última avaliação de campo com o alvo: (avaliação, valores)."""
        for a in reversed(x.campo or []):
            v = campo.valores(a, x.ficha)
            if any(alvo in r for r in v.values()):
                return a, v
        return None, {}

    treino, lista = [], []
    for x in s.scalars(select(Trial).order_by(Trial.id)):
        if x.id == t.id:
            continue
        item = {"id": x.id, "nome": x.nome, "usado": False, "motivo": ""}
        lista.append(item)
        voos = _voos_calculados(x)
        a, Y = colheita(x)
        if not voos or not a:
            item["motivo"] = " e ".join(m for m, falta in (("sem voo processado", not voos), (f"sem {alvo} no campo", not a)) if falta)
            continue
        f, dif = pg.escolher_voo(voos, x.ficha, dias, a.get("data") or "")
        if not f:
            item["motivo"] = "só tem voo depois da colheita"
            continue
        rows = pg.linhas(plots_of(x.croqui or {}, x.tratamentos or []), _source_values(s, x, f"v{f.id}")[1], Y, alvo)
        item.update(voo=f.rotulo, n=len(rows))
        if len(rows) < pg.MIN_PARCELAS:
            item["motivo"] = f"só {len(rows)} parcelas com voo e {alvo}"
        elif x.id in (fora or []):
            item["motivo"] = "desmarcado"
        else:
            item["usado"] = True
            treino.append({"id": x.id, "nome": x.nome, "linhas": rows, "dif": dif})
    out = pg.prever(treino, novo, plots_of(t.croqui or {}, t.tratamentos or []), t.tratamentos or [], alvo, colheita(t)[1], alpha)
    return {**out, "lista": lista}


@app.get("/api/ensaios/{tid}/selecao")
def trial_selection(tid: int, voo: int | None = None, aval: str | None = None, vars: list[str] | None = Query(None),
                    pesos: str = "", metodo: str = "smith", n_sel: int = Query(3, ge=1), alvo: str | None = None,
                    _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Herdabilidade (repetibilidade) de cada medida e índice de seleção para ranquear tratamentos/clones."""
    from . import selecao
    t = get_trial(s, tid)
    if voo is None and not aval:
        raise HTTPException(400, "Informe o voo ou a avaliação.")
    vals: dict = {}
    for src in ([f"v{voo}"] if voo is not None else []) + ([f"c{aval}"] if aval else []):
        for pid, v in _source_values(s, t, src)[1].items():
            vals.setdefault(pid, {}).update(v)
    if not vars:
        from .campo import VARS as CAMPO
        vars = sorted({k for v in vals.values() for k, x in v.items() if isinstance(x, (int, float)) and (k in INDICES or k in CAMPO)})
    w = {}
    for par in pesos.split(","):
        if ":" in par:
            k, x = par.split(":", 1)
            try:
                w[k.strip()] = float(x)
            except ValueError:
                pass
    return selecao.analisar(plots_of(t.croqui or {}, t.tratamentos or []), vals, t.tratamentos or [], vars, w, metodo, n_sel, alvo)


def _source_values(s: Session, t: Trial, src: str) -> tuple[str, dict]:
    """'v<id>' = voo de drone, 'c<id>' = avaliação de campo. Devolve (rótulo, {parcela: {var: valor}})."""
    from . import campo
    if src.startswith("c"):
        a = next((x for x in (t.campo or []) if str(x.get("id")) == src[1:]), None)
        if not a:
            raise HTTPException(404, "Avaliação de campo não encontrada.")
        return a.get("rotulo") or "Avaliação", campo.valores(a, t.ficha)
    try:
        f = get_flight(s, int(src.lstrip("v")))
    except ValueError:
        raise HTTPException(400, "Fonte inválida.")
    if f.ensaio_id != t.id:
        raise HTTPException(404, "Voo não pertence a este ensaio.")
    return f.rotulo, {k: {kk: vv for kk, vv in v.items() if kk != "cells"} for k, v in (f.resultados or {}).items()}


@app.get("/api/ensaios/{tid}/correlacao")
def correlation(tid: int, fx: str, fy: str, vx: list[str] | None = Query(None), vy: list[str] | None = Query(None),
                nivel: str = "parcela", metodo: str = "pearson", modelo: str = "auto",
                _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Correlação de Pearson entre variáveis de duas fontes (voo × avaliação de campo), por parcela ou por média de tratamento."""
    import math as _m

    from scipy import stats as _st
    t = get_trial(s, tid)
    lx, X = _source_values(s, t, fx)
    ly, Y = _source_values(s, t, fy)
    plots = [p for p in plots_of(t.croqui or {}, t.tratamentos or []) if p.trt and p.id in X and p.id in Y]
    vx = vx or sorted({k for v in X.values() for k, x in v.items() if isinstance(x, (int, float)) and k in INDICES})
    vy = vy or sorted({k for v in Y.values() for k, x in v.items() if isinstance(x, (int, float))})

    def pares(a, b):
        if nivel == "tratamento":
            grp: dict = {}
            for p in plots:
                xa, yb = X[p.id].get(a), Y[p.id].get(b)
                if xa is None or yb is None:
                    continue
                g = grp.setdefault(p.trt.get("code"), [[], [], p.trt])
                g[0].append(float(xa))
                g[1].append(float(yb))
            return [{"id": (g[2].get("sigla") or c), "trt": c, "x": sum(g[0]) / len(g[0]), "y": sum(g[1]) / len(g[1])} for c, g in grp.items()]
        out = []
        for p in plots:
            xa, yb = X[p.id].get(a), Y[p.id].get(b)
            if xa is not None and yb is not None and _m.isfinite(float(xa)) and _m.isfinite(float(yb)):
                out.append({"id": p.id, "trt": p.trt.get("code"), "x": float(xa), "y": float(yb)})
        return out

    def corr(pts):
        n = len(pts)
        if n < 3:
            return {"n": n, "r": None, "P": None}
        xs, ys = [q["x"] for q in pts], [q["y"] for q in pts]
        if max(xs) - min(xs) < 1e-12 or max(ys) - min(ys) < 1e-12:
            return {"n": n, "r": None, "P": None}
        r, P = _st.spearmanr(xs, ys) if metodo == "spearman" else _st.pearsonr(xs, ys)
        lr = _st.linregress(xs, ys)
        return {"n": n, "r": float(r), "R2": float(r * r), "P": float(P), "a": float(lr.intercept), "b": float(lr.slope)}

    matriz = [{"x": a, "y": b, **corr(pares(a, b))} for a in vx for b in vy]
    det = None
    if len(vx) == 1 and len(vy) == 1:
        pts = pares(vx[0], vy[0])
        det = {"pontos": pts, **corr(pts)}
        if det.get("r") is not None:
            from . import modelos as md
            xs, ys = [q["x"] for q in pts], [q["y"] for q in pts]
            fits = md.todos(xs, ys)
            fit = (next((f for f in fits if f["modelo"] == modelo), None) if modelo != "auto" else md.escolher(fits)) \
                or next((f for f in fits if f["modelo"] == "linear"), None)
            if fit:
                x0, x1 = min(xs), max(xs)
                grid = [x0 + (x1 - x0) * i / 40 for i in range(41)]
                det["ajuste"] = md.publico(fit)
                det["banda"] = [list(b) for b in md.banda(fit, grid)]
                det["modelos"] = [md.publico(f) for f in fits]

    return stats._clean({"fonte_x": lx, "fonte_y": ly, "nivel": nivel, "metodo": metodo, "vx": vx, "vy": vy, "matriz": matriz, "detalhe": det})


@app.get("/api/ensaios/{tid}/calibracao")
def calibration(tid: int, fx: str, fy: str, alvo: str, _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Modelo para estimar uma nota de campo (ex.: severidade de doença) pelos índices de um voo, com validação cruzada."""
    from . import calibracao
    t = get_trial(s, tid)
    lx, X = _source_values(s, t, fx)
    ly, Y = _source_values(s, t, fy)
    plots = [p for p in plots_of(t.croqui or {}, t.tratamentos or []) if p.trt]
    cand = [k for k in INDICES if any(isinstance((v or {}).get(k), (int, float)) for v in X.values())]
    out = calibracao.calibrar(X, Y, alvo, cand, plots)
    gsd = None
    if fx.startswith("v"):
        try:
            gsd = get_flight(s, int(fx[1:])).gsd_m
        except ValueError:
            pass
    return stats._clean({"fonte_x": lx, "fonte_y": ly, "gsd_m": gsd, **out})


class ClimaIn(BaseModel):
    modo: str = "buscar"  # buscar (pelas coordenadas) | colar (tabela da estação)
    texto: str = ""


@app.post("/api/ensaios/{tid}/clima")
def trial_climate(tid: int, body: ClimaIn, _: User = Depends(current_user), s: Session = Depends(get_session)):
    from . import clima
    t = get_trial(s, tid)
    try:
        cl = clima.colar(body.texto) if body.modo == "colar" else clima.buscar(t)
    except clima.ClimaError as e:
        raise HTTPException(400, str(e))
    t.ficha = {**(t.ficha or {}), "clima": cl}
    t.atualizado_em = datetime.now(timezone.utc)
    s.commit()
    return trial_out(t)


@app.delete("/api/ensaios/{tid}/clima")
def trial_climate_delete(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    t.ficha = {k: v for k, v in (t.ficha or {}).items() if k != "clima"}
    s.commit()
    return trial_out(t)


class PublicoIn(BaseModel):
    vars: list[str] | None = None
    teste: str = "scottknott"
    alpha: float = Field(0.05, gt=0, lt=1)
    mapa: str | None = None
    correl: str = "pearson"
    modelo: str = "auto"
    imagens: str = "todas"


def _link(t: Trial) -> dict | None:
    p = (t.ficha or {}).get("publico")
    if not p or not p.get("token"):
        return None
    return {**p, "url": f"{config.LINK_BASE.rstrip('/')}/p/{p['token']}" if config.LINK_BASE else "", "caminho": f"/p/{p['token']}"}


@app.get("/api/ensaios/{tid}/publico")
def public_link_get(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    return {"link": _link(get_trial(s, tid))}


@app.post("/api/ensaios/{tid}/publico")
def public_link_create(tid: int, body: PublicoIn, _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Cria (ou atualiza as opções do) link só de leitura do ensaio. O endereço continua o mesmo."""
    import secrets as _sec
    t = get_trial(s, tid)
    old = (t.ficha or {}).get("publico") or {}
    t.ficha = {**(t.ficha or {}), "publico": {"token": old.get("token") or _sec.token_urlsafe(18), "vars": body.vars, "teste": body.teste,
                                              "alpha": body.alpha, "mapa": body.mapa, "correl": body.correl, "modelo": body.modelo, "imagens": body.imagens,
                                              "criado_em": old.get("criado_em") or datetime.now(timezone.utc).isoformat()}}
    s.commit()
    return {"link": _link(t), "ficha": t.ficha}


@app.delete("/api/ensaios/{tid}/publico")
def public_link_delete(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    t.ficha = {k: v for k, v in (t.ficha or {}).items() if k != "publico"}
    s.commit()
    return {"link": None, "ficha": t.ficha}


def _pub_trial(s: Session, token: str) -> tuple[Trial, dict]:
    if len(token) < 16:
        raise HTTPException(404, "Link não encontrado.")
    for t in s.scalars(select(Trial)):
        p = (t.ficha or {}).get("publico") or {}
        if p.get("token") and secrets_eq(p["token"], token):
            return t, p
    raise HTTPException(404, "Link não encontrado.")


_PUB_HDR = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}
_LINK_OFF = ("<!doctype html><meta charset=utf-8><title>Link desativado</title><p style='font:16px sans-serif;padding:24px'>"
             "Este link não existe ou foi desligado. Peça um novo link a quem enviou o relatório.</p>")


@app.get("/p/{token}")
def public_map(token: str, s: Session = Depends(get_session)):
    """Mapa interativo só de leitura para o cliente (o mesmo visualizador do sistema, sem login)."""
    try:
        _pub_trial(s, token)
    except HTTPException:
        return Response(_LINK_OFF, status_code=404, media_type="text/html")
    html_ = (config.FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    html_ = html_.replace("<head>", f'<head>\n<base href="/">\n<script>window.FD_PUB={json.dumps(token)};</script>', 1)
    return Response(html_, media_type="text/html; charset=utf-8", headers=_PUB_HDR)


@app.get("/p/{token}/relatorio")
def public_report(token: str, s: Session = Depends(get_session)):
    """Relatório só de leitura para o cliente, sem login. Sai do ar quando o link é desligado."""
    from . import relatorio
    try:
        t, p = _pub_trial(s, token)
    except HTTPException:
        return Response(_LINK_OFF, status_code=404, media_type="text/html")
    _clima_em_dia(s, t)
    html_ = relatorio.gerar(t, p.get("vars"), p.get("teste") or "scottknott", float(p.get("alpha") or 0.05), "laudo", p.get("mapa"), publico=True,
                           correl=p.get("correl") or "pearson", modelo=p.get("modelo") or "auto",
                           imagens=p.get("imagens") or "todas")
    return Response(html_, media_type="text/html; charset=utf-8", headers=_PUB_HDR)


@app.get("/p/{token}/relatorio.pdf")
def public_report_pdf(token: str, s: Session = Depends(get_session)):
    """O relatório do link do cliente em PDF."""
    from . import relatorio
    try:
        t, p = _pub_trial(s, token)
    except HTTPException:
        return Response(_LINK_OFF, status_code=404, media_type="text/html")
    _clima_em_dia(s, t)
    html_ = relatorio.gerar(t, p.get("vars"), p.get("teste") or "scottknott", float(p.get("alpha") or 0.05), "laudo", p.get("mapa"), publico=True,
                           correl=p.get("correl") or "pearson", modelo=p.get("modelo") or "auto", imagens=p.get("imagens") or "todas")
    return _pdf_resp(t, html_, _PUB_HDR)


@app.get("/p/{token}/correlacoes")
def public_correl(token: str, s: Session = Depends(get_session)):
    """Só as correlações drone × campo (dispersões e matriz), para a aba do link do cliente."""
    from . import relatorio
    try:
        t, p = _pub_trial(s, token)
    except HTTPException:
        return Response(_LINK_OFF, status_code=404, media_type="text/html")
    # todas as variáveis disponíveis (drone e campo), para não faltar nenhum par
    html_ = relatorio.gerar(t, None, p.get("teste") or "scottknott", float(p.get("alpha") or 0.05), "laudo", p.get("mapa"), publico=True,
                           correl=p.get("correl") or "pearson", modelo=p.get("modelo") or "auto", imagens="ultima", so="correlacoes")
    return Response(html_, media_type="text/html; charset=utf-8", headers=_PUB_HDR)


@app.get("/p/{token}/analises")
def public_advanced(token: str, s: Session = Depends(get_session)):
    """Previsão de TCH, ranking, todos os índices juntos e severidade estimada pelo drone (aba do link do cliente)."""
    from . import relatorio
    try:
        t, p = _pub_trial(s, token)
    except HTTPException:
        return Response(_LINK_OFF, status_code=404, media_type="text/html")
    html_ = relatorio.gerar(t, None, p.get("teste") or "scottknott", float(p.get("alpha") or 0.05), "laudo", p.get("mapa"), publico=True,
                           imagens="ultima", so="analises")
    return Response(html_, media_type="text/html; charset=utf-8", headers=_PUB_HDR)


@app.get("/api/p/{token}/ensaio")
def public_trial(token: str, s: Session = Depends(get_session)):
    t, p = _pub_trial(s, token)
    d = trial_out(t, True)
    d["ficha"] = {k: v for k, v in d["ficha"].items() if k != "publico"}
    d["voos"] = [v for v in d["voos"] if v.get("previa_w") and v.get("status") in ("pronto", "processado")]
    from . import avancadas
    d["publico"] = {"teste": p.get("teste") or "scottknott", "analises": avancadas.disponiveis(t)}
    return d


@app.get("/api/p/{token}/voos/{fid}/previa.png")
def public_preview(token: str, fid: int, s: Session = Depends(get_session)):
    t, _ = _pub_trial(s, token)
    f = get_flight(s, fid)
    if f.ensaio_id != t.id:
        raise HTTPException(404, "Voo não encontrado.")
    return flight_preview(fid, None, s)


@app.get("/api/p/{token}/estatistica")
def public_stats(token: str, voo: int | None = None, indice: str = "CC", alpha: float = Query(0.05, gt=0, lt=1),
                 teste: str = "scottknott", s: Session = Depends(get_session)):
    t, _ = _pub_trial(s, token)
    return trial_stats(t.id, voo, indice, alpha, teste, None, None, s)


@app.get("/api/p/{token}/fundo")
def public_fundo(token: str, s: Session = Depends(get_session)):
    _pub_trial(s, token)
    return fundo(None)


def secrets_eq(a: str, b: str) -> bool:
    import hmac
    return hmac.compare_digest(a.encode(), b.encode())


@app.get("/api/ensaios/{tid}/relatorio/opcoes")
def report_options(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    from . import relatorio
    t = get_trial(s, tid)
    disp = relatorio.vars_disponiveis(t)
    return {"disponiveis": [{"k": k, "nome": relatorio.var_info(k)[0], "origem": relatorio.var_info(k)[3]} for k in disp],
            "padrao": relatorio.vars_padrao(disp)}


@app.get("/api/ensaios/{tid}/relatorio.html")
def report_html(tid: int, vars: list[str] | None = Query(None), teste: str = "scottknott", alpha: float = Query(0.05, gt=0, lt=1),
                formato: str = "laudo", mapa: str | None = None, correl: str = "pearson", modelo: str = "auto", imagens: str = "todas",
                _: User = Depends(current_user), s: Session = Depends(get_session)):
    from . import relatorio
    t = get_trial(s, tid)
    _clima_em_dia(s, t)
    return Response(relatorio.gerar(t, vars, teste, alpha, formato, mapa, correl=correl, modelo=modelo, imagens=imagens), media_type="text/html; charset=utf-8")


def _clima_em_dia(s: Session, t: Trial) -> None:
    """Antes do relatório: completa o clima do período todo (o Caderno só traz uns 60 dias). Falha sem barulho."""
    from . import clima
    try:
        novo = clima.completar(t)
    except Exception:  # noqa: BLE001 — sem internet o relatório sai com o clima que houver
        log.warning("clima: não deu para completar o ensaio %s", t.id, exc_info=True)
        return
    if novo:
        t.ficha = {**(t.ficha or {}), "clima": novo}
        s.commit()


def _pdf_resp(t: Trial, html_: str, headers: dict | None = None) -> Response:
    from urllib.parse import quote

    from . import relatorio
    try:
        dados = relatorio.pdf(html_)
    except relatorio.PDFIndisponivel as ex:
        raise HTTPException(503, str(ex))
    nome = relatorio.nome_pdf(t)
    return Response(dados, media_type="application/pdf",
                    headers={**(headers or {}), "Content-Disposition": f"attachment; filename=\"{nome}\"; filename*=UTF-8''{quote(nome)}"})


@app.get("/api/ensaios/{tid}/relatorio.pdf")
def report_pdf(tid: int, vars: list[str] | None = Query(None), teste: str = "scottknott", alpha: float = Query(0.05, gt=0, lt=1),
               formato: str = "laudo", mapa: str | None = None, correl: str = "pearson", modelo: str = "auto", imagens: str = "todas",
               _: User = Depends(current_user), s: Session = Depends(get_session)):
    """O mesmo laudo do HTML, já em PDF, pronto para enviar ao cliente."""
    from . import relatorio
    t = get_trial(s, tid)
    _clima_em_dia(s, t)
    html_ = relatorio.gerar(t, vars, teste, alpha, formato, mapa, correl=correl, modelo=modelo, imagens=imagens)
    return _pdf_resp(t, html_.replace(" contenteditable", ""))


_CADERNO_MAX = 30 * 1024 * 1024


def _ler_upload(f: UploadFile, maximo: int, nome: str) -> bytes:
    dados = f.file.read(maximo + 1)
    if len(dados) > maximo:
        raise HTTPException(413, f"{nome} grande demais (máximo {maximo // (1024 * 1024)} MB).")
    if not dados:
        raise HTTPException(400, f"{nome} vazio.")
    return dados


@app.post("/api/ensaios/{tid}/campo/sistema")
def campo_sistema_ler(tid: int, planilha: UploadFile | None = File(None), previa: str = Form(""), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Lê a planilha .xls do sistema de ensaios (valores por parcela) e devolve as avaliações de campo para conferir e importar.
    previa: JSON com tratamentos e croqui ainda não salvos (atualização pelo Caderno), usados no lugar dos do ensaio.
    Sem arquivo, usa a planilha guardada no ensaio."""
    from . import campo_sistema
    t = get_trial(s, tid)
    plano = None
    if planilha is not None and planilha.filename:
        dados = _ler_upload(planilha, _CADERNO_MAX, "Planilha")
    elif _planilha_path(tid).exists():
        dados, plano = _planilha_path(tid).read_bytes(), _meta(_planilha_path(tid).with_suffix(".xls.json")).get("plano")
    else:
        raise HTTPException(422, "Este ensaio ainda não tem planilha guardada. Envie o arquivo .xls.")
    trts, croqui = t.tratamentos or [], t.croqui or {}
    if previa:
        try:
            pv = json.loads(previa)
            trts, croqui = pv.get("tratamentos") or trts, pv.get("croqui") or croqui
            plots = plots_of(croqui, trts)
        except (ValueError, TypeError, AttributeError, KeyError):
            raise HTTPException(422, "Tratamentos ou croqui inválidos.")
    else:
        plots = plots_of(croqui, trts)
    if not plots:
        raise HTTPException(422, "Monte o croqui do ensaio antes (parcelas como 1A, 2B...), para eu saber em que parcela vai cada valor.")
    try:
        out = campo_sistema.para_avaliacoes(campo_sistema.ler(dados, plano), plots)
    except campo_sistema.PlanilhaErro as ex:
        raise HTTPException(422, str(ex))
    if not out["avaliacoes"] and out["repetidas"]:
        raise HTTPException(422, "O croqui deste ensaio repete o mesmo tratamento no mesmo bloco, então não dá para saber de qual parcela é cada valor. "
                                 "Use o croqui do Caderno ou escreva as parcelas com tratamento + bloco (ex.: 1A, 1B).")
    if not out["avaliacoes"]:
        raise HTTPException(422, "Nenhuma parcela da planilha bateu com o croqui (tratamento + bloco, ex.: T3R2 = 3B). "
                                 "Confira se os códigos dos tratamentos do ensaio são os números T do sistema.")
    return out


@app.post("/api/ensaios/caderno/ler")
def ensaio_caderno_ler(caderno: UploadFile = File(...), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Lê o Caderno de campo e monta um ensaio novo (tratamentos com os números T, croqui, ficha e clima) para conferir antes de criar."""
    from . import laudo_word
    dados = _ler_upload(caderno, _CADERNO_MAX, "Caderno")
    try:
        out = laudo_word.ensaio_do_caderno(dados)
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    igual = s.scalar(select(Trial).where(func.lower(Trial.nome) == out["ensaio"]["nome"].lower()))
    out["existente"] = {"id": igual.id, "nome": igual.nome} if igual else None
    return out


def _caderno_path(tid: int) -> Path:
    return config.DATA_DIR / "cadernos" / f"{tid}.docx"


def _planilha_path(tid: int) -> Path:
    return config.DATA_DIR / "cadernos" / f"{tid}.xls"


def _meta(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def _planilha_salvar(tid: int, dados: bytes, nome: str | None, plano: list | None = None, origem: str = "") -> None:
    """Guarda a planilha das avaliações no ensaio. plano: planejamento do Avalia, que diz a folha de cada avaliação."""
    p = _planilha_path(tid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(dados)
    p.with_suffix(".xls.json").write_text(json.dumps({"nome": nome or "planilha.xls", "em": datetime.now(timezone.utc).isoformat(), "plano": plano, "origem": origem}), encoding="utf8")


def _planilha_info(tid: int) -> dict | None:
    p = _planilha_path(tid)
    if not p.exists():
        return None
    m = _meta(p.with_suffix(".xls.json"))
    return {"nome": m.get("nome") or "planilha.xls", "em": m.get("em"), "origem": m.get("origem") or ""}


def _caderno_salvar(tid: int, dados: bytes, nome: str | None, origem: str = "") -> None:
    """Guarda o Caderno no ensaio, para o laudo não pedir o arquivo de novo."""
    p = _caderno_path(tid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(dados)
    p.with_suffix(".json").write_text(json.dumps({"nome": nome or "Caderno.docx", "em": datetime.now(timezone.utc).isoformat(), "origem": origem}), encoding="utf8")


def _caderno_info(tid: int) -> dict | None:
    p = _caderno_path(tid)
    if not p.exists():
        return None
    meta = _meta(p.with_suffix(".json"))
    return {"nome": meta.get("nome") or "Caderno.docx", "em": meta.get("em"), "origem": meta.get("origem") or ""}


def _caderno_dados(tid: int, caderno: UploadFile | None) -> bytes:
    """O Caderno enviado agora (e guardado no ensaio) ou, sem envio, o que já estava guardado."""
    if caderno is not None and caderno.filename:
        dados = _ler_upload(caderno, _CADERNO_MAX, "Caderno")
        try:
            from . import laudo_word
            laudo_word.ler(dados)
        except ValueError as ex:
            raise HTTPException(422, str(ex))
        _caderno_salvar(tid, dados, caderno.filename)
        return dados
    p = _caderno_path(tid)
    if not p.exists():
        raise HTTPException(422, "Este ensaio ainda não tem Caderno de campo guardado. Envie o arquivo .docx.")
    return p.read_bytes()


@app.get("/api/ensaios/{tid}/caderno")
def caderno_guardado(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Se o ensaio já tem Caderno de campo e planilha guardados (nome do arquivo, quando e de onde veio)."""
    get_trial(s, tid)
    return {"caderno": _caderno_info(tid), "planilha": _planilha_info(tid)}


@app.post("/api/ensaios/{tid}/planilha")
def planilha_guardar(tid: int, planilha: UploadFile = File(...), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Guarda a planilha das avaliações no ensaio, para a próxima atualização não pedir o arquivo."""
    from . import campo_sistema
    get_trial(s, tid)
    dados = _ler_upload(planilha, _CADERNO_MAX, "Planilha")
    try:
        campo_sistema.ler(dados)
    except campo_sistema.PlanilhaErro as ex:
        raise HTTPException(422, str(ex))
    _planilha_salvar(tid, dados, planilha.filename)
    return {"planilha": _planilha_info(tid)}


@app.post("/api/ensaios/{tid}/caderno")
def caderno_guardar(tid: int, caderno: UploadFile = File(...), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Guarda o Caderno no ensaio (o app chama ao criar o ensaio pelo Caderno)."""
    get_trial(s, tid)
    _caderno_dados(tid, caderno)
    return {"caderno": _caderno_info(tid)}


@app.post("/api/ensaios/{tid}/caderno/ler")
def caderno_ler_para_atualizar(tid: int, caderno: UploadFile | None = File(None), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Lê o Caderno (o enviado agora ou, sem arquivo, o guardado) para atualizar um ensaio que já existe.
    Só lê: nada muda no ensaio e o arquivo enviado não é guardado até a pessoa confirmar."""
    from . import laudo_word
    get_trial(s, tid)
    enviado = caderno is not None and caderno.filename
    dados = _ler_upload(caderno, _CADERNO_MAX, "Caderno") if enviado else _caderno_dados(tid, None)
    try:
        out = laudo_word.ensaio_do_caderno(dados)
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    out["guardado"] = None if enviado else _caderno_info(tid)
    return out


@app.post("/api/ensaios/{tid}/laudo-caderno/ler")
def laudo_caderno_ler(tid: int, caderno: UploadFile | None = File(None), _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Lê o Caderno de campo e diz o que vai entrar no laudo em Word (e se os tratamentos batem com os do ensaio).
    Sem arquivo, usa o Caderno já guardado no ensaio."""
    from . import laudo_word
    t = get_trial(s, tid)
    dados = _caderno_dados(tid, caderno)
    try:
        info = laudo_word.ler(dados)
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    info["aviso_trats"] = laudo_word.conferir_tratamentos(t, info["trats"])
    info["voos"] = laudo_word.voos_drone(t)
    ks = {k for v in info["voos"] for k in v["vars"]}
    info["indices"] = [{"k": k, "nome": laudo_word.INDICES[k]["nome"]} for k in laudo_word.INDICES if k in ks]
    info["guardado"] = _caderno_info(tid)
    return info


class ChaveIAIn(BaseModel):
    chave: str = ""


@app.get("/api/laudo-ia")
def laudo_ia_status(_: User = Depends(current_user)):
    """Se o laudo do Caderno pode sair com textos escritos pela IA (chave da Anthropic configurada)."""
    from . import laudo_word
    return {"ativa": laudo_word.ia_disponivel(), "no_env": bool(config.ANTHROPIC_API_KEY)}


@app.put("/api/laudo-ia")
def laudo_ia_chave(body: ChaveIAIn, _: User = Depends(admin_user)):
    """O administrador cola (ou apaga, vazia) a chave da API da Anthropic; ela fica só no servidor."""
    from . import laudo_word
    try:
        laudo_word.salvar_chave_ia(body.chave)
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    return {"ativa": laudo_word.ia_disponivel()}


@app.post("/api/ensaios/{tid}/laudo-caderno.docx")
def laudo_caderno_docx(tid: int, caderno: UploadFile | None = File(None), teste: str = Form("scottknott"), alpha: float = Form(0.1),
                       fenotipagem: bool = Form(False), vars: list[str] = Form([]), voos: list[int] = Form([]),
                       mapa: str = Form(""), sem_mapa: bool = Form(False), emissao: str = Form(""), empresa: list[str] = Form([]),
                       logo: UploadFile | None = File(None), ia: bool = Form(False),
                       _: User = Depends(current_user), s: Session = Depends(get_session)):
    """Relatório no modelo InovaAgro a partir do Caderno, com ou sem a seção de fenotipagem dos voos deste ensaio."""
    from datetime import date as _date
    from urllib.parse import quote

    from . import laudo_word
    if not 0 < alpha < 1:
        raise HTTPException(422, "Significância inválida.")
    t = get_trial(s, tid)
    dados = _caderno_dados(tid, caderno)
    lg = None
    if logo is not None and logo.filename:
        ext = Path(logo.filename).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg"):
            raise HTTPException(422, "O logo precisa ser PNG ou JPG.")
        lg = (_ler_upload(logo, 5 * 1024 * 1024, "Logo"), ext)
    try:
        de = _date.fromisoformat(emissao) if emissao else None
    except ValueError:
        raise HTTPException(422, "Data de emissão inválida.")
    try:
        info = laudo_word.ler(dados)
        docx_, pend, conf = laudo_word.gerar(t, dados, teste, alpha, fenotipagem, vars, voos or None, mapa or None, de, empresa or None, lg,
                                       mapas=not sem_mapa, ia=ia)
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    nome = laudo_word.nome_arquivo(info.get("mapa") or t.nome, fenotipagem)
    return Response(docx_, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename=\"laudo.docx\"; filename*=UTF-8''{quote(nome)}",
                             "X-Pendencias": laudo_word.pendencias_header(pend),
                             "X-Conferir": laudo_word.pendencias_header(conf), "X-Nome": quote(nome)})


@app.get("/api/ensaios/{tid}/parcelas.geojson")
def trial_geojson(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    return JSONResponse(plots_geojson(t.croqui or {}, t.tratamentos or []), media_type="application/geo+json")


def _plot_rows(t: Trial):
    plots = plots_of(t.croqui or {}, t.tratamentos or [])
    keys = list(INDICES)
    extra = ["falha_m", "linha_m", "n_linhas", "n_falhas", "stolf", "mato_m2", "alt_max"]
    head = ["voo", "data", "parcela", "tratamento", "sigla", "produto", "bloco", "linha", "coluna", "pixels", "area_m2", *keys, *extra]
    rows = []
    for f in t.voos:
        res = f.resultados or {}
        for p in plots:
            v = res.get(p.id)
            if not v:
                continue
            trt = p.trt or {}
            rows.append([f.rotulo, f.data_voo, p.id, trt.get("code"), trt.get("sigla"), trt.get("nome"), p.bloco, p.r + 1, p.c + 1,
                         v.get("n"), v.get("area"), *[v.get(k) for k in keys], *[v.get(k) for k in extra]])
    return head, rows


@app.get("/api/ensaios/{tid}/parcelas.csv")
def export_csv(tid: int, _: User = Depends(current_user), s: Session = Depends(get_session)):
    t = get_trial(s, tid)
    head, rows = _plot_rows(t)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(head)
    for r in rows:
        w.writerow(["" if x is None else (f"{x:.6f}".replace(".", ",") if isinstance(x, float) else x) for x in r])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="ensaio-{t.id}-parcelas.csv"'})


@app.get("/api/ensaios/{tid}/exportar.xlsx")
def export_xlsx(tid: int, alpha: float = 0.1, teste: str = "tukey", _: User = Depends(current_user), s: Session = Depends(get_session)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    t = get_trial(s, tid)
    wb = Workbook()
    ws = wb.active
    ws.title = "Ensaio"
    for k, v in [("Ensaio", t.nome), ("Cliente", t.cliente), ("Local", t.local), ("Cultura", t.cultura), ("Variedade", t.variedade),
                 ("Observações", t.observacoes)]:
        ws.append([k, v])
    ws.append([])
    ws.append(["Nº", "Sigla", "Produto / dose", "Controle"])
    for tr in t.tratamentos or []:
        ws.append([tr.get("code"), tr.get("sigla"), tr.get("nome"), "sim" if tr.get("ctrl") else ""])
    bold = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1D8A3A")

    ws2 = wb.create_sheet("Parcelas")
    head, rows = _plot_rows(t)
    ws2.append(head)
    for r in rows:
        ws2.append(r)
    for c in ws2[1]:
        c.font, c.fill = bold, fill

    ws3 = wb.create_sheet("Tratamentos")
    ws3.append(["voo", "índice", "tratamento", "sigla", "n", "média", "grupo", "desvio", "ganho", "ganho %", "delineamento", "F", "P", "CV %", "teste", "dif. mínima",
                "Shapiro-Wilk P", "Bartlett P", "Levene P"])
    for c in ws3[1]:
        c.font, c.fill = bold, fill
    plots = plots_of(t.croqui or {}, t.tratamentos or [])
    for f in t.voos:
        if not f.resultados:
            continue
        for k in INDICES:
            a = stats.analyze(plots, f.resultados, t.tratamentos or [], k, alpha, teste)
            if not a["grupos"]:
                continue
            for g in a["grupos"]:
                ws3.append([f.rotulo, k, g["code"], g["sigla"], g["n"], g["media"], g.get("letras", ""), g["desvio"], g.get("ganho"),
                            g.get("ganho_pct"), a.get("delineamento"), a.get("F"), a.get("P"), a.get("CV"), a.get("teste_nome"),
                            a.get("dif_minima"), *((a.get("pressupostos") or {}).get(x) for x in ("shapiro_P", "bartlett_P", "levene_P"))])
    # avaliações de campo: valores por parcela e análise por variável
    from . import campo as campo_mod
    avs = [a for a in (t.campo or []) if a.get("valores")]
    if avs:
        ws4 = wb.create_sheet("Campo (parcelas)")
        allv = []
        for a in avs:
            for v in campo_mod.variaveis(a):
                if v not in allv:
                    allv.append(v)
        ws4.append(["avaliação", "data", "parcela", "tratamento", "sigla", "bloco", *allv])
        for c in ws4[1]:
            c.font, c.fill = bold, fill
        for a in avs:
            vals = campo_mod.valores(a, t.ficha)
            for p in plots:
                r = vals.get(p.id) or {}
                if not r:
                    continue
                trt = p.trt or {}
                ws4.append([a.get("rotulo"), a.get("data"), p.id, trt.get("code"), trt.get("sigla"), p.bloco, *[r.get(v) for v in allv]])
        for a in avs:
            vals = campo_mod.valores(a, t.ficha)
            for k in campo_mod.variaveis(a):
                an = stats.analyze(plots, vals, t.tratamentos or [], k, alpha, teste)
                for g in an["grupos"]:
                    ws3.append([f"Campo: {a.get('rotulo')}", k, g["code"], g["sigla"], g["n"], g["media"], g.get("letras", ""), g["desvio"],
                                g.get("ganho"), g.get("ganho_pct"), an.get("delineamento"), an.get("F"), an.get("P"), an.get("CV"),
                                an.get("teste_nome"), an.get("dif_minima"),
                                *((an.get("pressupostos") or {}).get(x) for x in ("shapiro_P", "bartlett_P", "levene_P"))])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="ensaio-{t.id}.xlsx"'})


from . import avalia  # noqa: E402 — usa as funções acima
app.include_router(avalia.rotas)


# ------------------------------------------------------------------ site

import mimetypes
mimetypes.add_type("application/manifest+json", ".webmanifest")


class _Site(StaticFiles):
    """Arquivos do site sempre conferidos com o servidor, para uma atualização aparecer sem Ctrl+F5."""
    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        if not path.startswith("img/"):
            r.headers["Cache-Control"] = "no-cache"
        return r


if config.FRONTEND_DIR.exists():
    app.mount("/", _Site(directory=str(config.FRONTEND_DIR), html=True), name="site")
