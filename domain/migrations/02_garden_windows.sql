-- Current visit-window and immutable revision evidence.
CREATE TABLE garden_windows (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    stop TEXT NOT NULL REFERENCES sculptures(code) CHECK (length(stop) BETWEEN 1 AND 500),
    opens INTEGER NOT NULL CHECK (opens BETWEEN 0 AND 1000000),
    ends INTEGER NOT NULL CHECK (ends BETWEEN 1 AND 1000000),
    day_code TEXT NOT NULL CHECK (length(day_code) BETWEEN 1 AND 500),
    reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
    staffed INTEGER NOT NULL CHECK (staffed IN (0, 1))
);
CREATE INDEX garden_windows_lookup
    ON garden_windows (stop, withdrawn, code);
CREATE TABLE garden_windows_revisions (
    code TEXT NOT NULL
        REFERENCES garden_windows(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER garden_windows_revision_increments
BEFORE UPDATE ON garden_windows
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER garden_windows_no_restore_on_update
BEFORE UPDATE ON garden_windows
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
