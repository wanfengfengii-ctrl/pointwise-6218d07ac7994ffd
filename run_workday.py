import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from urllib.parse import urlencode

from dispatch.room import serve_room
from press.pages import serve_station
from workbench import Problem, dumps, read_seed, request_json, running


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
            with open_workday(Path(directory)) as (room, stations):
                demonstrate(room, stations)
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
