from copy import deepcopy

from tests.fixtures import WorkdayTest


class AcceptanceTests(WorkdayTest):
    def test_receipt_with_wrong_cells(self):
        approval = self.approved('wide')
        issued = self.issue(approval, sheet_id='W01')
        first, _ = self.receipts(issued)
        before = self.status(issued)
        forged = {**first, 'cells': [[0, 0], [0, 2]]}
        self.assertEqual(len(forged['cells']), len(first['cells']))
        self.intake(forged, status=409)
        self.assertEqual(self.status(issued), before)
        self.assertEqual(self.counts('room')['intake'], 0)
        self.assertEqual(self.intake(first)['record']['receipt'], first)

    def test_receipt_requires_original_station_record(self):
        issued = self.issue()
        first, _ = self.receipts(issued)
        self.intake({**first, 'receipt_id': first['receipt_id'] + '-unknown'}, status=409)
        self.intake({**first, 'actual_sequence': 2}, status=409)
        self.intake({**first, 'desk': 'south'}, status=409)
        self.intake({**first, 'load_id': 'unrelated-load'}, status=409)
        self.assertEqual(self.counts('room')['intake'], 0)
        self.assertEqual(self.intake(first)['status']['received'], [first])

    def test_duplicate_intake_and_same_identifier_different_payload(self):
        issued = self.issue()
        first, second = self.receipts(issued)
        initial = self.intake(first)
        self.assertEqual(self.intake({**first, 'cells': [[0, 1], [0, 0]]}), initial)
        self.intake({**first, 'cells': [[0, 0]]}, status=409)
        self.assertEqual(self.status(issued), initial['status'])
        self.assertEqual(self.counts('room')['intake'], 1)
        after = self.intake(second)['status']
        self.assertEqual(self.intake(first), {'record': initial['record'], 'status': after})
        self.assertEqual(self.counts('room')['intake'], 2)

    def test_reversed_delivery_uses_actual_impression_sequence(self):
        issued = self.issue()
        first, second = self.receipts(issued)
        waiting = self.intake(second)['status']
        self.assertEqual(waiting['received'], [second])
        self.assertEqual(waiting['missing'], [{'plate_id': 'Z', 'order_id': first['order_id'], 'cells': [[0, 0], [0, 1]]}])
        self.assertFalse(waiting['ready'])
        self.assertTrue(waiting['sequence_valid'])
        complete = self.intake(first)['status']
        self.assertEqual(complete['received'], [first, second])
        self.assertTrue(complete['ready'])
        self.assertEqual(self.seal(issued)['coverage'], complete)

    def test_missing_second_colour(self):
        issued = self.issue()
        first, second = self.receipts(issued)
        self.intake(first)
        wanted = [{'plate_id': 'A', 'order_id': second['order_id'], 'cells': [[0, 1]]}]
        current = self.status(issued)
        self.assertEqual(current['missing'], wanted)
        self.assertFalse(current['ready'])
        refusal = self.seal(issued, status=409)
        self.assertEqual(refusal['missing'], wanted)
        self.assertEqual(self.counts('room')['seals'], 0)
        self.intake(second)
        sealed = self.seal(issued)
        self.assertEqual(sealed['coverage']['missing'], [])
        self.assertEqual([(x['plate_id'], x['col'], x['receipt_id']) for x in sealed['coverage']['provenance']],
                         [('Z', 0, first['receipt_id']), ('Z', 1, first['receipt_id']), ('A', 1, second['receipt_id'])])

    def test_empty_layer_does_not_require_an_impression(self):
        data = deepcopy(self.seed['draft'])
        data['plates'][0]['dots'] = []
        issued = self.issue(self.approved(data=data))
        self.assertEqual([order['plate_id'] for order in issued['orders']], ['A'])
        self.assertEqual([item['plate_id'] for item in self.status(issued)['missing']], ['A'])
        only, = self.receipts(issued)
        self.intake(only)
        sealed = self.seal(issued)
        self.assertEqual([plate['plate_id'] for plate in sealed['approval']['preview']['plates']], ['Z', 'A'])
        self.assertEqual(sealed['coverage']['missing'], [])
        self.assertEqual([(p['plate_id'], p['col']) for p in sealed['coverage']['provenance']], [('A', 1)])
        self.assertEqual(self.counts('north')['impressions'], 1)

    def test_historical_copy(self):
        issued = self.issue()
        first, second = self.receipts(issued)
        for receipt in (first, second):
            self.intake(receipt)
        sealed = self.seal(issued)
        seal_id = sealed['seal_id']
        self.assertEqual(self.call('room', '/lookup', query={'seal_id': seal_id}), sealed)
        updated = deepcopy(self.seed['draft'])
        updated['lines'][0]['text'] = '今晚一起朗读。'
        updated['plates'][0]['dots'].pop()
        self.draft(updated)
        self.reopen('north')
        self.reopen('room')
        original = self.call('room', '/lookup', query={'seal_id': seal_id})
        self.assertEqual(original, sealed)
        self.assertEqual(original['approval']['preview']['reading'][0]['text'], '春风翻开大字书。')
        self.assertEqual([p['plate_id'] for p in original['approval']['preview']['plates']], ['Z', 'A'])
        self.assertEqual([(p['desk'], p['order_id'], p['receipt_id']) for p in original['coverage']['provenance']],
                         [('north', first['order_id'], first['receipt_id']),
                          ('north', first['order_id'], first['receipt_id']),
                          ('north', second['order_id'], second['receipt_id'])])
        self.assertEqual(self.seal(issued), sealed)
        self.call('room', '/lookup', status=404, query={'seal_id': 'S-I-999'})
        self.call('room', '/status', status=404, query={'issue_id': 'I-999'})
