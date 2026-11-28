from contextlib import contextmanager
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen


class FormParser(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.current = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'form':
            self.current = {'action': values['action'], 'method': values['method'], 'fields': {}}
            self.forms.append(self.current)
        if tag in ('input', 'select') and self.current is not None and 'name' in values:
            self.current['fields'][values['name']] = values.get('value', '')

    def handle_endtag(self, tag):
        if tag == 'form':
            self.current = None

    def find(self, action):
        return next(entry for entry in self.forms if entry['action'] == action)

    def find_all(self, action):
        return [entry for entry in self.forms if entry['action'] == action]


class Problem(Exception):
    def __init__(self, status, message, **details):
        super().__init__(message)
        self.status = status
        self.details = details

    def payload(self):
        return {'error': str(self), **self.details}


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise Problem(422, f'{label}须为非空文字')
    return value.strip()


def record_number(value, prefix):
    if isinstance(value, str) and re.fullmatch(prefix + r'-[1-9][0-9]{0,17}', value):
        return int(value[len(prefix) + 1:])
    raise Problem(404, f'无此{prefix}记录', number=value)


def field_json(value, label):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            raise Problem(422, f'{label}须为有效 JSON') from None
    return value


@contextmanager
def database(path, mode='rw'):
    uri = Path(path).resolve().as_uri() + f'?mode={mode}'
    db = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db, *, write=False):
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def read_seed():
    path = Path(__file__).resolve().parent / 'examples' / 'workday.json'
    return json.loads(path.read_text(encoding='utf-8'))


@dataclass(frozen=True)
class View:
    title: str
    data: dict
    body: str
    status: int = 200


def e(value):
    return escape(str(value), quote=True)


def link(path, label, **fields):
    target = path + ('?' + urlencode(fields) if fields else '')
    return f'<a href="{e(target)}">{e(label)}</a>'


def input_field(name, label, value='', *, required=True):
    flag = ' required' if required else ''
    return f'<label>{e(label)}<input name="{e(name)}" value="{e(value)}"{flag}></label>'


def json_field(name, label, value):
    content = json.dumps(value, ensure_ascii=False, indent=2) if value is not None else ''
    return f'<label>{e(label)}<textarea name="{e(name)}" rows="8" required>{e(content)}</textarea></label>'


def select_field(name, label, pairs):
    options = ''.join(f'<option value="{e(key)}">{e(caption)}</option>' for key, caption in pairs)
    return f'<label>{e(label)}<select name="{e(name)}" required>{options}</select></label>'


def form(path, caption, *controls, method='post'):
    return (f'<form action="{e(path)}" method="{e(method)}">' + ''.join(controls)
            + f'<button type="submit">{e(caption)}</button></form>')


def hidden(name, value):
    return f'<input type="hidden" name="{e(name)}" value="{e(value)}">'


def rows_table(headers, rows, caption):
    headings = ''.join(f'<th scope="col">{e(header)}</th>' for header in headers)
    body = ''.join('<tr>' + ''.join(f'<td>{e(cell)}</td>' for cell in row) + '</tr>' for row in rows)
    return (f'<div class="table"><table><caption>{e(caption)}</caption>'
            f'<thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>')


def grid_label(cells):
    return '、'.join(f'({row}, {col})' for row, col in cells)


def html_page(title, body, navigation):
    menu = ' '.join(link(path, label) for path, label in navigation)
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · 大字读物印房</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f7f4eb;color:#242721;font:1.1rem/1.55 system-ui,sans-serif}}
header,main{{max-width:72rem;margin:auto;padding:1.25rem 5vw}}header{{border-bottom:1px solid #afa796}}
nav{{display:flex;flex-wrap:wrap;gap:.4rem 1rem;margin-top:.5rem}}a{{color:#24446d}}
h1,h2{{line-height:1.2}}form,section{{background:#fffdf7;border:1px solid #afa796;padding:1rem;margin:1rem 0}}
label{{display:block;margin:.65rem 0}}input,textarea,select,button{{font:inherit}}
input:not([type=hidden]),textarea,select{{display:block;width:min(100%,48rem);padding:.45rem;border:1px solid #777365;background:white}}
button{{padding:.45rem .85rem;background:#263c33;color:white;border:0;cursor:pointer}}
.table{{overflow:auto}}table{{width:100%;border-collapse:collapse;margin:.6rem 0}}caption{{text-align:left;font-weight:700}}
th,td{{text-align:left;vertical-align:top;padding:.45rem;border-bottom:1px solid #bcb4a4}}
.columns{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,23rem),1fr));gap:1rem}}
.chip{{display:inline-block;width:1em;height:1em;border:1px solid #242721;vertical-align:middle;margin-right:.3em}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere}}:focus-visible{{outline:3px solid #285dc0;outline-offset:3px}}
</style><body><header><strong>大字读物印房</strong><nav aria-label="工作台">{menu}</nav></header>
<main><h1>{e(title)}</h1>{body}</main></body></html>'''


def _fields(encoded):
    try:
        parts = parse_qs(encoded, keep_blank_values=True, encoding='utf-8', errors='strict', max_num_fields=40)
    except (ValueError, UnicodeError):
        raise Problem(400, '无法读取表单') from None
    if any(len(values) != 1 for values in parts.values()):
        raise Problem(400, '同一个字段只可提交一次')
    return {name: values[0] for name, values in parts.items()}


def make_server(host, port, routes, navigation):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            self.respond('GET')

        def do_POST(self):
            self.respond('POST')

        def respond(self, method):
            media = self.headers.get_content_type()
            wants_json = 'application/json' in self.headers.get('Accept', '') or media == 'application/json'
            try:
                target = urlsplit(self.path)
                action = routes.get((method, target.path))
                if action is None:
                    raise Problem(404, '无此工作台入口')
                fields = _fields(target.query) if method == 'GET' else self.read_fields(media)
                view = action(fields)
            except Problem as problem:
                data = problem.payload()
                details = f'<pre>{e(json.dumps(problem.details, ensure_ascii=False, indent=2))}</pre>' if problem.details else ''
                view = View('办理未完成', data, f'<p>{e(problem)}</p>{details}', problem.status)
            except (ValueError, UnicodeError, RecursionError):
                view = View('请求格式错误', {'error': '请求格式错误'}, '<p>请核对提交格式。</p>', 400)
            body = dumps(view.data) if wants_json else html_page(view.title, view.body, navigation)
            payload = body.encode('utf-8')
            self.send_response(view.status)
            kind = 'application/json' if wants_json else 'text/html'
            self.send_header('Content-Type', f'{kind}; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(payload)

        def read_fields(self, media):
            length = int(self.headers.get('Content-Length', '0'))
            if length < 0 or length > 1_048_576:
                raise Problem(413, '表单超过 1 MiB 或长度无效')
            body = self.rfile.read(length).decode('utf-8')
            if media == 'application/x-www-form-urlencoded':
                return _fields(body)
            if media != 'application/json':
                raise Problem(415, '请提交 JSON 或网页表单')
            fields = json.loads(body)
            if not isinstance(fields, dict):
                raise Problem(400, 'JSON 请求须为对象')
            return fields

    return ThreadingHTTPServer((host, port), Handler)


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f'http://{host}:{port}'
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def request_json(base, path, payload=None, *, timeout=5):
    headers = {'Accept': 'application/json'}
    data = None
    if payload is not None:
        data = dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    request = Request(base + path, data=data, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            try:
                data = json.load(error)
            except (ValueError, UnicodeError):
                raise Problem(error.code, '工作台拒绝请求') from None
        if not isinstance(data, dict):
            raise Problem(error.code, '工作台拒绝请求') from None
        message = data.pop('error', '工作台拒绝请求')
        raise Problem(error.code, message, **data) from None
    except (URLError, TimeoutError, OSError, ValueError, UnicodeError):
        raise Problem(503, '无法联络工作台或读取响应') from None
