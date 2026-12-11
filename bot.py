import asyncio
import html
import logging
import os
from pathlib import Path

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    InputMediaVideo,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from dotenv import load_dotenv

from storage import Storage


class ProfileForm(StatesGroup):
    name = State()
    age = State()
    gender = State()
    faculty = State()
    interests = State()
    bio = State()
    media = State()
    edit_media = State()


router = Router()
storage: Storage
admin_ids: frozenset[int] = frozenset()

MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="👀 Переглянути анкети")],
        [KeyboardButton(text="📝 Моя анкета"), KeyboardButton(text="⚙️ Фільтр")],
        [KeyboardButton(text="💌 Мої вподобання"), KeyboardButton(text="💚 Мої метчі")],
        [KeyboardButton(text="✏️ Змінити анкету")],
    ],
    resize_keyboard=True,
)
GENDER_LABELS = {"male": "Хлопець", "female": "Дівчина", "other": "Інше"}
PREFERENCE_LABELS = {"male": "Хлопців", "female": "Дівчат", "all": "Будь-яку стать"}


def _gender_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Хлопець", callback_data="gender:male"),
                InlineKeyboardButton(text="Дівчина", callback_data="gender:female"),
            ],
            [InlineKeyboardButton(text="Інше", callback_data="gender:other")],
        ]
    )


def _main_menu(telegram_id: int) -> ReplyKeyboardMarkup:
    rows = [row[:] for row in MENU.keyboard]
    if telegram_id in admin_ids:
        rows.append([KeyboardButton(text="🛠 Адмін-панель")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def _onboarding_menu(telegram_id: int) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text="❌ Скасувати заповнення")]]
    if telegram_id in admin_ids:
        rows.append([KeyboardButton(text="🛠 Адмін-панель")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def _parse_admin_ids(value: str | None) -> frozenset[int]:
    if not value or not value.strip():
        return frozenset()
    try:
        return frozenset(int(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as error:
        raise ValueError("ADMIN_IDS must be a comma-separated list of Telegram IDs") from error


def _format_admin_stats(stats: dict[str, int]) -> str:
    return (
        "<b>🛠 Адмін-панель</b>\n\n"
        f"🚀 Активували бота: <b>{stats['activated_users']}</b>\n"
        f"📅 Активні за останні 7 днів: <b>{stats['active_last_7_days']}</b>\n"
        f"📝 Заповнені анкети: <b>{stats['profiles']}</b>\n"
        f"💚 Поставлені вподобання: <b>{stats['likes']}</b>\n"
        f"💕 Взаємні симпатії: <b>{stats['matches']}</b>\n"
        f"📷 Анкети з фото або відео: <b>{stats['profiles_with_media']}</b>"
    )


class ActivityMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user is not None:
            storage.record_activity(user.id)
        return await handler(event, data)


def _admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Оновити", callback_data="admin:refresh"
                )
            ]
        ]
    )


def _preference_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Хлопці", callback_data="preference:male"),
                InlineKeyboardButton(
                    text="Дівчата", callback_data="preference:female"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Будь-яка стать", callback_data="preference:all"
                )
            ],
        ]
    )


def _media_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Готово", callback_data="media:done")]
        ]
    )


def _profile_text(profile: dict) -> str:
    interests = html.escape(profile["interests"] or "Не вказані")
    faculty = html.escape(profile["faculty"] or "Не вказаний")
    bio = html.escape(profile["bio"] or "Без опису")
    gender = GENDER_LABELS.get(profile["gender"], profile["gender"])
    return (
        f"<b>{html.escape(profile['name'])}, {profile['age']}</b>\n"
        f"{gender} · {faculty}\n"
        f"<b>Захоплення:</b> {interests}\n\n"
        f"{bio}"
    )


def _match_caption(profile: dict) -> str:
    gender = GENDER_LABELS.get(profile["gender"], profile["gender"])
    interests = profile["interests"][:100] or "Не вказані"
    bio = profile["bio"][:250] or "Без опису"
    return (
        "💚 Взаємна симпатія! Ви сподобалися одне одному.\n\n"
        f"{profile['name'][:40]}, {profile['age']}\n"
        f"{gender} · {profile['faculty'][:80]}\n"
        f"Захоплення: {interests}\n\n"
        f"{bio}"
    )


def _profile_keyboard(
    telegram_id: int,
    media_count: int,
    media_index: int,
    can_swipe: bool,
    collection: str | None = None,
    collection_index: int = 0,
    collection_count: int = 0,
    is_match: bool = False,
    can_edit_media: bool = False,
) -> InlineKeyboardMarkup | None:
    rows = []
    if media_count > 1:
        previous_index = (media_index - 1) % media_count
        next_index = (media_index + 1) % media_count
        rows.append(
            [
                InlineKeyboardButton(
                    text="⬅️",
                    callback_data=_media_callback_data(
                        telegram_id, previous_index, collection, collection_index
                    ),
                ),
                InlineKeyboardButton(
                    text=f"{media_index + 1}/{media_count}",
                    callback_data="profile_media:current",
                ),
                InlineKeyboardButton(
                    text="➡️",
                    callback_data=_media_callback_data(
                        telegram_id, next_index, collection, collection_index
                    ),
                ),
            ]
        )
    if collection and collection_count > 1:
        previous_index = (collection_index - 1) % collection_count
        next_index = (collection_index + 1) % collection_count
        rows.append(
            [
                InlineKeyboardButton(
                    text="⬅️",
                    callback_data=f"saved:{collection}:{previous_index}",
                ),
                InlineKeyboardButton(
                    text=f"{collection_index + 1}/{collection_count}",
                    callback_data=f"saved:current",
                ),
                InlineKeyboardButton(
                    text="➡️",
                    callback_data=f"saved:{collection}:{next_index}",
                ),
            ]
        )
    if can_swipe:
        rows.append(
            [
                InlineKeyboardButton(
                    text="💚 Подобається",
                    callback_data=f"swipe:like:{telegram_id}",
                ),
                InlineKeyboardButton(
                    text="⏭ Пропустити",
                    callback_data=f"swipe:skip:{telegram_id}",
                ),
            ]
        )
    if is_match:
        rows.append(
            [
                InlineKeyboardButton(
                    text="💬 Написати",
                    url=f"tg://user?id={telegram_id}",
                )
            ]
        )
    if can_edit_media:
        rows.append(
            [
                InlineKeyboardButton(
                    text="📷 Додати / змінити фото",
                    callback_data="profile_media_edit:start",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def _media_callback_data(
    telegram_id: int,
    media_index: int,
    collection: str | None,
    collection_index: int,
) -> str:
    callback_data = f"profile_media:{telegram_id}:{media_index}"
    if collection:
        callback_data += f":{collection}:{collection_index}"
    return callback_data


def _input_media(
    item: dict, caption: str
) -> InputMediaPhoto | InputMediaVideo:
    media_options = {
        "media": item["file_id"],
        "caption": caption,
        "parse_mode": ParseMode.HTML,
    }
    if item["kind"] == "photo":
        return InputMediaPhoto(**media_options)
    return InputMediaVideo(**media_options)


async def _send_profile(
    bot: Bot,
    chat_id: int,
    profile: dict,
    can_swipe: bool = False,
    collection: str | None = None,
    collection_index: int = 0,
    collection_count: int = 0,
    is_match: bool = False,
    is_own_profile: bool = False,
) -> None:
    media = storage.get_media(profile["telegram_id"])
    keyboard = _profile_keyboard(
        profile["telegram_id"],
        len(media),
        0,
        can_swipe,
        collection,
        collection_index,
        collection_count,
        is_match,
        is_own_profile,
    )
    caption = _profile_text(profile)
    if not media:
        no_media_notice = (
            "\n\n📷 Фото чи відео ще не додані. Натисни кнопку нижче, "
            "щоб завантажити їх."
            if is_own_profile
            else "\n\n📷 Фото чи відео до анкети не додані."
        )
        await bot.send_message(
            chat_id,
            f"{caption}{no_media_notice}",
            reply_markup=keyboard,
        )
        return

    first_media = media[0]
    send_media = (
        bot.send_photo
        if first_media["kind"] == "photo"
        else bot.send_video
    )
    await send_media(
        chat_id,
        first_media["file_id"],
        caption=caption,
        reply_markup=keyboard,
        parse_mode=ParseMode.HTML,
    )


async def _start_onboarding(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(ProfileForm.name)
    await message.answer(
        "Заповнімо анкету! Як тебе показувати іншим? "
        "Напиши ім'я або ім'я та прізвище (до 40 символів).",
        reply_markup=_onboarding_menu(message.from_user.id),
    )


async def _show_next_candidate(bot: Bot, chat_id: int, telegram_id: int) -> None:
    candidate = storage.find_candidate(telegram_id)
    if candidate is None:
        await bot.send_message(
            chat_id,
            "Поки що відповідних анкет немає. Зазирни пізніше або зміни фільтр.",
            reply_markup=_main_menu(telegram_id),
        )
        return

    await _send_profile(bot, chat_id, candidate, can_swipe=True)


async def _send_match_notification(
    bot: Bot, recipient_id: int, other_profile: dict
) -> None:
    link = f"tg://user?id={other_profile['telegram_id']}"
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Написати {other_profile['name']}", url=link
                )
            ]
        ]
    )
    try:
        media = storage.get_media(other_profile["telegram_id"])
        if media:
            first_media = media[0]
            send_media = (
                bot.send_photo
                if first_media["kind"] == "photo"
                else bot.send_video
            )
            await send_media(
                recipient_id,
                first_media["file_id"],
                caption=_match_caption(other_profile),
                reply_markup=keyboard,
                parse_mode=None,
            )
        else:
            await bot.send_message(
                recipient_id,
                f"💚 Взаємна симпатія! Ви сподобалися одне одному.\n"
                f"Анкета: {_profile_text(other_profile)}\n\n"
                "📷 Фото чи відео до анкети не додані.",
                reply_markup=keyboard,
            )
    except TelegramForbiddenError:
        logging.warning(
            "Не вдалося сповістити користувача %s про збіг: бот заблоковано",
            recipient_id,
        )


@router.message(CommandStart())
async def start(message: Message, state: FSMContext) -> None:
    await state.clear()
    profile = storage.get_profile(message.from_user.id)
    if profile:
        await message.answer(
            f"З поверненням, {html.escape(profile['name'])}!",
            reply_markup=_main_menu(message.from_user.id),
        )
        return
    await _start_onboarding(message, state)


@router.message(F.text == "❌ Скасувати заповнення")
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    if storage.get_profile(message.from_user.id):
        await message.answer(
            "Заповнення скасовано.", reply_markup=_main_menu(message.from_user.id)
        )
    else:
        await message.answer(
            "Заповнення скасовано. Щоб створити анкету, натисни "
            "«✏️ Змінити анкету».",
            reply_markup=_main_menu(message.from_user.id),
        )


@router.message(F.text == "✏️ Змінити анкету")
async def edit_profile(message: Message, state: FSMContext) -> None:
    await _start_onboarding(message, state)


@router.message(F.text == "📝 Моя анкета")
async def show_own_profile(message: Message) -> None:
    profile = storage.get_profile(message.from_user.id)
    if profile is None:
        await message.answer(
            "Спочатку створи анкету: натисни «✏️ Змінити анкету»."
        )
        return
    await _send_profile(
        message.bot, message.chat.id, profile, is_own_profile=True
    )


@router.message(ProfileForm.name)
async def receive_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if not name or len(name) > 40:
        await message.answer("Ім'я має містити від 1 до 40 символів. Спробуй ще раз.")
        return
    await state.update_data(name=name)
    await state.set_state(ProfileForm.age)
    await message.answer(
        "Скільки тобі років? У боті можуть реєструватися користувачі від 16 років."
    )


@router.message(ProfileForm.age)
async def receive_age(message: Message, state: FSMContext) -> None:
    try:
        age = int((message.text or "").strip())
    except ValueError:
        age = 0
    if not 16 <= age <= 100:
        await message.answer("Вкажи вік від 16 до 100 років.")
        return
    await state.update_data(age=age)
    await state.set_state(ProfileForm.gender)
    await message.answer("Обери свою стать:", reply_markup=_gender_keyboard())


@router.callback_query(ProfileForm.gender, F.data.startswith("gender:"))
async def receive_gender(callback: CallbackQuery, state: FSMContext) -> None:
    gender = callback.data.split(":", maxsplit=1)[1]
    if gender not in GENDER_LABELS:
        await callback.answer("Невідомий варіант.", show_alert=True)
        return
    await state.update_data(gender=gender)
    await state.set_state(ProfileForm.faculty)
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("На якому ти факультеті? (до 100 символів)")


@router.message(ProfileForm.faculty)
async def receive_faculty(message: Message, state: FSMContext) -> None:
    faculty = (message.text or "").strip()
    if not faculty or len(faculty) > 100:
        await message.answer("Напиши назву факультету (від 1 до 100 символів).")
        return
    await state.update_data(faculty=faculty)
    await state.set_state(ProfileForm.interests)
    await message.answer(
        "Розкажи про свої захоплення через кому (до 300 символів)."
    )


@router.message(ProfileForm.interests)
async def receive_interests(message: Message, state: FSMContext) -> None:
    interests = (message.text or "").strip()
    if len(interests) > 300:
        await message.answer("Скороти список захоплень до 300 символів.")
        return
    await state.update_data(interests=interests)
    await state.set_state(ProfileForm.bio)
    await message.answer("Додай кілька слів про себе (до 500 символів).")


@router.message(ProfileForm.bio)
async def receive_bio(message: Message, state: FSMContext) -> None:
    bio = (message.text or "").strip()
    if len(bio) > 500:
        await message.answer("Опис має містити не більше 500 символів.")
        return
    await state.update_data(bio=bio, media=[])
    await state.set_state(ProfileForm.media)
    await message.answer(
        "Надішли до чотирьох фото або відео. Коли закінчиш, натисни «Готово». "
        "Цей крок можна пропустити.",
        reply_markup=_media_keyboard(),
    )


@router.message(ProfileForm.media)
@router.message(ProfileForm.edit_media)
async def receive_media(message: Message, state: FSMContext) -> None:
    if message.photo:
        kind, file_id = "photo", message.photo[-1].file_id
    elif message.video:
        kind, file_id = "video", message.video.file_id
    else:
        await message.answer("Надсилати можна лише фото або відео.")
        return

    data = await state.get_data()
    media = data.get("media", [])
    if len(media) >= 4:
        await message.answer("В анкеті може бути не більше чотирьох медіафайлів.")
        return
    media.append((kind, file_id))
    await state.update_data(media=media)
    await message.answer(
        f"Додано {len(media)} із 4. Можеш надіслати ще або натиснути «Готово».",
        reply_markup=_media_keyboard(),
    )


@router.callback_query(ProfileForm.media, F.data == "media:done")
async def finish_profile(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    storage.save_profile(
        telegram_id=callback.from_user.id,
        name=data["name"],
        age=data["age"],
        gender=data["gender"],
        faculty=data["faculty"],
        interests=data["interests"],
        bio=data["bio"],
        media=data.get("media", []),
    )
    await state.clear()
    await callback.answer("Анкету збережено!")
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        "Готово! Анкету опубліковано. Успіхів у пошуку нових знайомств 💚",
        reply_markup=_main_menu(callback.from_user.id),
    )


@router.callback_query(F.data == "profile_media_edit:start")
async def start_profile_media_edit(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if storage.get_profile(callback.from_user.id) is None:
        await callback.answer("Спочатку створи анкету.", show_alert=True)
        return
    await state.clear()
    await state.set_state(ProfileForm.edit_media)
    await state.update_data(media=[])
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        "Надішли від 1 до 4 фото або відео. Нові файли замінять медіа в анкеті. "
        "Коли закінчиш, натисни «Готово».",
        reply_markup=_media_keyboard(),
    )


@router.callback_query(ProfileForm.edit_media, F.data == "media:done")
async def finish_profile_media_edit(
    callback: CallbackQuery, state: FSMContext
) -> None:
    data = await state.get_data()
    media = data.get("media", [])
    if not media:
        await callback.answer("Надішли хоча б одне фото або відео.", show_alert=True)
        return
    storage.set_profile_media(callback.from_user.id, media)
    await state.clear()
    await callback.answer("Фото та відео анкети оновлено!")
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        "Фото та відео анкети оновлено 💚",
        reply_markup=_main_menu(callback.from_user.id),
    )


@router.message(F.text == "👀 Переглянути анкети")
async def browse(message: Message, state: FSMContext) -> None:
    await state.clear()
    if storage.get_profile(message.from_user.id) is None:
        await _start_onboarding(message, state)
        return
    await _show_next_candidate(message.bot, message.chat.id, message.from_user.id)


async def _edit_saved_profile(
    callback: CallbackQuery, collection: str, index: int
) -> None:
    if collection == "likes":
        profiles = storage.get_liked_profiles(callback.from_user.id)
        empty_message = "Ти ще нікому не ставила вподобання."
    elif collection == "matches":
        profiles = storage.get_matches(callback.from_user.id)
        empty_message = "У тебе поки немає взаємних симпатій."
    else:
        await callback.answer("Невідомий список.", show_alert=True)
        return

    if not profiles:
        await callback.answer(empty_message, show_alert=True)
        return
    if not 0 <= index < len(profiles):
        await callback.answer("Ця анкета більше недоступна.", show_alert=True)
        return

    profile = profiles[index]
    media = storage.get_media(profile["telegram_id"])
    keyboard = _profile_keyboard(
        profile["telegram_id"],
        len(media),
        0,
        can_swipe=False,
        collection=collection,
        collection_index=index,
        collection_count=len(profiles),
        is_match=collection == "matches",
    )
    message_has_media = bool(callback.message.photo or callback.message.video)
    if media and message_has_media:
        await callback.message.edit_media(
            media=_input_media(media[0], _profile_text(profile)),
            reply_markup=keyboard,
        )
    elif not media and not message_has_media:
        await callback.message.edit_text(
            f"{_profile_text(profile)}\n\n📷 Фото чи відео ще не додані.",
            reply_markup=keyboard,
            parse_mode=ParseMode.HTML,
        )
    else:
        await callback.answer()
        await callback.message.delete()
        await _send_profile(
            callback.bot,
            callback.message.chat.id,
            profile,
            collection=collection,
            collection_index=index,
            collection_count=len(profiles),
            is_match=collection == "matches",
        )
        return
    await callback.answer()


@router.message(F.text == "💌 Мої вподобання")
async def show_liked_profiles(message: Message) -> None:
    profiles = storage.get_liked_profiles(message.from_user.id)
    if not profiles:
        await message.answer("Ти ще нікому не ставила вподобання.")
        return
    await _send_profile(
        message.bot,
        message.chat.id,
        profiles[0],
        collection="likes",
        collection_count=len(profiles),
    )


@router.message(F.text == "💚 Мої метчі")
async def show_matches(message: Message) -> None:
    profiles = storage.get_matches(message.from_user.id)
    if not profiles:
        await message.answer("У тебе поки немає взаємних симпатій.")
        return
    await _send_profile(
        message.bot,
        message.chat.id,
        profiles[0],
        collection="matches",
        collection_count=len(profiles),
        is_match=True,
    )


@router.callback_query(F.data.startswith("saved:"))
async def browse_saved_profiles(callback: CallbackQuery) -> None:
    if callback.data == "saved:current":
        await callback.answer()
        return
    try:
        _, collection, index_text = callback.data.split(":")
        index = int(index_text)
    except (AttributeError, ValueError):
        await callback.answer("Ця анкета більше недоступна.", show_alert=True)
        return
    await _edit_saved_profile(callback, collection, index)


@router.callback_query(F.data.startswith("profile_media:"))
async def change_profile_media(callback: CallbackQuery) -> None:
    if callback.data == "profile_media:current":
        await callback.answer()
        return
    try:
        parts = callback.data.split(":")
        if len(parts) not in {3, 5}:
            raise ValueError("Invalid media callback")
        _, telegram_id_text, media_index_text = parts[:3]
        telegram_id = int(telegram_id_text)
        media_index = int(media_index_text)
        collection = parts[3] if len(parts) == 5 else None
        collection_index = int(parts[4]) if len(parts) == 5 else 0
    except (AttributeError, ValueError):
        await callback.answer("Це фото більше недоступне.", show_alert=True)
        return

    profile = storage.get_profile(telegram_id)
    media = storage.get_media(telegram_id)
    is_own_profile = telegram_id == callback.from_user.id
    can_swipe = not is_own_profile and collection is None
    if (
        profile is None
        or media_index < 0
        or media_index >= len(media)
        or (can_swipe and not storage.is_candidate(callback.from_user.id, telegram_id))
    ):
        await callback.answer("Це фото більше недоступне.", show_alert=True)
        return

    await callback.message.edit_media(
        media=_input_media(media[media_index], _profile_text(profile)),
        reply_markup=_profile_keyboard(
            telegram_id,
            len(media),
            media_index,
            can_swipe,
            collection,
            collection_index,
            len(storage.get_liked_profiles(callback.from_user.id))
            if collection == "likes"
            else len(storage.get_matches(callback.from_user.id))
            if collection == "matches"
            else 0,
            collection == "matches",
            is_own_profile,
        ),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("swipe:"))
async def swipe(callback: CallbackQuery) -> None:
    try:
        _, action, candidate_id_text = callback.data.split(":", maxsplit=2)
        candidate_id = int(candidate_id_text)
    except (AttributeError, ValueError):
        await callback.answer("Ця анкета більше недоступна.", show_alert=True)
        return

    if action not in {"like", "skip"}:
        await callback.answer("Невідома дія.", show_alert=True)
        return

    user_id = callback.from_user.id
    candidate = storage.get_profile(candidate_id)
    if (
        candidate is None
        or storage.get_profile(user_id) is None
        or not storage.is_candidate(user_id, candidate_id)
    ):
        await callback.answer("Ця анкета більше недоступна.", show_alert=True)
        return

    result = storage.record_swipe(user_id, candidate_id, action == "like")
    if result == "invalid":
        await callback.answer("Не вдалося обробити анкету.", show_alert=True)
        return
    if result == "already_swiped":
        await callback.answer("Цю анкету вже переглянуто.")
        await callback.message.edit_reply_markup(reply_markup=None)
        await _show_next_candidate(callback.bot, callback.message.chat.id, user_id)
        return

    await callback.answer(
        "Уподобання надіслано 💚" if action == "like" else "Анкету пропущено"
    )
    await callback.message.edit_reply_markup(reply_markup=None)
    if result == "matched":
        current_profile = storage.get_profile(user_id)
        await _send_match_notification(callback.bot, user_id, candidate)
        await _send_match_notification(callback.bot, candidate_id, current_profile)

    await _show_next_candidate(callback.bot, callback.message.chat.id, user_id)


async def _send_admin_panel(message: Message) -> None:
    await message.answer(
        _format_admin_stats(storage.get_admin_stats()),
        reply_markup=_admin_keyboard(),
    )


@router.message(F.text == "🛠 Адмін-панель")
async def show_admin_panel(message: Message) -> None:
    if message.from_user.id not in admin_ids:
        await message.answer("У тебе немає доступу до адмін-панелі.")
        return
    await _send_admin_panel(message)


@router.callback_query(F.data == "admin:refresh")
async def refresh_admin_panel(callback: CallbackQuery) -> None:
    if callback.from_user.id not in admin_ids:
        await callback.answer("У тебе немає доступу.", show_alert=True)
        return
    await callback.message.edit_text(
        _format_admin_stats(storage.get_admin_stats()),
        reply_markup=_admin_keyboard(),
    )
    await callback.answer("Статистику оновлено.")


@router.message(F.text == "⚙️ Фільтр")
async def settings(message: Message) -> None:
    profile = storage.get_profile(message.from_user.id)
    if profile is None:
        await message.answer(
            "Спочатку створи анкету: натисни «✏️ Змінити анкету»."
        )
        return
    current = PREFERENCE_LABELS[profile["preferred_gender"]]
    await message.answer(
        f"Зараз у вподобаннях: <b>{current}</b>. Обери, кого хочеш бачити "
        "в анкетах. Це налаштування не змінює твою анкету:",
        reply_markup=_preference_keyboard(),
    )


@router.callback_query(F.data.startswith("preference:"))
async def update_preference(callback: CallbackQuery) -> None:
    preferred_gender = callback.data.split(":", maxsplit=1)[1]
    if preferred_gender not in PREFERENCE_LABELS:
        await callback.answer("Невідомий варіант.", show_alert=True)
        return
    if storage.get_profile(callback.from_user.id) is None:
        await callback.answer(
            "Спочатку створи анкету кнопкою «Змінити анкету».",
            show_alert=True,
        )
        return
    storage.set_preferred_gender(callback.from_user.id, preferred_gender)
    await callback.answer("Фільтр оновлено.")
    await callback.message.edit_text(
        f"Вподобання оновлено: <b>{PREFERENCE_LABELS[preferred_gender]}</b>."
    )


async def main() -> None:
    load_dotenv()
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError(
            "Не задано BOT_TOKEN. Додайте змінну середовища BOT_TOKEN "
            "або вкажіть її у локальному файлі .env."
        )

    global admin_ids
    admin_ids = _parse_admin_ids(os.getenv("ADMIN_IDS"))
    database_path = os.getenv("DATABASE_PATH", "data/bot.sqlite3")
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    global storage
    storage = Storage(database_path)
    storage.initialize()

    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    activity_middleware = ActivityMiddleware()
    router.message.outer_middleware(activity_middleware)
    router.callback_query.outer_middleware(activity_middleware)
    await dispatcher.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
