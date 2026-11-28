"""Cópia diária do banco (todas as tabelas do sistema) em /dados/backup, sem depender de ferramentas externas.

Cada arquivo banco-AAAA-MM-DD.json.gz tem {tabela: [linhas]}; datas em ISO e bytes em base64.
Os arquivos de /dados (ortomosaicos e estas cópias) ficam protegidos pelos backups da Hetzner.
"""
from __future__ import annotations

import base64
import gzip
import json
import logging
import threading
import time
from datetime import date, datetime

from sqlalchemy import select

from . import config
from .db import Base, SessionLocal

log = logging.getLogger("fenotipagem")
GUARDAR = 30
HORA = 3


def _val(v):
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"b64": base64.b64encode(bytes(v)).decode()}
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def fazer() -> str:
    pasta = config.DATA_DIR / "backup"
    pasta.mkdir(parents=True, exist_ok=True)
    dados = {}
    with SessionLocal() as s:
        for t in Base.metadata.sorted_tables:
            dados[t.name] = [{k: _val(v) for k, v in r._mapping.items()} for r in s.execute(select(t))]
    out = pasta / f"banco-{date.today().isoformat()}.json.gz"
    tmp = out.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump({"criado_em": datetime.now().isoformat(), "tabelas": dados}, fh, ensure_ascii=False)
    tmp.replace(out)
    for velho in sorted(pasta.glob("banco-*.json.gz"))[:-GUARDAR]:
        velho.unlink(missing_ok=True)
    log.warning("cópia do banco feita: %s", out.name)
    return str(out)


def iniciar() -> None:
    """Faz uma cópia ao ligar (se ainda não houver a de hoje) e depois todo dia às 3h."""
    def loop():
        feito = None
        while True:
            try:
                hoje = date.today()
                existe = (config.DATA_DIR / "backup" / f"banco-{hoje.isoformat()}.json.gz").exists()
                if feito != hoje and (not existe or datetime.now().hour == HORA):
                    fazer()
                    feito = hoje
            except Exception:  # noqa: BLE001
                log.exception("falha na cópia diária do banco")
            time.sleep(1800)
    threading.Thread(target=loop, daemon=True, name="copia-banco").start()
