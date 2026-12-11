-- Current sculpture-stop and immutable revision evidence.
CREATE TABLE sculptures (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 500),
    medium TEXT NOT NULL CHECK (medium IN ('steel', 'stone', 'wood')),
    allows_wheelchairs INTEGER NOT NULL CHECK (allows_wheelchairs IN (0, 1)),
    dwell INTEGER NOT NULL CHECK (dwell BETWEEN 0 AND 90),
    plaza TEXT NOT NULL CHECK (length(plaza) BETWEEN 1 AND 500),
    night_lit INTEGER NOT NULL CHECK (night_lit IN (0, 1))
);
CREATE INDEX sculptures_lookup
    ON sculptures (title, withdrawn, code);
CREATE TABLE sculptures_revisions (
    code TEXT NOT NULL
        REFERENCES sculptures(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER sculptures_revision_increments
BEFORE UPDATE ON sculptures
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER sculptures_no_restore_on_update
BEFORE UPDATE ON sculptures
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
