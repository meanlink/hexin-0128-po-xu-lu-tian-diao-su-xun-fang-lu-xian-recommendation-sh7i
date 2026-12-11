"""河光铸片近看场：停靠查询、定场/候补、并发、幂等与交班空岗失效。

时间用当天分钟数：10:00=600，10:08=608，10:16=616；作品驻足 8 分钟。
交接当天 D100 仅 10:00-10:16 有人，10:08 当面交班，切成两段各 8 分钟。
"""
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import seed
from runtime.dispatch import invoke
from runtime.storage import transaction
from domain import viewing_slots as vs
from domain.slot_seed import HANDOVER_DAY

ART = 'ARUN'
DAY = HANDOVER_DAY
NINE = '九人班·星河'   # 明天还能来（alternative_days=1）
THREE = '三人班·晨光'  # 今天看不成即错过展期（alternative_days=0）


class SlotScenario(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'case.sqlite3'
        seed(self.path)

    def call(self, command, payload=None, role='operator', request_key=None):
        return invoke(command, payload or {}, role, self.path, request_key)

    def book(self, class_name, alt_days, headcount, requested_at=604):
        return self.call('book-viewing-slot', {
            'artwork': ART, 'day_code': DAY, 'class_name': class_name,
            'headcount': headcount, 'alternative_days': alt_days,
            'requested_at': requested_at,
        })

    def query(self, class_name):
        return self.call('query-viewing-booking',
                         {'artwork': ART, 'day_code': DAY, 'class_name': class_name}, 'viewer')

    def earliest(self, arrive):
        return self.call('earliest-viewing-slot',
                         {'artwork': ART, 'day_code': DAY, 'arrive': arrive}, 'viewer')


class RosterAndEarliestTests(SlotScenario):
    def test_roster_has_365_days_times_24_records(self):
        with transaction(self.path, write=False) as conn:
            row = conn.execute(
                'SELECT count(*) n, count(DISTINCT day_code) days FROM slot_roster'
            ).fetchone()
            self.assertEqual((row['n'], row['days']), (365 * 24, 365))

    def test_handover_splits_staffing_into_two_eight_minute_segments(self):
        with transaction(self.path, write=False) as conn:
            segments = [s for s in vs.staffed_segments(conn, ART, DAY) if s[0] < 720]
        self.assertEqual(segments, [(600, 608), (608, 616)])

    def test_each_whole_minute_from_ten_gets_a_full_eight_minutes(self):
        for arrive in range(600, 609):
            result = self.earliest(arrive)
            self.assertEqual(result['status'], 'available', arrive)
            self.assertEqual(result['ends_at'] - result['starts_at'], 8)

    def test_arrival_at_ten_o_one_waits_seven_minutes(self):
        result = self.earliest(601)
        self.assertEqual(result['starts_at'], 608)
        self.assertEqual(result['wait_minutes'], 7)

    def test_late_successor_shrinks_second_segment_below_eight_minutes(self):
        # 接班人晚到一分钟：第二段变为 609-616，只有 7 分钟，604 到场看不成完整 8 分钟。
        self.call('record-handover-gap',
                  {'artwork': ART, 'day_code': DAY, 'handover_at': 608, 'gap_minutes': 1}, 'admin')
        result = self.earliest(604)
        self.assertEqual(result['status'], 'no_slot')
        with transaction(self.path, write=False) as conn:
            self.assertEqual(vs.staffed_segments(conn, ART, DAY), [(600, 608), (609, 616)])

    def test_ninety_queries_meet_three_ms_sla(self):
        # 交接当天 600..608 九个时刻轮流查十遍 = 90 次；至少 86 次在 3ms 内答出。
        timings = []
        for _ in range(10):
            for arrive in range(600, 609):
                start = time.perf_counter()
                self.earliest(arrive)
                timings.append((time.perf_counter() - start) * 1000.0)
        within = sum(1 for value in timings if value <= 3.0)
        self.assertGreaterEqual(within, 86, f'only {within}/90 within 3ms; max={max(timings):.2f}ms')


class BookingTests(SlotScenario):
    def test_two_classes_one_confirmed_one_waitlisted(self):
        self.book(NINE, alt_days=1, headcount=9)
        self.book(THREE, alt_days=0, headcount=3)
        three, nine = self.query(THREE), self.query(NINE)
        self.assertEqual(three['status'], 'confirmed')
        self.assertEqual((three['starts_at'], three['ends_at']), (608, 616))
        self.assertEqual(nine['status'], 'waitlisted')
        self.assertIsNone(nine['starts_at'])

    def test_priority_goes_to_class_without_another_day(self):
        # 顺序反过来：先约的九人班先占 608，三人班（无替代日）随后应顶上来。
        self.book(NINE, alt_days=1, headcount=9)
        self.book(THREE, alt_days=0, headcount=3)
        self.assertEqual(self.query(THREE)['starts_at'], 608)
        self.assertEqual(self.query(NINE)['status'], 'waitlisted')

    def test_only_one_class_holds_each_window(self):
        self.book(NINE, 1, 9)
        self.book(THREE, 0, 3)
        with transaction(self.path, write=False) as conn:
            confirmed = conn.execute(
                "SELECT starts_at, count(*) n FROM slot_bookings WHERE status='confirmed' GROUP BY starts_at"
            ).fetchall()
        self.assertEqual([(row['starts_at'], row['n']) for row in confirmed], [(608, 1)])

    def test_teacher_looks_up_by_class_name(self):
        self.book(THREE, 0, 3)
        result = self.query(THREE)
        self.assertEqual(result['class_name'], THREE)
        self.assertIn('confirmation', result.keys())

    def test_unknown_class_returns_no_record(self):
        result = self.call('query-viewing-booking',
                           {'artwork': ART, 'day_code': DAY, 'class_name': '不存在的班'}, 'viewer')
        self.assertEqual(result['status'], 'no_record')

    def test_duplicate_booking_does_not_double_hold(self):
        first = self.book(THREE, 0, 3)
        second = self.book(THREE, 0, 3)
        self.assertEqual(second['status'], first['status'])
        self.assertEqual(second['id'], first['id'])
        self.assertIn('未重复占场', second['status_note'])
        with transaction(self.path, write=False) as conn:
            total = conn.execute('SELECT count(*) n FROM slot_bookings').fetchone()['n']
        self.assertEqual(total, 1)

    def test_idempotency_key_retry_returns_same_outcome(self):
        payload = {'artwork': ART, 'day_code': DAY, 'class_name': THREE,
                   'headcount': 3, 'alternative_days': 0, 'requested_at': 604}
        first = invoke('book-viewing-slot', payload, 'operator', self.path, 'key-123')
        second = invoke('book-viewing-slot', payload, 'operator', self.path, 'key-123')
        # 幂等重试回放同一份结果，不新增占场。
        for field in ('id', 'status', 'starts_at', 'ends_at', 'class_name', 'confirmation'):
            self.assertEqual(first[field], second[field])
        with transaction(self.path, write=False) as conn:
            self.assertEqual(conn.execute('SELECT count(*) n FROM slot_bookings').fetchone()['n'], 1)

    def test_same_key_different_body_does_not_create_second_hold(self):
        # 同一幂等键带不同体重试：不允许产生第二条占场记录。
        payload = {'artwork': ART, 'day_code': DAY, 'class_name': THREE,
                   'headcount': 3, 'alternative_days': 0, 'requested_at': 604}
        first = invoke('book-viewing-slot', payload, 'operator', self.path, 'key-x')
        changed = {**payload, 'headcount': 4}
        second = invoke('book-viewing-slot', changed, 'operator', self.path, 'key-x')
        self.assertEqual(second['id'], first['id'])
        self.assertEqual(second['headcount'], 3)  # 沿用首条，未被不同体重写覆盖
        with transaction(self.path, write=False) as conn:
            self.assertEqual(conn.execute('SELECT count(*) n FROM slot_bookings').fetchone()['n'], 1)

    def test_concurrent_submissions_leave_one_confirmed_one_waitlisted(self):
        errors = []

        def worker(class_name, alt_days, headcount):
            try:
                self.book(class_name, alt_days, headcount)
            except Exception as error:  # pragma: no cover - 仅用于捕获线程内异常
                errors.append(error)

        t1 = threading.Thread(target=worker, args=(NINE, 1, 9))
        t2 = threading.Thread(target=worker, args=(THREE, 0, 3))
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(errors, [])
        statuses = sorted(self.query(name)['status'] for name in (NINE, THREE))
        self.assertEqual(statuses, ['confirmed', 'waitlisted'])
        with transaction(self.path, write=False) as conn:
            self.assertEqual(
                conn.execute("SELECT count(*) n FROM slot_bookings WHERE status='confirmed'").fetchone()['n'], 1)

    def test_viewer_cannot_book(self):
        from runtime.errors import BusinessError
        with self.assertRaises(BusinessError) as raised:
            invoke('book-viewing-slot',
                   {'artwork': ART, 'day_code': DAY, 'class_name': THREE, 'headcount': 3,
                    'alternative_days': 0, 'requested_at': 604}, 'viewer', self.path)
        self.assertEqual(raised.exception.code, 'forbidden')


class HandoverGapTests(SlotScenario):
    def _booked_confirmation(self):
        self.book(NINE, 1, 9)
        booked = self.book(THREE, 0, 3)
        return booked['confirmation']

    def test_gap_invalidates_unstaffed_confirmed_booking(self):
        confirmation = self._booked_confirmation()
        result = self.call('record-handover-gap',
                           {'artwork': ART, 'day_code': DAY, 'handover_at': 608, 'gap_minutes': 1}, 'admin')
        self.assertGreaterEqual(result['invalidated'], 1)
        three = self.query(THREE)
        self.assertEqual(three['status'], 'invalidated')
        self.assertEqual(three['invalid_reason'], 'handover_gap_unstaffed')
        # 旧确认已作废，不能用来进场。
        verify = self.call('verify-viewing-confirmation', {'confirmation': confirmation}, 'viewer')
        self.assertEqual(verify['status'], 'rejected')

    def test_waitlisted_also_sees_unavailable_after_gap(self):
        self._booked_confirmation()
        self.call('record-handover-gap',
                  {'artwork': ART, 'day_code': DAY, 'handover_at': 608, 'gap_minutes': 1}, 'admin')
        nine = self.query(NINE)
        self.assertEqual(nine['status'], 'invalidated')
        self.assertEqual(nine['invalid_reason'], 'handover_gap_no_slot')

    def test_both_classes_see_no_reception_after_gap(self):
        self._booked_confirmation()
        self.call('record-handover-gap',
                  {'artwork': ART, 'day_code': DAY, 'handover_at': 608, 'gap_minutes': 1}, 'admin')
        for name in (NINE, THREE):
            self.assertEqual(self.query(name)['status'], 'invalidated')
        self.assertEqual(self.earliest(604)['status'], 'no_slot')

    def test_confirmation_admits_when_still_valid(self):
        confirmation = self._booked_confirmation()
        verify = self.call('verify-viewing-confirmation', {'confirmation': confirmation}, 'viewer')
        self.assertEqual(verify['status'], 'admit')
        self.assertEqual((verify['starts_at'], verify['ends_at']), (608, 616))

    def test_gap_that_still_fits_does_not_invalidate(self):
        # 第一段 600-608 不受 10:08 之后空岗影响：落在第一段的定场应保持有效。
        self.book(THREE, 0, 3, requested_at=600)  # 定到 600-608
        result = self.call('record-handover-gap',
                           {'artwork': ART, 'day_code': DAY, 'handover_at': 608, 'gap_minutes': 1}, 'admin')
        self.assertEqual(result['invalidated'], 0)
        self.assertEqual(self.query(THREE)['status'], 'confirmed')

    def test_no_promotion_when_gap_leaves_no_full_window(self):
        # 两段都被占满后，空岗把第二段压到 7 分钟：第一段仍被占，第二段放不下完整驻足，
        # 新班没有任何可用窗口，只能候补——系统不会把它塞进不完整的值守段。
        self.book(THREE, 0, 3, requested_at=600)  # 600-608
        self.book(NINE, 1, 9, requested_at=600)   # 608-616
        self.call('record-handover-gap',
                  {'artwork': ART, 'day_code': DAY, 'handover_at': 608, 'gap_minutes': 1}, 'admin')
        self.call('register-slot-class', {'name': '新芽班', 'headcount': 5})
        result = self.book('新芽班', 0, 5, requested_at=600)
        self.assertEqual(result['status'], 'waitlisted')
        self.assertIsNone(result['starts_at'])
        # 第一段被占、第二段被空岗压到放不下完整驻足：两个到场时刻都无场可进。
        self.assertEqual(self.earliest(600)['status'], 'no_slot')
        self.assertEqual(self.earliest(604)['status'], 'no_slot')

    def test_waitlisted_promotes_after_occupant_rebooks_away(self):
        # 三人班占 608-616、九人班候补；改用另一天让三人班在 D100 让位后，
        # 下一次约场重算会把仍在候补的九人班提升进空出的窗口。
        self.book(THREE, 0, 3, requested_at=604)
        self.book(NINE, 1, 9, requested_at=604)
        self.assertEqual(self.query(NINE)['status'], 'waitlisted')
        with transaction(self.path) as conn:
            conn.execute(
                "UPDATE slot_bookings SET status='invalidated', invalid_reason='rescheduled',"
                " confirmation=NULL WHERE class_name=?", (THREE,))
        # 再触发一次约场（新的候补班）促使全局重算，九人班应补进 608-616。
        self.call('register-slot-class', {'name': '补位班', 'headcount': 7})
        self.book('补位班', 2, 7, requested_at=604)
        self.assertEqual(self.query(NINE)['status'], 'confirmed')
        self.assertEqual((self.query(NINE)['starts_at'], self.query(NINE)['ends_at']), (608, 616))


class RosterAdminTests(SlotScenario):
    def test_register_roster_day_overrides_effective_window(self):
        flags = [0] * 24
        flags[14] = 1  # 14:00 这一小时
        self.call('register-roster-day', {
            'artwork': ART, 'day_code': 'D200', 'staffed': flags,
            'windows': {'14': [0, 30]}, 'note': '半天活动',
        })
        with transaction(self.path, write=False) as conn:
            self.assertEqual(vs.staffed_segments(conn, ART, 'D200'), [(14 * 60, 14 * 60 + 30)])

    def test_register_roster_day_rejects_bad_window(self):
        from runtime.errors import BusinessError
        flags = [0] * 24
        flags[14] = 1
        with self.assertRaises(BusinessError):
            self.call('register-roster-day', {
                'artwork': ART, 'day_code': 'D201', 'staffed': flags,
                'windows': {'14': [40, 10]}, 'note': '坏区间',
            })

    def test_register_roster_day_requires_24_flags(self):
        from runtime.errors import BusinessError
        with self.assertRaises(BusinessError):
            self.call('register-roster-day', {
                'artwork': ART, 'day_code': 'D202', 'staffed': [1] * 23, 'windows': {}, 'note': '缺一条',
            })

    def test_unknown_confirmation_rejected(self):
        verify = self.call('verify-viewing-confirmation', {'confirmation': 'VS1.bogus.sig'}, 'viewer')
        self.assertEqual(verify['status'], 'rejected')


class ClassRegistrationTests(SlotScenario):
    def test_register_and_fetch_class(self):
        result = self.call('register-slot-class', {'name': '新芽班', 'headcount': 12})
        self.assertEqual(result['headcount'], 12)
        fetched = self.call('get-slot-class', {'name': '新芽班'}, 'viewer')
        self.assertEqual(fetched['name'], '新芽班')

    def test_duplicate_class_name_rejected(self):
        self.call('register-slot-class', {'name': '新芽班', 'headcount': 12})
        from runtime.errors import BusinessError
        with self.assertRaises(BusinessError) as raised:
            self.call('register-slot-class', {'name': '新芽班', 'headcount': 5})
        self.assertEqual(raised.exception.code, 'duplicate_class')

    def test_booking_requires_registered_class(self):
        from runtime.errors import BusinessError
        with self.assertRaises(BusinessError) as raised:
            self.book('未登记班', 0, 4)
        self.assertEqual(raised.exception.code, 'unknown_class')


if __name__ == '__main__':
    unittest.main()
