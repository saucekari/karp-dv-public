CREATE TABLE profiles (
    telegram_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    age INTEGER NOT NULL CHECK (age BETWEEN 16 AND 100),
    gender TEXT NOT NULL CHECK (gender IN ('male', 'female', 'other')),
    faculty TEXT NOT NULL,
    interests TEXT NOT NULL,
    bio TEXT NOT NULL,
    preferred_gender TEXT NOT NULL DEFAULT 'all'
        CHECK (preferred_gender IN ('male', 'female', 'all'))
);

CREATE TABLE profile_media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER NOT NULL REFERENCES profiles(telegram_id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 3),
    kind TEXT NOT NULL CHECK (kind IN ('photo', 'video')),
    file_id TEXT NOT NULL,
    UNIQUE (telegram_id, position)
);

CREATE TABLE swipes (
    from_id INTEGER NOT NULL REFERENCES profiles(telegram_id) ON DELETE CASCADE,
    to_id INTEGER NOT NULL REFERENCES profiles(telegram_id) ON DELETE CASCADE,
    liked INTEGER NOT NULL CHECK (liked IN (0, 1)),
    PRIMARY KEY (from_id, to_id),
    CHECK (from_id != to_id)
);

CREATE TABLE matches (
    user_a INTEGER NOT NULL REFERENCES profiles(telegram_id) ON DELETE CASCADE,
    user_b INTEGER NOT NULL REFERENCES profiles(telegram_id) ON DELETE CASCADE,
    PRIMARY KEY (user_a, user_b),
    CHECK (user_a < user_b)
);

CREATE TABLE user_activity (
    telegram_id INTEGER PRIMARY KEY,
    first_seen_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_seen_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE user_states (
    telegram_id INTEGER PRIMARY KEY,
    step TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE INDEX profile_media_telegram_id_idx ON profile_media(telegram_id, position);
CREATE INDEX swipes_from_liked_idx ON swipes(from_id, liked);
