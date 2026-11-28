from dataclasses import asdict

from acceptance.archive import lookup_seal
from acceptance.intake import get_status, receive_receipt
from acceptance.seal import seal_sheet
from proof.pages import proof_panel
from workbench import View, e, form, grid_label, hidden, input_field, json_field, link, rows_table, text


def acceptance_page(_fields):
    intake = form('/intake', '核对并收件', json_field('receipt', '台端原首执 JSON', None))
    status = form('/status', '查看已收与欠格', input_field('issue_id', '领纸号'), method='get')
    lookup = form('/lookup', '领取固定签样', input_field('seal_id', '签样号'), method='get')
    return View('验收与查领', {}, intake + status + lookup)


def _coverage_panel(status):
    missing = [(item['plate_id'], item['order_id'], grid_label(item['cells'])) for item in status['missing']]
    received = [(item['actual_sequence'], item['plate_id'], item['order_id'], item['receipt_id'],
                 grid_label(item['cells'])) for item in status['received']]
    with_command = any('command' in item for item in status['provenance'])
    if with_command:
        evidence = [(item['plate_id'], grid_label([[item['row'], item['col']]]), item['desk'],
                     item['order_id'], item['receipt_id'], item['actual_sequence'], item['command'])
                    for item in status['provenance']]
        evidence_table = rows_table(('版号', '纸格', '实压台', '原单', '原据', '实压序', '指令'),
                                    evidence, '逐格实压原据')
    else:
        evidence = [(item['plate_id'], grid_label([[item['row'], item['col']]]), item['desk'],
                     item['order_id'], item['receipt_id']) for item in status['provenance']]
        evidence_table = rows_table(('版号', '纸格', '实压台', '原单', '首执'), evidence, '逐格实压原据')
    order_note = '' if status['sequence_valid'] else '<p>实压顺序不符，请核对台端原据。</p>'
    return (rows_table(('实压序', '版号', '原单', '首执', '格组'), received, '已收原件')
            + (rows_table(('版号', '待交原单', '欠格'), missing, '待补原件') if missing else '<p>无欠格。</p>')
            + evidence_table + order_note)


def _status_body(status):
    body = f"<p>领纸 {e(status['issue_id'])}</p>" + _coverage_panel(status)
    if status['ready']:
        body += form('/seal', '签发这张试印样', hidden('issue_id', status['issue_id']))
    return body


def handle_intake(db, fields, read_authority):
    result = receive_receipt(db, fields.get('receipt'), read_authority)
    return View('原首执已入账', result,
                f"<p>回件号 {e(result['record']['intake_id'])}</p>" + _status_body(result['status']))


def handle_status(db, fields):
    status = asdict(get_status(db, text(fields.get('issue_id'), '领纸号')))
    return View('逐色验收状态', status, _status_body(status))


def _sample_view(sample):
    lookup = link('/lookup', '按签样号复领', seal_id=sample.seal_id)
    return View('固定签样', asdict(sample),
                f'<p>签样号 {e(sample.seal_id)} · {lookup}</p>'
                + proof_panel(sample.approval['preview']) + _coverage_panel(sample.coverage))


def handle_seal(db, fields):
    return _sample_view(seal_sheet(db, text(fields.get('issue_id'), '领纸号')))


def handle_lookup(db, fields):
    return _sample_view(lookup_seal(db, text(fields.get('seal_id'), '签样号')))
