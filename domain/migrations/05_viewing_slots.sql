-- 作品近看场：365 天值班登记（每天 24 条）、当面交班、班级与约场记录。
-- 时间一律使用“当天分钟数”（0..1440），驻足时长为作品登记的整分钟数。
CREATE TABLE IF NOT EXISTS slot_roster (
    id INTEGER PRIMARY KEY,
    artwork TEXT NOT NULL,
    day_code TEXT NOT NULL,
    hour INTEGER NOT NULL CHECK (hour BETWEEN 0 AND 23),
    staffed INTEGER NOT NULL CHECK (staffed IN (0, 1)),
    -- 该小时内真正有人值守的分钟区间（默认整点到整点）。用于刻画面 10:00-10:16 这种
    -- 不足一小时的值守：仍保留每天 24 条登记，只在第 10 小时收窄有效区间。
    effective_start INTEGER NOT NULL DEFAULT 0 CHECK (effective_start BETWEEN 0 AND 59),
    effective_end INTEGER NOT NULL DEFAULT 60 CHECK (effective_end BETWEEN 1 AND 60),
    note TEXT NOT NULL DEFAULT '',
    UNIQUE (artwork, day_code, hour),
    CHECK (staffed = 0 OR effective_start < effective_end)
);
CREATE INDEX IF NOT EXISTS slot_roster_day
    ON slot_roster (artwork, day_code, hour, staffed);

-- 当面交班记录。handover_at 为交班时刻；gap_minutes>0 表示接班人迟到造成的空岗分钟。
CREATE TABLE IF NOT EXISTS slot_handovers (
    id INTEGER PRIMARY KEY,
    artwork TEXT NOT NULL,
    day_code TEXT NOT NULL,
    handover_at INTEGER NOT NULL CHECK (handover_at BETWEEN 1 AND 1439),
    gap_minutes INTEGER NOT NULL DEFAULT 0 CHECK (gap_minutes BETWEEN 0 AND 240),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (artwork, day_code)
);

-- 前台登记的班级（班名即老师回查凭据）。
CREATE TABLE IF NOT EXISTS slot_classes (
    name TEXT PRIMARY KEY NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    headcount INTEGER NOT NULL CHECK (headcount BETWEEN 1 AND 200),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK (withdrawn IN (0, 1)),
    registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 约场：定场(confirmed)/候补(waitlisted)/因交班空岗失效(invalidated)。
CREATE TABLE IF NOT EXISTS slot_bookings (
    id INTEGER PRIMARY KEY,
    artwork TEXT NOT NULL,
    day_code TEXT NOT NULL,
    class_name TEXT NOT NULL REFERENCES slot_classes(name),
    headcount INTEGER NOT NULL CHECK (headcount BETWEEN 1 AND 200),
    alternative_days INTEGER NOT NULL DEFAULT 0 CHECK (alternative_days BETWEEN 0 AND 365),
    requested_at INTEGER NOT NULL CHECK (requested_at BETWEEN 0 AND 1440),
    starts_at INTEGER,
    ends_at INTEGER,
    status TEXT NOT NULL CHECK (status IN ('confirmed', 'waitlisted', 'invalidated')),
    confirmation TEXT,
    invalid_reason TEXT,
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (artwork, day_code, class_name)
);
-- 同一近看时段只能定一个班；候补与失效记录的 starts_at 为 NULL，不参与唯一约束。
CREATE UNIQUE INDEX IF NOT EXISTS slot_bookings_one_per_window
    ON slot_bookings (artwork, day_code, starts_at)
    WHERE status = 'confirmed';

CREATE TABLE IF NOT EXISTS slot_booking_revisions (
    booking_id INTEGER NOT NULL REFERENCES slot_bookings(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (booking_id, revision)
);
