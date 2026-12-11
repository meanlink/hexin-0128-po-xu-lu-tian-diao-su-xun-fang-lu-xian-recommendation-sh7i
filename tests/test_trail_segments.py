"""步道邻接和坡度的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class TrailSegmentsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-trail-segment', {'code': 'E-ARUN', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-trail-segment', {'code': 'E-ARUN'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'E-ARUN', 'source': 'GATE', 'destination': 'ARUN', 'meters': 65, 'grade': 4, 'surface': 'paved', 'clear_width': 130, 'direction': 'one-way'}
        payload['code'] = ' bad / internal '
        self.rejected('register-trail-segment', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-trail-segment')['items']), 3)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-trail-segment', {'code': 'E-ARUN', 'source': 'GATE', 'destination': 'ARUN', 'meters': 65, 'grade': 4, 'surface': 'paved', 'clear_width': 130, 'direction': 'one-way'}, 'duplicate_code')
        history = self.call('revisions-trail-segment', {'code': 'E-ARUN'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'E-ARUN')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-trail-segment', {'code': 'E-ARUN', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-trail-segment', {'code': 'E-ARUN'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-trail-segment', {'code': 'E-ARUN', 'if_revision': 1})
        self.assertNotIn('E-ARUN', [row['code'] for row in self.call('browse-trail-segment')['items']])
        changes = self.call('revisions-trail-segment', {'code': 'E-ARUN'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-trail-segment', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-trail-segment', {'source': 'GATE'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'E-ARUN' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-trail-segment', {'code': 'E-ARUN', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-trail-segment', {'code': 'E-ARUN'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-trail-segment', {'code': 'E-ARUN', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-trail-segment', {'code': 'E-ARUN'})['revisions']), 1)

    def test_grade_cutoff_hard(self):
        result = self.call('accessible-segment', {'code': 'E-ARUN', 'chair': 1, 'max_grade': 3, 'minimum_width': 95, 'meters_per_minute': 45})
        self.assertEqual(result['status'], 'bypass')

    def test_minutes_include_grade(self):
        result = self.call('accessible-segment', {'code': 'E-ARUN', 'chair': 1, 'max_grade': 5, 'minimum_width': 95, 'meters_per_minute': 45})
        self.assertEqual(result['minutes'], 2)
