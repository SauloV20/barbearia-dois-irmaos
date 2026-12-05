"""Roda cada teste no SQLite e, se TESTE_POSTGRES estiver definido, também no Postgres."""
import os
import uuid

import pytest

PG = os.environ.get("TESTE_POSTGRES")  # ex.: postgresql://postgres@127.0.0.1:5433/postgres


@pytest.fixture(params=["sqlite"] + (["postgres"] if PG else []))
def banco_teste(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        yield str(tmp_path / "t.db")
        return
    import psycopg

    monkeypatch.setenv("SECRET_KEY", "chave-de-teste")
    nome = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(PG, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {nome}")
    yield PG.rsplit("/", 1)[0] + "/" + nome
    with psycopg.connect(PG, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE {nome} WITH (FORCE)")
