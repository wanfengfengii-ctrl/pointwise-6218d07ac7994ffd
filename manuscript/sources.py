from dataclasses import dataclass

from workbench import Problem


@dataclass(frozen=True)
class SourceEntry:
    source_id: str
    title: str
    reference: str


def seed_sources(db, entries):
    db.execute('''CREATE TABLE IF NOT EXISTS sources (
        source_id TEXT PRIMARY KEY, title TEXT NOT NULL, reference TEXT NOT NULL
    )''')
    db.executemany('INSERT INTO sources VALUES (:source_id, :title, :reference)', entries)


def read_source(db, source_id):
    row = db.execute('SELECT * FROM sources WHERE source_id = ?', (source_id,)).fetchone()
    if row is None:
        raise Problem(422, '来源尚未登记', source_id=source_id)
    return SourceEntry(**dict(row))


def list_sources(db):
    return [SourceEntry(**dict(row)) for row in db.execute('SELECT * FROM sources ORDER BY source_id')]
