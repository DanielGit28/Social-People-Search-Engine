"""Sync psycopg connection from the SQLAlchemy-style DATABASE_URL."""

import psycopg

from core.config import get_settings


def connect() -> psycopg.Connection:
    url = get_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    return psycopg.connect(url)
