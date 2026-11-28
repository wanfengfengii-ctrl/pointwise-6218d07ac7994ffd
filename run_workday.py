import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from dispatch.room import serve_room
from press.head_fixture import Head
from press.pages import serve_station
from press.resume import head_path_for
from workbench import Problem, database, dumps, read_seed, request_json, running
from workbench import FormParser, Problem, database, dumps, read_seed, request_json, running


@dataclass(frozen=True)
class Workday:
    state: Path

    @property
    def room_path(self):
        return self.state / 'room.sqlite3'

    def station_path(self, desk):
        return self.state / f'{desk}.sqlite3'

    def station(self, desk, port=0):
        return serve_station(self.station_path(desk), desk, self.room_path, port=port)

    def room(self, urls, port=0):
        return serve_room(self.room_path, urls, port=port)


@contextmanager
def open_workday(state, port=0):
    state.mkdir(parents=True, exist_ok=True)
    day = Workday(state)
    with ExitStack() as stack:
        stations = {}
        for offset, desk in enumerate(('north', 'south'), 1):
            station_port = port + offset if port else 0
            stations[desk] = stack.enter_context(running(day.station(desk, station_port)))
        room = stack.enter_context(running(day.room(stations, port)))
        yield room, stations


class RestartableWorkday:
    """演示用：保留端口，可单独重开某台或印房。"""

    def __init__(self, state):
        self.day = Workday(state)
        self.contexts = {}
        self.urls = {}

    def __enter__(self):
        self._start('north')
        self._start('south')
        self._start('room')
        return self

    def __exit__(self, *exc):
        for name in reversed(list(self.contexts)):
            self._stop(name)
        return False

    def _start(self, name, port=0):
        if name == 'room':
            server = self.day.room({desk: self.urls[desk] for desk in ('north', 'south')}, port)
        else:
            server = self.day.station(name, port)
        context = running(server)
        self.urls[name] = context.__enter__()
        self.contexts[name] = context

    def _stop(self, name):
        self.contexts.pop(name).__exit__(None, None, None)

    def restart(self, name):
        endpoint = self.urls[name]
        port = urlsplit(endpoint).port
        self._stop(name)
        self._start(name, port)
        if self.urls[name] != endpoint:
            raise RuntimeError('重开后端口应保持不变')

    @property
    def room(self):
        return self.urls['room']

    def station(self, desk):
        return self.urls[desk]


def _equal(actual, expected, label):
    if actual != expected:
        raise RuntimeError(f'{label}：应为 {expected!r}，实得 {actual!r}')


def _scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    _equal(actual, expected, case_id)
    _equal(downstream_actual, downstream_expected, case_id + ' 下游')
    print('POINTWISE_SCENARIO ' + dumps({
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }))


def demonstrate(room, stations):
    sample = read_seed()['draft']
    draft = request_json(room, '/draft', sample)
    preview = request_json(room, '/preview', {'revision_id': draft['revision_id'], 'paper_id': 'strip'})
    approval = request_json(room, '/approve', {'preview_id': preview['preview_id']})
    issued = request_json(room, '/issue', {'approval_id': approval['approval_id'], 'sheet_id': 'P01', 'desk': 'north'})
    expected_layers = [['Z'], ['Z', 'A']]
    actual_layers = [[layer['plate_id'] for layer in cell['layers']] for cell in preview['cells']]
    ordered = [[item['plate_id'], item['cells']] for item in issued['orders']]
    _scenario('v1', {'paper': 'strip', 'plates': sample['plates']}, expected_layers, actual_layers,
              [['Z', [[0, 0], [0, 1]]], ['A', [[0, 1]]]], ordered,
              ['proof/placement.py', 'proof/overprint.py', 'dispatch/orders.py'],
              '手算双格。左格仅靛色，右格按声明先靛后赭。')
    issue_id = issued['issue']['issue_id']
    desk = stations['north']
    load = request_json(desk, '/load', {'desk': 'north', 'issue_id': issue_id, 'sheet_id': 'P01'})['load']
    first, second = issued['orders']

    def press(order):
        return request_json(desk, '/press', {'load_id': load['load_id'], 'order_id': order['order_id']})

    first_receipt = press(first)
    second_receipt = press(second)
    initial = request_json(room, '/intake', {'receipt': first_receipt})['status']
    wanted = [{'plate_id': 'A', 'order_id': second['order_id'], 'cells': [[0, 1]]}]
    try:
        request_json(room, '/seal', {'issue_id': issue_id})
    except Problem as error:
        refusal = {'status': error.status, 'missing': error.details.get('missing')}
    else:
        raise RuntimeError('实收首色时不应产生签样')
    _scenario('v8', {'received_order': first['order_id'], 'issue_id': issue_id}, wanted, initial['missing'],
              {'status': 409, 'missing': wanted}, refusal,
              ['acceptance/coverage.py', 'acceptance/seal.py'], '按版号分开核算右格的两层。')
    ready = request_json(room, '/intake', {'receipt': second_receipt})['status']
    sealed = request_json(room, '/seal', {'issue_id': issue_id})
    looked_up = request_json(room, '/lookup?' + urlencode({'seal_id': sealed['seal_id']}))
    origins = [[p['plate_id'], p['row'], p['col'], p['desk'], p['order_id'], p['receipt_id']]
               for p in looked_up['coverage']['provenance']]
    expected_origins = [
        ['Z', 0, 0, 'north', first['order_id'], first_receipt['receipt_id']],
        ['Z', 0, 1, 'north', first['order_id'], first_receipt['receipt_id']],
        ['A', 0, 1, 'north', second['order_id'], second_receipt['receipt_id']],
    ]
    _equal(looked_up, sealed, '按签样号重领')
    _equal([line['text'] for line in looked_up['approval']['preview']['reading']],
           [line['text'] for line in sample['lines']], '签样阅读稿')
    _scenario('v4', {'sheet': 'P01', 'desk': 'north', 'issue_id': issue_id},
              [[1, 'Z'], [2, 'A']], [[r['actual_sequence'], r['plate_id']] for r in ready['received']],
              expected_origins, origins,
              ['press/impressions.py', 'acceptance/intake.py', 'acceptance/coverage.py', 'acceptance/archive.py'],
              '手列三项应收色格，原单号取自派单，首执号取自各次台端实压。')
    print(f"实纸 P01 已签样 {sealed['seal_id']}，首执 {first_receipt['receipt_id']}、{second_receipt['receipt_id']}。")


def _form(base, path, form_fields):
    request = Request(base + path, data=urlencode(form_fields).encode('utf-8'),
                      headers={'Accept': 'text/html', 'Content-Type': 'application/x-www-form-urlencoded'})
    with urlopen(request, timeout=5) as response:
        return response.read().decode('utf-8')


def _page(base, path):
    request = Request(base + path, headers={'Accept': 'text/html'})
    with urlopen(request, timeout=5) as response:
        return response.read().decode('utf-8')


def _issue_sheet(room, approval_id, sheet_id, desk='north'):
    return request_json(room, '/issue',
                        {'approval_id': approval_id, 'sheet_id': sheet_id, 'desk': desk})


def _pilot_commands(snapshot):
    return [(pulse['pulse_id'], pulse['cell'], pulse['command'], pulse['window'])
            for pulse in snapshot['pulses']]


def demonstrate_resume(workday, sheet_id, variant, approval_id):
    """走网页/HTTP 表单办理一张续印试点纸，演示迟到旧令的一种先后。"""
    desk = 'north'
    room = workday.room
    base = workday.station(desk)
    day = workday.day
    issued = _issue_sheet(room, approval_id, sheet_id)
    issue = issued['issue']
    issue_id = issue['issue_id']
    first, second = issued['orders']
    landing = _page(base, '/')
    self_check = FormParser(landing).find('/load')
    if 'mode' not in self_check['fields']:
        raise RuntimeError('续印试点装载表单缺少模式选项')
    load_fields = {'desk': desk, 'issue_id': issue_id, 'sheet_id': sheet_id, 'mode': 'resume'}
    loaded_page = _form(base, '/load', load_fields)
    load_id = FormParser(loaded_page).find('/press')['fields']['load_id']
    # 安排第一次下发在第一个目标后断压。
    with database(head_path_for(day.station_path(desk))) as head_db:
        Head(head_db).arm_cut(load_id, after=1, release_on_write=(variant == 1))
    press_fields = FormParser(loaded_page).find('/press')['fields']
    _form(base, '/press', press_fields)
    cut = request_json(base, '/receipt?' + urlencode(
        {'load_id': load_id, 'order_id': first['order_id']}))
    pressed_now = cut['progress'][0]
    _equal(pressed_now['pressed'], [[0, 0]], f'v{variant} 断压后只实压靛左')
    _equal(pressed_now['missing'], [[0, 1]], f'v{variant} 靛右留在途中')
    # 此时压赭色须 409 且不推动压头。
    try:
        request_json(base, '/press', {'load_id': load_id, 'order_id': second['order_id']})
    except Problem as error:
        _equal(error.status, 409, f'v{variant} 前色欠格拒压赭版')
    else:
        raise RuntimeError(f'v{variant}：前色未齐不应受理赭版')
    # 查装载和原据不加脉冲。
    before = _pilot_commands(_snapshot(day, desk, load_id))
    request_json(base, '/load?' + urlencode({'load_id': load_id}))
    request_json(base, '/receipt?' + urlencode({'load_id': load_id, 'order_id': first['order_id']}))
    _equal(_pilot_commands(_snapshot(day, desk, load_id)), before, f'v{variant} 查件不动压头')
    # 首次失答后重开印台再续办（同一装载、同一原单）。
    workday.restart(desk)
    base = workday.station(desk)
    request_json(base, '/press', {'load_id': load_id, 'order_id': first['order_id']})
    if variant == 2:
        with database(head_path_for(day.station_path(desk))) as head_db:
            Head(head_db).release(load_id)
    request_json(base, '/press', {'load_id': load_id, 'order_id': second['order_id']})
    completed = request_json(base, '/load?' + urlencode({'load_id': load_id}))
    _equal(completed['progress'][1]['missing'], [], f'v{variant} 赭右已实压')
    # 完成后重投同一实压表单，不添脉冲。
    request_json(base, '/press', {'load_id': load_id, 'order_id': second['order_id']})
    pulses = _pilot_commands(_snapshot(day, desk, load_id))
    expected_commands = ([f'{first["order_id"]}#1', f'{first["order_id"]}#1', f'{second["order_id"]}#1']
                         if variant == 1
                         else [f'{first["order_id"]}#1', f'{first["order_id"]}#2', f'{second["order_id"]}#1'])
    _equal([pulse[2] for pulse in pulses], expected_commands, f'v{variant} 实际指令归属')
    _equal([pulse[1] for pulse in pulses], [[0, 0], [0, 1], [0, 1]], f'v{variant} 实际落墨坐标')
    _equal([pulse[3] for pulse in pulses], [0, 0, 1], f'v{variant} 色版窗口先后')
    sequences = [pulse[0] for pulse in pulses]
    if sequences != sorted(sequences) or len(set(sequences)) != 3:
        raise RuntimeError(f'v{variant}：实压序须按落墨先后唯一递增，实得 {sequences}')
    # 逐格原据：乱序交验收（先赭右，再靛右，再靛左），重交只算一次，篡改 409。
    load_view = request_json(base, '/load?' + urlencode({'load_id': load_id}))
    receipt_ids = [rid for item in load_view['progress'] for rid in item['receipt_ids']]
    receipts = [request_json(base, '/receipt?' + urlencode({'receipt_id': rid})) for rid in receipt_ids]
    z_left = next(r for r in receipts if r['plate_id'] == 'Z' and r['cells'] == [[0, 0]])
    z_right = next(r for r in receipts if r['plate_id'] == 'Z' and r['cells'] == [[0, 1]])
    a_right = next(r for r in receipts if r['plate_id'] == 'A')
    request_json(room, '/intake', {'receipt': a_right})
    request_json(room, '/intake', {'receipt': z_right})
    waiting = request_json(room, '/status?' + urlencode({'issue_id': issue_id}))
    _equal(waiting['missing'],
           [{'plate_id': 'Z', 'order_id': first['order_id'], 'cells': [[0, 0]]}],
           f'v{variant} 乱序收件后只欠靛左')
    try:
        request_json(room, '/seal', {'issue_id': issue_id})
    except Problem as error:
        _equal(error.status, 409, f'v{variant} 欠格拒签')
    else:
        raise RuntimeError(f'v{variant}：欠格不应签样')
    duplicate = request_json(room, '/intake', {'receipt': a_right})
    _equal(len(duplicate['status']['received']), 2, f'v{variant} 重复交回只算一次')
    try:
        request_json(room, '/intake', {'receipt': {**a_right, 'command': 'FORGED#9'}})
    except Problem as error:
        _equal(error.status, 409, f'v{variant} 同号异文拒改账')
    else:
        raise RuntimeError(f'v{variant}：篡改指令必须拒收')
    request_json(room, '/intake', {'receipt': z_left})
    sealed = request_json(room, '/seal', {'issue_id': issue_id})
    looked = request_json(room, '/lookup?' + urlencode({'seal_id': sealed['seal_id']}))
    expected_provenance = [
        ('Z', 0, 0, first['order_id'], f'{first["order_id"]}#1'),
        ('Z', 0, 1, first['order_id'], expected_commands[1]),
        ('A', 0, 1, second['order_id'], f'{second["order_id"]}#1'),
    ]
    actual_provenance = [(p['plate_id'], p['row'], p['col'], p['order_id'], p['command'])
                         for p in looked['coverage']['provenance']]
    _equal(actual_provenance, expected_provenance, f'v{variant} 签样逐格原据')
    actual_sequences = [p['actual_sequence'] for p in looked['coverage']['provenance']]
    if actual_sequences != sorted(actual_sequences):
        raise RuntimeError(f'v{variant}：签样实压序须按落墨先后，实得 {actual_sequences}')
    print(f"续印试点 v{variant}（{sheet_id}）：3 次实压、欠格拒签、按号查样 {sealed['seal_id']} 完成。")
    print('  实际指令序列：' + '、'.join(f"{cell}->{command}" for _, cell, command, _ in pulses))


def _snapshot(day, desk, load_id):
    with database(head_path_for(day.station_path(desk))) as head_db:
        return Head(head_db).snapshot(load_id)


def main():
    parser = argparse.ArgumentParser(description='社区大字读物印房工作台')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('demo')
    serve = commands.add_parser('serve')
    serve.add_argument('--state', required=True, type=Path)
    serve.add_argument('--port', type=int, default=8765)
    options = parser.parse_args()
    if options.command == 'demo':
        with TemporaryDirectory(prefix='reading-print-') as directory:
            state = Path(directory)
            # 普通整版工作日：沿用原回归演示。
            with open_workday(state) as (room, stations):
                demonstrate(room, stations)
            # 续印试点：两种迟到旧令先后，走网页/HTTP 表单办理原纸。
            with RestartableWorkday(state) as workday:
                seed = read_seed()['draft']
                draft = request_json(workday.room, '/draft', seed)
                preview = request_json(workday.room, '/preview',
                                       {'revision_id': draft['revision_id'], 'paper_id': 'strip'})
                approval_id = request_json(workday.room, '/approve',
                                           {'preview_id': preview['preview_id']})['approval_id']
                demonstrate_resume(workday, 'P02', 1, approval_id)
                demonstrate_resume(workday, 'P03', 2, approval_id)
        return
    if not 1 <= options.port <= 65533:
        parser.error('印房端口须在 1 到 65533 之间，以便相邻端口供两台使用')
    try:
        with open_workday(options.state, options.port) as (room, stations):
            print(f"印房 {room} · 甲台 {stations['north']} · 乙台 {stations['south']}", flush=True)
            Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
