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
