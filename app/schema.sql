CREATE TABLE IF NOT EXISTS quiz_sessions (
    id TEXT PRIMARY KEY NOT NULL,
    schema_version INTEGER NOT NULL CHECK (schema_version = 1),
    title TEXT NOT NULL,
    join_token TEXT,
    published_at INTEGER,
    expires_at INTEGER,
    registration_closed_at INTEGER,
    CHECK (
        (
            published_at IS NULL AND expires_at IS NULL
            AND registration_closed_at IS NULL
        ) OR (
            published_at IS NOT NULL AND expires_at IS NOT NULL
            AND expires_at > published_at
            AND (
                registration_closed_at IS NULL
                OR registration_closed_at BETWEEN published_at AND expires_at - 1
            )
        )
    )
);

CREATE TABLE IF NOT EXISTS questions (
    session_id TEXT NOT NULL,
    id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    text TEXT NOT NULL,
    correct_option_id TEXT NOT NULL,
    PRIMARY KEY (session_id, id),
    UNIQUE (session_id, position),
    FOREIGN KEY (session_id) REFERENCES quiz_sessions (id) ON DELETE CASCADE,
    -- Вопрос записывается раньше вариантов, поэтому проверяем ссылку при COMMIT.
    FOREIGN KEY (session_id, id, correct_option_id)
        REFERENCES answer_options (session_id, question_id, id)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE IF NOT EXISTS answer_options (
    session_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    text TEXT NOT NULL,
    PRIMARY KEY (session_id, question_id, id),
    UNIQUE (session_id, question_id, position),
    FOREIGN KEY (session_id, question_id)
        REFERENCES questions (session_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS participants (
    session_id TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    PRIMARY KEY (session_id, id),
    FOREIGN KEY (session_id) REFERENCES quiz_sessions (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS answers (
    session_id TEXT NOT NULL,
    participant_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    option_id TEXT NOT NULL,
    PRIMARY KEY (session_id, participant_id, question_id),
    FOREIGN KEY (session_id, participant_id)
        REFERENCES participants (session_id, id) ON DELETE CASCADE,
    FOREIGN KEY (session_id, question_id, option_id)
        REFERENCES answer_options (session_id, question_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_answers_option
    ON answers (session_id, question_id, option_id);