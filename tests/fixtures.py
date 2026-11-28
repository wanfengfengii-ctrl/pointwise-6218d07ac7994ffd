from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from run_workday import Workday
from workbench import FormParser, database, read_seed, running
from press.head_fixture import Head
from press.resume import head_path_for


class ResponseLost(Exception):
    pass


class WorkdayTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='reading-print-test-')
        self.addCleanup(temp.cleanup)
        self.day = Workday(Path(temp.name))
        self.seed = read_seed()
        self.servers = {}
        self.urls = {}
        self.addCleanup(self.stop_servers)
        for desk in ('north', 'south'):
            self.start(desk)
        self.start('room')

    def start(self, name, port=0):
        if name == 'room':
            stations = {desk: self.urls[desk] for desk in ('north', 'south')}
            server = self.day.room(stations, port)
        else:
            server = self.day.station(name, port)
        context = running(server)
        self.urls[name] = context.__enter__()
        self.servers[name] = context

    def stop(self, name):
        context = self.servers.pop(name)
        context.__exit__(None, None, None)

    def stop_servers(self):
        for name in reversed(list(self.servers)):
            self.stop(name)

    def reopen(self, name):
        endpoint = self.urls[name]
        self.stop(name)
        self.start(name, urlsplit(endpoint).port)
        self.assertEqual(endpoint, self.urls[name])

    def transport(self, name, path, *, payload=None, form=None, query=None, html=False):
        headers = {'Accept': 'text/html' if html or form is not None else 'application/json'}
        data = None
        if form is not None:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
            data = urlencode(form).encode('utf-8')
        elif payload is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        if query is not None:
            path += '?' + urlencode(query)
        request = Request(self.urls[name] + path, data=data, headers=headers)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            mime = response.headers.get_content_type()
            body = response.read().decode('utf-8')
            if mime == 'application/json':
                return response.code, json.loads(body)
            self.assertEqual(mime, 'text/html')
            return response.code, body

    def call(self, name, path, *, status=200, **fields):
        code, result = self.transport(name, path, **fields)
        self.assertEqual(code, status, result)
        return result

    def counts(self, name):
        if name == 'room':
            path = self.day.room_path
            tables = ('initialized', 'sources', 'paper_types', 'sheet_cards', 'revisions',
                      'previews', 'approvals', 'issues', 'orders', 'intake', 'seals')
        else:
            path = self.day.station_path(name)
            tables = ('loads', 'loaded_orders', 'impressions')
        with database(path, 'ro') as db:
            return {table: db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in tables}

    def draft(self, data=None):
        return self.call('room', '/draft', status=201,
                         payload=deepcopy(self.seed['draft']) if data is None else data)

    def preview(self, revision_id, paper_id='strip'):
        return self.call('room', '/preview', status=201, payload={'revision_id': revision_id, 'paper_id': paper_id})

    def approved(self, paper_id='strip', data=None):
        revision = self.draft(data)
        preview = self.preview(revision['revision_id'], paper_id)
        return self.call('room', '/approve', status=201, payload={'preview_id': preview['preview_id']})

    def issue(self, approved=None, *, desk='north', sheet_id='P01'):
        approval_id = (self.approved() if approved is None else approved)['approval_id']
        return self.call('room', '/issue', status=201,
                         payload={'approval_id': approval_id, 'desk': desk, 'sheet_id': sheet_id})

    def load(self, issued):
        issue = issued['issue']
        return self.call(issue['desk'], '/load', status=201,
                         payload={key: issue[key] for key in ('desk', 'issue_id', 'sheet_id')})['load']

    def deferred_press(self, load, order):
        desk = load['desk']
        fields = {'load_id': load['load_id'], 'order_id': order['order_id']}
        return lambda: self.call(desk, '/press', payload=fields)

    def lose_response(self, deliver):
        deliver()
        raise ResponseLost('台端提交后的应答未交给操作员')

    def receipts(self, issued):
        load = self.load(issued)
        return [self.deferred_press(load, order)() for order in issued['orders']]

    def intake(self, receipt, status=200):
        return self.call('room', '/intake', status=status, payload={'receipt': receipt})

    def status(self, issued):
        return self.call('room', '/status', query={'issue_id': issued['issue']['issue_id']})

    def seal(self, issued, status=200):
        return self.call('room', '/seal', status=status, payload={'issue_id': issued['issue']['issue_id']})

    def head_path(self, desk):
        return head_path_for(self.day.station_path(desk))

    def head(self, desk):
        return database(self.head_path(desk), 'rw')

    def resume_load(self, issued, *, mode='resume'):
        issue = issued['issue']
        return self.call(issue['desk'], '/load', status=201,
                         payload={key: issue[key] for key in ('desk', 'issue_id', 'sheet_id')}
                         | {'mode': mode})

    def arm_cut(self, desk, load_id, *, after=1, release_on_write=False):
        with self.head(desk) as db:
            Head(db).arm_cut(load_id, after=after, release_on_write=release_on_write)

    def release_head(self, desk, load_id):
        with self.head(desk) as db:
            return Head(db).release(load_id)

    def head_pulses(self, desk, load_id):
        with self.head(desk) as db:
            return Head(db).snapshot(load_id)['pulses']
