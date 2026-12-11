"""个性巡访路线的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class RouteCardsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-visit-card', {'code': 'VISIT-A', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-visit-card', {'code': 'VISIT-A'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'VISIT-A', 'origin': 'GATE', 'target': 'APINE', 'profile': 'PROFILE-A', 'day_code': 'DEC9', 'starts': 598, 'finish_by': 650, 'approach': 'north-entrance'}
        payload['code'] = ' bad / internal '
        self.rejected('register-visit-card', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-visit-card')['items']), 1)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-visit-card', {'code': 'VISIT-A', 'origin': 'GATE', 'target': 'APINE', 'profile': 'PROFILE-A', 'day_code': 'DEC9', 'starts': 598, 'finish_by': 650, 'approach': 'north-entrance'}, 'duplicate_code')
        history = self.call('revisions-visit-card', {'code': 'VISIT-A'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'VISIT-A')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-visit-card', {'code': 'VISIT-A', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-visit-card', {'code': 'VISIT-A'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-visit-card', {'code': 'VISIT-A', 'if_revision': 1})
        self.assertNotIn('VISIT-A', [row['code'] for row in self.call('browse-visit-card')['items']])
        changes = self.call('revisions-visit-card', {'code': 'VISIT-A'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-visit-card', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-visit-card', {'origin': 'GATE'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'VISIT-A' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-visit-card', {'code': 'VISIT-A', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-visit-card', {'code': 'VISIT-A'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-visit-card', {'code': 'VISIT-A', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-visit-card', {'code': 'VISIT-A'})['revisions']), 1)

    def test_one_tight_gate_breaks_only_accessible_route(self):
        self.call('revise-visit-window',{'code':'W-ARUN','if_revision':1,'ends':607})
        result = self.call('recommend-sculpture-route',{'code':'VISIT-A'})
        self.assertEqual(result['status'],'staff_navigation')
        self.assertEqual(result['stops'],[])

    def test_more_space_changes_accessible_graph_without_mutating_window(self):
        self.call('revise-access-profile',{'code':'PROFILE-A','if_revision':1,'minimum_width':160})
        response = self.call('recommend-sculpture-route',{'code':'VISIT-A'})
        self.assertEqual(response['status'],'staff_navigation')
        self.assertEqual(response['profile_revision'],2)

    def test_use_steel_stop_and_ramp(self):
        result = self.call('recommend-sculpture-route', {'code': 'VISIT-A'})
        self.assertEqual(result['status'], 'route_found')
        self.assertEqual(result['stops'], ['ARUN', 'APINE'])
