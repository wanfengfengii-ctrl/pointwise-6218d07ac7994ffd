import json
import unittest
from concurrent.futures import ThreadPoolExecutor

from tests.fixtures import FormParser, WorkdayTest


class BrowserTests(WorkdayTest):
    def test_forms_drive_workday_and_archive(self):
        draft_page = self.call('room', '/draft', html=True)
        self.assertIn('登记大字稿', draft_page)
        self.assertEqual(FormParser(draft_page).find('/draft')['method'], 'post')
        draft = self.call('room', '/draft', status=201, form={
            key: json.dumps(value, ensure_ascii=False) for key, value in self.seed['draft'].items()
        })
        revision = self.call('room', '/draft')['revision']['revision_id']
        self.assertIn(revision, draft)
        preview_page = self.call('room', '/preview', html=True, query={'revision_id': revision})
        preview_fields = FormParser(preview_page).find('/preview')['fields']
        view = self.call('room', '/preview', status=201, form={**preview_fields, 'paper_id': 'strip'})
        self.assertIn('午后一起读。', view)
        self.assertIn('纸格叠印', view)
        approve_fields = FormParser(view).find('/approve')['fields']
        approved_page = self.call('room', '/approve', status=201, form=approve_fields)
        self.assertIn('为实纸派单', approved_page)
        approval_id = self.call('room', '/approve', status=201, payload=approve_fields)['approval_id']
        dispatch = self.call('room', '/issue', html=True, query={'approval_id': approval_id})
        issue_fields = FormParser(dispatch).find('/issue')['fields']
        issued_page = self.call('room', '/issue', status=201,
                                form={**issue_fields, 'desk': 'north', 'sheet_id': 'P01'})
        self.assertIn('到指定台装纸', issued_page)
        issued = self.call('room', '/issue', query={'issue_id': 'I-1'})
        issue_id = issued['issue']['issue_id']
        landing = self.call('north', '/', html=True, query={'issue_id': issue_id, 'sheet_id': 'P01'})
        load_fields = FormParser(landing).find('/load')['fields']
        loaded_page = self.call('north', '/load', status=201, form=load_fields)
        self.assertIn('等待前笔实压', loaded_page)
        for index, order in enumerate(issued['orders']):
            press_fields = FormParser(loaded_page).find('/press')['fields']
            self.assertEqual(press_fields['order_id'], order['order_id'])
            receipt_page = self.call('north', '/press', form=press_fields)
            receipt = self.call('north', '/receipt', query=press_fields)
            self.assertIn(receipt['receipt_id'], receipt_page)
            acceptance = self.call('room', '/intake', form={'receipt': json.dumps(receipt, ensure_ascii=False)})
            self.assertIn(receipt['receipt_id'], acceptance)
            if not index:
                self.assertIn('待补原件', acceptance)
                self.assertNotIn('签发这张试印样', acceptance)
            loaded_page = self.call('north', '/load', html=True, query={'load_id': receipt['load_id']})
        status_page = self.call('room', '/status', html=True, query={'issue_id': issue_id})
        seal_fields = FormParser(status_page).find('/seal')['fields']
        sealed_page = self.call('room', '/seal', form=seal_fields)
        self.assertIn('逐格实压原据', sealed_page)
        sealed = self.seal(issued)
        lookup = self.call('room', '/lookup', html=True, query={'seal_id': sealed['seal_id']})
        self.assertIn('春风翻开大字书。', lookup)
        self.assertIn(sealed['seal_id'], lookup)

    def test_simultaneous_original_order_returns_one_receipt(self):
        issued = self.issue()
        load = self.load(issued)
        first = issued['orders'][0]
        deliver = self.deferred_press(load, first)
        with ThreadPoolExecutor(max_workers=2) as workers:
            calls = [workers.submit(deliver) for _ in range(2)]
            results = [call.result() for call in calls]
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]['actual_sequence'], 1)
        self.assertEqual(self.counts('north')['impressions'], 1)

    def test_wrong_format_and_unknown_route_have_explicit_errors(self):
        self.call('room', '/status', status=422)
        self.call('room', '/no-route', status=404)
        self.call('room', '/draft', status=400, payload=['not an object'])
        self.assertEqual(self.counts('room')['revisions'], 0)


if __name__ == '__main__':
    unittest.main()
