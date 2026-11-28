from urllib.parse import urlencode

from acceptance.archive import init_archive
from acceptance.intake import init_intake
from acceptance.pages import acceptance_page, handle_intake, handle_lookup, handle_seal, handle_status
from dispatch.issue import DESKS
from dispatch.ledger import init_issue_ledger
from dispatch.pages import handle_issue, issue_page
from dispatch.sheets import seed_sheet_cards
from manuscript.pages import draft_page, handle_draft
from manuscript.revisions import init_revisions
from manuscript.sources import seed_sources
from proof.approval import init_proofs
from proof.pages import approval_page, handle_approve, handle_preview, preview_page
from proof.paper_types import seed_paper_types
from workbench import Problem, View, database, link, make_server, read_seed, request_json, transaction


def initialize_room(path, seed=None):
    seed = read_seed() if seed is None else seed
    with database(path, 'rwc') as db, transaction(db, write=True):
        db.execute('CREATE TABLE IF NOT EXISTS initialized (seed_id TEXT PRIMARY KEY)')
        if db.execute('SELECT 1 FROM initialized WHERE seed_id = ?', (seed['seed_id'],)).fetchone():
            return
        seed_sources(db, seed['sources'])
        seed_paper_types(db, seed['paper_types'])
        seed_sheet_cards(db, seed['sheet_cards'])
        init_revisions(db)
        init_proofs(db)
        init_issue_ledger(db)
        init_intake(db)
        init_archive(db)
        db.execute('INSERT INTO initialized VALUES (?)', (seed['seed_id'],))


def serve_room(path, station_urls, *, host='127.0.0.1', port=0, seed=None):
    if set(station_urls) != set(DESKS):
        raise ValueError('须配置甲、乙两台的本机入口')
    seed = read_seed() if seed is None else seed
    initialize_room(path, seed)

    def route(handler, *args, write=False):
        def run(fields):
            with database(path, 'rw' if write else 'ro') as db:
                return handler(db, fields, *args)
        return run

    def authoritative_receipt(desk, receipt_id):
        base = station_urls.get(desk)
        if base is None:
            raise Problem(409, '回件台号无法核对', desk=desk)
        return request_json(base, '/receipt?' + urlencode({'receipt_id': receipt_id}), timeout=2)

    def home(_fields):
        items = ''.join(f'<li>{link(url + "/", DESKS[desk])}</li>' for desk, url in station_urls.items())
        return View('印房工作台', {'stations': station_urls},
                    '<p>登记字号清楚的读物稿，批准套色校样，为实纸发单，再凭原首执核定试印。</p>'
                    f'<p>{link("/draft", "登记或查看当前稿")} · {link("/acceptance", "验收与查领")}</p>'
                    f'<h2>印台</h2><ul>{items}</ul>')

    def show_draft(db, fields):
        return draft_page(db, seed['draft'], fields)

    navigation = [('/', '印房'), ('/draft', '大字稿'), ('/preview', '校样'),
                  ('/issue', '派单'), ('/acceptance', '验收')]
    routes = {
        ('GET', '/'): home,
        ('GET', '/draft'): route(show_draft),
        ('POST', '/draft'): route(handle_draft, write=True),
        ('GET', '/preview'): route(preview_page),
        ('POST', '/preview'): route(handle_preview, write=True),
        ('POST', '/approve'): route(handle_approve, write=True),
        ('GET', '/approval'): route(approval_page),
        ('GET', '/issue'): route(issue_page, station_urls),
        ('POST', '/issue'): route(handle_issue, station_urls, write=True),
        ('GET', '/acceptance'): acceptance_page,
        ('POST', '/intake'): route(handle_intake, authoritative_receipt, write=True),
        ('GET', '/status'): route(handle_status),
        ('POST', '/seal'): route(handle_seal, write=True),
        ('GET', '/lookup'): route(handle_lookup),
    }
    return make_server(host, port, routes, navigation)
