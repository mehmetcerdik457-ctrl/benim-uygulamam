"""Isolated signed single-device API candidate. No provider calls or deployment."""
import os
import json
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from psycopg import connect, Error
from psycopg.types.json import Jsonb
from omega_core.security import Denied, load_key, verify

MAX_BODY = 65536

class EntityCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    entity_key: str = Field(min_length=1, max_length=255)
    payload: dict

@contextmanager
def database(dsn):
    with connect(dsn, connect_timeout=3, options='-c statement_timeout=3000 -c lock_timeout=2000') as conn:
        row = conn.execute("""SELECT NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb
          AND NOT rolbypassrls AND NOT rolreplication
          AND pg_has_role(current_user,'omega_core_service','USAGE')
          AND NOT has_table_privilege(current_user,'schema4.tombstone_records','DELETE')
          AND NOT has_table_privilege(current_user,'schema4.tombstone_records','UPDATE')
          AND NOT has_table_privilege(current_user,'schema4.request_nonces','DELETE')
          FROM pg_roles WHERE rolname=current_user""").fetchone()
        if row != (True,):
            raise HTTPException(503, 'DATABASE_ROLE_REJECTED')
        yield conn

def mutate(dsn, identity, operation):
    try:
        with database(dsn) as conn:
            row = conn.execute("""INSERT INTO schema4.request_nonces(device_id,nonce)
              VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING nonce""", identity).fetchone()
            if row is None:
                raise HTTPException(409, 'REPLAY_REJECTED')
            result = operation(conn)
        return result
    except Error as exc:
        code = exc.sqlstate
        if code in ('23505','55000'):
            raise HTTPException(409,'CONFLICT') from None
        if code == 'P0002':
            raise HTTPException(404,'NOT_FOUND') from None
        raise HTTPException(503,'DATABASE_UNAVAILABLE') from None

def create_app(dsn, device, pem):
    key = load_key(pem)
    if not dsn or not device:
        raise ValueError('explicit database and enrolled device required')
    app = FastAPI(title='OMEGA signed API candidate', docs_url=None, redoc_url=None, openapi_url=None)

    async def authenticated(request):
        if request.url.query:
            raise HTTPException(400,'QUERY_NOT_ALLOWED')
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                raise HTTPException(413,'BODY_TOO_LARGE')
            body.extend(chunk)
        raw = bytes(body)
        try:
            identity = verify(key,device,request.method,request.url.path,raw,request.headers)
        except Denied:
            raise HTTPException(401,'SIGNATURE_REJECTED') from None
        return raw,identity

    @app.get('/api/health')
    def health():
        try:
            with database(dsn) as conn:
                conn.execute('SELECT id FROM schema4.core_entities LIMIT 0')
                conn.execute('SELECT nonce FROM schema4.request_nonces LIMIT 0')
        except Error:
            raise HTTPException(503,'DATABASE_UNAVAILABLE') from None
        return {'status':'OK','database':'reachable','production_accepted':False}

    @app.post('/api/v1/entities',status_code=201)
    async def create(request: Request):
        raw,identity = await authenticated(request)
        try:
            item = EntityCreate.model_validate_json(raw)
        except ValidationError:
            raise HTTPException(422,'INVALID_ENTITY') from None
        def op(conn):
            row = conn.execute("""INSERT INTO schema4.core_entities(entity_key,payload)
              VALUES(%s,%s) RETURNING id,version""",(item.entity_key,Jsonb(item.payload))).fetchone()
            return {'id':str(row[0]),'version':row[1]}
        return await run_in_threadpool(mutate,dsn,identity,op)

    @app.post('/api/v1/tombstone/restore/{tombstone_id}')
    async def restore(tombstone_id: UUID, request: Request):
        raw,identity = await authenticated(request)
        if raw:
            raise HTTPException(400,'EMPTY_BODY_REQUIRED')
        def op(conn):
            row = conn.execute('SELECT * FROM schema4.restore_tombstone(%s)',(tombstone_id,)).fetchone()
            return {'restored_id':str(row[0]),'new_version':row[1]}
        return await run_in_threadpool(mutate,dsn,identity,op)

    return app

def from_env():
    return create_app(os.environ['OMEGA_DATABASE_URL'],os.environ['OMEGA_DEVICE_ID'],
                      Path(os.environ['OMEGA_DEVICE_PUBLIC_KEY_FILE']).read_bytes())
