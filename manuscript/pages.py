from dataclasses import asdict

from manuscript.revisions import create_revision, read_current_revision, read_revision
from manuscript.sources import list_sources
from workbench import View, e, field_json, form, json_field, link, rows_table, text


def draft_page(db, sample, fields):
    requested = fields.get('revision_id')
    revision = read_revision(db, text(requested, '稿号')) if requested is not None else read_current_revision(db)
    data = asdict(revision) if revision else None
    inputs = data if data is not None else sample
    sources = rows_table(('来源号', '底本', '登记出处'),
                         [(source.source_id, source.title, source.reference) for source in list_sources(db)],
                         '可用来源')
    heading = f'<p>所阅稿号 {e(revision.revision_id)}</p>' if revision else '<p>尚未登记稿件。</p>'
    body = heading + form('/draft', '登记新修订', json_field('lines', '正文行', inputs['lines']),
                          json_field('plates', '有序双色版', inputs['plates'])) + sources
    return View('登记大字稿', {'revision': data}, body)


def handle_draft(db, fields):
    revision = create_revision(db, field_json(fields.get('lines'), '正文行'),
                               field_json(fields.get('plates'), '双色版'))
    next_step = link('/preview', '选择纸型查看校样', revision_id=revision.revision_id)
    return View('已登记新稿', asdict(revision),
                f'<p>稿号 {e(revision.revision_id)}</p><p>{next_step}</p>', 201)
