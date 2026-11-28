from dataclasses import asdict
import json

from dispatch.issue import DESKS
from press.impressions import press_order
from press.loading import load_sheet
from press.receipts import encode_receipt, find_order_receipt, read_station_receipt
from press.resume import (find_dot_receipt, head_path_for, open_head, press_resume, progress_for)
from press.station_store import list_impressions, open_station_store, read_load, read_loaded_orders, read_load_mode
from workbench import View, Problem, database, e, form, grid_label, hidden, input_field, link, make_server, text


def station_page(desk, fields):
    load = form('/load', '核对并装纸', hidden('desk', desk),
                input_field('issue_id', '领纸号', fields.get('issue_id', '')),
                input_field('sheet_id', '实纸号', fields.get('sheet_id', '')),
                ('<label>办理方式<select name="mode">'
                 '<option value="">普通整版办理</option>'
                 '<option value="resume">续印试点（可断压续办）</option>'
                 '</select></label>'))
    resume = form('/load', '查回原装载', input_field('load_id', '装载号'), method='get')
    receipt = form('/receipt', '按首执号查领', input_field('receipt_id', '原首执号'), method='get')
    return View(DESKS[desk] + '工作台', {'desk': desk}, load + resume + receipt)


def _load_view(db, load, status=200, head_db=None):
    orders = read_loaded_orders(db, load['load_id'])
    mode = read_load_mode(db, load['load_id'])
    impressions = list_impressions(db, load['load_id'])
    controls = []
    progress = None
    if mode == 'resume':
        progress = progress_for(db, head_db, load['load_id'])
        by_order = {item['order_id']: item for item in progress}
        for order in orders:
            item = by_order[order['order_id']]
            description = (f"{order['ordinal']} · {order['order_id']} · {order['plate_id']} · "
                           + grid_label(order['cells']))
            pressed = grid_label(item['pressed']) if item['pressed'] else '尚无实压'
            if item['missing']:
                action = form('/press', '续办这笔原单', hidden('load_id', load['load_id']),
                              hidden('order_id', order['order_id']))
                state = f"<p>已压 {e(pressed)} · 待补 {e(grid_label(item['missing']))}</p>"
            else:
                state = f"<p>已压齐 {e(pressed)}</p>"
                action = ' '.join(link('/receipt', '查件', receipt_id=receipt_id)
                                  for receipt_id in item['receipt_ids'])
            controls.append(f'<li><strong>{e(description)}</strong>{state}<div>{action}</div></li>')
        body = (f"<p>装载 {e(load['load_id'])} · 续印试点 · 实纸 {e(load['sheet_id'])} · "
                f"领纸 {e(load['issue_id'])} · 批准号 {e(load['approval_id'])}</p>"
                '<ol>' + ''.join(controls) + '</ol>')
        data = {'load': load, 'mode': mode, 'orders': orders, 'impressions': impressions, 'progress': progress}
        return View('台上原单（续印）', data, body, status)
    completed = {receipt['order_id']: receipt for receipt in impressions}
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
    return View('台上原单', {'load': load, 'mode': mode, 'orders': orders, 'impressions': impressions}, body, status)


def handle_load(room, db, head_db, desk, fields):
    load, _fixed_mode = load_sheet(room, db, desk, text(fields.get('desk'), '请求台号'),
                                   text(fields.get('issue_id'), '领纸号'),
                                   text(fields.get('sheet_id'), '实纸号'), fields.get('mode'))
    record = asdict(load)
    return _load_view(db, record, 201, head_db)


def _receipt_view(receipt):
    data = encode_receipt(receipt)
    resume = link('/load', '返回台上原单', load_id=receipt.load_id)
    return View('原实压首执', data,
                f'<p>{e(receipt.receipt_id)} · {e(receipt.plate_id)} · 实压第 {receipt.actual_sequence} 笔</p>'
                f'<p>实压格 {e(grid_label(receipt.cells))} · {resume}</p>'
                f'<h2>交给验收的首执</h2><pre>{e(json.dumps(data, ensure_ascii=False, indent=2))}</pre>')


def _dot_receipt_view(data):
    resume = link('/load', '返回台上原单', load_id=data['load_id'])
    return View('逐格原据', data,
                f"<p>{e(data['receipt_id'])} · {e(data['plate_id'])} · 脉冲 {e(data['actual_sequence'])} · "
                f"指令 {e(data['command'])}</p><p>实压格 {e(grid_label(data['cells']))} · {resume}</p>"
                f'<h2>交给验收的格据</h2><pre>{e(json.dumps(data, ensure_ascii=False, indent=2))}</pre>')


def _progress_view(load_id, progress, status=200):
    rows = []
    for item in progress:
        if item['missing']:
            action = form('/press', '续办这笔原单', hidden('load_id', load_id),
                          hidden('order_id', item['order_id']))
        else:
            action = ' '.join(link('/receipt', '查件', receipt_id=receipt_id)
                              for receipt_id in item['receipt_ids']) or '<p>已压齐</p>'
        rows.append(
            f"<li><strong>{e(item['order_id'])}</strong> · 已压 {e(grid_label(item['pressed']) or '无')} · "
            f"待补 {e(grid_label(item['missing']) or '无')} · 原据 {e('、'.join(item['receipt_ids']) or '无')}"
            f"<div>{action}</div></li>")
    return View('原单进度', {'order_id': progress[0]['order_id'] if progress else None,
                            'load_id': load_id, 'progress': progress},
                f'<p>装载 {e(load_id)}</p><ol>{"".join(rows)}</ol>', status)


def handle_press(db, head_db, fields):
    load_id = text(fields.get('load_id'), '装载号')
    order_id = text(fields.get('order_id'), '原单号')
    load = read_load(db, load_id)
    if load is None:
        raise Problem(409, '本台无匹配装载', load_id=load_id)
    if read_load_mode(db, load_id) == 'resume':
        progress = press_resume(db, head_db, load_id, order_id)
        return _progress_view(load_id, progress)
    return _receipt_view(press_order(db, load_id, order_id))


def serve_station(path, desk, room_path, *, host='127.0.0.1', port=0):
    if desk not in DESKS:
        raise ValueError('未知印台')
    with open_station_store(path, desk, create=True):
        pass
    head_path = head_path_for(path)

    def load(fields):
        with database(room_path, 'ro') as room:
            with open_head(head_path) as head, open_station_store(path, desk) as db:
                return handle_load(room, db, head, desk, fields)

    def show_load(fields):
        load_id = text(fields.get('load_id'), '装载号')
        with open_head(head_path) as head, open_station_store(path, desk, readonly=True) as db:
            record = read_load(db, load_id)
            if record is None:
                raise Problem(404, '本台无此装载', load_id=load_id)
            return _load_view(db, record, head_db=head)

    def press(fields):
        with open_head(head_path) as head, open_station_store(path, desk) as db:
            return handle_press(db, head, fields)

    def receipt(fields):
        with open_head(head_path) as head, open_station_store(path, desk, readonly=True) as db:
            if 'receipt_id' in fields:
                dot = find_dot_receipt(db, head, text(fields['receipt_id'], '首执号'))
                if dot is not None:
                    return _dot_receipt_view(dot)
                result = read_station_receipt(db, text(fields['receipt_id'], '首执号'))
                return _receipt_view(result)
            load_id = text(fields.get('load_id'), '装载号')
            order_id = text(fields.get('order_id'), '原单号')
            if read_load_mode(db, load_id) == 'resume':
                record = read_load(db, load_id)
                if record is None:
                    raise Problem(404, '本台无此装载', load_id=load_id)
                progress = progress_for(db, head, load_id)
                item = next((candidate for candidate in progress
                             if candidate['order_id'] == order_id), None)
                if item is None:
                    raise Problem(409, '原单不属所选装载', load_id=load_id, order_id=order_id)
                return _progress_view(load_id, [item])
            result = find_order_receipt(db, load_id, order_id)
            if result is None:
                raise Problem(404, '本台无此原单的实压首执', load_id=load_id, order_id=order_id)
            return _receipt_view(result)

    routes = {('GET', '/'): lambda fields: station_page(desk, fields),
              ('GET', '/load'): show_load, ('POST', '/load'): load,
              ('POST', '/press'): press, ('GET', '/receipt'): receipt}
    return make_server(host, port, routes, [('/', DESKS[desk] + '工作台')])
