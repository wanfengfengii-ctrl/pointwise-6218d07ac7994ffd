from dataclasses import asdict

from manuscript.revisions import read_current_revision
from proof.approval import approve_preview, create_preview, read_approval, read_preview
from proof.paper_types import list_paper_types
from workbench import View, e, form, grid_label, hidden, input_field, link, select_field, text


def proof_panel(preview):
    reading = ''.join(f"<li>{e(line['text'])} <small>{e(line['source_id'])}</small></li>"
                      for line in preview['reading'])
    sources = ''.join(f"<li>{e(source['source_id'])} · {e(source['title'])} · {e(source['reference'])}</li>"
                      for source in preview['sources'])
    plates = {plate['plate_id']: plate for plate in preview['plates']}
    legend = ' → '.join(e(f"{plate['plate_id']} {plate['colour']}") for plate in plates.values())
    rows = []
    for cell in preview['cells']:
        stack = []
        for layer in cell['layers']:
            plate = plates[layer['plate_id']]
            origins = '、'.join(f"{origin['source_id']} 第{origin['line']}行 {grid_label([origin['original']])}"
                               for origin in layer['origins'])
            stack.append(f'<li><span class="chip" style="background:{e(plate["swatch"])}"></span>'
                         f'{e(plate["colour"])} · {e(origins)}</li>')
        layers = '<ol>' + ''.join(stack) + '</ol>' if stack else '空白'
        coordinate = grid_label([[cell['row'], cell['col']]])
        rows.append(f'<tr><th scope="row">{e(coordinate)}</th><td>{layers}</td></tr>')
    paper = preview['paper']
    return (f"<p>稿号 {e(preview['revision_id'])} · {e(paper['name'])} · {legend}</p>"
            '<div class="columns"><section><h2>阅读稿</h2><ol>' + reading + '</ol><ul>' + sources
            + '</ul></section><section><h2>纸格叠印</h2><div class="table"><table>'
            '<thead><tr><th scope="col">纸格</th><th scope="col">色层与原据</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div></section></div>')


def _preview_view(preview, status=200):
    data = asdict(preview)
    action = form('/approve', '批准所见校样', hidden('preview_id', preview.preview_id))
    return View('套色校样', data, f'<p>所见号 {e(preview.preview_id)}</p>' + proof_panel(data) + action, status)


def preview_page(db, fields):
    if 'preview_id' in fields:
        return _preview_view(read_preview(db, text(fields['preview_id'], '所见号')))
    current = read_current_revision(db)
    revision_id = fields.get('revision_id', current.revision_id if current else '')
    options = [(paper.paper_id, f'{paper.name} · {paper.height} 行 × {paper.width} 列')
               for paper in list_paper_types(db)]
    body = form('/preview', '查看叠色', input_field('revision_id', '稿号', revision_id),
                select_field('paper_id', '纸型', options))
    return View('选择校样纸型', {'revision_id': revision_id}, body)


def handle_preview(db, fields):
    return _preview_view(create_preview(db, text(fields.get('revision_id'), '稿号'),
                                        text(fields.get('paper_id'), '纸型')), 201)


def _approval_view(approval, status=200):
    next_step = link('/issue', '为实纸派单', approval_id=approval.approval_id)
    return View('已批准校样', asdict(approval),
                f'<p>批准号 {e(approval.approval_id)} · {next_step}</p>' + proof_panel(approval.preview), status)


def handle_approve(db, fields):
    return _approval_view(approve_preview(db, text(fields.get('preview_id'), '所见号')), 201)


def approval_page(db, fields):
    return _approval_view(read_approval(db, text(fields.get('approval_id'), '批准号')))
