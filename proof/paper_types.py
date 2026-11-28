from dataclasses import dataclass

from workbench import Problem


@dataclass(frozen=True)
class PaperType:
    paper_id: str
    name: str
    width: int
    height: int

    def contains(self, row, col):
        return (type(row) is int and type(col) is int
                and 0 <= row < self.height and 0 <= col < self.width)


def seed_paper_types(db, entries):
    db.execute('''CREATE TABLE IF NOT EXISTS paper_types (
        paper_id TEXT PRIMARY KEY, name TEXT NOT NULL,
        width INTEGER NOT NULL CHECK(width > 0), height INTEGER NOT NULL CHECK(height > 0)
    )''')
    db.executemany('INSERT INTO paper_types VALUES (:paper_id, :name, :width, :height)', entries)


def read_paper_type(db, paper_id):
    row = db.execute('SELECT * FROM paper_types WHERE paper_id = ?', (paper_id,)).fetchone()
    if row is None:
        raise Problem(404, '无此纸型', paper_id=paper_id)
    return PaperType(**dict(row))


def list_paper_types(db):
    return [PaperType(**dict(row)) for row in db.execute('SELECT * FROM paper_types ORDER BY paper_id')]
