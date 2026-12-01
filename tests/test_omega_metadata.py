import sqlite3
from datetime import datetime, timezone
import pytest
from backend.metadata import MetadataStore

SOURCE = 'a' * 64
OWNER = 'b' * 64
DATE = '2026-11-30T05:00:00Z'


def test_provenance_and_findings_are_queryable_without_raw_values():
    db = sqlite3.connect(':memory:')
    store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
    store.record_source(SOURCE, 'github', OWNER, 'internal', DATE, 30)
    store.record_finding(SOURCE, 'openai', 'high', 'open')
    assert db.execute('SELECT source_id, source_type, owner_id, access_level, verified_at, retention_days FROM provenance').fetchone() == (SOURCE, 'github', OWNER, 'internal', DATE, 30)
    assert db.execute('SELECT source_id, provider, risk, state FROM findings').fetchone() == (SOURCE, 'openai', 'high', 'open')


def test_rejects_raw_secret_and_invalid_metadata():
    db = sqlite3.connect(':memory:')
    store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
    with pytest.raises(ValueError):
        store.record_source('raw credential', 'github', OWNER, 'internal', DATE, 30)
    with pytest.raises(ValueError):
        store.record_source(SOURCE, 'github', OWNER, 'internal', 'not a date', 30)
    with pytest.raises(ValueError):
        store.record_source(SOURCE, 'github', OWNER, 'internal', DATE, -1)
    with pytest.raises(ValueError):
        store.record_finding(SOURCE, 'arbitrary raw value', 'high', 'open')
    assert db.execute('SELECT count(*) FROM provenance').fetchone()[0] == 0
    assert db.execute('SELECT count(*) FROM findings').fetchone()[0] == 0


def test_finding_requires_existing_source_and_updates_status():
    db = sqlite3.connect(':memory:')
    store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
    with pytest.raises(sqlite3.IntegrityError):
        store.record_finding(SOURCE, 'github', 'high', 'open')
    store.record_source(SOURCE, 'github', OWNER, 'restricted', DATE, 7)
    store.record_finding(SOURCE, 'github', 'high', 'open')
    store.record_finding(SOURCE, 'github', 'high', 'rotated')
    assert db.execute('SELECT state FROM findings').fetchall() == [('rotated',)]


@pytest.mark.parametrize('owner,kind,level,date', [
    ('c' * 64, 'github', 'internal', DATE),
    (OWNER, 'drive', 'internal', DATE),
    (OWNER, 'github', 'public', DATE),
    (OWNER, 'github', 'internal', '2026-11-29T05:00:00Z'),
])
def test_conflicting_or_stale_provenance_fails_closed(owner, kind, level, date):
    db = sqlite3.connect(':memory:')
    store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
    store.record_source(SOURCE, 'github', OWNER, 'internal', DATE, 30)
    with pytest.raises(ValueError, match='conflicting or stale provenance'):
        store.record_source(SOURCE, kind, owner, level, date, 90)
    assert db.execute('SELECT owner_id, source_type, access_level, verified_at, retention_days FROM provenance').fetchone() == (OWNER, 'github', 'internal', DATE, 30)


def test_consistent_newer_verification_updates_timestamp():
    db = sqlite3.connect(':memory:')
    store = MetadataStore(db, clock=lambda: datetime(2026, 11, 30, 6, tzinfo=timezone.utc))
    store.record_source(SOURCE, 'github', OWNER, 'internal', DATE, 30)
    newer = '2026-11-30T06:00:00Z'
    store.record_source(SOURCE, 'github', OWNER, 'internal', newer, 20)
    assert db.execute('SELECT verified_at, retention_days FROM provenance').fetchone() == (newer, 20)
