from dataclasses import asdict, dataclass
import json

from acceptance.coverage import compute_coverage
from dispatch.ledger import read_issue_orders, read_order
from press.loading import load_identity
from press.receipts import decode_receipt, encode_receipt
from workbench import Problem, dumps, transaction


@dataclass(frozen=True)
class IntakeRecord:
    intake_id: str
    receipt: dict


def init_intake(db):
    db.execute('''CREATE TABLE IF NOT EXISTS intake (
        receipt_id TEXT PRIMARY KEY, order_id TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
        issue_id TEXT NOT NULL, payload TEXT NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS intake_issue ON intake(issue_id)')


def verify_receipt(db, receipt, read_authority):
    try:
        order = read_order(db, receipt.order_id)
    except Problem as error:
        if error.status != 404:
            raise
        raise Problem(409, '首执没有对应的原单', order_id=receipt.order_id) from None
    bindings = ('issue_id', 'approval_id', 'sheet_id', 'desk', 'plate_id')
    if (any(getattr(order, key) != getattr(receipt, key) for key in bindings)
            or receipt.actual_sequence != order.ordinal or receipt.cells != order.cells
            or receipt.load_id != load_identity(order.desk, order.issue_id)):
        raise Problem(409, '首执与冻结原单不符', order_id=order.order_id, receipt_id=receipt.receipt_id)
    try:
        original = read_authority(order.desk, receipt.receipt_id)
    except Problem as error:
        if error.status != 404:
            raise
        raise Problem(409, '受理台无此原首执', receipt_id=receipt.receipt_id) from None
    if decode_receipt(original) != receipt:
        raise Problem(409, '提交内容与台端原首执不符', receipt_id=receipt.receipt_id)


def read_intake(db, receipt_id):
    row = db.execute('SELECT payload FROM intake WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        return None
    return IntakeRecord(f'IN-{receipt_id}', json.loads(row['payload']))


def get_status(db, issue_id):
    orders = read_issue_orders(db, issue_id)
    rows = db.execute('SELECT payload FROM intake WHERE issue_id = ?', (issue_id,))
    receipts = [decode_receipt(json.loads(row['payload'])) for row in rows]
    return compute_coverage(issue_id, orders, receipts)


def receive_receipt(db, raw_receipt, read_authority):
    receipt = decode_receipt(raw_receipt)
    data = encode_receipt(receipt)
    with transaction(db, write=True):
        existing = read_intake(db, receipt.receipt_id)
        if existing is None:
            verify_receipt(db, receipt, read_authority)
            cursor = db.execute('''INSERT INTO intake VALUES (?, ?, ?, ?)
                ON CONFLICT(order_id) DO NOTHING''',
                                (receipt.receipt_id, receipt.order_id, receipt.issue_id, dumps(data)))
            if cursor.rowcount == 0:
                raise Problem(409, '原单已登记另一张首执', order_id=receipt.order_id)
            existing = IntakeRecord(f'IN-{receipt.receipt_id}', data)
        elif existing.receipt != data:
            raise Problem(409, '同号首执与已收原件异文', receipt_id=receipt.receipt_id)
        return {'record': asdict(existing), 'status': asdict(get_status(db, receipt.issue_id))}
