import sqlite3
import tempfile
import unittest
from pathlib import Path

from storage import Storage


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage = Storage(str(Path(self.temp_dir.name) / "bot.sqlite3"))
        self.storage.initialize()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def add_profile(
        self,
        telegram_id: int,
        gender: str,
        preferred_gender: str = "all",
        age: int = 20,
        media: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.storage.save_profile(
            telegram_id=telegram_id,
            name=f"Student {telegram_id}",
            age=age,
            gender=gender,
            faculty="Engineering",
            interests="Music",
            bio="Hello",
            media=media,
        )
        self.storage.set_preferred_gender(telegram_id, preferred_gender)

    def test_candidates_respect_both_users_gender_preferences(self) -> None:
        self.add_profile(1, "male", "female")
        self.add_profile(2, "female", "male")
        self.add_profile(3, "male", "male")

        candidate = self.storage.find_candidate(1)

        self.assertEqual(candidate["telegram_id"], 2)

    def test_skipped_candidate_is_available_again_after_exhaustion(self) -> None:
        self.add_profile(1, "male")
        self.add_profile(2, "female")
        self.assertEqual(self.storage.find_candidate(1)["telegram_id"], 2)
        self.assertTrue(self.storage.is_candidate(1, 2))

        self.assertEqual(self.storage.record_swipe(1, 2, False), "recorded")
        self.assertEqual(self.storage.find_candidate(1)["telegram_id"], 2)
        self.assertTrue(self.storage.is_candidate(1, 2))

    def test_skipped_profiles_repeat_after_all_new_profiles_are_seen(self) -> None:
        self.add_profile(1, "male")
        self.add_profile(2, "female")
        self.add_profile(3, "female")

        first = self.storage.find_candidate(1)
        self.assertIn(first["telegram_id"], {2, 3})
        self.assertEqual(self.storage.record_swipe(1, first["telegram_id"], False), "recorded")

        second = self.storage.find_candidate(1)
        self.assertNotEqual(first["telegram_id"], second["telegram_id"])
        self.assertEqual(self.storage.record_swipe(1, second["telegram_id"], False), "recorded")

        repeated = self.storage.find_candidate(1)

        self.assertIn(repeated["telegram_id"], {2, 3})
        self.assertTrue(self.storage.is_candidate(1, repeated["telegram_id"]))

    def test_liked_profiles_do_not_repeat_when_candidates_are_exhausted(self) -> None:
        self.add_profile(1, "male")
        self.add_profile(2, "female")
        self.assertEqual(self.storage.record_swipe(1, 2, True), "recorded")

        self.assertIsNone(self.storage.find_candidate(1))

    def test_non_matching_profile_cannot_be_liked(self) -> None:
        self.add_profile(1, "male", "female")
        self.add_profile(2, "male")

        self.assertFalse(self.storage.is_candidate(1, 2))

    def test_minor_profiles_are_only_shown_to_other_minor_profiles(self) -> None:
        self.add_profile(1, "female", age=16)
        self.add_profile(2, "male", age=17)
        self.add_profile(3, "male", age=18)

        candidate = self.storage.find_candidate(1)

        self.assertEqual(candidate["telegram_id"], 2)
        self.assertTrue(self.storage.is_candidate(1, 2))
        self.assertFalse(self.storage.is_candidate(1, 3))
        self.assertFalse(self.storage.is_candidate(3, 1))

    def test_profile_age_must_be_between_16_and_100(self) -> None:
        for age in (15, 101):
            with self.subTest(age=age):
                with self.assertRaises(ValueError):
                    self.storage.save_profile(
                        telegram_id=age,
                        name="Student",
                        age=age,
                        gender="male",
                        faculty="Engineering",
                        interests="Music",
                        bio="Hello",
                        media=(),
                    )

    def test_existing_database_is_migrated_without_losing_profiles_or_media(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        connection = sqlite3.connect(legacy_path)
        with connection:
            connection.executescript(
                """
                CREATE TABLE profiles (
                    telegram_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    age INTEGER NOT NULL CHECK (age >= 18),
                    gender TEXT NOT NULL CHECK (gender IN ('male', 'female', 'other')),
                    faculty TEXT NOT NULL,
                    interests TEXT NOT NULL,
                    bio TEXT NOT NULL,
                    preferred_gender TEXT NOT NULL DEFAULT 'all'
                        CHECK (preferred_gender IN ('male', 'female', 'all'))
                );
                CREATE TABLE profile_media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER NOT NULL REFERENCES profiles(telegram_id)
                        ON DELETE CASCADE,
                    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 3),
                    kind TEXT NOT NULL CHECK (kind IN ('photo', 'video')),
                    file_id TEXT NOT NULL,
                    UNIQUE (telegram_id, position)
                );
                INSERT INTO profiles VALUES
                    (10, 'Existing', 20, 'female', 'Arts', 'Books', 'Hello', 'all');
                INSERT INTO profile_media (telegram_id, position, kind, file_id)
                    VALUES (10, 0, 'photo', 'existing-photo');
                """
            )
        connection.close()

        migrated_storage = Storage(str(legacy_path))
        migrated_storage.initialize()
        self.assertEqual(migrated_storage.get_profile(10)["name"], "Existing")
        self.assertEqual(
            migrated_storage.get_media(10),
            [{"kind": "photo", "file_id": "existing-photo"}],
        )
        migrated_storage.save_profile(
            telegram_id=11,
            name="New student",
            age=16,
            gender="male",
            faculty="Science",
            interests="Music",
            bio="Hello",
            media=(),
        )
        connection = sqlite3.connect(legacy_path)
        with connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        connection.close()

    def test_mutual_likes_create_match_once(self) -> None:
        self.add_profile(1, "male")
        self.add_profile(2, "female")
        self.add_profile(3, "female")

        self.assertEqual(self.storage.record_swipe(1, 2, True), "recorded")
        self.assertEqual(self.storage.record_swipe(1, 3, True), "recorded")
        self.assertEqual(self.storage.record_swipe(2, 1, True), "matched")
        self.assertEqual(self.storage.record_swipe(2, 1, True), "already_swiped")
        self.assertEqual(
            [profile["telegram_id"] for profile in self.storage.get_liked_profiles(1)],
            [3, 2],
        )
        self.assertEqual(
            [profile["telegram_id"] for profile in self.storage.get_matches(1)], [2]
        )
        self.assertEqual(self.storage.get_matches(3), [])

    def test_admin_stats_track_activated_active_and_engagement_counts(self) -> None:
        self.storage.record_activity(1)
        self.storage.record_activity(1)
        self.storage.record_activity(2)
        self.add_profile(1, "male", media=(("photo", "photo-1"),))
        self.add_profile(2, "female")
        self.add_profile(3, "female")
        self.storage.record_swipe(1, 2, True)
        self.storage.record_swipe(2, 1, True)

        stats = self.storage.get_admin_stats()

        self.assertEqual(
            stats,
            {
                "activated_users": 2,
                "active_last_7_days": 2,
                "profiles": 3,
                "likes": 2,
                "matches": 1,
                "profiles_with_media": 1,
            },
        )

    def test_profile_edit_replaces_media(self) -> None:
        self.add_profile(1, "male", media=(("photo", "photo-id"),))
        self.add_profile(1, "male", media=(("video", "video-id"),))

        self.assertEqual(
            self.storage.get_media(1), [{"kind": "video", "file_id": "video-id"}]
        )

    def test_profile_media_can_be_added_without_changing_profile_fields(self) -> None:
        self.add_profile(1, "female", media=())

        self.storage.set_profile_media(
            1, (("photo", "photo-id"), ("video", "video-id"))
        )

        self.assertEqual(self.storage.get_profile(1)["name"], "Student 1")
        self.assertEqual(
            self.storage.get_media(1),
            [
                {"kind": "photo", "file_id": "photo-id"},
                {"kind": "video", "file_id": "video-id"},
            ],
        )

    def test_profile_media_update_rejects_empty_media(self) -> None:
        self.add_profile(1, "female", media=(("photo", "existing-photo"),))

        with self.assertRaises(ValueError):
            self.storage.set_profile_media(1, ())

        self.assertEqual(
            self.storage.get_media(1),
            [{"kind": "photo", "file_id": "existing-photo"}],
        )

    def test_profile_cannot_store_more_than_four_media_items(self) -> None:
        with self.assertRaises(ValueError):
            self.storage.save_profile(
                telegram_id=1,
                name="Student",
                age=20,
                gender="male",
                faculty="Engineering",
                interests="Music",
                bio="Hello",
                media=(
                    ("photo", "1"),
                    ("photo", "2"),
                    ("photo", "3"),
                    ("photo", "4"),
                    ("photo", "5"),
                ),
            )

    def test_swipe_requires_two_distinct_existing_profiles(self) -> None:
        self.add_profile(1, "male")

        self.assertEqual(self.storage.record_swipe(1, 1, True), "invalid")
        self.assertEqual(self.storage.record_swipe(1, 2, True), "invalid")


if __name__ == "__main__":
    unittest.main()
