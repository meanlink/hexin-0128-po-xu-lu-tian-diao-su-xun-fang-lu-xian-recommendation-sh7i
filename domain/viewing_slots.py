"""河光铸片近看场：值班登记、停靠查询、约场定场与候补、交班空岗失效。

时间一律使用“当天分钟数”（0..1440）。作品登记的驻足时长（dwell，分钟）即一次
近看需要的连续值守长度；近看区一次只容一个班，因此一个可进场窗口至多定给一个班。

当面交班时刻是硬边界：一场近看必须完整落在一段连续值守内，不能跨过交班点。接班人
迟到会在交班点后留出空岗分钟，值守段相应缩短，容纳不下完整驻足的旧定场一律失效。
"""
from bisect import bisect_left
import base64
import hashlib
import hmac
import json
from threading import RLock

from runtime import auth, storage
from runtime.errors import BusinessError
from runtime.records import expect, read, rows

ROSTER_DAYS = 365
ROSTER_HOURS = 24

# 两级值守段缓存：
#   _SEGMENT_CACHE 进程级共享缓存，让只读停靠查询走内存，满足毫秒级 SLA；
#   _LOCAL 连接级覆盖层（按 id(conn) 键控），写入值班/交班后当前连接立刻看到新段，
#          但在提交前不污染共享缓存。连接关闭时由 release_connection 清理，避免 id 复用。
_CACHE_LOCK = RLock()
_SEGMENT_CACHE = {}
_ARTWORK_CACHE = {}          # code -> (dwell, withdrawn)
_CONFIRMED_CACHE = {}        # (artwork, day_code) -> [(starts_at, ends_at), ...]
_LOCAL = {}


# --------------------------------------------------------------------------- #
# 值守段推导：把 24 条/天的值班登记与当面交班记录合并成连续值守段。
# --------------------------------------------------------------------------- #
def invalidate_cache(conn=None):
    """清空共享缓存与（可选的）当前连接覆盖层。写事务提交后由存储钩子调用。"""
    with _CACHE_LOCK:
        _SEGMENT_CACHE.clear()
        _ARTWORK_CACHE.clear()
        _CONFIRMED_CACHE.clear()
    if conn is not None:
        _LOCAL.pop(id(conn), None)


def release_connection(conn):
    _LOCAL.pop(id(conn), None)


# 写事务一旦提交，派生的值守段缓存即作废，后续连接会从最新值班/交班数据重新推导。
storage.on_commit(invalidate_cache)
# 连接关闭后清理其覆盖层，避免新连接复用同一 id 时读到上一条连接的临时段。
storage.on_close(release_connection)


def _set_local(conn, key, segments):
    overlay = _LOCAL.get(id(conn))
    if overlay is None:
        overlay = {}
        _LOCAL[id(conn)] = overlay
    overlay[key] = segments


def handover(conn, artwork, day_code):
    return conn.execute(
        'SELECT * FROM slot_handovers WHERE artwork=? AND day_code=?', (artwork, day_code),
    ).fetchone()


def _build_segments(roster, change):
    segments = []
    for row in roster:
        if not row['staffed']:
            continue
        base = row['hour'] * 60
        start, end = base + row['effective_start'], base + row['effective_end']
        if segments and segments[-1][1] == start:
            segments[-1] = (segments[-1][0], end)
        else:
            segments.append((start, end))
    if change is not None:
        point, gap = change['handover_at'], change['gap_minutes']
        split = []
        for start, end in segments:
            if start < point < end:
                split.append((start, point))
                if point + gap < end:
                    split.append((point + gap, end))
            else:
                split.append((start, end))
        segments = split
    return segments


def staffed_segments(conn, artwork, day_code):
    """返回当天的连续值守段 [(start_minute, end_minute), ...]，按开始时刻排序。

    值守小时在整点处首尾相接时合并为一段；当面交班时刻强制切段；若登记了空岗分钟，
    交班后的值守段起点顺延空岗长度。
    """
    key = (artwork, day_code)
    overlay = _LOCAL.get(id(conn))
    if overlay is not None and key in overlay:
        return overlay[key]
    with _CACHE_LOCK:
        cached = _SEGMENT_CACHE.get(key)
    if cached is not None:
        return cached

    roster = rows(
        conn,
        'SELECT hour, staffed, effective_start, effective_end FROM slot_roster WHERE artwork=? AND day_code=? ORDER BY hour',
        (artwork, day_code),
    )
    segments = _build_segments(roster, handover(conn, artwork, day_code))
    with _CACHE_LOCK:
        _SEGMENT_CACHE.setdefault(key, segments)
    return segments


def _recompute_local(conn, artwork, day_code):
    """写值班/交班后：清掉该天的缓存并在当前连接覆盖层重建，保证同事务读到最新段。

    共享缓存的整体清理由 storage 提交后调用 invalidate_cache 完成；在那之前，未提交
    的新段只对当前连接可见，不会污染其它连接。
    """
    with _CACHE_LOCK:
        _SEGMENT_CACHE.pop((artwork, day_code), None)
    roster = rows(
        conn,
        'SELECT hour, staffed, effective_start, effective_end FROM slot_roster WHERE artwork=? AND day_code=? ORDER BY hour',
        (artwork, day_code),
    )
    segments = _build_segments(roster, handover(conn, artwork, day_code))
    _set_local(conn, (artwork, day_code), segments)
    return segments


def _confirmed_windows(conn, artwork, day_code, *, use_cache):
    key = (artwork, day_code)
    if use_cache:
        with _CACHE_LOCK:
            cached = _CONFIRMED_CACHE.get(key)
        if cached is not None:
            return cached
    confirmed = [
        (row['starts_at'], row['ends_at'])
        for row in rows(
            conn,
            """SELECT starts_at, ends_at FROM slot_bookings
               WHERE artwork=? AND day_code=? AND status='confirmed'
               ORDER BY starts_at""",
            (artwork, day_code),
        )
    ]
    if use_cache:
        with _CACHE_LOCK:
            _CONFIRMED_CACHE.setdefault(key, confirmed)
    return confirmed


def earliest_window(conn, artwork, day_code, arrive, dwell, *, use_cache=True):
    """停靠查询：返回不早于 arrive、能完整容纳 dwell 分钟的最早可进场时刻。

    已被定场占用的窗口会跳过；候选场次同样不能与既有定场时间重叠。
    找不到时返回 None。只读停靠查询可使用进程缓存（use_cache=True），写事务内必须读库。
    """
    if dwell <= 0:
        raise BusinessError('作品驻足时长必须为正整数', 400, code='invalid_field')
    segments = staffed_segments(conn, artwork, day_code)
    starts = [segment[0] for segment in segments]
    index = bisect_left(starts, arrive)
    # arrive 可能落在某一段内部，因此还要回退检查包含 arrive 的那一段。
    if index > 0 and segments[index - 1][1] > arrive:
        index -= 1

    confirmed = _confirmed_windows(conn, artwork, day_code, use_cache=use_cache)

    for start, end in segments[index:]:
        candidate = max(arrive, start)
        while candidate + dwell <= end:
            candidate_end = candidate + dwell
            clash = next(
                (window for window in confirmed
                 if candidate < window[1] and window[0] < candidate_end),
                None,
            )
            if clash is None:
                return candidate
            candidate = clash[1]
    return None


# --------------------------------------------------------------------------- #
# 班级登记。
# --------------------------------------------------------------------------- #
CLASS_FIELDS = ('headcount',)


def register_class(conn, body, role):
    name = read(body, 'name', 'text')
    expect(body, ('name', *CLASS_FIELDS))
    headcount = read(body, 'headcount', 'int:1:200')
    if conn.execute('SELECT 1 FROM slot_classes WHERE name=?', (name,)).fetchone():
        raise BusinessError('该班名已登记，请直接用班名回查', code='duplicate_class')
    conn.execute(
        'INSERT INTO slot_classes(name, headcount) VALUES (?, ?)', (name, headcount),
    )
    return get_class(conn, {'name': name}, role)


def get_class(conn, body, role):
    name = read(body, 'name', 'text')
    row = conn.execute('SELECT * FROM slot_classes WHERE name=?', (name,)).fetchone()
    if row is None:
        raise BusinessError('查无此班，请核对班名', 404, code='unknown_class')
    return dict(row)


def browse_classes(conn, body, role):
    limit = read(body, 'limit', 'int:1:200', default=50)
    items = rows(conn, 'SELECT * FROM slot_classes ORDER BY name LIMIT ?', (limit,))
    return {'items': items}


# --------------------------------------------------------------------------- #
# 约场：定场或候补。
# --------------------------------------------------------------------------- #
def _require_artwork(conn, artwork):
    with _CACHE_LOCK:
        cached = _ARTWORK_CACHE.get(artwork)
    if cached is not None:
        dwell, withdrawn = cached
        if withdrawn or dwell <= 0:
            raise BusinessError('该作品当前不开放近看', code='unavailable_artwork')
        return {'code': artwork, 'dwell': dwell, 'withdrawn': withdrawn}
    row = conn.execute(
        'SELECT code, dwell, withdrawn FROM sculptures WHERE code=?', (artwork,),
    ).fetchone()
    if row is None:
        raise BusinessError('查无此作品', 404, code='unknown_reference')
    with _CACHE_LOCK:
        _ARTWORK_CACHE[artwork] = (row['dwell'], row['withdrawn'])
    if row['withdrawn'] or row['dwell'] <= 0:
        raise BusinessError('该作品当前不开放近看', code='unavailable_artwork')
    return row


def _snapshot(conn, booking_id):
    return dict(conn.execute('SELECT * FROM slot_bookings WHERE id=?', (booking_id,)).fetchone())


def _remember_booking(conn, booking_id, role, action):
    item = _snapshot(conn, booking_id)
    conn.execute(
        'INSERT INTO slot_booking_revisions(booking_id, revision, actor_role, action, snapshot)'
        ' VALUES (?,?,?,?,?)',
        (booking_id, item['revision'], role, action,
         json.dumps(item, ensure_ascii=False, sort_keys=True)),
    )
    return item


def _make_confirmation(artwork, day_code, class_name, starts_at, ends_at):
    payload = {'art': artwork, 'day': day_code, 'cls': class_name,
               'start': starts_at, 'end': ends_at}
    raw = base64.urlsafe_b64encode(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    ).decode().rstrip('=')
    sig = base64.urlsafe_b64encode(
        hmac.new(auth.key(), raw.encode(), hashlib.sha256).digest()
    ).decode().rstrip('=')
    return f'VS1.{raw}.{sig}'


BOOK_FIELDS = ('artwork', 'day_code', 'headcount', 'alternative_days', 'requested_at')


def book_viewing(conn, body, role):
    """两个前台可同时提交；事务由 BEGIN IMMEDIATE 串行化，唯一索引兜底防重占。

    优先把可进场窗口给“还能来的天数更少”的班（今天看不成即错过展期的班优先），
    天数相同时人数少者优先，再相同按班名排序。未抢到窗口的班落候补。
    """
    expect(body, ('class_name', *BOOK_FIELDS))
    class_name = read(body, 'class_name', 'text')
    artwork = read(body, 'artwork', 'code')
    day_code = read(body, 'day_code', 'code')
    headcount = read(body, 'headcount', 'int:1:200')
    alternative_days = read(body, 'alternative_days', 'int:0:365')
    requested_at = read(body, 'requested_at', 'int:0:1440')

    cls = conn.execute('SELECT * FROM slot_classes WHERE name=?', (class_name,)).fetchone()
    if cls is None:
        raise BusinessError('请先登记班级再约场', 404, code='unknown_class')
    artwork_row = _require_artwork(conn, artwork)
    dwell = artwork_row['dwell']

    existing = conn.execute(
        'SELECT * FROM slot_bookings WHERE artwork=? AND day_code=? AND class_name=?',
        (artwork, day_code, class_name),
    ).fetchone()
    if existing is not None:
        # 回音丢失后的重试：直接回原记录，绝不重复占场。
        result = dict(existing)
        result['status_note'] = '该班当天已有约场记录，未重复占场'
        return result

    cursor = conn.execute(
        'INSERT INTO slot_bookings(artwork, day_code, class_name, headcount,'
        ' alternative_days, requested_at, status) VALUES (?,?,?,?,?,?,?)',
        (artwork, day_code, class_name, headcount, alternative_days, requested_at, 'waitlisted'),
    )
    self_id = cursor.lastrowid

    # BEGIN IMMEDIATE 已把并发约场串行化。对当天所有有效候选（定场+候补）做一次确定性
    # 全局重算：按优先级排序后贪心分配最早且不冲突的窗口。每次提交都从同一组候选出发，
    # 结果只取决于候选集合本身，因此不依赖既有窗口的增量状态，也不会发生窗口漂移。
    candidates = rows(
        conn,
        """SELECT id, class_name, headcount, alternative_days, requested_at
           FROM slot_bookings WHERE artwork=? AND day_code=?
           AND status IN ('confirmed','waitlisted')""",
        (artwork, day_code),
    )
    candidates.sort(key=lambda item: (item['alternative_days'], item['headcount'], item['class_name']))

    conn.execute(
        "UPDATE slot_bookings SET starts_at=NULL, ends_at=NULL, status='waitlisted',"
        " confirmation=NULL, invalid_reason=NULL WHERE artwork=? AND day_code=?"
        " AND status IN ('confirmed','waitlisted')",
        (artwork, day_code),
    )

    taken = []
    placements = {}
    for candidate in candidates:
        starts = _earliest_given(conn, artwork, day_code, candidate['requested_at'], dwell, taken)
        if starts is None:
            continue
        ends = starts + dwell
        taken.append((starts, ends))
        placements[candidate['id']] = (starts, ends)

    for booking_id, (starts, ends) in placements.items():
        target = next(item for item in candidates if item['id'] == booking_id)
        confirmation = _make_confirmation(artwork, day_code, target['class_name'], starts, ends)
        conn.execute(
            "UPDATE slot_bookings SET starts_at=?, ends_at=?, status='confirmed',"
            " confirmation=? WHERE id=?",
            (starts, ends, confirmation, booking_id),
        )
    return _remember_booking(conn, self_id, role, 'booked')


def _earliest_given(conn, artwork, day_code, arrive, dwell, taken):
    """在给定已占窗口集合下，求不早于 arrive 的最早完整驻足时刻。"""
    segments = staffed_segments(conn, artwork, day_code)
    starts = [segment[0] for segment in segments]
    index = bisect_left(starts, arrive)
    if index > 0 and segments[index - 1][1] > arrive:
        index -= 1
    for start, end in segments[index:]:
        candidate = max(arrive, start)
        while candidate + dwell <= end:
            candidate_end = candidate + dwell
            clash = next(
                (window for window in taken
                 if candidate < window[1] and window[0] < candidate_end),
                None,
            )
            if clash is None:
                return candidate
            candidate = clash[1]
    return None


def query_booking(conn, body, role):
    """老师凭班名回查自己的场次或候补结果。"""
    expect(body, ('artwork', 'day_code', 'class_name'))
    artwork = read(body, 'artwork', 'code')
    day_code = read(body, 'day_code', 'code')
    class_name = read(body, 'class_name', 'text')
    row = conn.execute(
        'SELECT * FROM slot_bookings WHERE artwork=? AND day_code=? AND class_name=?',
        (artwork, day_code, class_name),
    ).fetchone()
    if row is None:
        return {'status': 'no_record', 'class_name': class_name}
    return dict(row)


def verify_confirmation(conn, body, role):
    """老师手里的旧确认在空岗失效后不能用来进场。"""
    expect(body, ('confirmation',))
    token = read(body, 'confirmation', 'text')
    row = conn.execute(
        'SELECT * FROM slot_bookings WHERE confirmation=?', (token,),
    ).fetchone()
    if row is None or row['confirmation'] != token:
        return {'status': 'rejected', 'reason': 'confirmation_not_found'}
    if row['status'] != 'confirmed':
        return {'status': 'rejected', 'reason': row['invalid_reason'] or row['status']}
    return {'status': 'admit', 'class_name': row['class_name'],
            'starts_at': row['starts_at'], 'ends_at': row['ends_at'],
            'day_code': row['day_code']}


# --------------------------------------------------------------------------- #
# 停靠查询（最早能进场的时刻）与值班/交班管理。
# --------------------------------------------------------------------------- #
def query_earliest(conn, body, role):
    expect(body, ('artwork', 'day_code', 'arrive', 'dwell'))
    artwork = read(body, 'artwork', 'code')
    day_code = read(body, 'day_code', 'code')
    arrive = read(body, 'arrive', 'int:0:1440')
    dwell = read(body, 'dwell', 'int:1:90', default=_require_artwork(conn, artwork)['dwell'])
    starts = earliest_window(conn, artwork, day_code, arrive, dwell)
    if starts is None:
        return {'status': 'no_slot', 'arrive': arrive, 'starts_at': None,
                'segments': staffed_segments(conn, artwork, day_code)}
    return {'status': 'available', 'arrive': arrive, 'starts_at': starts,
            'ends_at': starts + dwell, 'wait_minutes': starts - arrive}


def register_roster_day(conn, body, role):
    """补录某天的 24 条值班登记。staffed 为 24 个 0/1。

    可选 windows 给出不足整小时的有效值守区间，形如 {"10": [0, 16]} 表示第 10 小时
    只在 10:00-10:16 有人；未给出时按整点到整点处理。
    """
    expect(body, ('artwork', 'day_code', 'staffed', 'windows', 'note'))
    artwork = read(body, 'artwork', 'code')
    day_code = read(body, 'day_code', 'code')
    flags = body['staffed']
    windows = body.get('windows', {})
    if not isinstance(flags, list) or len(flags) != ROSTER_HOURS or any(v not in (0, 1) for v in flags):
        raise BusinessError('staffed 必须是 24 个 0/1', 400, code='invalid_field')
    if not isinstance(windows, dict):
        raise BusinessError('windows 必须是以小时为键的映射', 400, code='invalid_field')
    note = read(body, 'note', 'text', default='')
    for hour, staffed in enumerate(flags):
        eff_start, eff_end = 0, 60
        if str(hour) in windows:
            window = windows[str(hour)]
            if (not isinstance(window, list) or len(window) != 2
                    or not all(isinstance(v, int) for v in window)
                    or not (0 <= window[0] < window[1] <= 60)):
                raise BusinessError(f'第 {hour} 小时的有效区间必须是 [起, 止] 且 0<=起<止<=60',
                                    400, code='invalid_field')
            eff_start, eff_end = window
        conn.execute(
            """INSERT INTO slot_roster(artwork, day_code, hour, staffed,
               effective_start, effective_end, note) VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(artwork, day_code, hour) DO UPDATE SET
                 staffed=excluded.staffed, effective_start=excluded.effective_start,
                 effective_end=excluded.effective_end, note=excluded.note""",
            (artwork, day_code, hour, staffed, eff_start, eff_end, note),
        )
    _recompute_local(conn, artwork, day_code)
    return {'artwork': artwork, 'day_code': day_code, 'records': ROSTER_HOURS}


def record_handover(conn, body, role):
    """登记当面交班；gap_minutes>0 证实接班人迟到、交接时空过若干分钟。

    一旦空岗被证实，容纳不下完整驻足的既有定场立即失效，候补也同步判为无法接待；
    老师手里的旧确认再验即拒。
    """
    expect(body, ('artwork', 'day_code', 'handover_at', 'gap_minutes'))
    artwork = read(body, 'artwork', 'code')
    day_code = read(body, 'day_code', 'code')
    handover_at = read(body, 'handover_at', 'int:1:1439')
    gap_minutes = read(body, 'gap_minutes', 'int:0:240')
    _require_artwork(conn, artwork)

    conn.execute(
        """INSERT INTO slot_handovers(artwork, day_code, handover_at, gap_minutes)
           VALUES (?,?,?,?)
           ON CONFLICT(artwork, day_code) DO UPDATE SET
             handover_at=excluded.handover_at, gap_minutes=excluded.gap_minutes,
             revision=revision+1""",
        (artwork, day_code, handover_at, gap_minutes),
    )
    segments = _recompute_local(conn, artwork, day_code)

    affected = []
    if gap_minutes > 0:
        dwell = _require_artwork(conn, artwork)['dwell']
        bookings = rows(
            conn,
            'SELECT * FROM slot_bookings WHERE artwork=? AND day_code=?', (artwork, day_code),
        )

        def fits(starts_at, ends_at):
            return any(start <= starts_at and ends_at <= end for start, end in segments)

        for booking in bookings:
            if booking['status'] == 'confirmed' and not fits(booking['starts_at'], booking['ends_at']):
                conn.execute(
                    """UPDATE slot_bookings SET status='invalidated', invalid_reason=?,
                       confirmation=NULL, revision=revision+1 WHERE id=?""",
                    ('handover_gap_unstaffed', booking['id']),
                )
                affected.append(_remember_booking(conn, booking['id'], role, 'invalidated_by_gap'))
            elif booking['status'] == 'waitlisted':
                # 空岗后若全天已无任何可容纳完整驻足的窗口，候补同样落空。
                if earliest_window(conn, artwork, day_code, booking['requested_at'], dwell,
                                   use_cache=False) is None:
                    conn.execute(
                        """UPDATE slot_bookings SET status='invalidated', invalid_reason=?,
                           revision=revision+1 WHERE id=?""",
                        ('handover_gap_no_slot', booking['id']),
                    )
                    affected.append(_remember_booking(conn, booking['id'], role, 'invalidated_by_gap'))
    return {'artwork': artwork, 'day_code': day_code, 'handover_at': handover_at,
            'gap_minutes': gap_minutes, 'invalidated': len(affected)}
