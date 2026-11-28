from dataclasses import asdict
import json

from dispatch.issue import DESKS
from press.impressions import press_order
from press.loading import load_sheet
from press.receipts import encode_receipt, find_order_receipt, read_station_receipt
from press.station_store import list_impressions, open_station_store, read_load, read_loaded_orders
from workbench import View, Problem, database, e, form, grid_label, hidden, input_field, link, make_server, text


def station_page(desk, fields):
    load = form('/load', '核对并装纸', hidden('desk', desk),
                input_field('issue_id', '领纸号', fields.get('issue_id', '')),
                input_field('sheet_id', '实纸号', fields.get('sheet_id', '')))
    resume = form('/load', '查回原装载', input_field('load_id', '装载号'), method='get')
    receipt = form('/receipt', '按首执号查领', input_field('receipt_id', '原首执号'), method='get')
    return View(DESKS[desk] + '工作台', {'desk': desk}, load + resume + receipt)


def _load_view(db, load, status=200):
    orders = read_loaded_orders(db, load['load_id'])
    impressions = list_impressions(db, load['load_id'])
    completed = {receipt['order_id']: receipt for receipt in impressions}
    controls = []
    for index, order in enumerate(orders):
        order_id = order['order_id']
        description = (f"{order['ordinal']} · {order_id} · {order['plate_id']} · "
                       + grid_label(order['cells']))
        if order_id in completed:
            action = link('/receipt', '复领原首执', receipt_id=completed[order_id]['receipt_id'])
        elif index == len(impressions):
            action = form('/press', '实压这笔原单', hidden('load_id', load['load_id']), hidden('order_id', order_id))
        else:
            action = '<p>等待前笔实压</p>'
        controls.append(f'<li><strong>{e(description)}</strong><div>{action}</div></li>')
    body = (f"<p>装载 {e(load['load_id'])} · 实纸 {e(load['sheet_id'])} · "
            f"领纸 {e(load['issue_id'])} · 批准号 {e(load['approval_id'])}</p>"
            '<ol>' + ''.join(controls) + '</ol>')
    return View('台上原单', {'load': load, 'orders': orders, 'impressions': impressions}, body, status)


def handle_load(room, db, desk, fields):
    load = load_sheet(room, db, desk, text(fields.get('desk'), '请求台号'),
                      text(fields.get('issue_id'), '领纸号'), text(fields.get('sheet_id'), '实纸号'))
    return _load_view(db, asdict(load), 201)


def _receipt_view(receipt):
    data = encode_receipt(receipt)
    resume = link('/load', '返回台上原单', load_id=receipt.load_id)
    return View('原实压首执', data,
                f'<p>{e(receipt.receipt_id)} · {e(receipt.plate_id)} · 实压第 {receipt.actual_sequence} 笔</p>'
                f'<p>实压格 {e(grid_label(receipt.cells))} · {resume}</p>'
                f'<h2>交给验收的首执</h2><pre>{e(json.dumps(data, ensure_ascii=False, indent=2))}</pre>')


def handle_press(db, fields):
    return _receipt_view(press_order(db, text(fields.get('load_id'), '装载号'),
                                     text(fields.get('order_id'), '原单号')))


def serve_station(path, desk, room_path, *, host='127.0.0.1', port=0):
    if desk not in DESKS:
        raise ValueError('未知印台')
    with open_station_store(path, desk, create=True):
        pass

    def load(fields):
        with database(room_path, 'ro') as room, open_station_store(path, desk) as db:
            return handle_load(room, db, desk, fields)

    def show_load(fields):
        load_id = text(fields.get('load_id'), '装载号')
        with open_station_store(path, desk, readonly=True) as db:
            record = read_load(db, load_id)
            if record is None:
                raise Problem(404, '本台无此装载', load_id=load_id)
            return _load_view(db, record)

    def press(fields):
        with open_station_store(path, desk) as db:
            return handle_press(db, fields)

    def receipt(fields):
        with open_station_store(path, desk, readonly=True) as db:
            if 'receipt_id' in fields:
                result = read_station_receipt(db, text(fields['receipt_id'], '首执号'))
            else:
                load_id = text(fields.get('load_id'), '装载号')
                order_id = text(fields.get('order_id'), '原单号')
                result = find_order_receipt(db, load_id, order_id)
                if result is None:
                    raise Problem(404, '本台无此原单的实压首执', load_id=load_id, order_id=order_id)
            return _receipt_view(result)

    routes = {('GET', '/'): lambda fields: station_page(desk, fields),
              ('GET', '/load'): show_load, ('POST', '/load'): load,
              ('POST', '/press'): press, ('GET', '/receipt'): receipt}
    return make_server(host, port, routes, [('/', DESKS[desk] + '工作台')])
