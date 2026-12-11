-- Current access-profile and immutable revision evidence.
CREATE TABLE access_profiles (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    chair INTEGER NOT NULL CHECK (chair IN (0, 1)),
    max_grade REAL NOT NULL CHECK (max_grade BETWEEN 0 AND 35),
    minimum_width INTEGER NOT NULL CHECK (minimum_width BETWEEN 40 AND 600),
    meters_per_minute REAL NOT NULL CHECK (meters_per_minute BETWEEN 1 AND 200),
    max_wait INTEGER NOT NULL CHECK (max_wait BETWEEN 0 AND 180),
    favorite TEXT NOT NULL CHECK (favorite IN ('steel', 'stone', 'wood'))
);
CREATE INDEX access_profiles_lookup
    ON access_profiles (chair, withdrawn, code);
CREATE TABLE access_profiles_revisions (
    code TEXT NOT NULL
        REFERENCES access_profiles(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER access_profiles_revision_increments
BEFORE UPDATE ON access_profiles
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER access_profiles_no_restore_on_update
BEFORE UPDATE ON access_profiles
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
