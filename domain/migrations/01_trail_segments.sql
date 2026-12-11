-- Current trail-segment and immutable revision evidence.
CREATE TABLE trail_segments (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    source TEXT NOT NULL REFERENCES sculptures(code) CHECK (length(source) BETWEEN 1 AND 500),
    destination TEXT NOT NULL REFERENCES sculptures(code) CHECK (length(destination) BETWEEN 1 AND 500),
    meters INTEGER NOT NULL CHECK (meters BETWEEN 1 AND 10000),
    grade REAL NOT NULL CHECK (grade BETWEEN 0 AND 35),
    surface TEXT NOT NULL CHECK (surface IN ('paved', 'gravel', 'stairs')),
    clear_width INTEGER NOT NULL CHECK (clear_width BETWEEN 40 AND 600),
    direction TEXT NOT NULL CHECK (direction IN ('one-way', 'both'))
);
CREATE INDEX trail_segments_lookup
    ON trail_segments (source, withdrawn, code);
CREATE TABLE trail_segments_revisions (
    code TEXT NOT NULL
        REFERENCES trail_segments(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER trail_segments_revision_increments
BEFORE UPDATE ON trail_segments
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER trail_segments_no_restore_on_update
BEFORE UPDATE ON trail_segments
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
