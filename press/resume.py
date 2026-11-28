"""断压续印试点：用独立压头夹具按版格落墨，每个版格至多落墨一次。"""
from contextlib import contextmanager
from pathlib import Path
import re

from press.head_fixture import Head, init_head
from press.station_store import next_resume_command, read_load, read_loaded_orders
from workbench import Problem, database


def head_path_for(station_path):
    desk = Path(station_path).name.split('.', 1)[0]
    return str(Path(station_path).resolve().parent / f'{desk}-head.sqlite3')


@contextmanager
def open_head(head_path):
    with database(head_path, 'rwc') as db:
        init_head(db)
        yield db


def _pulse_cells(snapshot):
    counts = {}
    for pulse in snapshot['pulses']:
        key = tuple(pulse['cell'])
        counts[key] = counts.get(key, 0) + 1
    return counts


def order_progress(orders, snapshot, load_id):
    """按冻结原单顺序组装每色的办理结果。"""
    pulses = snapshot['pulses']
    progress = []
    for order in orders:
        plate_cells = [tuple(cell) for cell in order['cells']]
        fired = [pulse for pulse in pulses
                 if pulse['window'] == order['ordinal'] - 1
                 and tuple(pulse['cell']) in plate_cells]
        fired_cells = {tuple(pulse['cell']) for pulse in fired}
        pressed = [[row, col] for row, col in order['cells'] if (row, col) in fired_cells]
        missing = [[row, col] for row, col in order['cells'] if (row, col) not in fired_cells]
        receipt_ids = [dot_receipt_id(load_id, pulse['pulse_id']) for pulse in fired]
        progress.append({'order_id': order['order_id'], 'pressed': pressed,
                         'missing': missing, 'receipt_ids': receipt_ids})
    return progress


def dot_receipt_id(load_id, pulse_id):
    return f'RC-DOT-{load_id}-P{pulse_id}'


_DOT_RECEIPT_RE = re.compile(r'^RC-DOT-(?P<load>.+)-P(?P<pulse>[1-9][0-9]*)$')


def parse_dot_receipt_id(receipt_id):
    match = _DOT_RECEIPT_RE.fullmatch(receipt_id or '')
    if match is None:
        return None
    return match.group('load'), int(match.group('pulse'))


def build_dot_receipt(load, order, pulse):
    return {
        'kind': 'dot',
        'receipt_id': dot_receipt_id(load['load_id'], pulse['pulse_id']),
        'desk': load['desk'],
        'load_id': load['load_id'],
        'issue_id': load['issue_id'],
        'sheet_id': load['sheet_id'],
        'order_id': order['order_id'],
        'approval_id': load['approval_id'],
        'plate_id': order['plate_id'],
        'cells': [list(pulse['cell'])],
        'actual_sequence': pulse['pulse_id'],
        'command': pulse['command'],
    }


def find_dot_receipt(station_db, head_db, receipt_id):
    parsed = parse_dot_receipt_id(receipt_id)
    if parsed is None:
        return None
    load_id, pulse_id = parsed
    load = read_load(station_db, load_id)
    if load is None:
        return None
    orders = read_loaded_orders(station_db, load_id)
    snapshot = Head(head_db).snapshot(load_id)
    pulse = next((item for item in snapshot['pulses'] if item['pulse_id'] == pulse_id), None)
    if pulse is None:
        return None
    order_id = _order_for_pulse(orders, pulse)
    if order_id is None:
        return None
    order = next(candidate for candidate in orders if candidate['order_id'] == order_id)
    return build_dot_receipt(load, order, pulse)


def _order_for_pulse(orders, pulse):
    for candidate in orders:
        cells = {tuple(cell) for cell in candidate['cells']}
        if candidate['ordinal'] - 1 == pulse['window'] and tuple(pulse['cell']) in cells:
            return candidate['order_id']
    return None


def progress_for(station_db, head_db, load_id):
    load = read_load(station_db, load_id)
    orders = read_loaded_orders(station_db, load_id)
    snapshot = Head(head_db).snapshot(load_id)
    return order_progress(orders, snapshot, load_id)


def press_resume(station_db, head_db, load_id, order_id):
    """试点压印：同装载同原单可多次续办，版格只落墨一次，查询不推动压头。"""
    load = read_load(station_db, load_id)
    if load is None:
        raise Problem(409, '本台无匹配装载', load_id=load_id)
    orders = read_loaded_orders(station_db, load_id)
    order = next((candidate for candidate in orders if candidate['order_id'] == order_id), None)
    if order is None:
        raise Problem(409, '原单不属所选装载', load_id=load_id, order_id=order_id)
    head = Head(head_db)
    snapshot = head.snapshot(load_id)
    window = order['ordinal'] - 1
    progress = order_progress(orders, snapshot, load_id)
    current = next(item for item in progress if item['order_id'] == order_id)
    # 前色未齐不推动压头。
    for earlier in orders[:order['ordinal'] - 1]:
        earlier_progress = next(item for item in progress if item['order_id'] == earlier['order_id'])
        if earlier_progress['missing']:
            raise Problem(409, '前色实压未齐，不能压下一色', order_id=order_id,
                          missing=earlier_progress['missing'])
    # 已完成单再办只显示现有结果，绝不重压。
    if not current['missing']:
        return order_progress(orders, head.snapshot(load_id), load_id)
    # 补齐此前已完成色版的窗口代际（例如服务重开后续办）。
    for earlier in orders[:order['ordinal'] - 1]:
        head.advance_window(load_id, earlier['ordinal'] - 1)
    counts = _pulse_cells(snapshot)
    targets = [[row, col, counts.get((row, col), 0)] for row, col in current['missing']]
    command = next_resume_command(station_db, load_id, order_id)
    try:
        head.submit(load_id, window, command, targets)
    except TimeoutError:
        # 设备失答但部分格已实压：只返回已核实的进度。
        pass
    return order_progress(orders, head.snapshot(load_id), load_id)
