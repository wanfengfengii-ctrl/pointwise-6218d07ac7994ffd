from copy import deepcopy

from tests.fixtures import FormParser, WorkdayTest


class ProofTests(WorkdayTest):
    def test_overprint_a_and_b(self):
        revision = self.draft()
        preview = self.preview(revision['revision_id'])
        origin_z0 = {'source_id': 'READ-01', 'line': 1, 'original': [0, 0]}
        origin_z1 = {'source_id': 'READ-01', 'line': 1, 'original': [0, 1]}
        origin_a = {'source_id': 'NOTE-02', 'line': 2, 'original': [0, 0]}
        self.assertEqual(preview['cells'], [
            {'row': 0, 'col': 0, 'layers': [{'plate_id': 'Z', 'origins': [origin_z0]}]},
            {'row': 0, 'col': 1, 'layers': [{'plate_id': 'Z', 'origins': [origin_z1]},
                                            {'plate_id': 'A', 'origins': [origin_a]}]},
        ])
        self.assertEqual([s['source_id'] for s in preview['sources']], ['READ-01', 'NOTE-02'])
        self.assertEqual(preview['reading'][1]['text'], '午后一起读。')
        wide = self.preview(revision['revision_id'], 'wide')
        self.assertEqual(wide['cells'][-1], {'row': 0, 'col': 2, 'layers': []})
        approval = self.call('room', '/approve', status=201, payload={'preview_id': preview['preview_id']})
        self.assertEqual(approval['preview'], preview)
        issued = self.issue(approval)
        self.assertEqual([(order['plate_id'], order['cells']) for order in issued['orders']],
                         [('Z', [[0, 0], [0, 1]]), ('A', [[0, 1]])])

    def test_plate_sequence_survives_approval(self):
        approval = self.approved()
        result = self.call('room', '/approval', query={'approval_id': approval['approval_id']})
        self.assertEqual(result, approval)
        self.assertEqual([plate['plate_id'] for plate in result['preview']['plates']], ['Z', 'A'])
        self.assertEqual([layer['plate_id'] for layer in result['preview']['cells'][1]['layers']], ['Z', 'A'])
        self.assertEqual([l['origins'][0]['source_id'] for l in result['preview']['cells'][1]['layers']],
                         ['READ-01', 'NOTE-02'])

    def test_plate_outside_paper(self):
        first = self.draft()
        valid = self.preview(first['revision_id'])
        self.assertEqual(valid['cells'][1]['col'], 1)
        data = deepcopy(self.seed['draft'])
        data['plates'][1]['dots'][0]['target'] = [0, 2]
        revision = self.draft(data)
        counts = self.counts('room')
        error = self.call('room', '/preview', status=422,
                          payload={'revision_id': revision['revision_id'], 'paper_id': 'strip'})
        self.assertEqual((error['plate_id'], error['target']), ('A', [0, 2]))
        self.assertEqual(self.counts('room'), counts)
        wider = self.preview(revision['revision_id'], 'wide')
        self.assertEqual(wider['cells'][2]['layers'][0]['plate_id'], 'A')
        self.call('room', '/preview', status=404, payload={'revision_id': 'R-999', 'paper_id': 'strip'})

    def test_draft_rejects_invalid_source_or_grid_atomically(self):
        original = self.draft()
        baseline = self.counts('room')
        for case in ('source', 'bool-coordinate', 'original-edge', 'mapping', 'missing-plate'):
            with self.subTest(case=case):
                data = deepcopy(self.seed['draft'])
                if case == 'source':
                    data['lines'][0]['source_id'] = 'UNKNOWN'
                elif case == 'bool-coordinate':
                    data['plates'][0]['dots'][0]['target'] = [False, 0]
                elif case == 'original-edge':
                    data['plates'][0]['dots'][0]['original'] = [0, 2]
                elif case == 'mapping':
                    data['plates'][0]['dots'][0]['line'] = 3
                else:
                    data['plates'].pop()
                self.call('room', '/draft', status=422, payload=data)
                self.assertEqual(self.counts('room'), baseline)
                self.assertEqual(self.call('room', '/draft')['revision'], original)

    def test_explicit_empty_layer_is_visible_and_has_no_order(self):
        data = deepcopy(self.seed['draft'])
        data['plates'][0]['dots'] = []
        approval = self.approved(data=data)
        self.assertEqual([plate['plate_id'] for plate in approval['preview']['plates']], ['Z', 'A'])
        self.assertEqual(approval['preview']['cells'][0]['layers'], [])
        self.assertEqual([layer['plate_id'] for layer in approval['preview']['cells'][1]['layers']], ['A'])
        issued = self.issue(approval)
        self.assertEqual([(o['plate_id'], o['ordinal'], o['cells']) for o in issued['orders']], [('A', 1, [[0, 1]])])

    def test_stale_approval(self):
        approved = self.approved()
        revision_id = approved['preview']['revision_id']
        first = self.preview(revision_id)
        second = self.preview(revision_id)
        first_html = self.call('room', '/preview', html=True, query={'preview_id': first['preview_id']})
        second_html = self.call('room', '/preview', html=True, query={'preview_id': second['preview_id']})
        old_form = FormParser(first_html).find('/approve')['fields']
        self.assertEqual(old_form['preview_id'], first['preview_id'])
        self.assertIn(second['preview_id'], second_html)
        update = deepcopy(self.seed['draft'])
        update['plates'][1]['dots'][0]['target'] = [0, 0]
        current = self.draft(update)
        baseline = self.counts('room')
        failed = self.call('room', '/approve', status=409, form=old_form)
        self.assertIn('当前稿已变', failed)
        self.assertIn(current['revision_id'], failed)
        self.assertEqual(self.counts('room'), baseline)
        self.assertEqual(self.call('room', '/approval', query={'approval_id': approved['approval_id']}), approved)
        new_preview = self.preview(current['revision_id'])
        self.assertEqual([layer['plate_id'] for layer in new_preview['cells'][0]['layers']], ['Z', 'A'])

    def test_repeated_initialization_preserves_user_revision(self):
        data = deepcopy(self.seed['draft'])
        data['lines'][0]['text'] = '请留出朗读间隔。'
        original = self.draft()
        current = self.draft(data)
        baseline = self.counts('room')
        self.reopen('room')
        self.reopen('room')
        self.assertEqual(self.counts('room'), baseline)
        self.assertEqual(baseline['initialized'], 1)
        self.assertEqual(baseline['sources'], 2)
        self.assertEqual(baseline['sheet_cards'], 4)
        self.assertEqual(self.call('room', '/draft')['revision'], current)
        by_id = self.call('room', '/draft', query={'revision_id': original['revision_id']})
        self.assertEqual(by_id['revision'], original)
