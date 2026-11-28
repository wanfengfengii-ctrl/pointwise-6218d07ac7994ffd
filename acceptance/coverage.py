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


def compute_dot_coverage(issue_id, orders, dot_receipts):
    """续印试点：逐格原据，按实际脉冲序核对色版先后。"""
    required = {order.order_id: order for order in orders}
    expected = {(order.plate_id, row, col) for order in orders for row, col in order.cells}
    ordered = sorted(dot_receipts, key=lambda receipt: receipt.actual_sequence)
    known = {}
    sequences = set()
    consistent = True
    prior_ordinal = 0
    for receipt in ordered:
        order = required.get(receipt.order_id)
        if order is None:
            consistent = False
            continue
        if receipt.actual_sequence in sequences:
            consistent = False
        sequences.add(receipt.actual_sequence)
        # 实际落墨顺序须与冻结版序一致：同色可交错，后色脉冲不得早于前色。
        if order.ordinal < prior_ordinal:
            consistent = False
        prior_ordinal = order.ordinal
        if len(receipt.cells) != 1:
            consistent = False
            continue
        row, col = receipt.cells[0]
        key = (receipt.plate_id, row, col)
        if key in known or key not in expected:
            consistent = False
        entry = {'plate_id': receipt.plate_id, 'row': row, 'col': col,
                 'desk': receipt.desk, 'load_id': receipt.load_id,
                 'order_id': receipt.order_id, 'receipt_id': receipt.receipt_id,
                 'actual_sequence': receipt.actual_sequence, 'command': receipt.command}
        known.setdefault(key, entry)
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
    provenance.sort(key=lambda entry: entry['actual_sequence'])
    ready = bool(orders) and consistent and not missing and len(known) == len(expected)
    return CoverageResult(issue_id, [encode_receipt(receipt) for receipt in ordered],
                          missing, provenance, consistent, ready)
