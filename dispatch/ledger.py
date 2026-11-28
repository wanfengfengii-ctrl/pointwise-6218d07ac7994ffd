from dataclasses import asdict, dataclass
import json

from dispatch.orders import PressOrder, build_orders
from proof.approval import read_approval
from workbench import Problem, dumps, record_number


@dataclass(frozen=True)
class SheetIssue:
    issue_id: str
    approval_id: str
    sheet_id: str
    desk: str


def init_issue_ledger(db):
    db.execute('''CREATE TABLE IF NOT EXISTS issues (
        id INTEGER PRIMARY KEY, sheet_id TEXT NOT NULL UNIQUE REFERENCES sheet_cards(sheet_id),
        approval_id TEXT NOT NULL, desk TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS orders (
        order_id TEXT PRIMARY KEY, issue INTEGER NOT NULL REFERENCES issues(id),
        ordinal INTEGER NOT NULL CHECK(ordinal > 0), payload TEXT NOT NULL, UNIQUE(issue, ordinal)
    )''')


def record_issue(db, approval, sheet_id, desk):
    cursor = db.execute('''INSERT INTO issues(sheet_id, approval_id, desk) VALUES (?, ?, ?)
        ON CONFLICT(sheet_id) DO NOTHING''', (sheet_id, approval.approval_id, desk))
    if cursor.rowcount == 0:
        old = db.execute('SELECT id, desk FROM issues WHERE sheet_id = ?', (sheet_id,)).fetchone()
        raise Problem(409, '实纸已有领纸', sheet_id=sheet_id, issue_id=f"I-{old['id']}", desk=old['desk'])
    key = cursor.lastrowid
    issue = SheetIssue(f'I-{key}', approval.approval_id, sheet_id, desk)
    orders = build_orders(issue.issue_id, approval, sheet_id, desk)
    db.executemany('INSERT INTO orders VALUES (?, ?, ?, ?)',
                   [(order.order_id, key, order.ordinal, dumps(asdict(order))) for order in orders])
    return issue, orders


def read_issue(db, issue_id):
    key = record_number(issue_id, 'I')
    row = db.execute('SELECT approval_id, sheet_id, desk FROM issues WHERE id = ?', (key,)).fetchone()
    if row is None:
        raise Problem(404, '无此领纸', issue_id=issue_id)
    return SheetIssue(issue_id, **dict(row))


def read_issue_orders(db, issue_id):
    key = record_number(issue_id, 'I')
    rows = db.execute('SELECT payload FROM orders WHERE issue = ? ORDER BY ordinal', (key,)).fetchall()
    if not rows:
        read_issue(db, issue_id)
    return [PressOrder(**json.loads(row['payload'])) for row in rows]


def read_order(db, order_id):
    row = db.execute('SELECT payload FROM orders WHERE order_id = ?', (order_id,)).fetchone()
    if row is None:
        raise Problem(404, '无此原单', order_id=order_id)
    return PressOrder(**json.loads(row['payload']))


def issue_approval(db, issue):
    return read_approval(db, issue.approval_id)
