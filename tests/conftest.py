import pixeltable_pgserver
import psycopg
import pytest

from bustracker.db import migrate


@pytest.fixture(scope="session")
def pg_url(tmp_path_factory):
    server = pixeltable_pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="delete")
    yield server.get_uri()
    server.cleanup()


@pytest.fixture
def conn(pg_url):
    with psycopg.connect(pg_url) as c:
        c.execute("drop schema if exists raw cascade")
        migrate(c)
        yield c
