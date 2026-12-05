# 【檔案用途】資料庫連線：建立 SQLAlchemy 連線池與 Session。
#   API 路由用 get_db() 取得 Session；背景程式與命令列工具直接用 SessionLocal()。

from functools import lru_cache

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings


# 所有資料表類別（core/models.py）的共同父類別。
class Base(DeclarativeBase):
    pass


engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=25, max_overflow=10)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


@lru_cache(maxsize=1)
def public_engine():
    """共用課庫查詢連線，使用獨立的 PostgreSQL 唯讀帳號。"""
    if settings.public_database_url == settings.database_url:
        raise RuntimeError('Separate public database account required')
    return create_engine(
        settings.public_database_url, pool_pre_ping=True, pool_size=6, max_overflow=4, pool_timeout=2,
        connect_args={'connect_timeout': 2, 'options': '-c default_transaction_read_only=on -c statement_timeout=2000'},
    )


def database_now(db):
    """取資料庫現在時間，包含交易開始後經過的時間。"""
    return db.scalar(select(func.clock_timestamp()))


# FastAPI 相依注入：每個請求開一個 Session，請求結束自動關閉。
def get_db():
    with SessionLocal() as db:
        yield db
