from dataclasses import dataclass
import json

from workbench import Problem, dumps


@dataclass(frozen=True)
class SealedSample:
    seal_id: str
    issue_id: str
    issue: dict
    approval: dict
    orders: list[dict]
    coverage: dict


def init_archive(db):
    db.execute('''CREATE TABLE IF NOT EXISTS seals (
        seal_id TEXT PRIMARY KEY, issue_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL
    )''')


def save_seal(db, issue, approval, orders, coverage):
    issue_id = issue['issue_id']
    seal_id = f'S-{issue_id}'
    payload = {'issue': issue, 'approval': approval, 'orders': orders, 'coverage': coverage}
    db.execute('INSERT INTO seals VALUES (?, ?, ?)', (seal_id, issue_id, dumps(payload)))
    return SealedSample(seal_id, issue_id, **payload)


def _sample(row):
    return SealedSample(row['seal_id'], row['issue_id'], **json.loads(row['payload']))


def find_seal_for_issue(db, issue_id):
    row = db.execute('SELECT * FROM seals WHERE issue_id = ?', (issue_id,)).fetchone()
    return _sample(row) if row is not None else None


def lookup_seal(db, seal_id):
    row = db.execute('SELECT * FROM seals WHERE seal_id = ?', (seal_id,)).fetchone()
    if row is None:
        raise Problem(404, '无此签样', seal_id=seal_id)
    return _sample(row)
