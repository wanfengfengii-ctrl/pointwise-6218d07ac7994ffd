from dataclasses import asdict, dataclass

from dispatch.ledger import read_issue, read_issue_orders
from press.station_store import read_load, save_load, station_write
from workbench import Problem, transaction


@dataclass(frozen=True)
class LoadRecord:
    load_id: str
    issue_id: str
    approval_id: str
    sheet_id: str
    desk: str


def load_identity(desk, issue_id):
    return f'LD-{desk}-{issue_id}'


def load_sheet(room, station, receiver_desk, requested_desk, issue_id, sheet_id):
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
            return LoadRecord(**existing)
        load = LoadRecord(load_id, issue_id, issue.approval_id, sheet_id, receiver_desk)
        save_load(station, asdict(load), orders)
        return load
