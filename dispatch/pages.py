from dataclasses import asdict

from dispatch.issue import DESKS, issue_sheet
from dispatch.ledger import read_issue, read_issue_orders
from dispatch.sheets import list_sheet_cards
from workbench import View, e, form, grid_label, input_field, link, rows_table, select_field, text


def _issued(issue, orders, station_urls, status=200):
    data = {'issue': asdict(issue), 'orders': [asdict(order) for order in orders]}
    table = rows_table(('版序', '原单', '色版', '整组纸格'),
                       [(order.ordinal, order.order_id, order.plate_id, grid_label(order.cells))
                        for order in orders], '原单')
    station = link(station_urls[issue.desk] + '/', '到指定台装纸', issue_id=issue.issue_id, sheet_id=issue.sheet_id)
    receive = link('/status', '查看本纸验收', issue_id=issue.issue_id)
    body = (f'<p>领纸 {e(issue.issue_id)} · 实纸 {e(issue.sheet_id)} · {e(DESKS[issue.desk])} · '
            f'批准号 {e(issue.approval_id)}</p>{table}<p>{station} · {receive}</p>')
    return View('整纸领用', data, body, status)


def issue_page(db, fields, station_urls):
    if 'issue_id' in fields:
        issue_id = text(fields['issue_id'], '领纸号')
        return _issued(read_issue(db, issue_id), read_issue_orders(db, issue_id), station_urls)
    sheets = [(sheet.sheet_id, f'{sheet.sheet_id} · {sheet.label}') for sheet in list_sheet_cards(db)]
    body = form('/issue', '发放整纸原单', input_field('approval_id', '批准号', fields.get('approval_id', '')),
                select_field('sheet_id', '实纸卡', sheets), select_field('desk', '指定台', DESKS.items()))
    return View('整纸派单', {'sheets': [key for key, _ in sheets], 'desks': DESKS}, body)


def handle_issue(db, fields, station_urls):
    issue, orders = issue_sheet(db, text(fields.get('approval_id'), '批准号'),
                                text(fields.get('sheet_id'), '实纸号'), text(fields.get('desk'), '台号'))
    return _issued(issue, orders, station_urls, 201)
