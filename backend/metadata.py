"""OMEGA-017/020: local, metadata-only provenance and findings store."""
import re
from datetime import datetime, timezone


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('invalid opaque identifier')
    return value


def _choice(value, allowed):
    if value not in allowed:
        raise ValueError('invalid metadata category')
    return value


class MetadataStore:
    def __init__(self, db, *, max_age_seconds=86400, clock=None):
        if type(max_age_seconds) is not int or max_age_seconds <= 0:
            raise ValueError('invalid verification freshness limit')
        if clock is not None and not callable(clock):
            raise ValueError('invalid trusted clock')
        self._max_age_seconds = max_age_seconds
        self._clock = clock or (lambda: datetime.now(timezone.utc))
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
            CREATE TABLE IF NOT EXISTS provenance_checksums (
                source_id TEXT PRIMARY KEY REFERENCES provenance(source_id),
                checksum TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS provenance_git_versions (
                source_id TEXT PRIMARY KEY REFERENCES provenance(source_id) ON DELETE CASCADE,
                repo_id TEXT NOT NULL,
                commit_sha TEXT NOT NULL,
                path_sha256 TEXT NOT NULL,
                metadata_sha256 TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS findings (
                source_id TEXT NOT NULL REFERENCES provenance(source_id),
                provider TEXT NOT NULL, risk TEXT NOT NULL, state TEXT NOT NULL,
                PRIMARY KEY(source_id, provider, risk)
            );
        ''')

    def record_source(self, source_id, source_type, owner_id, access_level, verified_at, retention_days, *, checksum=None):
        _digest(source_id)
        _digest(owner_id)
        _choice(source_type, ('github', 'drive', 'local', 'cloud', 'archive'))
        _choice(access_level, ('public', 'internal', 'confidential', 'restricted'))
        if not isinstance(verified_at, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', verified_at):
            raise ValueError('invalid verification time')
        try:
            verified = datetime.strptime(verified_at, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
        except ValueError:
            raise ValueError('invalid verification time') from None
        now = self._clock()
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError('invalid trusted clock')
        age = (now - verified).total_seconds()
        if not 0 <= age <= self._max_age_seconds:
            raise ValueError('conflicting or stale provenance')
        if checksum is not None:
            _digest(checksum)
        if type(retention_days) is not int or not 1 <= retention_days <= 36500:
            raise ValueError('invalid retention period')
        # SAVEPOINT preserves atomicity even on autocommit connections.
        self.db.execute('SAVEPOINT omega_provenance_write')
        try:
            result = self.db.execute('INSERT INTO provenance VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(source_id) DO UPDATE SET verified_at=excluded.verified_at, retention_days=excluded.retention_days WHERE provenance.owner_id=excluded.owner_id AND provenance.source_type=excluded.source_type AND provenance.access_level=excluded.access_level AND (excluded.verified_at>provenance.verified_at OR (excluded.verified_at=provenance.verified_at AND excluded.retention_days<=provenance.retention_days))', (source_id, source_type, owner_id, access_level, verified_at, retention_days))
            if result.rowcount != 1:
                raise ValueError('conflicting or stale provenance')
            pinned = self.db.execute('SELECT checksum FROM provenance_checksums WHERE source_id=?', (source_id,)).fetchone()
            if pinned is not None and checksum != pinned[0]:
                raise ValueError('conflicting or stale provenance')
            if checksum is not None and pinned is None:
                self.db.execute('INSERT INTO provenance_checksums VALUES (?, ?)', (source_id, checksum))
        except BaseException:
            self.db.execute('ROLLBACK TO omega_provenance_write')
            self.db.execute('RELEASE omega_provenance_write')
            raise
        else:
            self.db.execute('RELEASE omega_provenance_write')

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
                   p.verified_at, p.retention_days, c.checksum,
                   f.provider, f.risk, f.state,
                   g.repo_id, g.commit_sha, g.path_sha256, g.metadata_sha256
            FROM provenance p
            LEFT JOIN provenance_checksums c ON c.source_id=p.source_id
            LEFT JOIN findings f ON f.source_id=p.source_id
            LEFT JOIN provenance_git_versions g ON g.source_id=p.source_id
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
        result = dict(zip(('source_id', 'source_type', 'owner_id', 'access_level',
                         'verified_at', 'retention_days'), row[:6]),
                    findings=[dict(zip(('provider', 'risk', 'state'), r[7:10]))
                              for r in rows if r[7] is not None])
        if row[6] is not None:
            result['checksum_sha256'] = row[6]
        if row[10] is not None:
            result['git_version'] = dict(zip(
                ('repo_id', 'commit', 'path_sha256', 'metadata_sha256'), row[10:14]
            ))
        return result
