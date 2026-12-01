"""OMEGA-017/020: local, metadata-only provenance and findings store."""
import re
from datetime import datetime


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('invalid opaque identifier')
    return value


def _choice(value, allowed):
    if value not in allowed:
        raise ValueError('invalid metadata category')
    return value


class MetadataStore:
    def __init__(self, db):
        if db.in_transaction:
            raise ValueError('database must not have an active transaction')
        self.db = db
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript('''
            CREATE TABLE IF NOT EXISTS provenance (
                source_id TEXT PRIMARY KEY, source_type TEXT NOT NULL,
                owner_id TEXT NOT NULL, access_level TEXT NOT NULL,
                verified_at TEXT NOT NULL, retention_days INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS findings (
                source_id TEXT NOT NULL REFERENCES provenance(source_id),
                provider TEXT NOT NULL, risk TEXT NOT NULL, state TEXT NOT NULL,
                PRIMARY KEY(source_id, provider, risk)
            );
        ''')

    def record_source(self, source_id, source_type, owner_id, access_level, verified_at, retention_days):
        _digest(source_id)
        _digest(owner_id)
        _choice(source_type, ('github', 'drive', 'local', 'cloud', 'archive'))
        _choice(access_level, ('public', 'internal', 'confidential', 'restricted'))
        if not isinstance(verified_at, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', verified_at):
            raise ValueError('invalid verification time')
        try:
            datetime.strptime(verified_at, '%Y-%m-%dT%H:%M:%SZ')
        except ValueError:
            raise ValueError('invalid verification time') from None
        if type(retention_days) is not int or not 1 <= retention_days <= 36500:
            raise ValueError('invalid retention period')
        with self.db:
            result = self.db.execute('INSERT INTO provenance VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(source_id) DO UPDATE SET verified_at=excluded.verified_at, retention_days=excluded.retention_days WHERE provenance.owner_id=excluded.owner_id AND provenance.source_type=excluded.source_type AND provenance.access_level=excluded.access_level AND (excluded.verified_at>provenance.verified_at OR (excluded.verified_at=provenance.verified_at AND excluded.retention_days<=provenance.retention_days))', (source_id, source_type, owner_id, access_level, verified_at, retention_days))
            if result.rowcount != 1:
                raise ValueError('conflicting or stale provenance')

    def record_finding(self, source_id, provider, risk, state):
        _digest(source_id)
        _choice(provider, ('openai', 'github', 'google', 'anthropic', 'xai', 'groq', 'generic'))
        _choice(risk, ('low', 'medium', 'high', 'critical'))
        _choice(state, ('open', 'investigating', 'revoked', 'rotated', 'resolved'))
        with self.db:
            self.db.execute('INSERT INTO findings VALUES (?, ?, ?, ?) ON CONFLICT(source_id, provider, risk) DO UPDATE SET state=excluded.state', (source_id, provider, risk, state))

    def read_source(self, source_id, *, owner_id, clearance, as_of):
        """Read metadata within a trusted caller's authenticated scope.

        Caller must derive owner_id and clearance from authorization and as_of
        from a trusted UTC clock. This does not authenticate a caller or delete
        expired records.
        """
        _digest(source_id)
        _digest(owner_id)
        levels = ('public', 'internal', 'confidential', 'restricted')
        _choice(clearance, levels)
        if not isinstance(as_of, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', as_of):
            raise ValueError('invalid read time')
        try:
            now = datetime.strptime(as_of, '%Y-%m-%dT%H:%M:%SZ')
        except ValueError:
            raise ValueError('invalid read time') from None
        rows = self.db.execute('''
            SELECT p.source_id, p.source_type, p.owner_id, p.access_level,
                   p.verified_at, p.retention_days, f.provider, f.risk, f.state
            FROM provenance p LEFT JOIN findings f ON f.source_id=p.source_id
            WHERE p.source_id=? AND p.owner_id=?
            ORDER BY f.provider, f.risk
        ''', (source_id, owner_id)).fetchall()
        if not rows:
            return None
        row = rows[0]
        if row[3] not in levels or levels.index(row[3]) > levels.index(clearance):
            return None
        verified = datetime.strptime(row[4], '%Y-%m-%dT%H:%M:%SZ')
        age = now - verified
        if age.total_seconds() < 0 or age.days >= row[5]:
            return None
        return dict(zip(('source_id', 'source_type', 'owner_id', 'access_level',
                         'verified_at', 'retention_days'), row[:6]),
                    findings=[dict(zip(('provider', 'risk', 'state'), r[6:]))
                              for r in rows if r[6] is not None])
