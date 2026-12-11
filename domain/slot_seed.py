"""河光铸片近看场的 365 天值班登记播种与当天场景播种。

每天 24 条值班记录（slot_roster）。交接当天额外登记一次当面交班（默认无空岗），
把 10:00-11:00 的值守小时在 10:08 处切成两段，正好容纳两个 8 分钟近看场。
"""
from domain import viewing_slots as slots
from runtime.records import read

ARTWORK = 'ARUN'
HANDOVER_DAY = 'D100'
HANDOVER_AT = 10 * 60 + 8      # 10:08 当面交班
VIEWING_DWELL = 8              # 作品登记的驻足时间（分钟）
DAY_COUNT = slots.ROSTER_DAYS  # 365 天
DAY_PREFIX = 'D'


def day_codes():
    return [f'{DAY_PREFIX}{index:03d}' for index in range(DAY_COUNT)]


def seed_roster(conn, artwork=ARTWORK):
    """写入 365 天 × 24 条值班登记；重复执行不覆盖在线修订。

    普通天全天 24 小时有人值守。交接当天只有 10:00-11:00 这一小时有人（作品 10:00 开放、
    10:16 结束值守），再由 10:08 的当面交班切成两段，各容纳一个完整的 8 分钟近看场。
    """
    marker = conn.execute(
        "SELECT 1 FROM service_metadata WHERE name='slot_roster_seed' AND value=?",
        (artwork,),
    ).fetchone()
    if marker is not None:
        return {'days': DAY_COUNT, 'records_per_day': slots.ROSTER_HOURS, 'skipped': True}

    for day_code in day_codes():
        for hour in range(slots.ROSTER_HOURS):
            is_handover_day = day_code == HANDOVER_DAY
            if is_handover_day and hour == 10:
                # 作品 10:00 开放、10:16 结束值守；10:08 当面交班再切成两段。
                staffed, eff_start, eff_end = 1, 0, 16
            elif is_handover_day:
                staffed, eff_start, eff_end = 0, 0, 60
            else:
                staffed, eff_start, eff_end = 1, 0, 60
            note = '近看场值守' if staffed else '非展期/闭场'
            conn.execute(
                'INSERT INTO slot_roster(artwork, day_code, hour, staffed,'
                ' effective_start, effective_end, note) VALUES (?,?,?,?,?,?,?)',
                (artwork, day_code, hour, staffed, eff_start, eff_end, note),
            )
    # 交接当天：10:08 当面交班，接班人准时，暂无空岗。
    conn.execute(
        'INSERT INTO slot_handovers(artwork, day_code, handover_at, gap_minutes)'
        ' VALUES (?,?,?,0)',
        (artwork, HANDOVER_DAY, HANDOVER_AT),
    )
    conn.execute(
        'INSERT INTO service_metadata(name, value) VALUES (?, ?)',
        ('slot_roster_seed', artwork),
    )
    return {'days': DAY_COUNT, 'records_per_day': slots.ROSTER_HOURS,
            'handover_day': HANDOVER_DAY, 'handover_at': HANDOVER_AT}


def seed_handover_classes(conn, artwork=ARTWORK, day_code=HANDOVER_DAY):
    """登记题目中的两个班：九人班明天还能来，三人班今天看不成即错过展期。"""
    classes = [
        {'name': '三人班·晨光', 'headcount': 3, 'alternative_days': 0},
        {'name': '九人班·星河', 'headcount': 9, 'alternative_days': 1},
    ]
    for item in classes:
        if not conn.execute('SELECT 1 FROM slot_classes WHERE name=?', (item['name'],)).fetchone():
            conn.execute(
                'INSERT INTO slot_classes(name, headcount) VALUES (?, ?)',
                (item['name'], item['headcount']),
            )
    return classes
