"""Freshness and immutable checksum contracts on the real SQLite store."""
import sqlite3
from datetime import datetime, timedelta, timezone
import pytest
from backend.metadata import MetadataStore

SOURCE='a'*64
OWNER='b'*64
DIGEST='d'*64

def utc(delta=timedelta()):
    return (datetime.now(timezone.utc)+delta).strftime('%Y-%m-%dT%H:%M:%SZ')

@pytest.mark.parametrize('delta',[timedelta(days=-2),timedelta(hours=1)])
def test_untrusted_verification_age_denied(delta):
    db=sqlite3.connect(':memory:')
    store=MetadataStore(db)
    with pytest.raises(ValueError):
        store.record_source(SOURCE,'github',OWNER,'internal',utc(delta),30)
    assert db.execute('SELECT count(*) FROM provenance').fetchone()==(0,)

def test_valid_refresh_retains_persistent_identity():
    db=sqlite3.connect(':memory:')
    store=MetadataStore(db)
    store.record_source(SOURCE,'github',OWNER,'internal',utc(timedelta(minutes=-10)),30)
    store.record_source(SOURCE,'github',OWNER,'internal',utc(),20)
    assert db.execute('SELECT owner_id,retention_days FROM provenance').fetchone()==(OWNER,20)

@pytest.mark.parametrize('isolation_level',['DEFERRED',None])
def test_checksum_cannot_be_changed_or_removed(isolation_level):
    db=sqlite3.connect(':memory:',isolation_level=isolation_level)
    store=MetadataStore(db)
    original=utc(timedelta(minutes=-10))
    store.record_source(SOURCE,'github',OWNER,'internal',original,30,checksum=DIGEST)
    for bad in ('e'*64,None,'invalid'):
        with pytest.raises(ValueError):
            store.record_source(SOURCE,'github',OWNER,'internal',utc(),20,checksum=bad)
        assert db.execute('SELECT verified_at,retention_days FROM provenance').fetchone()==(original,30)
        assert db.execute('SELECT checksum FROM provenance_checksums').fetchone()==(DIGEST,)
    store.record_source(SOURCE,'github',OWNER,'internal',utc(),20,checksum=DIGEST)
    assert db.execute('SELECT retention_days FROM provenance').fetchone()==(20,)

def test_checksum_persists_after_reopen(tmp_path):
    path=tmp_path/'metadata.sqlite'
    with sqlite3.connect(path) as db:
        MetadataStore(db).record_source(SOURCE,'github',OWNER,'internal',utc(),30,checksum=DIGEST)
    db.close()
    with sqlite3.connect(path) as db:
        store=MetadataStore(db)
        with pytest.raises(ValueError):
            store.record_source(SOURCE,'github',OWNER,'internal',utc(),20,checksum='e'*64)
        assert db.execute('SELECT checksum FROM provenance_checksums').fetchone()==(DIGEST,)
    db.close()

def test_age_boundary_and_naive_clock():
    now=datetime(2026,12,1,8,tzinfo=timezone.utc)
    db=sqlite3.connect(':memory:')
    store=MetadataStore(db,max_age_seconds=60,clock=lambda:now)
    store.record_source(SOURCE,'github',OWNER,'internal','2026-12-01T07:59:00Z',1)
    with pytest.raises(ValueError):
        store.record_source('f'*64,'github',OWNER,'internal','2026-12-01T07:58:59Z',1)
    store=MetadataStore(db,clock=lambda:now.replace(tzinfo=None))
    with pytest.raises(ValueError):
        store.record_source('f'*64,'github',OWNER,'internal','2026-12-01T08:00:00Z',1)
