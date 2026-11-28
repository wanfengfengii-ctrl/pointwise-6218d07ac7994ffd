from dataclasses import asdict, dataclass
import json

from manuscript.plates import validate_plates
from manuscript.reading import validate_reading
from workbench import Problem, dumps, record_number, transaction


@dataclass(frozen=True)
class ManuscriptRevision:
    revision_id: str
    lines: list[dict]
    plates: list[dict]


def init_revisions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS revisions (
        id INTEGER PRIMARY KEY, lines TEXT NOT NULL, plates TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS current_revision (
        slot INTEGER PRIMARY KEY CHECK (slot = 1), revision INTEGER NOT NULL REFERENCES revisions(id)
    )''')


def create_revision(db, raw_lines, raw_plates):
    with transaction(db, write=True):
        reading = validate_reading(db, raw_lines)
        plates = validate_plates(raw_plates, reading)
        lines_data = [asdict(line) for line in reading]
        plates_data = [asdict(plate) for plate in plates]
        row_id = db.execute('INSERT INTO revisions(lines, plates) VALUES (?, ?)',
                            (dumps(lines_data), dumps(plates_data))).lastrowid
        db.execute('''INSERT INTO current_revision VALUES (1, ?)
            ON CONFLICT(slot) DO UPDATE SET revision = excluded.revision''', (row_id,))
        return ManuscriptRevision(f'R-{row_id}', lines_data, plates_data)


def _revision(row):
    return ManuscriptRevision(f"R-{row['id']}", json.loads(row['lines']), json.loads(row['plates']))


def read_revision(db, revision_id):
    key = record_number(revision_id, 'R')
    row = db.execute('SELECT * FROM revisions WHERE id = ?', (key,)).fetchone()
    if row is None:
        raise Problem(404, '无此稿修订', revision_id=revision_id)
    return _revision(row)


def read_current_revision(db):
    row = db.execute('''SELECT revisions.* FROM current_revision
        JOIN revisions ON revisions.id = current_revision.revision WHERE slot = 1''').fetchone()
    return _revision(row) if row is not None else None
