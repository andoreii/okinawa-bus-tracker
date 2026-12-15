from bustracker.db import migrate


def test_migrate_can_run_twice(conn):
    migrate(conn)
    n = conn.execute(
        "select count(*) from information_schema.tables where table_schema = 'raw'"
    ).fetchone()[0]
    assert n == 9
