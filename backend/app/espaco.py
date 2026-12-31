"""Espaço em disco do servidor: confere antes de receber ou montar, e limpa sobras de montagens que falharam."""
from __future__ import annotations

import errno
import logging
import re
import shutil
from pathlib import Path

from sqlalchemy import select

from . import config
from .db import Flight, SessionLocal

log = logging.getLogger("fenotipagem.espaco")

RESERVA = 512 * 1024 * 1024  # folga que sempre fica livre (banco, prévias, relatórios)
# Resultado da montagem em relação ao tamanho das fotos: o ortomosaico deu 28% (265 fotos, 14/12/2026);
# o resto é o DSM e a cópia temporária do recorte.
FATOR_MONTAGEM = 0.7
_PARCIAL = re.compile(r"^\d+_odm\d+(_dsm)?\.tif")
_TEMPORARIO = (".recorte.tif", ".tmp.tif", "_all.zip")


class SemEspaco(Exception):
    """Falta espaço no disco; a mensagem já vai pronta para a tela."""


def livre() -> int:
    return shutil.disk_usage(config.DATA_DIR).free


def _gb(n: float) -> str:
    return f"{n / 1024 ** 3:.1f}".replace(".", ",") + " GB"


def exigir(bytes_: float, para: str) -> None:
    """Levanta SemEspaco se não couberem bytes_ mais a reserva."""
    tem, precisa = livre(), bytes_ + RESERVA
    if tem < precisa:
        raise SemEspaco(f"Falta espaço no servidor para {para}: precisa de cerca de {_gb(precisa)} e há {_gb(tem)} livres. "
                        "Exclua voos ou ortomosaicos que não usa mais, ou aumente o disco do servidor")


def disco_cheio(e: BaseException) -> bool:
    return isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT)


def apagar_resultado(caminho: str | Path) -> None:
    """Apaga um .tif da montagem e o que fica ao lado dele (temporários, marca do recorte)."""
    p = Path(caminho)
    for q in (p, p.with_suffix(".recorte.tif"), Path(f"{p}.tmp.tif"), Path(f"{p}_all.zip"), Path(f"{p}.recortado")):
        q.unlink(missing_ok=True)


def limpar_sobras() -> int:
    """Apaga o que nenhum voo usa: resultados parciais de montagens que falharam, temporários e fotos de voos
    que não existem mais. As fotos de voos que ainda existem (mesmo com erro) nunca são tocadas, nem os
    ortomosaicos enviados pelo usuário. Só roda ao iniciar, antes de aceitar envios. Devolve os bytes liberados."""
    # lista as pastas antes de ler o banco: um voo criado no meio não corre risco
    arquivos = [p for p in config.UPLOAD_DIR.iterdir() if p.is_file()]
    pastas = [p for p in config.FOTOS_DIR.iterdir() if p.is_dir() and p.name.isdigit()]
    with SessionLocal() as s:
        voos = s.execute(select(Flight.id, Flight.caminho, Flight.dsm_caminho)).all()
    if not voos:  # banco vazio ou trocado: não dá para saber o que é sobra
        return 0
    ids = {v.id for v in voos}
    usados = {re.split(r"[\\/]", c)[-1] for v in voos for c in (v.caminho, v.dsm_caminho) if c}
    total = 0
    for p in arquivos:
        if p.name in usados:
            continue
        m = _PARCIAL.match(p.name)
        if p.name.endswith(_TEMPORARIO) or (m and m.group(0) not in usados):
            total += p.stat().st_size
            p.unlink(missing_ok=True)
            log.warning("sobra apagada: %s", p.name)
    for d in pastas:
        if int(d.name) not in ids:
            total += sum(q.stat().st_size for q in d.rglob("*") if q.is_file())
            shutil.rmtree(d, ignore_errors=True)
            log.warning("fotos do voo %s apagadas: o voo não existe mais", d.name)
    if total:
        log.warning("limpeza de sobras: %s liberados", _gb(total))
    return total
