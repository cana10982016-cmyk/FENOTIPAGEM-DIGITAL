"""Modelos do banco (SQLAlchemy). Funciona com SQLite e Postgres (Supabase)."""
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from . import config


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    nome: Mapped[str] = mapped_column(String(200), default="")
    senha_hash: Mapped[str] = mapped_column(String(200))
    admin: Mapped[bool] = mapped_column(Boolean, default=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Trial(Base):
    """Ensaio: dados do experimento, tratamentos e croqui."""
    __tablename__ = "ensaios"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(300))
    cliente: Mapped[str] = mapped_column(String(300), default="")
    local: Mapped[str] = mapped_column(String(300), default="")
    cultura: Mapped[str] = mapped_column(String(200), default="")
    variedade: Mapped[str] = mapped_column(String(200), default="")
    observacoes: Mapped[str] = mapped_column(Text, default="")
    # [{code, sigla, nome, ctrl}]
    tratamentos: Mapped[list] = mapped_column(JSON, default=list)
    # {kind: "lonlat"|"frac", corners: [[x,y]*4], rows, cols, margin, gx, gy, cells: [[str]]}
    croqui: Mapped[dict] = mapped_column(JSON, default=dict)
    # {thr_mode: "otsu"|"fixed", thr_value: float}
    ajustes: Mapped[dict] = mapped_column(JSON, default=dict)
    # avaliações de campo: [{id, rotulo, data, vars: [..], valores: {parcela: {var: valor}}}]
    campo: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # ficha do ensaio: local, coordenadas, solo, clima, aplicação etc.
    ficha: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    criado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    voos: Mapped[list["Flight"]] = relationship(back_populates="ensaio", cascade="all, delete-orphan", order_by="Flight.id")


class Flight(Base):
    """Voo de drone (um ortomosaico por data)."""
    __tablename__ = "voos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ensaio_id: Mapped[int] = mapped_column(ForeignKey("ensaios.id", ondelete="CASCADE"), index=True)
    rotulo: Mapped[str] = mapped_column(String(100), default="")
    data_voo: Mapped[str] = mapped_column(String(20), default="")  # AAAA-MM-DD
    arquivo: Mapped[str] = mapped_column(String(300), default="")
    caminho: Mapped[str] = mapped_column(String(500), default="")
    tamanho: Mapped[int] = mapped_column(BigInteger, default=0)
    # recebido -> preparando -> pronto -> calculando -> processado | erro
    status: Mapped[str] = mapped_column(String(20), default="recebido")
    erro: Mapped[str] = mapped_column(Text, default="")
    crs: Mapped[str] = mapped_column(String(200), default="")
    georref: Mapped[bool] = mapped_column(Boolean, default=False)
    largura: Mapped[int] = mapped_column(Integer, default=0)
    altura: Mapped[int] = mapped_column(Integer, default=0)
    gsd_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    # pré-visualização: em EPSG:4326 quando georreferenciada, senão em pixels
    previa: Mapped[str] = mapped_column(String(500), default="")
    previa_w: Mapped[int] = mapped_column(Integer, default=0)
    previa_h: Mapped[int] = mapped_column(Integer, default=0)
    limites: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [oeste, sul, leste, norte]
    otsu: Mapped[float | None] = mapped_column(Float, nullable=True)
    limiar_usado: Mapped[float | None] = mapped_column(Float, nullable=True)
    # bandas do ortomosaico {r, g, b, re, nir} (0 = não tem); vazio = RGB nas bandas 1, 2, 3
    bandas: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # modelo digital de superfície (altura de plantas), opcional
    dsm_arquivo: Mapped[str] = mapped_column(String(300), default="")
    dsm_caminho: Mapped[str] = mapped_column(String(500), default="")
    # como a altura foi calculada no último processamento: {tipo: dtm|estimado|parcela, frac_solo, desnivel_m}
    altura_info: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # alinhamento com a data de referência: {dx_m, dy_m (total já aplicado, leste/norte), metodo, ref, confianca, em, aviso}
    alinhamento: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # qualidade do voo: {gsd_cm, cobertura_pct, nitidez, sombra_pct, estouro_pct, avisos, nivel}
    qualidade: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # montagem do ortomosaico a partir das fotos (OpenDroneMap): fotos -> montando -> preparando
    odm_uuid: Mapped[str] = mapped_column(String(64), default="")
    # tarefa separada só para o DSM (altura); o ortomosaico sai da tarefa odm_uuid, no modo direto das fotos
    odm_uuid_dsm: Mapped[str] = mapped_column(String(64), default="")
    odm_fotos: Mapped[int] = mapped_column(Integer, default=0)
    odm_qualidade: Mapped[str] = mapped_column(String(20), default="")
    odm_progresso: Mapped[float | None] = mapped_column(Float, nullable=True)
    # {plot_id: {n, area, CC, ExG, ..., cells: [{...}]}}
    resultados: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    processado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ensaio: Mapped[Trial] = relationship(back_populates="voos")


class PreviewImage(Base):
    """Pré-visualização do voo guardada no banco, para o site na nuvem mostrar o mapa sem o arquivo original."""
    __tablename__ = "previas_img"
    voo_id: Mapped[int] = mapped_column(ForeignKey("voos.id", ondelete="CASCADE"), primary_key=True)
    tipo: Mapped[str] = mapped_column(String(40), default="image/webp")
    dados: Mapped[bytes] = mapped_column(LargeBinary)


class WritingSample(Base):
    """Discussão e conclusões de um laudo assinado, com os produtos trocados por nomes genéricos: referência de escrita para
    a IA do laudo. Fica só no banco, nunca no código (o repositório é público)."""
    __tablename__ = "exemplos_escrita"
    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(40))
    ano: Mapped[int] = mapped_column(Integer)
    dados: Mapped[dict] = mapped_column(JSON)


_sqlite = config.DATABASE_URL.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _sqlite else {}
if config.DB_SCHEMA and not _sqlite:
    _connect_args["options"] = f"-csearch_path={config.DB_SCHEMA}"
engine = create_engine(config.DATABASE_URL, connect_args=_connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    config.ensure_dirs()
    if config.DB_SCHEMA and not _sqlite:
        with engine.begin() as c:
            c.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{config.DB_SCHEMA}"'))
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """Colunas novas em tabelas que já existem (o create_all não altera tabelas)."""
    from sqlalchemy import inspect as sa_inspect

    insp = sa_inspect(engine)
    schema = config.DB_SCHEMA if (config.DB_SCHEMA and not _sqlite) else None
    with engine.begin() as c:
        for table in Base.metadata.sorted_tables:
            have = {col["name"] for col in insp.get_columns(table.name, schema=schema)}
            for col in table.columns:
                if col.name in have:
                    continue
                typ = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    v = col.default.arg
                    default = f" DEFAULT '{v}'" if isinstance(v, str) else f" DEFAULT {v}"
                name = f'"{schema}"."{table.name}"' if schema else f'"{table.name}"'
                c.execute(text(f'ALTER TABLE {name} ADD COLUMN "{col.name}" {typ}{default}'))


def get_session():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()
