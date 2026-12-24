import time

from sqlalchemy import JSON, Float, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class TestRecord(Base):
    """One feed / silage test (done on the phone offline, or on the server). offline_id makes syncing idempotent."""
    __tablename__ = "tests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    offline_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=True)
    created: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    farm: Mapped[str] = mapped_column(String(80), default="", index=True)
    village: Mapped[str] = mapped_column(String(80), default="", index=True)
    district: Mapped[str] = mapped_column(String(80), default="")
    feed_type: Mapped[str] = mapped_column(String(30), index=True)
    lang: Mapped[str] = mapped_column(String(5), default="en")
    source: Mapped[str] = mapped_column(String(10), default="server")
    overall: Mapped[str] = mapped_column(String(10), default="info")
    adult_level: Mapped[str] = mapped_column(String(10), default="none")
    adult_type: Mapped[str] = mapped_column(String(10), default="pure")
    cp: Mapped[float] = mapped_column(Float, nullable=True)
    moisture: Mapped[float] = mapped_column(Float, nullable=True)
    silage_grade: Mapped[str] = mapped_column(String(10), nullable=True)
    storage_level: Mapped[str] = mapped_column(String(10), nullable=True)
    batch_id: Mapped[str] = mapped_column(String(20), nullable=True, index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)


class Batch(Base):
    __tablename__ = "batches"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    created: Mapped[float] = mapped_column(Float, default=time.time)
    product: Mapped[str] = mapped_column(String(120))
    feed_type: Mapped[str] = mapped_column(String(30))
    supplier: Mapped[str] = mapped_column(String(120))
    lot_no: Mapped[str] = mapped_column(String(60), default="")
    manufactured: Mapped[str] = mapped_column(String(20), default="")
    status: Mapped[str] = mapped_column(String(12), default="active")      # active | recalled
    recall_reason: Mapped[str] = mapped_column(Text, default="")


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    farm: Mapped[str] = mapped_column(String(80), default="")
    village: Mapped[str] = mapped_column(String(80), default="")
    label: Mapped[str] = mapped_column(String(80), default="")
    created: Mapped[float] = mapped_column(Float, default=time.time)


class Reading(Base):
    __tablename__ = "readings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(40), index=True)
    ts: Mapped[float] = mapped_column(Float, index=True)
    temp_c: Mapped[float] = mapped_column(Float)
    humidity_pct: Mapped[float] = mapped_column(Float)
    moisture_pct: Mapped[float] = mapped_column(Float, nullable=True)


def make_session_factory(url):
    kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    engine = create_engine(url, **kw)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _wal(conn, _):
            conn.execute("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
