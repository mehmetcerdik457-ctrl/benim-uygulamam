import sqlite3
from datetime import datetime, timezone

import pytest

from backend.metadata import MetadataStore

SOURCE = 'a' * 64
OWNER = 'b' * 64
OTHER = 'c' * 64
DATE = '2026-11-30T05:00:00Z'


@pytest.fixture
def store():
    with sqlite3.connect(':memory:') as db:
        store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
        store.record_source(SOURCE, 'github', OWNER, 'confidential', DATE, 1)
        store.record_finding(SOURCE, 'github', 'high', 'open')
        yield store


def test_authorized_read_returns_only_metadata(store):
    assert callable(getattr(store, 'read_source', None)), 'Owner-scoped metadata retrieval is missing'
    result = store.read_source(SOURCE, owner_id=OWNER, clearance='confidential', as_of=DATE)
    assert result == dict(source_id=SOURCE, source_type='github', owner_id=OWNER,
                          access_level='confidential', verified_at=DATE, retention_days=1,
                          findings=[dict(provider='github', risk='high', state='open')])


@pytest.mark.parametrize('owner,clearance,as_of', [
    (OTHER, 'restricted', DATE),
    (OWNER, 'internal', DATE),
    (OWNER, 'restricted', '2026-12-01T05:00:00Z'),
    (OWNER, 'restricted', '2026-11-30T04:59:59Z'),
])
def test_wrong_owner_clearance_expiry_or_future_record_is_hidden(store, owner, clearance, as_of):
    assert callable(getattr(store, 'read_source', None)), 'Owner-scoped metadata retrieval is missing'
    assert store.read_source(SOURCE, owner_id=owner, clearance=clearance, as_of=as_of) is None
    assert store.db.execute('SELECT count(*) FROM provenance').fetchone() == (1,)
    assert store.db.execute('SELECT count(*) FROM findings').fetchone() == (1,)


def test_invalid_context_rejected(store):
    assert callable(getattr(store, 'read_source', None)), 'Owner-scoped metadata retrieval is missing'
    with pytest.raises(ValueError):
        store.read_source(SOURCE, owner_id=OWNER, clearance='unknown', as_of=DATE)
    with pytest.raises(ValueError):
        store.read_source(SOURCE, owner_id=OWNER, clearance='restricted', as_of='invalid')


@pytest.mark.parametrize('retention_days', [2, 90])
def test_same_verification_cannot_extend_retention(retention_days):
    with sqlite3.connect(':memory:') as db:
        store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
        source, owner = 'a' * 64, 'b' * 64
        verified = '2026-11-30T05:00:00Z'
        store.record_source(source, 'github', owner, 'internal', verified, 1)
        with pytest.raises(ValueError, match='conflicting or stale provenance'):
            store.record_source(source, 'github', owner, 'internal', verified, retention_days)
        assert store.read_source(source, owner_id=owner, clearance='internal',
                                 as_of='2026-12-01T05:00:00Z') is None


def test_same_verification_can_be_replayed_without_extending_retention():
    with sqlite3.connect(':memory:') as db:
        store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
        source, owner = 'a' * 64, 'b' * 64
        verified = '2026-11-30T05:00:00Z'
        store.record_source(source, 'github', owner, 'internal', verified, 2)
        store.record_source(source, 'github', owner, 'internal', verified, 2)
        store.record_source(source, 'github', owner, 'internal', verified, 1)
        assert store.read_source(source, owner_id=owner, clearance='internal',
                                 as_of='2026-12-01T05:00:00Z') is None
