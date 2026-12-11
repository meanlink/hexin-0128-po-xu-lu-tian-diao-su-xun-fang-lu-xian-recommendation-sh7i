"""巡访偏好卡的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class AccessProfilesTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-access-profile', {'code': 'PROFILE-A', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-access-profile', {'code': 'PROFILE-A'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'PROFILE-A', 'chair': 1, 'max_grade': 5, 'minimum_width': 95, 'meters_per_minute': 45, 'max_wait': 14, 'favorite': 'steel'}
        payload['code'] = ' bad / internal '
        self.rejected('register-access-profile', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-access-profile')['items']), 1)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-access-profile', {'code': 'PROFILE-A', 'chair': 1, 'max_grade': 5, 'minimum_width': 95, 'meters_per_minute': 45, 'max_wait': 14, 'favorite': 'steel'}, 'duplicate_code')
        history = self.call('revisions-access-profile', {'code': 'PROFILE-A'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'PROFILE-A')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-access-profile', {'code': 'PROFILE-A', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-access-profile', {'code': 'PROFILE-A'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-access-profile', {'code': 'PROFILE-A', 'if_revision': 1})
        self.assertNotIn('PROFILE-A', [row['code'] for row in self.call('browse-access-profile')['items']])
        changes = self.call('revisions-access-profile', {'code': 'PROFILE-A'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-access-profile', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-access-profile', {'chair': 1}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'PROFILE-A' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-access-profile', {'code': 'PROFILE-A', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-access-profile', {'code': 'PROFILE-A'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-access-profile', {'code': 'PROFILE-A', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-access-profile', {'code': 'PROFILE-A'})['revisions']), 1)

    def test_profile_passes_main_ramp(self):
        result = self.call('preview-profile-edge', {'profile': 'PROFILE-A', 'edge': 'E-ARUN'})
        self.assertEqual(result['status'], 'traversable')
        self.assertEqual(result['profile_revision'], 1)

    def test_profile_skips_stairs_even_when_fast(self):
        result = self.call('preview-profile-edge', {'profile': 'PROFILE-A', 'edge': 'E-STAIRS'})
        self.assertEqual(result['status'], 'bypass')
