"""作品驻足点的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class SculpturesTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-sculpture-stop', {'code': 'ARUN', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-sculpture-stop', {'code': 'ARUN'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'ARUN', 'title': '河光铸片', 'medium': 'steel', 'allows_wheelchairs': 1, 'dwell': 8, 'plaza': 'U-NORTH', 'night_lit': 1}
        payload['code'] = ' bad / internal '
        self.rejected('register-sculpture-stop', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-sculpture-stop')['items']), 3)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-sculpture-stop', {'code': 'ARUN', 'title': '河光铸片', 'medium': 'steel', 'allows_wheelchairs': 1, 'dwell': 8, 'plaza': 'U-NORTH', 'night_lit': 1}, 'duplicate_code')
        history = self.call('revisions-sculpture-stop', {'code': 'ARUN'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'ARUN')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-sculpture-stop', {'code': 'ARUN', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-sculpture-stop', {'code': 'ARUN'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-sculpture-stop', {'code': 'ARUN', 'if_revision': 1})
        self.assertNotIn('ARUN', [row['code'] for row in self.call('browse-sculpture-stop')['items']])
        changes = self.call('revisions-sculpture-stop', {'code': 'ARUN'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-sculpture-stop', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-sculpture-stop', {'title': '河光铸片'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'ARUN' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-sculpture-stop', {'code': 'ARUN', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-sculpture-stop', {'code': 'ARUN'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-sculpture-stop', {'code': 'ARUN', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-sculpture-stop', {'code': 'ARUN'})['revisions']), 1)

    def test_steel_work_has_accessible_pause(self):
        result = self.call('sculpture-dwell', {'code': 'ARUN'})
        self.assertEqual(result['dwell'], 8)

    def test_dark_unlit_point_cannot_be_pause(self):
        result = self.call('sculpture-dwell', {'code': 'APINE', 'dark': 1})
        self.assertEqual(result['status'], 'observe_from_distance')
