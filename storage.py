import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence

try:
    import sqlite3
except ModuleNotFoundError as error:
    if error.name != "_sqlite3":
        raise
    import pysqlite3 as sqlite3


class Storage:
    def __init__(self, database_path: str) -> None:
        self.database_path = database_path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS profiles (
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

                CREATE TABLE IF NOT EXISTS profile_media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER NOT NULL REFERENCES profiles(telegram_id)
                        ON DELETE CASCADE,
                    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 3),
                    kind TEXT NOT NULL CHECK (kind IN ('photo', 'video')),
                    file_id TEXT NOT NULL,
                    UNIQUE (telegram_id, position)
                );

                CREATE TABLE IF NOT EXISTS swipes (
                    from_id INTEGER NOT NULL REFERENCES profiles(telegram_id)
                        ON DELETE CASCADE,
                    to_id INTEGER NOT NULL REFERENCES profiles(telegram_id)
                        ON DELETE CASCADE,
                    liked INTEGER NOT NULL CHECK (liked IN (0, 1)),
                    PRIMARY KEY (from_id, to_id),
                    CHECK (from_id != to_id)
                );

                CREATE TABLE IF NOT EXISTS matches (
                    user_a INTEGER NOT NULL REFERENCES profiles(telegram_id)
                        ON DELETE CASCADE,
                    user_b INTEGER NOT NULL REFERENCES profiles(telegram_id)
                        ON DELETE CASCADE,
                    PRIMARY KEY (user_a, user_b),
                    CHECK (user_a < user_b)
                );

                CREATE TABLE IF NOT EXISTS user_activity (
                    telegram_id INTEGER PRIMARY KEY,
                    first_seen_at TEXT NOT NULL DEFAULT
                        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    last_seen_at TEXT NOT NULL DEFAULT
                        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                """
            )
            self._migrate_minimum_age(connection)

    @staticmethod
    def _migrate_minimum_age(connection: sqlite3.Connection) -> None:
        row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'profiles'"
        ).fetchone()
        if row is None or re.search(r"\bage\s*>=\s*18\b", row["sql"] or "") is None:
            return

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute("BEGIN")
            connection.execute(
                """
                CREATE TABLE profiles_new (
                    telegram_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    age INTEGER NOT NULL CHECK (age BETWEEN 16 AND 100),
                    gender TEXT NOT NULL CHECK (gender IN ('male', 'female', 'other')),
                    faculty TEXT NOT NULL,
                    interests TEXT NOT NULL,
                    bio TEXT NOT NULL,
                    preferred_gender TEXT NOT NULL DEFAULT 'all'
                        CHECK (preferred_gender IN ('male', 'female', 'all'))
                )
                """
            )
            connection.execute(
                """
                INSERT INTO profiles_new
                    (telegram_id, name, age, gender, faculty, interests, bio,
                     preferred_gender)
                SELECT telegram_id, name, age, gender, faculty, interests, bio,
                       preferred_gender
                FROM profiles
                """
            )
            connection.execute("DROP TABLE profiles")
            connection.execute("ALTER TABLE profiles_new RENAME TO profiles")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")

    def save_profile(
        self,
        telegram_id: int,
        name: str,
        age: int,
        gender: str,
        faculty: str,
        interests: str,
        bio: str,
        media: Sequence[tuple[str, str]],
    ) -> None:
        if len(media) > 4:
            raise ValueError("A profile can contain at most four media items")
        if not 16 <= age <= 100:
            raise ValueError("Profile age must be between 16 and 100")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO profiles
                    (telegram_id, name, age, gender, faculty, interests, bio)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (telegram_id) DO UPDATE SET
                    name = excluded.name,
                    age = excluded.age,
                    gender = excluded.gender,
                    faculty = excluded.faculty,
                    interests = excluded.interests,
                    bio = excluded.bio
                """,
                (telegram_id, name, age, gender, faculty, interests, bio),
            )
            connection.execute(
                "DELETE FROM profile_media WHERE telegram_id = ?", (telegram_id,)
            )
            connection.executemany(
                """
                INSERT INTO profile_media (telegram_id, position, kind, file_id)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (telegram_id, position, kind, file_id)
                    for position, (kind, file_id) in enumerate(media)
                ],
            )

    def get_profile(self, telegram_id: int) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM profiles WHERE telegram_id = ?", (telegram_id,)
            ).fetchone()
            return dict(row) if row else None

    def get_media(self, telegram_id: int) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT kind, file_id FROM profile_media
                WHERE telegram_id = ? ORDER BY position
                """,
                (telegram_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def set_profile_media(
        self, telegram_id: int, media: Sequence[tuple[str, str]]
    ) -> None:
        if not 1 <= len(media) <= 4:
            raise ValueError("A profile must have between one and four media items")
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM profiles WHERE telegram_id = ?", (telegram_id,)
            ).fetchone() is None:
                raise ValueError("Profile does not exist")
            connection.execute(
                "DELETE FROM profile_media WHERE telegram_id = ?", (telegram_id,)
            )
            connection.executemany(
                """
                INSERT INTO profile_media (telegram_id, position, kind, file_id)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (telegram_id, position, kind, file_id)
                    for position, (kind, file_id) in enumerate(media)
                ],
            )

    def set_preferred_gender(self, telegram_id: int, preferred_gender: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE profiles SET preferred_gender = ? WHERE telegram_id = ?",
                (preferred_gender, telegram_id),
            )

    def find_candidate(self, telegram_id: int) -> dict | None:
        with self._connect() as connection:
            new_candidate = connection.execute(
                """
                SELECT candidate.*
                FROM profiles AS me
                JOIN profiles AS candidate ON candidate.telegram_id != me.telegram_id
                WHERE me.telegram_id = ?
                  AND (
                    me.preferred_gender = 'all'
                    OR candidate.gender = me.preferred_gender
                  )
                  AND (
                    candidate.preferred_gender = 'all'
                    OR candidate.preferred_gender = me.gender
                  )
                  AND (me.age < 18) = (candidate.age < 18)
                  AND NOT EXISTS (
                    SELECT 1 FROM swipes
                    WHERE from_id = me.telegram_id
                      AND to_id = candidate.telegram_id
                  )
                ORDER BY RANDOM()
                LIMIT 1
                """,
                (telegram_id,),
            ).fetchone()
            if new_candidate:
                return dict(new_candidate)

            repeated_candidate = connection.execute(
                """
                SELECT candidate.*
                FROM profiles AS me
                JOIN profiles AS candidate ON candidate.telegram_id != me.telegram_id
                JOIN swipes
                  ON swipes.from_id = me.telegram_id
                 AND swipes.to_id = candidate.telegram_id
                 AND swipes.liked = 0
                WHERE me.telegram_id = ?
                  AND (
                    me.preferred_gender = 'all'
                    OR candidate.gender = me.preferred_gender
                  )
                  AND (
                    candidate.preferred_gender = 'all'
                    OR candidate.preferred_gender = me.gender
                  )
                  AND (me.age < 18) = (candidate.age < 18)
                ORDER BY RANDOM()
                LIMIT 1
                """,
                (telegram_id,),
            ).fetchone()
            if repeated_candidate:
                connection.execute(
                    "DELETE FROM swipes WHERE from_id = ? AND to_id = ? AND liked = 0",
                    (telegram_id, repeated_candidate["telegram_id"]),
                )
                return dict(repeated_candidate)
            return None

    def is_candidate(self, telegram_id: int, candidate_id: int) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT 1
                FROM profiles AS me
                JOIN profiles AS candidate
                  ON candidate.telegram_id = ?
                 AND candidate.telegram_id != me.telegram_id
                WHERE me.telegram_id = ?
                  AND (
                    me.preferred_gender = 'all'
                    OR candidate.gender = me.preferred_gender
                  )
                  AND (
                    candidate.preferred_gender = 'all'
                    OR candidate.preferred_gender = me.gender
                  )
                  AND (me.age < 18) = (candidate.age < 18)
                  AND NOT EXISTS (
                    SELECT 1 FROM swipes
                    WHERE from_id = me.telegram_id
                      AND to_id = candidate.telegram_id
                  )
                """,
                (candidate_id, telegram_id),
            ).fetchone()
            return row is not None

    def get_liked_profiles(self, telegram_id: int) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT profiles.*
                FROM swipes
                JOIN profiles ON profiles.telegram_id = swipes.to_id
                WHERE swipes.from_id = ? AND swipes.liked = 1
                ORDER BY swipes.rowid DESC
                """,
                (telegram_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_matches(self, telegram_id: int) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT other.*
                FROM matches
                JOIN profiles AS other
                  ON other.telegram_id = CASE
                    WHEN matches.user_a = ? THEN matches.user_b
                    ELSE matches.user_a
                  END
                WHERE matches.user_a = ? OR matches.user_b = ?
                ORDER BY matches.rowid DESC
                """,
                (telegram_id, telegram_id, telegram_id),
            ).fetchall()
            return [dict(row) for row in rows]

    def record_activity(self, telegram_id: int) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO user_activity (telegram_id)
                VALUES (?)
                ON CONFLICT (telegram_id) DO UPDATE SET
                    last_seen_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                """,
                (telegram_id,),
            )

    def get_admin_stats(self) -> dict[str, int]:
        with self._connect() as connection:
            return {
                "activated_users": connection.execute(
                    "SELECT COUNT(*) FROM user_activity"
                ).fetchone()[0],
                "active_last_7_days": connection.execute(
                    """
                    SELECT COUNT(*) FROM user_activity
                    WHERE last_seen_at >= strftime(
                        '%Y-%m-%dT%H:%M:%fZ', 'now', '-7 days'
                    )
                    """
                ).fetchone()[0],
                "profiles": connection.execute(
                    "SELECT COUNT(*) FROM profiles"
                ).fetchone()[0],
                "likes": connection.execute(
                    "SELECT COUNT(*) FROM swipes WHERE liked = 1"
                ).fetchone()[0],
                "matches": connection.execute(
                    "SELECT COUNT(*) FROM matches"
                ).fetchone()[0],
                "profiles_with_media": connection.execute(
                    "SELECT COUNT(DISTINCT telegram_id) FROM profile_media"
                ).fetchone()[0],
            }

    def record_swipe(self, from_id: int, to_id: int, liked: bool) -> str:
        if from_id == to_id:
            return "invalid"

        with self._connect() as connection:
            profile_count = connection.execute(
                """
                SELECT COUNT(*) FROM profiles
                WHERE telegram_id IN (?, ?)
                """,
                (from_id, to_id),
            ).fetchone()[0]
            if profile_count != 2:
                return "invalid"

            cursor = connection.execute(
                "INSERT OR IGNORE INTO swipes (from_id, to_id, liked) VALUES (?, ?, ?)",
                (from_id, to_id, int(liked)),
            )
            if cursor.rowcount == 0:
                return "already_swiped"

            reciprocal_like = connection.execute(
                "SELECT 1 FROM swipes WHERE from_id = ? AND to_id = ? AND liked = 1",
                (to_id, from_id),
            ).fetchone()
            if liked and reciprocal_like:
                user_a, user_b = sorted((from_id, to_id))
                connection.execute(
                    "INSERT OR IGNORE INTO matches (user_a, user_b) VALUES (?, ?)",
                    (user_a, user_b),
                )
                return "matched"
            return "recorded"
