"""Actual PostgreSQL integration: MUST fail (not skip) without disposable DB."""
import os
from unittest.mock import MagicMock
from uuid import uuid4
import pytest
import psycopg
from fastapi.testclient import TestClient
from db.migrate import apply, assert_disposable_target
from db import store
from db.test_api import factory

@pytest.fixture
def connection():
    url = os.environ.get("OMEGA_DATABASE_URL")
    sentinel = os.environ.get("OMEGA_TEST_DB_SENTINEL")
    if not url or not sentinel:
        if os.environ.get("OMEGA_REQUIRE_REAL_DB")=="1":
            pytest.fail("dedicated PostgreSQL CI must provide real disposable DB")
        pytest.skip("non-integration workflow: real DB assertions run only in dedicated PostgreSQL job")
    with psycopg.connect(url,autocommit=True,connect_timeout=3) as conn:
        assert_disposable_target(url,sentinel,conn)
        apply(conn,"down",database_url=url,sentinel=sentinel)
        apply(conn,"up",database_url=url,sentinel=sentinel)
        yield conn
        apply(conn,"down",database_url=url,sentinel=sentinel)

def test_migration_roundtrip_and_idempotence(connection):
    url=os.environ["OMEGA_DATABASE_URL"]
    sentinel=os.environ["OMEGA_TEST_DB_SENTINEL"]
    assert apply(connection,"up",database_url=url,sentinel=sentinel) is False
    assert [r[0] for r in connection.execute("SELECT version FROM omega_schema_version ORDER BY version").fetchall()] == [1,2]
    assert apply(connection,"down",database_url=url,sentinel=sentinel) is True
    assert apply(connection,"down",database_url=url,sentinel=sentinel) is False
    assert apply(connection,"up",database_url=url,sentinel=sentinel) is True

@pytest.mark.parametrize("versions", [(2,), (1, 2, 3), (0, 1, 2), (1, 3)])
@pytest.mark.parametrize("direction", ["up", "down"])
def test_invalid_history_stops_before_migration_sql(monkeypatch, versions, direction):
    monkeypatch.setattr("db.migrate.assert_disposable_target", lambda *_: None)
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value = [(n,) for n in versions]
    with pytest.raises(ValueError, match="invalid migration history"):
        apply(conn, direction)
    assert [call.args[0] for call in cur.execute.call_args_list] == [
        "SELECT pg_advisory_xact_lock(91833711)",
        "CREATE TABLE IF NOT EXISTS omega_schema_version(version INTEGER PRIMARY KEY)",
        "SELECT version FROM omega_schema_version ORDER BY version ASC",
    ]


@pytest.mark.parametrize("direction", ["up", "down"])
def test_disposable_pg_rejects_inconsistent_history_without_changing_schema(connection, direction):
    url = os.environ["OMEGA_DATABASE_URL"]
    sentinel = os.environ["OMEGA_TEST_DB_SENTINEL"]
    task = store.create(connection, "fixture-owner", uuid4())
    connection.execute("DELETE FROM omega_schema_version WHERE version=1")
    try:
        with pytest.raises(ValueError, match="invalid migration history"):
            apply(connection, direction, database_url=url, sentinel=sentinel)
        assert connection.execute("SELECT version FROM omega_schema_version").fetchall() == [(2,)]
        assert store.get(connection, task)["state"] == "CREATED"
    finally:
        connection.execute("INSERT INTO omega_schema_version VALUES (1)")


def test_persistent_create_read_and_transitions(connection):
    tid=store.create(connection,"fixture-owner",uuid4(),{"label":"mock"})
    assert store.get(connection,tid)["state"]=="CREATED"
    with pytest.raises(psycopg.Error):
        store.advance(connection,tid,"SUCCEEDED")
    store.advance(connection,tid,"PLANNED")
    store.advance(connection,tid,"APPROVAL_PENDING")
    with pytest.raises(psycopg.Error):
        store.advance(connection,tid,"RUNNING")
    with pytest.raises(psycopg.Error):
        store.advance(connection,tid,"RUNNING","test-only-owner-approval-reference")
    assert store.get(connection,tid)["state"]=="APPROVAL_PENDING"
    store.advance(connection,tid,"CANCELLED")
    assert connection.execute("SELECT count(*) FROM omega_task_events WHERE task_id=%s",(tid,)).fetchone()[0]==3

def test_direct_update_rejected_and_integrity(connection):
    tid=store.create(connection,"fixture-owner",uuid4())
    with pytest.raises(psycopg.Error):
        connection.execute("UPDATE omega_tasks SET state='RUNNING' WHERE task_id=%s",(tid,))
    store.advance(connection,tid,"PLANNED")
    with pytest.raises(psycopg.Error):
        connection.execute("DELETE FROM omega_task_events")
    assert store.get(connection,tid)["state"]=="PLANNED"
    with pytest.raises(ValueError):
        store.create(connection,"fixture-owner",uuid4(),{"secret":"never-index"})

def test_live_api_create_and_get_and_fail_closed(connection):
    client=TestClient(factory(os.environ["OMEGA_DATABASE_URL"],verified_identity=lambda:"fixture-owner"))
    trace=str(uuid4())
    response=client.post("/demo/tasks",json={"trace_id":trace,"label":"synthetic"})
    assert response.status_code==201,response.text
    tid=response.json()["task_id"]
    got=client.get("/demo/tasks/"+tid)
    assert got.status_code==200 and got.json()["state"]=="CREATED"
    assert got.json()["trace_id"]==trace
    closed=TestClient(factory("postgresql://127.0.0.1:1/doesnotexist",verified_identity=lambda:"fixture-owner"))
    assert closed.get("/demo/tasks/"+tid).status_code==503
