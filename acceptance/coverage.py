from dataclasses import dataclass

from press.receipts import encode_receipt


@dataclass(frozen=True)
class CoverageResult:
    issue_id: str
    received: list[dict]
    missing: list[dict]
    provenance: list[dict]
    sequence_valid: bool
    ready: bool


def compute_coverage(issue_id, orders, receipts):
    required = {order.order_id: order for order in orders}
    ordered_receipts = sorted(receipts, key=lambda receipt: receipt.actual_sequence)
    expected = {(order.plate_id, row, col) for order in orders for row, col in order.cells}
    known = {}
    sequences = set()
    consistent = True
    for receipt in ordered_receipts:
        order = required.get(receipt.order_id)
        if (order is None or receipt.actual_sequence != order.ordinal
                or receipt.actual_sequence in sequences):
            consistent = False
        sequences.add(receipt.actual_sequence)
        for row, col in receipt.cells:
            key = (receipt.plate_id, row, col)
            if key in known or key not in expected:
                consistent = False
            known[key] = {'plate_id': receipt.plate_id, 'row': row, 'col': col,
                          'desk': receipt.desk, 'load_id': receipt.load_id,
                          'order_id': receipt.order_id, 'receipt_id': receipt.receipt_id,
                          'actual_sequence': receipt.actual_sequence}
    missing_keys = expected - known.keys()
    missing = []
    provenance = []
    for order in orders:
        lacking = []
        for row, col in order.cells:
            key = (order.plate_id, row, col)
            if key in missing_keys:
                lacking.append([row, col])
            else:
                provenance.append(known[key])
        if lacking:
            missing.append({'plate_id': order.plate_id, 'order_id': order.order_id, 'cells': lacking})
    return CoverageResult(issue_id, [encode_receipt(receipt) for receipt in ordered_receipts],
                          missing, provenance, consistent, bool(orders) and consistent and not missing)
