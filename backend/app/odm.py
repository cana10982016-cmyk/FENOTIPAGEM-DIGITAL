"""Montagem do ortomosaico e do DSM a partir das fotos do drone, pelo OpenDroneMap (API do NodeODM).

Funciona com qualquer nó NodeODM: o OpenDroneMap instalado em outro computador da rede, num Mac,
ou a nuvem do WebODM Lightning (ODM_URL + ODM_TOKEN no .env). Com HCLOUD_TOKEN no .env, o sistema
liga um servidor na Hetzner só enquanto há fotos para montar (ver nuvem.py).

Fluxo de um voo: fotos (recebendo as fotos) -> montando (enviado ao ODM) -> preparando -> pronto.
Uma linha de execução em segundo plano envia as fotos, acompanha o progresso e baixa o resultado.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

import requests
from sqlalchemy import select

from . import config, nuvem, recorte
from .db import Flight, SessionLocal, Trial

log = logging.getLogger("fenotipagem.odm")

FOTO_EXT = {".jpg", ".jpeg", ".tif", ".tiff", ".png", ".dng"}
# orthophoto-resolution baixo = "a resolução das fotos": o ODM nunca faz o mosaico mais fino que o GSD das
# fotos, então com 0,5 cm ele sai exatamente na resolução que o app mostra antes de montar (antes, 2 cm fixos
# faziam um voo de 1,1 cm/px virar 2 cm/px depois de pronto).
RES_FOTOS = 0.5
QUALIDADES = {
    # rápido: só ortomosaico (sem altura), bem mais leve
    "rapido": [{"name": "fast-orthophoto", "value": True}, {"name": "orthophoto-resolution", "value": RES_FOTOS},
               {"name": "auto-boundary", "value": True}],
    # completo: ortomosaico + modelo de superfície (DSM) para a altura de plantas.
    # Nuvem de pontos "high" e mais pontos-chave por foto: com "medium" a cana (textura repetida e folhas que
    # se mexem) gerava uma superfície falhada e o mosaico saía "derretido", com manchas e bordas esticadas.
    "completo": [{"name": "dsm", "value": True}, {"name": "orthophoto-resolution", "value": RES_FOTOS},
                 {"name": "dem-resolution", "value": 2}, {"name": "pc-quality", "value": "high"},
                 {"name": "feature-quality", "value": "high"}, {"name": "min-num-features", "value": 12000},
                 {"name": "mesh-size", "value": 300000}, {"name": "auto-boundary", "value": True},
                 # economiza memória: o modelo 3D texturizado completo não é usado na fenotipagem
                 {"name": "skip-3dmodel", "value": True}],
    # máxima: pontos-chave "ultra", DSM na resolução máxima (mais lento, servidor de 32 GB)
    "maxima": [{"name": "dsm", "value": True}, {"name": "orthophoto-resolution", "value": RES_FOTOS},
               {"name": "dem-resolution", "value": 1}, {"name": "pc-quality", "value": "high"},
               {"name": "feature-quality", "value": "ultra"}, {"name": "min-num-features", "value": 16000},
               {"name": "mesh-size", "value": 400000}, {"name": "mesh-octree-depth", "value": 12},
               {"name": "auto-boundary", "value": True}, {"name": "skip-3dmodel", "value": True}],
}
# códigos de status do NodeODM
QUEUED, RUNNING, FAILED, COMPLETED, CANCELED = 10, 20, 30, 40, 50
LOTE = 20  # fotos por envio ao ODM
_lock = threading.Lock()
_started = False


class OdmError(Exception):
    pass


_node = {"url": "", "token": ""}  # servidor sob demanda em uso (Hetzner), senão ODM_URL do .env


def _base() -> str:
    return _node["url"] or config.ODM_URL


def _url(path: str) -> str:
    u = _base() + path
    tok = _node["token"] if _node["url"] else config.ODM_TOKEN
    if tok:
        u += ("&" if "?" in u else "?") + "token=" + tok
    return u


def _check(r: requests.Response) -> dict:
    try:
        d = r.json()
    except ValueError:
        d = {}
    if r.status_code >= 400 or (isinstance(d, dict) and d.get("error")):
        raise OdmError(str(d.get("error") if isinstance(d, dict) and d.get("error") else f"HTTP {r.status_code}"))
    return d


def info(timeout: float = 3) -> dict | None:
    """Informações do nó ODM, ou None se não estiver acessível."""
    if nuvem.ativo() and not _node["url"]:
        return {"version": "servidor sob demanda (Hetzner)", "taskQueueCount": 0, "maxImages": None}
    try:
        return _check(requests.get(_url("/info"), timeout=timeout))
    except Exception:  # noqa: BLE001
        return None


def fotos_dir(fid: int) -> Path:
    return config.FOTOS_DIR / str(fid)


_XMP = {k: re.compile(rf'drone-dji:{k}(?:="|>)\s*([-+]?\d+(?:\.\d+)?)'.encode())
        for k in ("GimbalPitchDegree", "RelativeAltitude")}
PITCH_MAX = -60.0  # câmera mais levantada que isso olha para o horizonte


def _xmp(p: Path) -> dict:
    try:
        with p.open("rb") as fh:
            head = fh.read(256 * 1024)
    except OSError:
        return {}
    out = {}
    for k, rx in _XMP.items():
        m = rx.search(head)
        if m:
            out[k] = float(m.group(1))
    return out


def escolher_fotos(fotos: list[Path]) -> tuple[list[Path], int, int]:
    """Tira as fotos que deformam o mosaico: câmera olhando para o horizonte (pega céu e construções
    longe) e fotos da decolagem/pouso, bem abaixo da altura do voo. Devolve (usar, inclinadas, baixas)."""
    meta = {p: _xmp(p) for p in fotos}
    alts = sorted(m["RelativeAltitude"] for m in meta.values() if "RelativeAltitude" in m)
    alt = alts[len(alts) // 2] if alts else None
    usar, tortas, baixas = [], 0, 0
    for p in fotos:
        m = meta[p]
        if m.get("GimbalPitchDegree") is not None and m["GimbalPitchDegree"] > PITCH_MAX:
            tortas += 1
        elif alt and alt > 5 and m.get("RelativeAltitude") is not None and m["RelativeAltitude"] < alt * 0.6:
            baixas += 1
        else:
            usar.append(p)
    if len(usar) < 5:  # sem metadados confiáveis: melhor mandar tudo do que nada
        return fotos, 0, 0
    return usar, tortas, baixas


def _submit(f: Flight) -> str:
    fotos = sorted(p for p in fotos_dir(f.id).iterdir() if p.suffix.lower() in FOTO_EXT)
    fotos, tortas, baixas = escolher_fotos(fotos)
    if tortas or baixas:
        log.info("voo %s: %s foto(s) inclinada(s) e %s baixa(s) ficaram de fora do ODM", f.id, tortas, baixas)
    if len(fotos) < 5:
        raise OdmError("Envie pelo menos 5 fotos com sobreposição para montar o ortomosaico.")
    opts = QUALIDADES.get(f.odm_qualidade or "completo", QUALIDADES["completo"])
    # o NodeODM só lê os campos em multipart/form-data (com urlencoded ignora as opções)
    # outputs: o pacote final leva só o ortomosaico e o DSM (bem menor para baixar)
    form = {"name": (None, f"voo-{f.id} {f.rotulo}"[:100]), "options": (None, json.dumps(opts)),
            "outputs": (None, json.dumps(["odm_orthophoto/odm_orthophoto.tif", "odm_dem/dsm.tif"]))}
    d = _check(requests.post(_url("/task/new/init"), files=form, timeout=60))
    uid = d["uuid"]
    for i in range(0, len(fotos), LOTE):
        files = []
        try:
            files = [("images", (p.name, p.open("rb"), "image/jpeg")) for p in fotos[i:i + LOTE]]
            _check(requests.post(_url(f"/task/new/upload/{uid}"), files=files, timeout=600))
        finally:
            for _, (_, fh, _) in files:
                fh.close()
        _set(f.id, odm_progresso=round(-(i + LOTE) / len(fotos) * 100, 1))  # negativo = enviando fotos
    _check(requests.post(_url(f"/task/new/commit/{uid}"), timeout=120))
    return uid


def _download(uid: str, asset: str, dest: Path) -> bool:
    with requests.get(_url(f"/task/{uid}/download/{asset}"), stream=True, timeout=600) as r:
        # asset inexistente volta 200 com {"error": ...}
        if r.status_code >= 400 or "json" in r.headers.get("content-type", ""):
            return False
        with dest.open("wb") as out:
            for chunk in r.iter_content(8 * 1024 * 1024):
                out.write(chunk)
    return dest.stat().st_size > 0


def _fetch_results(f: Flight) -> tuple[Path, Path | None]:
    base = config.UPLOAD_DIR / f"{f.ensaio_id}_odm{f.id}"
    orto, dsm = Path(f"{base}.tif"), Path(f"{base}_dsm.tif")
    ok_o = _download(f.odm_uuid, "orthophoto.tif", orto)
    ok_d = (f.odm_qualidade != "rapido") and _download(f.odm_uuid, "dsm.tif", dsm)
    if not ok_o:
        # nós antigos só entregam o pacote completo
        z = Path(f"{base}_all.zip")
        if not _download(f.odm_uuid, "all.zip", z):
            raise OdmError("O OpenDroneMap terminou mas não entregou o ortomosaico.")
        with zipfile.ZipFile(z) as zz:
            names = zz.namelist()
            for want, out in (("odm_orthophoto/odm_orthophoto.tif", orto), ("odm_dem/dsm.tif", dsm)):
                if want in names:
                    with zz.open(want) as src, out.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
        z.unlink(missing_ok=True)
        ok_o, ok_d = orto.exists(), dsm.exists()
        if not ok_o:
            raise OdmError("O pacote do OpenDroneMap não tem o ortomosaico.")
    if not ok_d:
        dsm.unlink(missing_ok=True)
    return orto, (dsm if ok_d else None)


def _set(fid: int, **kw) -> None:
    with SessionLocal() as s:
        f = s.get(Flight, fid)
        if f:
            for k, v in kw.items():
                setattr(f, k, v)
            s.commit()


def remove_task(uid: str) -> None:
    for p in ("/task/cancel", "/task/remove"):
        try:
            requests.post(_url(p), data={"uuid": uid}, timeout=10)  # aqui o NodeODM só lê urlencoded
        except Exception:  # noqa: BLE001
            pass


_step_lock = threading.Lock()


def step(prepare) -> None:
    """Uma rodada: envia voos novos ao ODM, atualiza o progresso e recebe os que terminaram."""
    if not _step_lock.acquire(blocking=False):
        return
    try:
        _step(prepare)
    finally:
        _step_lock.release()


def _nuvem(ids: list[int]) -> bool:
    """Liga/desliga o servidor da Hetzner. Devolve True quando o servidor está pronto para receber tarefas."""
    if not nuvem.ativo():
        return True
    try:
        if not ids:
            if nuvem.desligar_todos("(sem fotos para montar)"):
                _node.update(url="", token="")
            return False
        srv = nuvem.garantir()
        if srv["idade_h"] > nuvem.MAX_HORAS:
            nuvem.desligar_todos("(passou do tempo máximo)")
            _node.update(url="", token="")
            raise nuvem.NuvemError(f"A montagem passou de {nuvem.MAX_HORAS} horas e o servidor foi desligado.")
        _node.update(url=srv["url"], token=srv["token"])
        if not srv["pronto"]:
            for fid in ids:
                with SessionLocal() as s:
                    f = s.get(Flight, fid)
                    if f and not f.odm_uuid:
                        f.erro = "Ligando o servidor de montagem na nuvem (leva uns 5 minutos)…"
                        s.commit()
        return srv["pronto"]
    except (nuvem.NuvemError, requests.RequestException) as e:
        grave = "token" in str(e) or "tempo máximo" in str(e)
        for fid in ids:
            with SessionLocal() as s:
                f = s.get(Flight, fid)
                if f:
                    if grave:
                        f.status = "erro"
                    f.erro = f"Servidor na nuvem: {e}" + ("" if grave else " Vou tentar de novo.")
                    s.commit()
        return False


def _step(prepare) -> None:
    with SessionLocal() as s:
        ids = list(s.scalars(select(Flight.id).where(Flight.status == "montando")))
    if not _nuvem(ids):
        return
    for fid in ids:
        with SessionLocal() as s:
            f = s.get(Flight, fid)
            if not f or f.status != "montando":
                continue
            try:
                if not f.odm_uuid:
                    if info() is None:
                        f.erro = f"O OpenDroneMap não está acessível em {_base()}. Vou tentar de novo."
                        s.commit()
                        continue
                    f.erro = ""
                    s.commit()
                    uid = _submit(f)
                    _set(fid, odm_uuid=uid, odm_progresso=0.0)
                    continue
                r = requests.get(_url(f"/task/{f.odm_uuid}/info"), timeout=30)
                if r.status_code == 404:
                    raise OdmError("A tarefa sumiu do OpenDroneMap (o programa foi reiniciado?). Envie as fotos de novo.")
                d = _check(r)
                code = (d.get("status") or {}).get("code")
                if code in (QUEUED, RUNNING):
                    f.odm_progresso, f.erro = float(d.get("progress") or 0), ""
                    s.commit()
                elif code == COMPLETED:
                    orto, dsm = _fetch_results(f)
                    t = s.get(Trial, f.ensaio_id)
                    if t:
                        res = recorte.recortar_voo(str(orto), str(dsm) if dsm else None, t.ajustes, t.croqui)
                        recorte.registrar(fid, res)
                        log.info("voo %s: recorte na área do ensaio: %s", fid, res)
                    f.caminho, f.arquivo, f.tamanho = str(orto), f"Ortomosaico ODM ({f.odm_fotos} fotos)", orto.stat().st_size
                    if dsm:
                        f.dsm_caminho, f.dsm_arquivo = str(dsm), "DSM do OpenDroneMap"
                    f.status, f.odm_progresso, f.erro = "preparando", 100.0, ""
                    s.commit()
                    remove_task(f.odm_uuid)
                    shutil.rmtree(fotos_dir(fid), ignore_errors=True)
                    prepare(fid)
                else:
                    msg = (d.get("status") or {}).get("errorMessage") or ("cancelada" if code == CANCELED else "falhou")
                    raise OdmError(f"O OpenDroneMap não conseguiu montar: {msg}. Confira a sobreposição das fotos.")
            except OdmError as e:
                f.status, f.erro = "erro", str(e)
                s.commit()
            except requests.RequestException as e:
                f.erro = f"Sem contato com o OpenDroneMap ({type(e).__name__}). Vou tentar de novo."
                s.commit()
            except Exception as e:  # noqa: BLE001
                log.exception("falha na montagem do voo %s", fid)
                f.status, f.erro = "erro", f"Falha na montagem: {e}"
                s.commit()


def start_worker(prepare, intervalo: float = 15) -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True

    def loop():
        while True:
            try:
                step(prepare)
            except Exception:  # noqa: BLE001
                log.exception("falha no acompanhamento do OpenDroneMap")
            time.sleep(intervalo)

    threading.Thread(target=loop, name="odm", daemon=True).start()
