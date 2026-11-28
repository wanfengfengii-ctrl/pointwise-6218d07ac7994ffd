from dataclasses import asdict, dataclass

from dispatch.ledger import read_issue, read_issue_orders
from press.station_store import (read_load, read_load_mode, save_load, save_load_mode, station_write)
from workbench import Problem, transaction

LOAD_MODES = ('whole', 'resume')


@dataclass(frozen=True)
class LoadRecord:
    load_id: str
    issue_id: str
    approval_id: str
    sheet_id: str
    desk: str


def load_identity(desk, issue_id):
    return f'LD-{desk}-{issue_id}'


def normalize_mode(value):
    if value is None or value == '':
        return None
    if value not in LOAD_MODES:
        raise Problem(422, '装载模式不合法', mode=value)
    return value


def load_sheet(room, station, receiver_desk, requested_desk, issue_id, sheet_id, mode=None):
    if receiver_desk != requested_desk:
        raise Problem(409, '请求台与受理台不符', desk=receiver_desk, requested_desk=requested_desk)
    with transaction(room):
        issue = read_issue(room, issue_id)
        if issue.desk != receiver_desk or issue.sheet_id != sheet_id:
            raise Problem(409, '原领纸与本台或实纸不符', issue_id=issue_id,
                          issued_desk=issue.desk, issued_sheet=issue.sheet_id)
        orders = [asdict(order) for order in read_issue_orders(room, issue_id)]
    load_id = load_identity(receiver_desk, issue_id)
    with station_write(station):
        existing = read_load(station, load_id)
        if existing is not None:
            # 重投未指定模式时复领原装载；显式要求变更时返回 409。
            fixed_mode = read_load_mode(station, load_id)
            if mode is not None and mode != fixed_mode:
                raise Problem(409, '装载模式已固定，不能变更', load_id=load_id,
                              mode=normalize_mode(mode), fixed_mode=fixed_mode)
            return LoadRecord(**existing), fixed_mode
        fixed_mode = normalize_mode(mode)
        load = LoadRecord(load_id, issue_id, issue.approval_id, sheet_id, receiver_desk)
        save_load(station, asdict(load), orders)
        save_load_mode(station, load_id, fixed_mode if fixed_mode is not None else 'whole')
        return load, fixed_mode if fixed_mode is not None else 'whole'
