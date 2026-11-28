from dataclasses import asdict, dataclass, fields

from press.station_store import read_stored_receipt
from workbench import Problem, field_json


@dataclass(frozen=True)
class PressReceipt:
    receipt_id: str
    desk: str
    load_id: str
    issue_id: str
    sheet_id: str
    order_id: str
    approval_id: str
    plate_id: str
    cells: list[list[int]]
    actual_sequence: int


@dataclass(frozen=True)
class DotReceipt:
    kind: str
    receipt_id: str
    desk: str
    load_id: str
    issue_id: str
    sheet_id: str
    order_id: str
    approval_id: str
    plate_id: str
    cells: list[list[int]]
    actual_sequence: int
    command: str


def build_receipt(load, order, actual_sequence):
    return PressReceipt(f"RC-{load['desk']}-{order['order_id']}", load['desk'], load['load_id'],
                        load['issue_id'], load['sheet_id'], order['order_id'], load['approval_id'],
                        order['plate_id'], order['cells'], actual_sequence)


def find_order_receipt(db, load_id, order_id):
    stored = read_stored_receipt(db, load_id=load_id, order_id=order_id)
    return PressReceipt(**stored) if stored is not None else None


def read_station_receipt(db, receipt_id):
    stored = read_stored_receipt(db, receipt_id=receipt_id)
    if stored is None:
        raise Problem(404, '本台无此实压首执', receipt_id=receipt_id)
    return PressReceipt(**stored)


def encode_receipt(receipt):
    return asdict(receipt)


def _valid_cell(cell):
    return (isinstance(cell, list) and len(cell) == 2
            and all(type(coord) is int and coord >= 0 for coord in cell))


def _check_identity(value, keys):
    for key in keys:
        part = value[key]
        if not isinstance(part, str) or not part or part.strip() != part:
            raise Problem(409, '首执身份不合法', field=key)


def decode_receipt(raw):
    try:
        value = field_json(raw, '首执')
    except Problem:
        raise Problem(409, '无法读取提交的首执') from None
    if not isinstance(value, dict):
        raise Problem(409, '首执字段不完整或不一致')
    if value.get('kind') == 'dot':
        return _decode_dot(value)
    return _decode_press(value)


def _decode_press(value):
    keys = {field.name for field in fields(PressReceipt)}
    if set(value) != keys:
        raise Problem(409, '首执字段不完整或不一致')
    _check_identity(value, keys - {'cells', 'actual_sequence'})
    sequence = value['actual_sequence']
    if type(sequence) is not int or sequence < 1:
        raise Problem(409, '实压序位不合法')
    cells = value['cells']
    if not isinstance(cells, list) or not cells:
        raise Problem(409, '首执须包含实压格组')
    seen = set()
    for cell in cells:
        if not _valid_cell(cell):
            raise Problem(409, '首执含非法纸格')
        point = tuple(cell)
        if point in seen:
            raise Problem(409, '首执含重复纸格')
        seen.add(point)
    return PressReceipt(**{**value, 'cells': sorted(cells)})


def _decode_dot(value):
    keys = {field.name for field in fields(DotReceipt)}
    if set(value) != keys or value['kind'] != 'dot':
        raise Problem(409, '格据字段不完整或不一致')
    _check_identity(value, keys - {'cells', 'actual_sequence'})
    sequence = value['actual_sequence']
    if type(sequence) is not int or sequence < 1:
        raise Problem(409, '实压序位不合法')
    cells = value['cells']
    if not isinstance(cells, list) or len(cells) != 1 or not _valid_cell(cells[0]):
        raise Problem(409, '格据须恰含一格实压')
    return DotReceipt(**value)
