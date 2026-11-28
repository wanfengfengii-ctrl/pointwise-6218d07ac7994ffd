import json

from tests.fixtures import FormParser, WorkdayTest
from workbench import database
from press.resume import head_path_for


class ResumePilotTests(WorkdayTest):
    def _resume_issue(self, sheet_id='P01'):
        issued = self.issue(sheet_id=sheet_id)
        issue = issued['issue']
        load_response = self.call(issue['desk'], '/load', status=201, payload={
            key: issue[key] for key in ('desk', 'issue_id', 'sheet_id')} | {'mode': 'resume'})
        return issued, load_response

    def _dot_receipts(self, desk, load_id):
        response = self.call(desk, '/load', query={'load_id': load_id})
        ids = [receipt_id for item in response['progress'] for receipt_id in item['receipt_ids']]
        return [self.call(desk, '/receipt', query={'receipt_id': receipt_id}) for receipt_id in ids]

    def _finish(self, issued, load_id, variant):
        desk = issued['issue']['desk']
        first, second = issued['orders']
        self.arm_cut(desk, load_id, after=1, release_on_write=(variant == 1))
        cut = self.call(desk, '/press', payload={'load_id': load_id, 'order_id': first['order_id']})
        self.assertEqual([item['pressed'] for item in cut['progress']],
                         [[[0, 0]], []])
        self.assertEqual(cut['progress'][0]['missing'], [[0, 1]])
        # 前色未齐，压下一色须拒绝且不推进压头。
        self.call(desk, '/press', status=409,
                  payload={'load_id': load_id, 'order_id': second['order_id']})
        # 查询不增加脉冲。
        before = self.head_pulses(desk, load_id)
        self.call(desk, '/load', query={'load_id': load_id})
        self.call(desk, '/receipt', query={'load_id': load_id, 'order_id': first['order_id']})
        self.assertEqual(self.head_pulses(desk, load_id), before)
        # 不等待旧令答复，用同一装载同一原单续办。
        self.call(desk, '/press', payload={'load_id': load_id, 'order_id': first['order_id']})
        if variant == 2:
            self.assertEqual(self.release_head(desk, load_id), [])
        self.call(desk, '/press', payload={'load_id': load_id, 'order_id': second['order_id']})
        return first, second

    def _assert_three_pulses(self, desk, load_id, variant):
        pulses = self.head_pulses(desk, load_id)
        self.assertEqual([pulse['cell'] for pulse in pulses], [[0, 0], [0, 1], [0, 1]])
        self.assertEqual([pulse['window'] for pulse in pulses], [0, 0, 1])
        if variant == 1:
            self.assertEqual([pulse['command'] for pulse in pulses],
                             ['I-1.1#1', 'I-1.1#1', 'I-1.2#1'])
        else:
            self.assertEqual([pulse['command'] for pulse in pulses],
                             ['I-1.1#1', 'I-1.1#2', 'I-1.2#1'])

    def test_mode_is_fixed_and_conflict_returns_409(self):
        issued = self.issue()
        issue = issued['issue']
        payload = {key: issue[key] for key in ('desk', 'issue_id', 'sheet_id')}
        pilot = self.call('north', '/load', status=201, payload=payload | {'mode': 'resume'})
        self.assertEqual(pilot['mode'], 'resume')
        self.assertEqual([item['missing'] for item in pilot['progress']],
                         [[[0, 0], [0, 1]], [[0, 1]]])
        # 重投未指定模式复领原装载。
        reloaded = self.call('north', '/load', status=201, payload=payload)
        self.assertEqual(reloaded['load'], pilot['load'])
        self.assertEqual(reloaded['mode'], 'resume')
        # 显式要求变更模式返回 409，账不动。
        baseline = self.counts('north')
        error = self.call('north', '/load', status=409, payload=payload | {'mode': 'whole'})
        self.assertEqual(error['fixed_mode'], 'resume')
        self.assertEqual(self.counts('north'), baseline)
        # 非法模式 422。
        self.call('north', '/load', status=422, payload=payload | {'mode': 'mystery'})

    def test_default_load_keeps_whole_plate_behaviour(self):
        issued = self.issue()
        load = self.load(issued)
        response = self.call('north', '/load', query={'load_id': load['load_id']})
        self.assertNotIn('progress', response)
        self.assertEqual(response['mode'], 'whole')
        receipts = [self.deferred_press(load, order)() for order in issued['orders']]
        self.assertEqual([receipt['cells'] for receipt in receipts],
                         [[[0, 0], [0, 1]], [[0, 1]]])
        self.assertNotIn('kind', receipts[0])

    def test_variant_one_old_command_arrives_before_resume_write(self):
        issued, load_response = self._resume_issue('P01')
        load_id = load_response['load']['load_id']
        self._finish(issued, load_id, variant=1)
        self._assert_three_pulses('north', load_id, variant=1)
        # 完成后重投同一表单，不添脉冲。
        for order in issued['orders']:
            again = self.call('north', '/press',
                              payload={'load_id': load_id, 'order_id': order['order_id']})
            self.assertTrue(all(not item['missing'] for item in again['progress']))
        self.assertEqual(len(self.head_pulses('north', load_id)), 3)

    def test_variant_two_held_remainder_releases_after_ochre(self):
        issued, load_response = self._resume_issue('P02')
        load_id = load_response['load']['load_id']
        self._finish(issued, load_id, variant=2)
        self._assert_three_pulses('north', load_id, variant=2)

    def test_dot_receipts_are_fixed_one_cell_and_survive_restart(self):
        issued, load_response = self._resume_issue('P01')
        load_id = load_response['load']['load_id']
        self._finish(issued, load_id, variant=2)
        receipts = self._dot_receipts('north', load_id)
        self.assertEqual([r['kind'] for r in receipts], ['dot'] * 3)
        self.assertTrue(all(len(r['cells']) == 1 for r in receipts))
        self.assertEqual([r['actual_sequence'] for r in receipts], [1, 2, 3])
        self.assertEqual([(r['plate_id'], tuple(r['cells'][0]), r['command']) for r in receipts],
                         [('Z', (0, 0), 'I-1.1#1'), ('Z', (0, 1), 'I-1.1#2'),
                          ('A', (0, 1), 'I-1.2#1')])
        before = {r['receipt_id']: r for r in receipts}
        self.reopen('north')
        after = {r['receipt_id']: r for r in self._dot_receipts('north', load_id)}
        self.assertEqual(before, after)
        # 无此格据返回 404。
        self.call('north', '/receipt', status=404,
                  query={'receipt_id': 'RC-DOT-LD-north-I-1-P999'})

    def test_acceptance_out_of_order_duplicates_and_conflicts(self):
        issued, load_response = self._resume_issue('P01')
        load_id = load_response['load']['load_id']
        first, second = self._finish(issued, load_id, variant=2)
        receipts = self._dot_receipts('north', load_id)
        z_left = next(r for r in receipts if r['plate_id'] == 'Z' and r['cells'] == [[0, 0]])
        z_right = next(r for r in receipts if r['plate_id'] == 'Z' and r['cells'] == [[0, 1]])
        a_right = next(r for r in receipts if r['plate_id'] == 'A')
        issue_id = issued['issue']['issue_id']
        # 乱序：先赭右，再靛右，只欠靛左且拒签。
        self.intake(a_right)
        self.intake(z_right)
        status = self.call('room', '/status', query={'issue_id': issue_id})
        self.assertEqual(status['missing'],
                         [{'plate_id': 'Z', 'order_id': first['order_id'], 'cells': [[0, 0]]}])
        refusal = self.seal(issued, status=409)
        self.assertEqual(refusal['missing'], status['missing'])
        # 重复交回只算一次。
        duplicate = self.intake(a_right)
        self.assertEqual(len(duplicate['status']['received']), 2)
        # 同号异文（改指令、改归属）一律 409，原账不动。
        baseline = self.counts('room')
        self.intake({**a_right, 'command': 'FORGED#9'}, status=409)
        self.intake({**z_left, 'desk': 'south'}, status=409)
        self.intake({**z_left, 'cells': [[0, 1]]}, status=409)
        self.intake({**a_right, 'receipt_id': a_right['receipt_id'] + '-x'}, status=409)
        self.assertEqual(self.counts('room'), baseline)
        # 整版首执与逐格试点互不混入。
        whole = {k: v for k, v in a_right.items() if k != 'kind' and k != 'command'}
        whole['receipt_id'] = f"RC-north-{second['order_id']}"
        whole['cells'] = second['cells']
        whole['actual_sequence'] = second['ordinal']
        self.intake(whole, status=409)
        # 补齐后签样，provenance 固定原单、指令和实压序。
        self.intake(z_left)
        sealed = self.seal(issued)
        provenance = [(p['plate_id'], p['row'], p['col'], p['order_id'],
                       p['actual_sequence'], p['command'], p['receipt_id'])
                      for p in sealed['coverage']['provenance']]
        self.assertEqual(provenance, [
            ('Z', 0, 0, first['order_id'], 1, 'I-1.1#1', z_left['receipt_id']),
            ('Z', 0, 1, first['order_id'], 2, 'I-1.1#2', z_right['receipt_id']),
            ('A', 0, 1, second['order_id'], 3, 'I-1.2#1', a_right['receipt_id']),
        ])
        # 重开后按号查回，冻结稿源仍在。
        self.reopen('room')
        looked = self.call('room', '/lookup', query={'seal_id': sealed['seal_id']})
        self.assertEqual(looked, sealed)
        origins = looked['approval']['preview']['cells'][1]['layers']
        self.assertEqual([layer['plate_id'] for layer in origins], ['Z', 'A'])
        self.assertTrue(all(layer['origins'] for layer in origins))

    def test_head_fixture_uses_independent_sqlite_file(self):
        issued = self.issue()
        self.resume_load(issued)
        head_file = self.day.state / 'north-head.sqlite3'
        self.assertTrue(head_file.exists())
        self.assertNotEqual(str(head_file), str(self.day.station_path('north')))
        with database(head_file, 'ro') as db:
            row = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='pulses'").fetchone()
            self.assertIsNotNone(row)
            # 夹具只记原始坐标、窗口、脉冲，无色版及原单状态。
            columns = {item['name'] for item in db.execute('PRAGMA table_info(pulses)')}
            self.assertEqual(columns, {'pulse_id', 'carrier', 'window', 'command', 'row', 'col'})

    def test_dot_conflicts_leave_ledger_untouched(self):
        issued, load_response = self._resume_issue('P01')
        load_id = load_response['load']['load_id']
        self._finish(issued, load_id, variant=1)
        receipts = self._dot_receipts('north', load_id)
        z_left = next(r for r in receipts if r['plate_id'] == 'Z' and r['cells'] == [[0, 0]])
        # 错格：把靛左格据改成右格，落在同版另一格，台端无对应原据 -> 409。
        baseline = self.counts('room')
        self.intake({**z_left, 'cells': [[0, 1]]}, status=409)
        # 错单：指向不存在的原单。
        self.intake({**z_left, 'order_id': 'I-1.9'}, status=409)
        # 错纸/错源：批准号不一致。
        self.intake({**z_left, 'approval_id': 'A-999'}, status=409)
        self.assertEqual(self.counts('room'), baseline)
        # 合法件仍可入账。
        self.assertEqual(self.intake(z_left)['record']['receipt'], z_left)

    def test_browser_forms_drive_resume_pilot(self):
        issued = self.issue(sheet_id='P03')
        issue = issued['issue']
        landing = self.call('north', '/', html=True, query={'issue_id': issue['issue_id'], 'sheet_id': 'P03'})
        load_form = FormParser(landing).find('/load')
        self.assertIn('mode', load_form['fields'])
        loaded = self.call('north', '/load', status=201, form={
            **load_form['fields'], 'mode': 'resume'})
        self.assertIn('续印试点', loaded)
        load_id = FormParser(loaded).find('/press')['fields']['load_id']
        self.arm_cut('north', load_id, after=1)
        first_press = self.call('north', '/press', html=True,
                                form=FormParser(loaded).find('/press')['fields'])
        self.assertIn('待补', first_press)
        # 续办表单可继续同一原单。
        resumed = self.call('north', '/press', html=True,
                            form=FormParser(first_press).find('/press')['fields'])
        self.assertIn('查件', resumed)
        self.release_head('north', load_id)
        load_page = self.call('north', '/load', html=True, query={'load_id': load_id})
        second_form = FormParser(load_page).find_all('/press')[-1]['fields']
        second_press = self.call('north', '/press', html=True, form=second_form)
        self.assertIn('查件', second_press)
        # 网页格据可粘到验收表单。
        receipts = self._dot_receipts('north', load_id)
        for receipt in receipts:
            page = self.call('room', '/intake', html=True,
                             form={'receipt': json.dumps(receipt, ensure_ascii=False)})
            self.assertIn(receipt['receipt_id'], page)
        status_page = self.call('room', '/status', html=True,
                                query={'issue_id': issue['issue_id']})
        seal_page = self.call('room', '/seal', html=True,
                              form=FormParser(status_page).find('/seal')['fields'])
        self.assertIn('指令', seal_page)
        self.assertIn('逐格实压原据', seal_page)
