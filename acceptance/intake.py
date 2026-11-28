from dataclasses import asdict, dataclass
import json

from acceptance.coverage import compute_coverage, compute_dot_coverage
from dispatch.ledger import read_issue_orders, read_order
from press.loading import load_identity
from press.receipts import DotReceipt, decode_receipt, encode_receipt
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
    db.execute('''CREATE TABLE IF NOT EXISTS dot_intake (
        receipt_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders(order_id),
        issue_id TEXT NOT NULL, plate_id TEXT NOT NULL, row INTEGER NOT NULL, col INTEGER NOT NULL,
        payload TEXT NOT NULL, UNIQUE(issue_id, plate_id, row, col), UNIQUE(order_id, row, col)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS intake_issue ON intake(issue_id)')
    db.execute('CREATE INDEX IF NOT EXISTS dot_intake_issue ON dot_intake(issue_id)')


def _check_order_binding(order, receipt):
    bindings = ('issue_id', 'approval_id', 'sheet_id', 'desk', 'plate_id')
    if any(getattr(order, key) != getattr(receipt, key) for key in bindings):
        raise Problem(409, '首执与冻结原单不符', order_id=order.order_id,
                      receipt_id=receipt.receipt_id)
    if receipt.load_id != load_identity(order.desk, order.issue_id):
        raise Problem(409, '首执与冻结原单不符', order_id=order.order_id,
                      receipt_id=receipt.receipt_id)


def verify_receipt(db, receipt, read_authority):
    try:
        order = read_order(db, receipt.order_id)
    except Problem as error:
        if error.status != 404:
            raise
        raise Problem(409, '首执没有对应的原单', order_id=receipt.order_id) from None
    _check_order_binding(order, receipt)
    if receipt.actual_sequence != order.ordinal or receipt.cells != order.cells:
        raise Problem(409, '首执与冻结原单不符', order_id=order.order_id, receipt_id=receipt.receipt_id)
    try:
        original = read_authority(order.desk, receipt.receipt_id)
    except Problem as error:
        if error.status != 404:
            raise
        raise Problem(409, '受理台无此原首执', receipt_id=receipt.receipt_id) from None
    if decode_receipt(original) != receipt:
        raise Problem(409, '提交内容与台端原首执不符', receipt_id=receipt.receipt_id)


def verify_dot_receipt(db, receipt, read_authority):
    try:
        order = read_order(db, receipt.order_id)
    except Problem as error:
        if error.status != 404:
            raise
        raise Problem(409, '格据没有对应的原单', order_id=receipt.order_id) from None
    _check_order_binding(order, receipt)
    if len(receipt.cells) != 1 or receipt.cells[0] not in order.cells:
        raise Problem(409, '格据纸格与冻结原单不符', order_id=order.order_id,
                      receipt_id=receipt.receipt_id)
    row, col = receipt.cells[0]
    if db.execute('SELECT 1 FROM intake WHERE order_id = ?', (receipt.order_id,)).fetchone() is not None:
        raise Problem(409, '该原单已按整版首执收件', order_id=receipt.order_id)
    try:
        original = read_authority(order.desk, receipt.receipt_id)
    except Problem as error:
        if error.status != 404:
            raise
        raise Problem(409, '受理台无此格据', receipt_id=receipt.receipt_id) from None
    if decode_receipt(original) != receipt:
        raise Problem(409, '提交内容与台端原格据不符', receipt_id=receipt.receipt_id)
    return row, col


def read_intake(db, receipt_id):
    row = db.execute('SELECT payload FROM intake WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        return None
    return IntakeRecord(f'IN-{receipt_id}', json.loads(row['payload']))


def read_dot_intake(db, receipt_id):
    row = db.execute('SELECT payload FROM dot_intake WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        return None
    return IntakeRecord(f'IN-{receipt_id}', json.loads(row['payload']))


def _dot_status(db, issue_id, orders):
    rows = db.execute('SELECT payload FROM dot_intake WHERE issue_id = ?', (issue_id,))
    dots = [DotReceipt(**json.loads(row['payload'])) for row in rows]
    return compute_dot_coverage(issue_id, orders, dots)


def get_status(db, issue_id):
    orders = read_issue_orders(db, issue_id)
    if db.execute('SELECT 1 FROM dot_intake WHERE issue_id = ? LIMIT 1', (issue_id,)).fetchone() is not None:
        return _dot_status(db, issue_id, orders)
    rows = db.execute('SELECT payload FROM intake WHERE issue_id = ?', (issue_id,))
    receipts = [decode_receipt(json.loads(row['payload'])) for row in rows]
    return compute_coverage(issue_id, orders, receipts)


def receive_receipt(db, raw_receipt, read_authority):
    receipt = decode_receipt(raw_receipt)
    if isinstance(receipt, DotReceipt):
        return receive_dot_receipt(db, receipt, read_authority)
    data = encode_receipt(receipt)
    with transaction(db, write=True):
        if db.execute('SELECT 1 FROM dot_intake WHERE issue_id = ? LIMIT 1',
                      (receipt.issue_id,)).fetchone() is not None:
            raise Problem(409, '该领纸按逐格格据验收，不受理整版首执', issue_id=receipt.issue_id)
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


def receive_dot_receipt(db, receipt, read_authority):
    data = encode_receipt(receipt)
    with transaction(db, write=True):
        existing = read_dot_intake(db, receipt.receipt_id)
        if existing is None:
            row, col = verify_dot_receipt(db, receipt, read_authority)
            cursor = db.execute('''INSERT INTO dot_intake
                (receipt_id, order_id, issue_id, plate_id, row, col, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(issue_id, plate_id, row, col) DO NOTHING''',
                                (receipt.receipt_id, receipt.order_id, receipt.issue_id,
                                 receipt.plate_id, row, col, dumps(data)))
            if cursor.rowcount == 0:
                raise Problem(409, '同一版格已登记另一实压', order_id=receipt.order_id,
                              plate_id=receipt.plate_id, cell=[row, col])
            existing = IntakeRecord(f'IN-{receipt.receipt_id}', data)
        elif existing.receipt != data:
            raise Problem(409, '同号格据与已收原件异文', receipt_id=receipt.receipt_id)
        return {'record': asdict(existing), 'status': asdict(get_status(db, receipt.issue_id))}
