from dataclasses import dataclass


@dataclass(frozen=True)
class PressOrder:
    order_id: str
    issue_id: str
    approval_id: str
    sheet_id: str
    desk: str
    plate_id: str
    ordinal: int
    cells: list[list[int]]


def build_orders(issue_id, approval, sheet_id, desk):
    groups = {plate['plate_id']: [] for plate in approval.preview['plates']}
    for cell in approval.preview['cells']:
        for layer in cell['layers']:
            groups[layer['plate_id']].append([cell['row'], cell['col']])
    orders = []
    for plate_id, cells in groups.items():
        if cells:
            ordinal = len(orders) + 1
            orders.append(PressOrder(f'{issue_id}.{ordinal}', issue_id, approval.approval_id,
                                     sheet_id, desk, plate_id, ordinal, cells))
    return orders
