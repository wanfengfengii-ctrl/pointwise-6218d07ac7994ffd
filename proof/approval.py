from dataclasses import asdict, dataclass
import json

from manuscript.revisions import read_current_revision, read_revision
from manuscript.sources import read_source
from proof.overprint import compose_overprint
from proof.paper_types import read_paper_type
from proof.placement import place_plates
from workbench import Problem, dumps, record_number, transaction


@dataclass(frozen=True)
class ProofPreview:
    preview_id: str
    revision_id: str
    paper: dict
    plates: list[dict]
    reading: list[dict]
    sources: list[dict]
    cells: list[dict]


@dataclass(frozen=True)
class ApprovedProof:
    approval_id: str
    preview: dict


def init_proofs(db):
    db.execute('''CREATE TABLE IF NOT EXISTS previews (
        id INTEGER PRIMARY KEY, payload TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS approvals (
        id INTEGER PRIMARY KEY, preview INTEGER NOT NULL UNIQUE REFERENCES previews(id)
    )''')


def create_preview(db, revision_id, paper_id):
    with transaction(db, write=True):
        revision = read_revision(db, revision_id)
        paper = read_paper_type(db, paper_id)
        placed = place_plates(revision, paper)
        cells = compose_overprint(paper, revision.plates, placed)
        source_ids = dict.fromkeys(line['source_id'] for line in revision.lines)
        payload = {
            'revision_id': revision.revision_id,
            'paper': asdict(paper),
            'plates': [{key: plate[key] for key in ('plate_id', 'colour', 'swatch')} for plate in revision.plates],
            'reading': revision.lines,
            'sources': [asdict(read_source(db, key)) for key in source_ids],
            'cells': [asdict(cell) for cell in cells],
        }
        key = db.execute('INSERT INTO previews(payload) VALUES (?)', (dumps(payload),)).lastrowid
        return ProofPreview(f'P-{key}', **payload)


def read_preview(db, preview_id):
    key = record_number(preview_id, 'P')
    row = db.execute('SELECT payload FROM previews WHERE id = ?', (key,)).fetchone()
    if row is None:
        raise Problem(404, '无此所见校样', preview_id=preview_id)
    return ProofPreview(preview_id, **json.loads(row['payload']))


def approve_preview(db, preview_id):
    with transaction(db, write=True):
        preview = read_preview(db, preview_id)
        current = read_current_revision(db)
        if current is None or current.revision_id != preview.revision_id:
            raise Problem(409, '当前稿已变，请重新查看校样', preview_id=preview_id,
                          viewed_revision=preview.revision_id,
                          current_revision=current.revision_id if current else None)
        preview_key = record_number(preview_id, 'P')
        db.execute('INSERT INTO approvals(preview) VALUES (?) ON CONFLICT(preview) DO NOTHING', (preview_key,))
        approved = db.execute('SELECT id FROM approvals WHERE preview = ?', (preview_key,)).fetchone()
        return ApprovedProof(f"A-{approved['id']}", asdict(preview))


def read_approval(db, approval_id):
    key = record_number(approval_id, 'A')
    row = db.execute('SELECT preview FROM approvals WHERE id = ?', (key,)).fetchone()
    if row is None:
        raise Problem(404, '无此校样批准件', approval_id=approval_id)
    return ApprovedProof(approval_id, asdict(read_preview(db, f"P-{row['preview']}")))
