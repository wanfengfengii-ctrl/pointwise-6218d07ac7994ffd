from dataclasses import dataclass

from workbench import Problem


@dataclass(frozen=True)
class SheetCard:
    sheet_id: str
    paper_id: str
    label: str


def seed_sheet_cards(db, entries):
    db.execute('''CREATE TABLE IF NOT EXISTS sheet_cards (
        sheet_id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES paper_types(paper_id), label TEXT NOT NULL
    )''')
    db.executemany('INSERT INTO sheet_cards VALUES (:sheet_id, :paper_id, :label)', entries)


def read_sheet_card(db, sheet_id):
    row = db.execute('SELECT * FROM sheet_cards WHERE sheet_id = ?', (sheet_id,)).fetchone()
    if row is None:
        raise Problem(404, '无此实纸卡', sheet_id=sheet_id)
    return SheetCard(**dict(row))


def list_sheet_cards(db):
    return [SheetCard(**dict(row)) for row in db.execute('SELECT * FROM sheet_cards ORDER BY sheet_id')]
