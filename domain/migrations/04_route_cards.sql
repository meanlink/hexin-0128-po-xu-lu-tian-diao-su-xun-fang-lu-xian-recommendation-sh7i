-- Current visit-card and immutable revision evidence.
CREATE TABLE route_cards (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    origin TEXT NOT NULL REFERENCES sculptures(code) CHECK (length(origin) BETWEEN 1 AND 500),
    target TEXT NOT NULL REFERENCES sculptures(code) CHECK (length(target) BETWEEN 1 AND 500),
    profile TEXT NOT NULL REFERENCES access_profiles(code) CHECK (length(profile) BETWEEN 1 AND 500),
    day_code TEXT NOT NULL CHECK (length(day_code) BETWEEN 1 AND 500),
    starts INTEGER NOT NULL CHECK (starts BETWEEN 0 AND 1000000),
    finish_by INTEGER NOT NULL CHECK (finish_by BETWEEN 1 AND 1000000),
    approach TEXT NOT NULL CHECK (length(approach) BETWEEN 1 AND 500)
);
CREATE INDEX route_cards_lookup
    ON route_cards (origin, withdrawn, code);
CREATE TABLE route_cards_revisions (
    code TEXT NOT NULL
        REFERENCES route_cards(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER route_cards_revision_increments
BEFORE UPDATE ON route_cards
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER route_cards_no_restore_on_update
BEFORE UPDATE ON route_cards
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
