# 【檔案用途】Alembic 設定：用 DATABASE_URL 連線並依序執行 versions/ 內的 migration（資料庫升級腳本）。

from alembic import context
from sqlalchemy import create_engine
from app.core.config import settings
from app.core.db import Base
from app.core import models


def run():
    if context.is_offline_mode():
        context.configure(url=settings.database_url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
    else:
        with create_engine(settings.database_url).connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()


run()
