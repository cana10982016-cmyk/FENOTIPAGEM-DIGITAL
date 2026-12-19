"""Configuração lida das variáveis de ambiente."""
import os
import re
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


DATA_DIR = Path(_env("DATA_DIR", str(Path(__file__).resolve().parents[2] / "dados")))
UPLOAD_DIR = DATA_DIR / "voos"
PREVIEW_DIR = DATA_DIR / "previas"
FOTOS_DIR = DATA_DIR / "fotos"

# SQLite por padrão; em produção use o Postgres do Supabase:
# postgresql+psycopg://postgres:SENHA@db.xxxx.supabase.co:5432/postgres
DATABASE_URL = _env("DATABASE_URL", f"sqlite:///{DATA_DIR / 'fenotipagem.db'}")


def _fix_db_url(url: str) -> str:
    """Aceita a URI copiada do Supabase como está: troca postgres:// e postgresql:// pelo driver
    psycopg e tira os colchetes de [SENHA]."""
    url = url.strip().strip('"').strip("'")
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            url = "postgresql+psycopg://" + url[len(old):]
    return re.sub(r"^(postgresql\+psycopg://[^:/@]+):\[([^\]@]*)\]@", r"\1:\2@", url)


DATABASE_URL = _fix_db_url(DATABASE_URL)
# Schema do Postgres onde ficam as tabelas (permite dividir um projeto Supabase com outro sistema)
DB_SCHEMA = _env("DB_SCHEMA", "")

SECRET_KEY = _env("SECRET_KEY", "troque-esta-chave-em-producao")
TOKEN_HOURS = int(_env("TOKEN_HOURS", "72"))

ADMIN_EMAIL = _env("ADMIN_EMAIL", "admin@fenotipagem.local")
ADMIN_PASSWORD = _env("ADMIN_PASSWORD", "")
ADMIN_NAME = _env("ADMIN_NAME", "Administrador")

# Lado maior da imagem de pré-visualização mostrada no mapa (px)
PREVIEW_MAX_PX = int(_env("PREVIEW_MAX_PX", "4096"))

# false na nuvem: lá não há os ortomosaicos originais, então não recebe arquivos nem processa
# endereço público (nuvem) usado nos links só de leitura enviados aos clientes
LINK_BASE = _env("LINK_BASE", "https://5-222-12-243.sslip.io")
PERMITIR_ENVIO = _env("PERMITIR_ENVIO", "true").lower() not in ("0", "false", "nao", "não", "no")

# Chave da API da Anthropic (console.anthropic.com): com ela, o laudo do Caderno sai com
# introdução, discussão e conclusões escritas pela IA para cada ensaio. Vazia = textos automáticos.
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY", "")

FRONTEND_DIR = Path(_env("FRONTEND_DIR", str(Path(__file__).resolve().parents[2] / "frontend")))


def ensure_dirs() -> None:
    for d in (DATA_DIR, UPLOAD_DIR, PREVIEW_DIR, FOTOS_DIR):
        d.mkdir(parents=True, exist_ok=True)

# cópia diária do banco em DATA_DIR/backup (ligada no servidor online)
COPIA_DIARIA = _env("COPIA_DIARIA", "false").lower() in ("1", "true", "sim")
# ao iniciar, recalcula sozinho os voos processados antes dos índices novos (sem reenviar nada)
RECALCULAR_ANTIGOS = _env("RECALCULAR_ANTIGOS", "true").lower() in ("1", "true", "sim")
VERSAO = _env("VERSAO", "")  # commit em produção (o atualizar.sh preenche)

# fundo de satélite mais recente (opcional): token público do Mapbox (pk...), criado pelo dono do sistema
MAPBOX_TOKEN = _env("MAPBOX_TOKEN", "")
# ou Google Map Tiles API (satélite): chave do Google Cloud; fica só no servidor, os ladrilhos passam por ele
GOOGLE_MAPS_KEY = _env("GOOGLE_MAPS_KEY", "")

# OpenDroneMap (NodeODM) para montar o ortomosaico e o DSM a partir das fotos do drone
ODM_URL = _env("ODM_URL", "http://localhost:3000").rstrip("/")
ODM_TOKEN = _env("ODM_TOKEN", "")
# servidor de montagem sob demanda na Hetzner Cloud (opcional): liga só quando há fotos para montar
HCLOUD_TOKEN = _env("HCLOUD_TOKEN", "")
HCLOUD_TIPOS = [x.strip() for x in _env("HCLOUD_TIPOS", "cpx62,ccx33,cx53,cpx51,cx52").split(",") if x.strip()]
HCLOUD_LOCAIS = [x.strip() for x in _env("HCLOUD_LOCAIS", "hel1,fsn1,nbg1").split(",") if x.strip()]
