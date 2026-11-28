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


def decode_receipt(raw):
    try:
        value = field_json(raw, '首执')
    except Problem:
        raise Problem(409, '无法读取提交的首执') from None
    keys = {field.name for field in fields(PressReceipt)}
    if not isinstance(value, dict) or set(value) != keys:
        raise Problem(409, '首执字段不完整或不一致')
    for key in keys - {'cells', 'actual_sequence'}:
        part = value[key]
        if not isinstance(part, str) or not part or part.strip() != part:
            raise Problem(409, '首执身份不合法', field=key)
    sequence = value['actual_sequence']
    if type(sequence) is not int or sequence < 1:
        raise Problem(409, '实压序位不合法')
    cells = value['cells']
    if not isinstance(cells, list) or not cells:
        raise Problem(409, '首执须包含实压格组')
    seen = set()
    for cell in cells:
        if (not isinstance(cell, list) or len(cell) != 2
                or any(type(coord) is not int or coord < 0 for coord in cell)):
            raise Problem(409, '首执含非法纸格')
        point = tuple(cell)
        if point in seen:
            raise Problem(409, '首执含重复纸格')
        seen.add(point)
    return PressReceipt(**{**value, 'cells': sorted(cells)})
