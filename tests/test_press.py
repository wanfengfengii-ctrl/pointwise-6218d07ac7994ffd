from copy import deepcopy
from urllib.parse import urlsplit

from tests.fixtures import ResponseLost, WorkdayTest


class PressTests(WorkdayTest):
    def test_two_plates_on_one_sheet(self):
        issued = self.issue()
        first, second = self.receipts(issued)
        self.assertEqual([(r['plate_id'], r['actual_sequence'], r['cells']) for r in (first, second)],
                         [('Z', 1, [[0, 0], [0, 1]]), ('A', 2, [[0, 1]])])
        for receipt, order in zip((first, second), issued['orders']):
            self.assertEqual(receipt['order_id'], order['order_id'])
            self.assertEqual((receipt['sheet_id'], receipt['desk']), ('P01', 'north'))
            self.intake(receipt)
        status = self.status(issued)
        self.assertEqual(status['received'], [first, second])
        self.assertTrue(status['ready'])
        self.assertEqual(status['missing'], [])
        self.assertEqual([(p['plate_id'], p['col'], p['receipt_id']) for p in status['provenance']],
                         [('Z', 0, first['receipt_id']), ('Z', 1, first['receipt_id']), ('A', 1, second['receipt_id'])])
        self.assertEqual(self.counts('north')['impressions'], 2)

    def test_fixed_orders_survive_new_revision(self):
        approval = self.approved()
        changed = deepcopy(self.seed['draft'])
        changed['plates'][0]['dots'].pop()
        changed['plates'][1]['dots'][0]['target'] = [0, 0]
        self.draft(changed)
        issued = self.issue(approval)
        orders = issued['orders']
        self.assertEqual([(o['plate_id'], o['ordinal'], o['cells']) for o in orders],
                         [('Z', 1, [[0, 0], [0, 1]]), ('A', 2, [[0, 1]])])
        load = self.load(issued)
        again = self.load(issued)
        self.assertEqual(load, again)
        page = self.call('north', '/load', query={'load_id': load['load_id']})
        self.assertEqual(page['orders'], orders)
        self.assertEqual(self.counts('north')['loads'], 1)

    def test_duplicate_sheet_is_rejected_across_desks(self):
        approval = self.approved()
        issued = self.issue(approval)
        counts = self.counts('room')
        for desk in ('south', 'north'):
            error = self.call('room', '/issue', status=409,
                              payload={'approval_id': approval['approval_id'], 'sheet_id': 'P01', 'desk': desk})
            self.assertEqual(error['issue_id'], issued['issue']['issue_id'])
            self.assertEqual(error['desk'], 'north')
        self.assertEqual(self.counts('room'), counts)
        self.assertEqual(self.counts('south')['loads'], 0)
        self.assertEqual(len(self.receipts(issued)), 2)

    def test_empty_job_cannot_take_paper(self):
        data = deepcopy(self.seed['draft'])
        for plate in data['plates']:
            plate['dots'] = []
        approval = self.approved(data=data)
        self.assertTrue(all(not cell['layers'] for cell in approval['preview']['cells']))
        baseline = self.counts('room')
        self.call('room', '/issue', status=422,
                  payload={'approval_id': approval['approval_id'], 'sheet_id': 'P01', 'desk': 'north'})
        self.assertEqual(self.counts('room'), baseline)
        self.issue()

    def test_two_desks_complete_separate_sheets(self):
        approval = self.approved()
        sealed = []
        for desk, sheet_id in (('north', 'P01'), ('south', 'P02')):
            issued = self.issue(approval, desk=desk, sheet_id=sheet_id)
            for receipt in self.receipts(issued):
                self.assertEqual(receipt['desk'], desk)
                self.assertEqual(receipt['sheet_id'], sheet_id)
                self.intake(receipt)
            sample = self.seal(issued)
            self.assertEqual({p['desk'] for p in sample['coverage']['provenance']}, {desk})
            sealed.append(sample['seal_id'])
        self.assertNotEqual(*sealed)
        self.assertEqual(self.counts('north')['impressions'], 2)
        self.assertEqual(self.counts('south')['impressions'], 2)

    def test_wrong_desk(self):
        issued = self.issue()
        issue_id = issued['issue']['issue_id']
        before = self.counts('south')
        self.call('south', '/load', status=409, payload={'desk': 'south', 'issue_id': issue_id, 'sheet_id': 'P01'})
        load = self.load(issued)
        self.call('south', '/press', status=409,
                  payload={'load_id': load['load_id'], 'order_id': issued['orders'][0]['order_id']})
        self.assertEqual(self.counts('south'), before)
        self.assertEqual(self.deferred_press(load, issued['orders'][0])()['desk'], 'north')

    def test_load_binding_rejects_wrong_paper_and_cross_load_order(self):
        approval = self.approved()
        one = self.issue(approval)
        two = self.issue(approval, sheet_id='P02')
        before = self.counts('north')
        self.call('north', '/load', status=409,
                  payload={'desk': 'north', 'issue_id': one['issue']['issue_id'], 'sheet_id': 'P02'})
        self.call('north', '/load', status=409,
                  payload={'desk': 'south', 'issue_id': one['issue']['issue_id'], 'sheet_id': 'P01'})
        self.assertEqual(self.counts('north'), before)
        load_one, load_two = self.load(one), self.load(two)
        first = self.deferred_press(load_one, one['orders'][0])()
        self.call('north', '/press', status=409,
                  payload={'load_id': load_two['load_id'], 'order_id': first['order_id']})
        self.assertEqual(self.counts('north')['impressions'], 1)

    def test_second_colour_cannot_go_first(self):
        issued = self.issue()
        load = self.load(issued)
        first, second = issued['orders']
        error = self.call('north', '/press', status=409,
                          payload={'load_id': load['load_id'], 'order_id': second['order_id']})
        self.assertEqual(error['next_order'], first['order_id'])
        self.assertEqual(self.counts('north')['impressions'], 0)
        self.call('north', '/receipt', status=404, query={'load_id': load['load_id'], 'order_id': second['order_id']})
        self.assertEqual(self.deferred_press(load, first)()['actual_sequence'], 1)
        self.assertEqual(self.deferred_press(load, second)()['actual_sequence'], 2)

    def test_replay_after_restart(self):
        issued = self.issue()
        load = self.load(issued)
        first, second = issued['orders']
        deliver = self.deferred_press(load, first)
        with self.assertRaises(ResponseLost):
            self.lose_response(deliver)
        query = {'load_id': load['load_id'], 'order_id': first['order_id']}
        original = self.call('north', '/receipt', query=query)
        self.assertEqual(original['cells'], [[0, 0], [0, 1]])
        self.assertEqual(original['actual_sequence'], 1)
        self.reopen('north')
        self.assertEqual(deliver(), original)
        self.assertEqual(self.counts('north')['impressions'], 1)
        self.deferred_press(load, second)()
        self.assertEqual(deliver(), original)
        self.assertEqual(self.call('north', '/receipt', query={'receipt_id': original['receipt_id']}), original)
        self.assertEqual(self.counts('north')['impressions'], 2)
        self.assertEqual(self.status(issued)['received'], [])
        self.assertEqual(self.intake(original)['record']['receipt'], original)

    def test_request_held_before_commit_leaves_no_receipt(self):
        issued = self.issue()
        load = self.load(issued)
        first = issued['orders'][0]
        delayed = self.deferred_press(load, first)
        self.call('north', '/receipt', status=404, query={'load_id': load['load_id'], 'order_id': first['order_id']})
        self.assertEqual(self.counts('north')['impressions'], 0)
        port = urlsplit(self.urls['room']).port
        self.stop('room')
        receipt = delayed()
        self.assertEqual(receipt['order_id'], first['order_id'])
        self.assertEqual(self.counts('north')['impressions'], 1)
        self.start('room', port)
        self.assertEqual(self.status(issued)['received'], [])
        self.assertEqual(self.intake(receipt)['status']['received'], [receipt])
