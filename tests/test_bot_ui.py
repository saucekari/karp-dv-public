import unittest

from aiogram.enums import ParseMode
from aiogram.types import InputMediaPhoto, InputMediaVideo

from bot import (
    _format_admin_stats,
    _input_media,
    _main_menu,
    _match_caption,
    _parse_admin_ids,
    _profile_keyboard,
)
import bot


class ProfileCardKeyboardTests(unittest.TestCase):
    def test_admin_ids_are_parsed_and_invalid_values_are_rejected(self) -> None:
        self.assertEqual(_parse_admin_ids("123, 456"), frozenset({123, 456}))
        self.assertEqual(_parse_admin_ids(""), frozenset())
        with self.assertRaises(ValueError):
            _parse_admin_ids("not-a-telegram-id")

    def test_admin_menu_button_is_visible_only_to_configured_admin(self) -> None:
        original_admin_ids = bot.admin_ids
        try:
            bot.admin_ids = frozenset({123})
            regular_labels = [
                button.text for row in _main_menu(456).keyboard for button in row
            ]
            admin_labels = [
                button.text for row in _main_menu(123).keyboard for button in row
            ]
        finally:
            bot.admin_ids = original_admin_ids

        self.assertNotIn("🛠 Адмін-панель", regular_labels)
        self.assertIn("🛠 Адмін-панель", admin_labels)

    def test_admin_stats_display_all_aggregate_metrics(self) -> None:
        text = _format_admin_stats(
            {
                "activated_users": 10,
                "active_last_7_days": 4,
                "profiles": 8,
                "likes": 12,
                "matches": 3,
                "profiles_with_media": 6,
            }
        )

        self.assertIn("Активували бота: <b>10</b>", text)
        self.assertIn("Активні за останні 7 днів: <b>4</b>", text)
        self.assertIn("Взаємні симпатії: <b>3</b>", text)

    def test_candidate_card_has_media_navigation_and_swipe_buttons(self) -> None:
        keyboard = _profile_keyboard(42, media_count=3, media_index=1, can_swipe=True)

        self.assertIsNotNone(keyboard)
        self.assertEqual(
            [button.callback_data for button in keyboard.inline_keyboard[0]],
            ["profile_media:42:0", "profile_media:current", "profile_media:42:2"],
        )
        self.assertEqual(
            [button.callback_data for button in keyboard.inline_keyboard[1]],
            ["swipe:like:42", "swipe:skip:42"],
        )

    def test_single_media_candidate_has_like_and_skip_buttons(self) -> None:
        keyboard = _profile_keyboard(42, media_count=1, media_index=0, can_swipe=True)

        self.assertEqual(len(keyboard.inline_keyboard), 1)
        self.assertEqual(
            [button.callback_data for button in keyboard.inline_keyboard[0]],
            ["swipe:like:42", "swipe:skip:42"],
        )

    def test_own_profile_can_browse_album_without_swipe_buttons(self) -> None:
        keyboard = _profile_keyboard(42, media_count=2, media_index=0, can_swipe=False)

        self.assertEqual(len(keyboard.inline_keyboard), 1)
        self.assertEqual(
            [button.callback_data for button in keyboard.inline_keyboard[0]],
            ["profile_media:42:1", "profile_media:current", "profile_media:42:1"],
        )

    def test_own_profile_has_quick_media_edit_button(self) -> None:
        keyboard = _profile_keyboard(
            42, media_count=0, media_index=0, can_swipe=False,
            can_edit_media=True,
        )

        self.assertEqual(
            keyboard.inline_keyboard[0][0].callback_data, "profile_media_edit:start"
        )

    def test_match_caption_includes_mutual_like_and_profile_details(self) -> None:
        caption = _match_caption(
            {
                "name": "Kari",
                "age": 18,
                "gender": "female",
                "faculty": "Arts",
                "interests": "Music",
                "bio": "Hello!",
            }
        )

        self.assertIn("Взаємна симпатія", caption)
        self.assertIn("Kari, 18", caption)
        self.assertIn("Hello!", caption)

    def test_saved_profiles_have_collection_navigation_and_match_contact(self) -> None:
        likes = _profile_keyboard(
            42,
            media_count=0,
            media_index=0,
            can_swipe=False,
            collection="likes",
            collection_index=0,
            collection_count=2,
        )
        matches = _profile_keyboard(
            42,
            media_count=0,
            media_index=0,
            can_swipe=False,
            collection="matches",
            collection_index=1,
            collection_count=2,
            is_match=True,
        )

        self.assertEqual(
            [button.callback_data for button in likes.inline_keyboard[0]],
            ["saved:likes:1", "saved:current", "saved:likes:1"],
        )
        self.assertEqual(
            matches.inline_keyboard[0][0].callback_data, "saved:matches:0"
        )
        self.assertEqual(matches.inline_keyboard[1][0].url, "tg://user?id=42")

    def test_media_carousel_preserves_caption_and_type(self) -> None:
        photo = _input_media({"kind": "photo", "file_id": "photo-id"}, "Profile")
        video = _input_media({"kind": "video", "file_id": "video-id"}, "Profile")

        self.assertIsInstance(photo, InputMediaPhoto)
        self.assertIsInstance(video, InputMediaVideo)
        self.assertEqual(photo.caption, "Profile")
        self.assertEqual(video.caption, "Profile")
        self.assertEqual(photo.parse_mode, ParseMode.HTML)
        self.assertEqual(video.parse_mode, ParseMode.HTML)


if __name__ == "__main__":
    unittest.main()
