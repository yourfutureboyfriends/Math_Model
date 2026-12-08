"""Consistent backup, verification and restoration of the ML research state.

Usage
-----
    python -m api.ml.backup create  [--dest DIR] [--root RESEARCH_ROOT] [--no-snapshots]
    python -m api.ml.backup verify  BACKUP_DIR
    python -m api.ml.backup restore BACKUP_DIR TARGET_DIR [--dry-run]
    python -m api.ml.backup prune   [--keep N] [--dest DIR] [--dry-run]

What is captured
----------------
* every SQLite database in the research root (ledger, jobs, receipts, evaluation/campaigns, serving, retraining),
  copied with SQLite's online backup API so a running writer cannot leave a torn copy;
* content-addressed snapshots (each re-verified against its file name);
* the ML tables of the application database (`ml_forecasts`, `ml_promotions`, `ml_retrains`) — never accounts,
  sessions, portfolios or any credential;
* `config/ml_promotion_policy.json`;
* a manifest with SHA-256 per file, table row counts, SQLite user versions, the git revision and when it was made.

Provider secrets (`.env`) are never included. Restoration only writes into a new, empty directory; it refuses the
live research root and any non-empty target. `verify` recomputes checksums and runs `PRAGMA integrity_check`.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_DEST = PROJECT / 'data' / 'backups' / 'ml'
APP_TABLES = ('ml_forecasts', 'ml_promotions', 'ml_retrains')
FORMAT = 'ml-backup-v1'


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _tables(path):
    with connect_db(f'file:{path}?mode=ro', uri=True) as c:
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {n: c.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}


def _sqlite_copy(src, dst):
    with connect_db(f'file:{src}?mode=ro', uri=True) as s, sqlite3.connect(dst) as d:
        s.backup(d)
        d.commit()


def _revision():
    try:
        head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=PROJECT, capture_output=True, text=True, timeout=5).stdout.strip()
        dirty = bool(subprocess.run(['git', 'status', '--porcelain', '--', 'api/ml'], cwd=PROJECT, capture_output=True, text=True, timeout=5).stdout.strip())
        return {'commit': head or None, 'ml_sources_uncommitted': dirty}
    except Exception:  # noqa: BLE001
        return {'commit': None, 'ml_sources_uncommitted': None}


def _is_sqlite(path):
    try:
        with open(path, 'rb') as f:
            return f.read(16) == b'SQLite format 3\x00'
    except OSError:
        return False


def create(dest=None, root=None, app_db=None, include_snapshots=True, now=None):
    from api.ml import research_ledger as L
    root = Path(root or L.ROOT)
    if app_db is None:
        from api.core.app_db import app_db_path
        app_db = app_db_path()
    stamp = (now or datetime.now(timezone.utc)).strftime('%Y%m%dT%H%M%SZ')
    out = Path(dest or DEFAULT_DEST) / stamp
    if out.exists():
        raise FileExistsError(f'{out} already exists')
    (out / 'research').mkdir(parents=True)
    files = {}
    for db in sorted(root.glob('*.sqlite')):
        if not _is_sqlite(db):
            continue
        target = out / 'research' / db.name
        _sqlite_copy(db, target)
        files['research/' + db.name] = {'sha256': _sha(target), 'tables': _tables(target), 'kind': 'sqlite'}
    if include_snapshots and (root / 'snapshots').exists():
        (out / 'research' / 'snapshots').mkdir()
        bad = []
        for snap in sorted((root / 'snapshots').glob('*.json')):
            digest = _sha(snap)
            if digest != snap.stem:
                bad.append(snap.name)
                continue  # never copy an artifact that fails its own content address
            shutil.copy2(snap, out / 'research' / 'snapshots' / snap.name)
            files['research/snapshots/' + snap.name] = {'sha256': digest, 'kind': 'snapshot'}
        if bad:
            files['_corrupt_snapshots_skipped'] = {'names': bad, 'kind': 'note'}
    if (root / 'native_results').exists():
        # published native-model results (content addressed: the file name starts with the payload's SHA-256)
        (out / 'research' / 'native_results').mkdir()
        for pay in sorted((root / 'native_results').glob('*.json')):
            digest = _sha(pay)
            if not pay.stem.split('-')[-1] or not digest.startswith(pay.stem.split('-')[-1]):
                continue
            shutil.copy2(pay, out / 'research' / 'native_results' / pay.name)
            files['research/native_results/' + pay.name] = {'sha256': digest, 'kind': 'native_result'}
    if app_db and Path(app_db).exists():
        target = out / 'app_ml_tables.sqlite'
        with connect_db(f'file:{app_db}?mode=ro', uri=True) as s, sqlite3.connect(target) as d:
            for table in APP_TABLES:
                row = s.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
                if not row:
                    continue
                d.execute(row[0])
                cols = [r[1] for r in s.execute(f'PRAGMA table_info("{table}")')]
                rows = s.execute(f'SELECT {",".join(cols)} FROM "{table}"').fetchall()
                d.executemany(f'INSERT INTO "{table}" VALUES ({",".join("?" * len(cols))})', rows)
        files['app_ml_tables.sqlite'] = {'sha256': _sha(target), 'tables': _tables(target), 'kind': 'sqlite',
                                         'note': 'ML tables only; no accounts, sessions, portfolios or credentials'}
    policy = PROJECT / 'config' / 'ml_promotion_policy.json'
    if policy.exists():
        (out / 'config').mkdir()
        shutil.copy2(policy, out / 'config' / policy.name)
        files['config/' + policy.name] = {'sha256': _sha(out / 'config' / policy.name), 'kind': 'config'}
    manifest = {'format': FORMAT, 'created_at': stamp, 'source_root': str(root), 'revision': _revision(),
                'python': sys.version.split()[0], 'files': files,
                'excluded': ['.env and provider credentials', 'accounts, sessions and portfolios', 'job_logs (operational text, regenerated)']}
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True))
    (out / 'manifest.sha256').write_text(_sha(out / 'manifest.json'))
    return {'path': str(out), 'files': len(files), 'manifest': manifest}


def verify(backup_dir):
    b = Path(backup_dir)
    problems = []
    try:
        manifest = json.loads((b / 'manifest.json').read_text())
    except (OSError, ValueError) as exc:
        return {'ok': False, 'problems': [f'manifest unreadable: {exc}']}
    if (b / 'manifest.sha256').read_text().strip() != _sha(b / 'manifest.json'):
        problems.append('manifest checksum mismatch')
    for rel, meta in manifest['files'].items():
        if meta.get('kind') == 'note':
            continue
        p = b / rel
        if not p.exists():
            problems.append(f'missing {rel}'); continue
        if _sha(p) != meta['sha256']:
            problems.append(f'checksum mismatch {rel}'); continue
        if meta['kind'] == 'sqlite':
            with connect_db(f'file:{p}?mode=ro', uri=True) as c:
                if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    problems.append(f'integrity_check failed {rel}')
            if _tables(p) != meta['tables']:
                problems.append(f'row counts differ {rel}')
    return {'ok': not problems, 'problems': problems, 'files': len(manifest['files']), 'format': manifest.get('format'),
            'created_at': manifest.get('created_at'), 'revision': manifest.get('revision')}


def restore(backup_dir, target, dry_run=False):
    """Restore into a NEW directory: `<target>/research` (research root) and `<target>/app_ml_tables.sqlite`."""
    from api.ml import research_ledger as L
    b, t = Path(backup_dir), Path(target).resolve()
    if t == Path(L.ROOT).resolve() or Path(L.ROOT).resolve() in t.parents or t in Path(L.ROOT).resolve().parents:
        raise PermissionError('Refusing to restore over or around the live research root')
    if t.exists() and any(t.iterdir()):
        raise FileExistsError('Target directory is not empty; restoration never overwrites existing state')
    check = verify(b)
    if not check['ok']:
        raise ValueError('Backup failed verification: ' + '; '.join(check['problems'][:5]))
    manifest = json.loads((b / 'manifest.json').read_text())
    actions = [f'copy {rel}' for rel, m in manifest['files'].items() if m.get('kind') != 'note']
    if dry_run:
        return {'dry_run': True, 'target': str(t), 'actions': actions, 'verified': check}
    for rel, meta in manifest['files'].items():
        if meta.get('kind') == 'note':
            continue
        dst = t / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(b / rel, dst)
        if _sha(dst) != meta['sha256']:
            raise ValueError(f'Copy verification failed for {rel}')
    return {'dry_run': False, 'target': str(t), 'research_root': str(t / 'research'),
            'app_ml_tables': str(t / 'app_ml_tables.sqlite') if (t / 'app_ml_tables.sqlite').exists() else None,
            'restored_files': len(actions), 'verified': check}


def post_restore_check(research_root):
    """Open the restored research root with the application's own modules and report what it reads."""
    from api.ml import artifacts, campaigns, factor_serving, jobs, research_ledger as L
    old = L.ROOT
    L.ROOT = Path(research_root)
    try:
        factor_serving._cache.update(at=0.0, pointers={})
        integrity = artifacts.verify()
        return {'ledger_counts': L.summary()['counts'], 'integrity_ok': integrity['ok'], 'integrity': integrity,
                'campaigns': [{k: c[k] for k in ('campaign_id', 'state', 'remaining', 'frozen_digest')} for c in campaigns.list_campaigns()],
                'serving_pointers': {k: v['candidate_id'] for k, v in factor_serving.pointers(fresh=True).items()},
                'serving_history': len(factor_serving.history(1000)), 'jobs': [(j['id'], j['kind'], j['state'], j['owner']) for j in jobs.list_jobs(100)]}
    finally:
        L.ROOT = old
        factor_serving._cache.update(at=0.0, pointers={})


def prune(dest=None, keep=7, dry_run=True):
    """Keep the newest `keep` verified backups. Backups are copies; deleting one never touches live evidence."""
    root = Path(dest or DEFAULT_DEST)
    found = sorted([p for p in root.glob('*') if (p / 'manifest.json').exists()], key=lambda p: p.name, reverse=True)
    drop = found[max(1, int(keep)):]
    if not dry_run:
        for p in drop:
            shutil.rmtree(p)
    return {'kept': [p.name for p in found[:max(1, int(keep))]], 'removed' if not dry_run else 'would_remove': [p.name for p in drop]}


def job_backup(config, progress, job):
    progress('backing up', .2, 'Snapshotting research databases and artifacts')
    out = create()
    progress('verifying', .7, 'Verifying the new backup')
    check = verify(out['path'])
    if not check['ok']:
        raise ValueError('New backup failed verification: ' + '; '.join(check['problems'][:3]))
    from api.ml.operations import ops_config
    pruned = prune(keep=int(config.get('keep', ops_config().get('backup_keep', 7))), dry_run=False)
    from api.ml import research_ledger as L
    L.append('backup', out['path'], {'path': out['path'], 'files': out['files'], 'verified': True, 'pruned': pruned.get('removed', [])})
    return {'path': out['path'], 'files': out['files'], 'verified': True, 'pruned': pruned.get('removed', [])}


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m api.ml.backup')
    sub = p.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('create'); c.add_argument('--dest'); c.add_argument('--root'); c.add_argument('--no-snapshots', action='store_true')
    v = sub.add_parser('verify'); v.add_argument('backup')
    r = sub.add_parser('restore'); r.add_argument('backup'); r.add_argument('target'); r.add_argument('--dry-run', action='store_true')
    k = sub.add_parser('prune'); k.add_argument('--dest'); k.add_argument('--keep', type=int, default=7); k.add_argument('--dry-run', action='store_true')
    a = p.parse_args(argv)
    if a.cmd == 'create':
        out = create(a.dest, a.root, include_snapshots=not a.no_snapshots); out.pop('manifest')
    elif a.cmd == 'verify':
        out = verify(a.backup)
    elif a.cmd == 'restore':
        out = restore(a.backup, a.target, a.dry_run)
        if not a.dry_run:
            out['post_restore'] = post_restore_check(out['research_root'])
    else:
        out = prune(a.dest, a.keep, a.dry_run)
    print(json.dumps(out, indent=2, default=str))
    return 0 if out.get('ok', True) else 1


if __name__ == '__main__':
    sys.exit(main())
