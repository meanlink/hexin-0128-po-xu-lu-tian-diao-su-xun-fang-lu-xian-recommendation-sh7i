"""作品围合时段的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class GardenWindowsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-visit-window', {'code': 'W-ARUN', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-visit-window', {'code': 'W-ARUN'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'W-ARUN', 'stop': 'ARUN', 'opens': 600, 'ends': 650, 'day_code': 'DEC9', 'reason': '早场作品课堂', 'staffed': 1}
        payload['code'] = ' bad / internal '
        self.rejected('register-visit-window', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-visit-window')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-visit-window', {'code': 'W-ARUN', 'stop': 'ARUN', 'opens': 600, 'ends': 650, 'day_code': 'DEC9', 'reason': '早场作品课堂', 'staffed': 1}, 'duplicate_code')
        history = self.call('revisions-visit-window', {'code': 'W-ARUN'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'W-ARUN')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-visit-window', {'code': 'W-ARUN', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-visit-window', {'code': 'W-ARUN'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-visit-window', {'code': 'W-ARUN', 'if_revision': 1})
        self.assertNotIn('W-ARUN', [row['code'] for row in self.call('browse-visit-window')['items']])
        changes = self.call('revisions-visit-window', {'code': 'W-ARUN'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-visit-window', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-visit-window', {'stop': 'ARUN'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'W-ARUN' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-visit-window', {'code': 'W-ARUN', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-visit-window', {'code': 'W-ARUN'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-visit-window', {'code': 'W-ARUN', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-visit-window', {'code': 'W-ARUN'})['revisions']), 1)

    def test_wait_for_staffed_opening(self):
        result = self.call('next-open-stop', {'stop': 'ARUN', 'arrive': 590, 'dwell': 10, 'day': 'DEC9'})
        self.assertEqual(result['wait'], 10)
        self.assertEqual(result['depart'], 610)

    def test_one_minute_over_blocks_stop(self):
        result = self.call('next-open-stop', {'stop': 'ARUN', 'arrive': 643, 'dwell': 8, 'day': 'DEC9'})
        self.assertEqual(result['status'], 'no_full_stop')
