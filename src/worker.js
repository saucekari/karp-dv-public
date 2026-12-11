const MENU = {
  keyboard: [
    [{ text: "👀 Переглянути анкети" }],
    [{ text: "📝 Моя анкета" }, { text: "⚙️ Фільтр" }],
    [{ text: "💌 Мої вподобання" }, { text: "💚 Мої метчі" }],
    [{ text: "✏️ Змінити анкету" }],
  ],
  resize_keyboard: true,
};

const GENDER_LABELS = {
  male: "Хлопець",
  female: "Дівчина",
  other: "Інше",
};

const PREFERENCE_LABELS = {
  male: "Хлопців",
  female: "Дівчат",
  all: "Будь-яку стать",
};

class TelegramApiError extends Error {
  constructor(method, status, description) {
    super(`Telegram API ${method} failed (${status}): ${description}`);
    this.name = "TelegramApiError";
    this.status = status;
  }
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function adminIds(env) {
  const value = env.ADMIN_IDS || "";
  const ids = new Set();
  for (const item of value.split(",").map((part) => part.trim()).filter(Boolean)) {
    if (!/^\d+$/.test(item)) {
      throw new Error("ADMIN_IDS must be a comma-separated list of Telegram IDs");
    }
    ids.add(Number(item));
  }
  return ids;
}

function mainMenu(env, telegramId) {
  const keyboard = MENU.keyboard.map((row) => row.slice());
  if (adminIds(env).has(telegramId)) {
    keyboard.push([{ text: "🛠 Адмін-панель" }]);
  }
  return { keyboard, resize_keyboard: true };
}

function onboardingMenu(env, telegramId) {
  const keyboard = [[{ text: "❌ Скасувати заповнення" }]];
  if (adminIds(env).has(telegramId)) {
    keyboard.push([{ text: "🛠 Адмін-панель" }]);
  }
  return { keyboard, resize_keyboard: true };
}

function inlineKeyboard(rows) {
  return rows.length ? { inline_keyboard: rows } : undefined;
}

function genderKeyboard() {
  return inlineKeyboard([
    [
      { text: "Хлопець", callback_data: "gender:male" },
      { text: "Дівчина", callback_data: "gender:female" },
    ],
    [{ text: "Інше", callback_data: "gender:other" }],
  ]);
}

function preferenceKeyboard() {
  return inlineKeyboard([
    [
      { text: "Хлопці", callback_data: "preference:male" },
      { text: "Дівчата", callback_data: "preference:female" },
    ],
    [{ text: "Будь-яка стать", callback_data: "preference:all" }],
  ]);
}

function adminKeyboard() {
  return inlineKeyboard([
    [{ text: "🔄 Оновити", callback_data: "admin:refresh" }],
  ]);
}

function mediaKeyboard() {
  return inlineKeyboard([[{ text: "Готово", callback_data: "media:done" }]]);
}

function profileText(profile) {
  const gender = GENDER_LABELS[profile.gender] || profile.gender;
  return (
    `<b>${escapeHtml(profile.name)}, ${profile.age}</b>\n` +
    `${gender} · ${escapeHtml(profile.faculty || "Не вказаний")}\n` +
    `<b>Захоплення:</b> ${escapeHtml(profile.interests || "Не вказані")}\n\n` +
    escapeHtml(profile.bio || "Без опису")
  );
}

function matchCaption(profile) {
  const gender = GENDER_LABELS[profile.gender] || profile.gender;
  return (
    "💚 Взаємна симпатія! Ви сподобалися одне одному.\n\n" +
    `${profile.name.slice(0, 40)}, ${profile.age}\n` +
    `${gender} · ${profile.faculty.slice(0, 80)}\n` +
    `Захоплення: ${profile.interests.slice(0, 100) || "Не вказані"}\n\n` +
    (profile.bio.slice(0, 250) || "Без опису")
  );
}

function mediaCallbackData(telegramId, mediaIndex, collection, collectionIndex) {
  let data = `profile_media:${telegramId}:${mediaIndex}`;
  if (collection) {
    data += `:${collection}:${collectionIndex}`;
  }
  return data;
}

function profileKeyboard(
  telegramId,
  mediaCount,
  mediaIndex,
  canSwipe,
  collection = null,
  collectionIndex = 0,
  collectionCount = 0,
  isMatch = false,
  canEditMedia = false,
) {
  const rows = [];
  if (mediaCount > 1) {
    rows.push([
      {
        text: "⬅️",
        callback_data: mediaCallbackData(
          telegramId,
          (mediaIndex - 1 + mediaCount) % mediaCount,
          collection,
          collectionIndex,
        ),
      },
      { text: `${mediaIndex + 1}/${mediaCount}`, callback_data: "profile_media:current" },
      {
        text: "➡️",
        callback_data: mediaCallbackData(
          telegramId,
          (mediaIndex + 1) % mediaCount,
          collection,
          collectionIndex,
        ),
      },
    ]);
  }
  if (collection && collectionCount > 1) {
    rows.push([
      {
        text: "⬅️",
        callback_data: `saved:${collection}:${(collectionIndex - 1 + collectionCount) % collectionCount}`,
      },
      {
        text: `${collectionIndex + 1}/${collectionCount}`,
        callback_data: "saved:current",
      },
      {
        text: "➡️",
        callback_data: `saved:${collection}:${(collectionIndex + 1) % collectionCount}`,
      },
    ]);
  }
  if (canSwipe) {
    rows.push([
      { text: "💚 Подобається", callback_data: `swipe:like:${telegramId}` },
      { text: "⏭ Пропустити", callback_data: `swipe:skip:${telegramId}` },
    ]);
  }
  if (isMatch) {
    rows.push([{ text: "💬 Написати", url: `tg://user?id=${telegramId}` }]);
  }
  if (canEditMedia) {
    rows.push([
      {
        text: "📷 Додати / змінити фото",
        callback_data: "profile_media_edit:start",
      },
    ]);
  }
  return inlineKeyboard(rows);
}

async function telegram(env, method, payload) {
  if (!env.BOT_TOKEN) {
    throw new Error("BOT_TOKEN secret is not configured");
  }
  const response = await fetch(
    `https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
  const result = await response.json();
  if (!response.ok || !result.ok) {
    throw new TelegramApiError(
      method,
      response.status,
      result.description || "Unknown Telegram API error",
    );
  }
  return result.result;
}

async function sendMessage(env, chatId, text, replyMarkup, parseMode = "HTML") {
  const payload = { chat_id: chatId, text };
  if (replyMarkup) payload.reply_markup = replyMarkup;
  if (parseMode) payload.parse_mode = parseMode;
  return telegram(env, "sendMessage", payload);
}

async function answerCallback(env, callbackId, text, showAlert = false) {
  const payload = { callback_query_id: callbackId };
  if (text) payload.text = text;
  if (showAlert) payload.show_alert = true;
  return telegram(env, "answerCallbackQuery", payload);
}

async function editReplyMarkup(env, chatId, messageId, replyMarkup) {
  return telegram(env, "editMessageReplyMarkup", {
    chat_id: chatId,
    message_id: messageId,
    reply_markup: replyMarkup || { inline_keyboard: [] },
  });
}

async function getState(env, telegramId) {
  const row = await env.DB.prepare(
    "SELECT step, data FROM user_states WHERE telegram_id = ?",
  )
    .bind(telegramId)
    .first();
  return row ? { step: row.step, data: JSON.parse(row.data) } : null;
}

async function setState(env, telegramId, step, data = {}) {
  if (!step) {
    await env.DB.prepare("DELETE FROM user_states WHERE telegram_id = ?")
      .bind(telegramId)
      .run();
    return;
  }
  await env.DB.prepare(
    `INSERT INTO user_states (telegram_id, step, data) VALUES (?, ?, ?)
     ON CONFLICT (telegram_id) DO UPDATE SET step = excluded.step, data = excluded.data`,
  )
    .bind(telegramId, step, JSON.stringify(data))
    .run();
}

async function recordActivity(env, telegramId) {
  await env.DB.prepare(
    `INSERT INTO user_activity (telegram_id) VALUES (?)
     ON CONFLICT (telegram_id) DO UPDATE SET
       last_seen_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')`,
  )
    .bind(telegramId)
    .run();
}

async function getProfile(env, telegramId) {
  return env.DB.prepare("SELECT * FROM profiles WHERE telegram_id = ?")
    .bind(telegramId)
    .first();
}

async function getMedia(env, telegramId) {
  const { results } = await env.DB.prepare(
    "SELECT kind, file_id FROM profile_media WHERE telegram_id = ? ORDER BY position",
  )
    .bind(telegramId)
    .all();
  return results;
}

async function saveMedia(env, telegramId, media) {
  const statements = [
    env.DB.prepare("DELETE FROM profile_media WHERE telegram_id = ?").bind(telegramId),
    ...media.map((item, position) =>
      env.DB.prepare(
        "INSERT INTO profile_media (telegram_id, position, kind, file_id) VALUES (?, ?, ?, ?)",
      ).bind(telegramId, position, item.kind, item.file_id),
    ),
  ];
  await env.DB.batch(statements);
}

async function saveProfile(env, telegramId, data) {
  await env.DB.prepare(
    `INSERT INTO profiles
       (telegram_id, name, age, gender, faculty, interests, bio)
     VALUES (?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT (telegram_id) DO UPDATE SET
       name = excluded.name, age = excluded.age, gender = excluded.gender,
       faculty = excluded.faculty, interests = excluded.interests, bio = excluded.bio`,
  )
    .bind(
      telegramId,
      data.name,
      data.age,
      data.gender,
      data.faculty,
      data.interests,
      data.bio,
    )
    .run();
  await saveMedia(env, telegramId, data.media || []);
}

async function setPreferredGender(env, telegramId, preferredGender) {
  await env.DB.prepare(
    "UPDATE profiles SET preferred_gender = ? WHERE telegram_id = ?",
  )
    .bind(preferredGender, telegramId)
    .run();
}

const candidateFilter = `
  me.telegram_id = ?
  AND (me.preferred_gender = 'all' OR candidate.gender = me.preferred_gender)
  AND (candidate.preferred_gender = 'all' OR candidate.preferred_gender = me.gender)
  AND (me.age < 18) = (candidate.age < 18)`;

async function findCandidate(env, telegramId) {
  const fresh = await env.DB.prepare(
    `SELECT candidate.* FROM profiles AS me
     JOIN profiles AS candidate ON candidate.telegram_id != me.telegram_id
     WHERE ${candidateFilter}
       AND NOT EXISTS (
         SELECT 1 FROM swipes
         WHERE from_id = me.telegram_id AND to_id = candidate.telegram_id
       )
     ORDER BY RANDOM() LIMIT 1`,
  )
    .bind(telegramId)
    .first();
  if (fresh) return fresh;

  const repeated = await env.DB.prepare(
    `SELECT candidate.* FROM profiles AS me
     JOIN profiles AS candidate ON candidate.telegram_id != me.telegram_id
     JOIN swipes ON swipes.from_id = me.telegram_id
       AND swipes.to_id = candidate.telegram_id AND swipes.liked = 0
     WHERE ${candidateFilter}
     ORDER BY RANDOM() LIMIT 1`,
  )
    .bind(telegramId)
    .first();
  if (!repeated) return null;
  await env.DB.prepare(
    "DELETE FROM swipes WHERE from_id = ? AND to_id = ? AND liked = 0",
  )
    .bind(telegramId, repeated.telegram_id)
    .run();
  return repeated;
}

async function isCandidate(env, telegramId, candidateId) {
  const row = await env.DB.prepare(
    `SELECT 1 FROM profiles AS me
     JOIN profiles AS candidate
       ON candidate.telegram_id = ? AND candidate.telegram_id != me.telegram_id
     WHERE ${candidateFilter}
       AND NOT EXISTS (
         SELECT 1 FROM swipes
         WHERE from_id = me.telegram_id AND to_id = candidate.telegram_id
       )`,
  )
    .bind(candidateId, telegramId)
    .first();
  return Boolean(row);
}

async function getLikedProfiles(env, telegramId) {
  const { results } = await env.DB.prepare(
    `SELECT profiles.* FROM swipes
     JOIN profiles ON profiles.telegram_id = swipes.to_id
     WHERE swipes.from_id = ? AND swipes.liked = 1
     ORDER BY swipes.rowid DESC`,
  )
    .bind(telegramId)
    .all();
  return results;
}

async function getMatches(env, telegramId) {
  const { results } = await env.DB.prepare(
    `SELECT other.* FROM matches
     JOIN profiles AS other
       ON other.telegram_id = CASE
         WHEN matches.user_a = ? THEN matches.user_b ELSE matches.user_a END
     WHERE matches.user_a = ? OR matches.user_b = ?
     ORDER BY matches.rowid DESC`,
  )
    .bind(telegramId, telegramId, telegramId)
    .all();
  return results;
}

async function getAdminStats(env) {
  const row = await env.DB.prepare(
    `SELECT
       (SELECT COUNT(*) FROM user_activity) AS activated_users,
       (SELECT COUNT(*) FROM user_activity
         WHERE last_seen_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-7 days'))
         AS active_last_7_days,
       (SELECT COUNT(*) FROM profiles) AS profiles,
       (SELECT COUNT(*) FROM swipes WHERE liked = 1) AS likes,
       (SELECT COUNT(*) FROM matches) AS matches,
       (SELECT COUNT(DISTINCT telegram_id) FROM profile_media) AS profiles_with_media`,
  ).first();
  return row;
}

async function recordSwipe(env, fromId, toId, liked) {
  if (fromId === toId) return "invalid";
  const profiles = await env.DB.prepare(
    "SELECT COUNT(*) AS count FROM profiles WHERE telegram_id IN (?, ?)",
  )
    .bind(fromId, toId)
    .first();
  if (profiles.count !== 2) return "invalid";

  const result = await env.DB.prepare(
    "INSERT OR IGNORE INTO swipes (from_id, to_id, liked) VALUES (?, ?, ?)",
  )
    .bind(fromId, toId, liked ? 1 : 0)
    .run();
  if (result.meta.changes === 0) return "already_swiped";

  const reciprocal = await env.DB.prepare(
    "SELECT 1 FROM swipes WHERE from_id = ? AND to_id = ? AND liked = 1",
  )
    .bind(toId, fromId)
    .first();
  if (liked && reciprocal) {
    const [userA, userB] = [fromId, toId].sort((a, b) => a - b);
    await env.DB.prepare(
      "INSERT OR IGNORE INTO matches (user_a, user_b) VALUES (?, ?)",
    )
      .bind(userA, userB)
      .run();
    return "matched";
  }
  return "recorded";
}

async function statsText(env) {
  const stats = await getAdminStats(env);
  return (
    "<b>🛠 Адмін-панель</b>\n\n" +
    `🚀 Активували бота: <b>${stats.activated_users}</b>\n` +
    `📅 Активні за останні 7 днів: <b>${stats.active_last_7_days}</b>\n` +
    `📝 Заповнені анкети: <b>${stats.profiles}</b>\n` +
    `💚 Поставлені вподобання: <b>${stats.likes}</b>\n` +
    `💕 Взаємні симпатії: <b>${stats.matches}</b>\n` +
    `📷 Анкети з фото або відео: <b>${stats.profiles_with_media}</b>`
  );
}

async function sendProfile(
  env,
  chatId,
  profile,
  {
    canSwipe = false,
    collection = null,
    collectionIndex = 0,
    collectionCount = 0,
    isMatch = false,
    isOwnProfile = false,
  } = {},
) {
  const media = await getMedia(env, profile.telegram_id);
  const keyboard = profileKeyboard(
    profile.telegram_id,
    media.length,
    0,
    canSwipe,
    collection,
    collectionIndex,
    collectionCount,
    isMatch,
    isOwnProfile,
  );
  const caption = profileText(profile);
  if (!media.length) {
    const notice = isOwnProfile
      ? "\n\n📷 Фото чи відео ще не додані. Натисни кнопку нижче, щоб завантажити їх."
      : "\n\n📷 Фото чи відео до анкети не додані.";
    return sendMessage(env, chatId, caption + notice, keyboard);
  }

  const item = media[0];
  return telegram(env, item.kind === "photo" ? "sendPhoto" : "sendVideo", {
    chat_id: chatId,
    [item.kind]: item.file_id,
    caption,
    parse_mode: "HTML",
    reply_markup: keyboard,
  });
}

async function showNextCandidate(env, chatId, telegramId) {
  const candidate = await findCandidate(env, telegramId);
  if (!candidate) {
    await sendMessage(
      env,
      chatId,
      "Поки що відповідних анкет немає. Зазирни пізніше або зміни фільтр.",
      mainMenu(env, telegramId),
    );
    return;
  }
  await sendProfile(env, chatId, candidate, { canSwipe: true });
}

async function sendMatchNotification(env, recipientId, otherProfile) {
  const keyboard = inlineKeyboard([
    [
      {
        text: `Написати ${otherProfile.name}`,
        url: `tg://user?id=${otherProfile.telegram_id}`,
      },
    ],
  ]);
  try {
    const media = await getMedia(env, otherProfile.telegram_id);
    if (media.length) {
      const item = media[0];
      await telegram(env, item.kind === "photo" ? "sendPhoto" : "sendVideo", {
        chat_id: recipientId,
        [item.kind]: item.file_id,
        caption: matchCaption(otherProfile),
        reply_markup: keyboard,
      });
    } else {
      await sendMessage(
        env,
        recipientId,
        "💚 Взаємна симпатія! Ви сподобалися одне одному.\n" +
          `Анкета: ${profileText(otherProfile)}\n\n` +
          "📷 Фото чи відео до анкети не додані.",
        keyboard,
      );
    }
  } catch (error) {
    if (error instanceof TelegramApiError && error.status === 403) {
      console.warn(`Could not notify Telegram user ${recipientId}: bot blocked`);
      return;
    }
    throw error;
  }
}

async function startOnboarding(env, message) {
  const telegramId = message.from.id;
  await setState(env, telegramId, "name");
  await sendMessage(
    env,
    message.chat.id,
    "Заповнімо анкету! Як тебе показувати іншим? " +
      "Напиши ім'я або ім'я та прізвище (до 40 символів).",
    onboardingMenu(env, telegramId),
  );
}

async function finishProfile(env, callback, state) {
  await saveProfile(env, callback.from.id, state.data);
  await setState(env, callback.from.id, null);
  await answerCallback(env, callback.id, "Анкету збережено!");
  await editReplyMarkup(
    env,
    callback.message.chat.id,
    callback.message.message_id,
  );
  await sendMessage(
    env,
    callback.message.chat.id,
    "Готово! Анкету опубліковано. Успіхів у пошуку нових знайомств 💚",
    mainMenu(env, callback.from.id),
  );
}

async function finishMediaEdit(env, callback, state) {
  if (!state.data.media?.length) {
    await answerCallback(
      env,
      callback.id,
      "Надішли хоча б одне фото або відео.",
      true,
    );
    return;
  }
  await saveMedia(env, callback.from.id, state.data.media);
  await setState(env, callback.from.id, null);
  await answerCallback(env, callback.id, "Фото та відео анкети оновлено!");
  await editReplyMarkup(
    env,
    callback.message.chat.id,
    callback.message.message_id,
  );
  await sendMessage(
    env,
    callback.message.chat.id,
    "Фото та відео анкети оновлено 💚",
    mainMenu(env, callback.from.id),
  );
}

async function handleMessage(env, message) {
  const telegramId = message.from.id;
  const chatId = message.chat.id;
  const text = message.text || "";
  let state = await getState(env, telegramId);

  if (/^\/start(?:@\w+)?(?:\s|$)/.test(text)) {
    await setState(env, telegramId, null);
    const profile = await getProfile(env, telegramId);
    if (profile) {
      await sendMessage(
        env,
        chatId,
        `З поверненням, ${escapeHtml(profile.name)}!`,
        mainMenu(env, telegramId),
      );
    } else {
      await startOnboarding(env, message);
    }
    return;
  }

  if (text === "❌ Скасувати заповнення") {
    await setState(env, telegramId, null);
    const profile = await getProfile(env, telegramId);
    await sendMessage(
      env,
      chatId,
      profile
        ? "Заповнення скасовано."
        : "Заповнення скасовано. Щоб створити анкету, натисни «✏️ Змінити анкету».",
      mainMenu(env, telegramId),
    );
    return;
  }

  if (text === "✏️ Змінити анкету") {
    await startOnboarding(env, message);
    return;
  }

  if (text === "👀 Переглянути анкети") {
    await setState(env, telegramId, null);
    if (!(await getProfile(env, telegramId))) {
      await startOnboarding(env, message);
    } else {
      await showNextCandidate(env, chatId, telegramId);
    }
    return;
  }

  if (text === "📝 Моя анкета") {
    const profile = await getProfile(env, telegramId);
    if (!profile) {
      await sendMessage(
        env,
        chatId,
        "Спочатку створи анкету: натисни «✏️ Змінити анкету».",
      );
    } else {
      await sendProfile(env, chatId, profile, { isOwnProfile: true });
    }
    return;
  }

  if (text === "💌 Мої вподобання") {
    const profiles = await getLikedProfiles(env, telegramId);
    if (!profiles.length) {
      await sendMessage(env, chatId, "Ти ще нікому не ставила вподобання.");
    } else {
      await sendProfile(env, chatId, profiles[0], {
        collection: "likes",
        collectionCount: profiles.length,
      });
    }
    return;
  }

  if (text === "💚 Мої метчі") {
    const profiles = await getMatches(env, telegramId);
    if (!profiles.length) {
      await sendMessage(env, chatId, "У тебе поки немає взаємних симпатій.");
    } else {
      await sendProfile(env, chatId, profiles[0], {
        collection: "matches",
        collectionCount: profiles.length,
        isMatch: true,
      });
    }
    return;
  }

  if (text === "🛠 Адмін-панель") {
    if (!adminIds(env).has(telegramId)) {
      await sendMessage(env, chatId, "У тебе немає доступу до адмін-панелі.");
    } else {
      await sendMessage(env, chatId, await statsText(env), adminKeyboard());
    }
    return;
  }

  if (text === "⚙️ Фільтр") {
    const profile = await getProfile(env, telegramId);
    if (!profile) {
      await sendMessage(
        env,
        chatId,
        "Спочатку створи анкету: натисни «✏️ Змінити анкету».",
      );
    } else {
      await sendMessage(
        env,
        chatId,
        `Зараз у вподобаннях: ${PREFERENCE_LABELS[profile.preferred_gender]}. ` +
          "Обери, кого хочеш бачити в анкетах. Це налаштування не змінює твою анкету:",
        preferenceKeyboard(),
      );
    }
    return;
  }

  if (!state) return;
  if (state.step === "name") {
    const name = text.trim();
    if (!name || name.length > 40) {
      await sendMessage(env, chatId, "Ім'я має містити від 1 до 40 символів. Спробуй ще раз.");
      return;
    }
    state.data.name = name;
    state.step = "age";
    await setState(env, telegramId, state.step, state.data);
    await sendMessage(
      env,
      chatId,
      "Скільки тобі років? У боті можуть реєструватися користувачі від 16 років.",
    );
  } else if (state.step === "age") {
    const age = /^\d+$/.test(text.trim()) ? Number(text.trim()) : 0;
    if (age < 16 || age > 100) {
      await sendMessage(env, chatId, "Вкажи вік від 16 до 100 років.");
      return;
    }
    state.data.age = age;
    state.step = "gender";
    await setState(env, telegramId, state.step, state.data);
    await sendMessage(env, chatId, "Обери свою стать:", genderKeyboard());
  } else if (state.step === "faculty") {
    const faculty = text.trim();
    if (!faculty || faculty.length > 100) {
      await sendMessage(env, chatId, "Напиши назву факультету (від 1 до 100 символів).");
      return;
    }
    state.data.faculty = faculty;
    state.step = "interests";
    await setState(env, telegramId, state.step, state.data);
    await sendMessage(env, chatId, "Розкажи про свої захоплення через кому (до 300 символів).");
  } else if (state.step === "interests") {
    const interests = text.trim();
    if (interests.length > 300) {
      await sendMessage(env, chatId, "Скороти список захоплень до 300 символів.");
      return;
    }
    state.data.interests = interests;
    state.step = "bio";
    await setState(env, telegramId, state.step, state.data);
    await sendMessage(env, chatId, "Додай кілька слів про себе (до 500 символів).");
  } else if (state.step === "bio") {
    const bio = text.trim();
    if (bio.length > 500) {
      await sendMessage(env, chatId, "Опис має містити не більше 500 символів.");
      return;
    }
    state.data.bio = bio;
    state.data.media = [];
    state.step = "media";
    await setState(env, telegramId, state.step, state.data);
    await sendMessage(
      env,
      chatId,
      "Надішли до чотирьох фото або відео. Коли закінчиш, натисни «Готово». " +
        "Цей крок можна пропустити.",
      mediaKeyboard(),
    );
  } else if (state.step === "media" || state.step === "edit_media") {
    const item = message.photo?.length
      ? { kind: "photo", file_id: message.photo.at(-1).file_id }
      : message.video
        ? { kind: "video", file_id: message.video.file_id }
        : null;
    if (!item) {
      await sendMessage(env, chatId, "Надсилати можна лише фото або відео.");
      return;
    }
    state.data.media ||= [];
    if (state.data.media.length >= 4) {
      await sendMessage(env, chatId, "В анкеті може бути не більше чотирьох медіафайлів.");
      return;
    }
    state.data.media.push(item);
    await setState(env, telegramId, state.step, state.data);
    await sendMessage(
      env,
      chatId,
      `Додано ${state.data.media.length} із 4. Можеш надіслати ще або натиснути «Готово».`,
      mediaKeyboard(),
    );
  }
}

async function editSavedProfile(env, callback, collection, index) {
  let profiles;
  let emptyMessage;
  if (collection === "likes") {
    profiles = await getLikedProfiles(env, callback.from.id);
    emptyMessage = "Ти ще нікому не ставила вподобання.";
  } else if (collection === "matches") {
    profiles = await getMatches(env, callback.from.id);
    emptyMessage = "У тебе поки немає взаємних симпатій.";
  } else {
    await answerCallback(env, callback.id, "Невідомий список.", true);
    return;
  }
  if (!profiles.length) {
    await answerCallback(env, callback.id, emptyMessage, true);
    return;
  }
  if (index < 0 || index >= profiles.length) {
    await answerCallback(env, callback.id, "Ця анкета більше недоступна.", true);
    return;
  }
  const profile = profiles[index];
  const media = await getMedia(env, profile.telegram_id);
  const keyboard = profileKeyboard(
    profile.telegram_id,
    media.length,
    0,
    false,
    collection,
    index,
    profiles.length,
    collection === "matches",
  );
  const message = callback.message;
  const messageHasMedia = Boolean(message.photo || message.video || message.document);

  if (media.length && messageHasMedia) {
    const item = media[0];
    await telegram(env, "editMessageMedia", {
      chat_id: message.chat.id,
      message_id: message.message_id,
      media: {
        type: item.kind,
        media: item.file_id,
        caption: profileText(profile),
        parse_mode: "HTML",
      },
      reply_markup: keyboard,
    });
  } else if (!media.length && !messageHasMedia) {
    await telegram(env, "editMessageText", {
      chat_id: message.chat.id,
      message_id: message.message_id,
      text: `${profileText(profile)}\n\n📷 Фото чи відео ще не додані.`,
      parse_mode: "HTML",
      reply_markup: keyboard,
    });
  } else {
    await answerCallback(env, callback.id);
    await telegram(env, "deleteMessage", {
      chat_id: message.chat.id,
      message_id: message.message_id,
    });
    await sendProfile(env, message.chat.id, profile, {
      collection,
      collectionIndex: index,
      collectionCount: profiles.length,
      isMatch: collection === "matches",
    });
    return;
  }
  await answerCallback(env, callback.id);
}

async function handleCallback(env, callback) {
  const telegramId = callback.from.id;
  const data = callback.data || "";
  const state = await getState(env, telegramId);

  if (data.startsWith("gender:")) {
    const gender = data.slice("gender:".length);
    if (state?.step !== "gender" || !Object.hasOwn(GENDER_LABELS, gender)) {
      await answerCallback(env, callback.id, "Невідомий варіант.", true);
      return;
    }
    state.data.gender = gender;
    state.step = "faculty";
    await setState(env, telegramId, state.step, state.data);
    await answerCallback(env, callback.id);
    await editReplyMarkup(env, callback.message.chat.id, callback.message.message_id);
    await sendMessage(env, callback.message.chat.id, "На якому ти факультеті? (до 100 символів)");
    return;
  }

  if (data === "media:done") {
    if (state?.step === "media") {
      await finishProfile(env, callback, state);
    } else if (state?.step === "edit_media") {
      await finishMediaEdit(env, callback, state);
    } else {
      await answerCallback(env, callback.id, "Ця дія більше недоступна.", true);
    }
    return;
  }

  if (data === "profile_media_edit:start") {
    if (!(await getProfile(env, telegramId))) {
      await answerCallback(env, callback.id, "Спочатку створи анкету.", true);
      return;
    }
    await setState(env, telegramId, "edit_media", { media: [] });
    await answerCallback(env, callback.id);
    await editReplyMarkup(env, callback.message.chat.id, callback.message.message_id);
    await sendMessage(
      env,
      callback.message.chat.id,
      "Надішли від 1 до 4 фото або відео. Нові файли замінять медіа в анкеті. " +
        "Коли закінчиш, натисни «Готово».",
      mediaKeyboard(),
    );
    return;
  }

  if (data.startsWith("preference:")) {
    const preferredGender = data.slice("preference:".length);
    if (!Object.hasOwn(PREFERENCE_LABELS, preferredGender)) {
      await answerCallback(env, callback.id, "Невідомий варіант.", true);
      return;
    }
    if (!(await getProfile(env, telegramId))) {
      await answerCallback(
        env,
        callback.id,
        "Спочатку створи анкету кнопкою «Змінити анкету».",
        true,
      );
      return;
    }
    await setPreferredGender(env, telegramId, preferredGender);
    await answerCallback(env, callback.id, "Фільтр оновлено.");
    await telegram(env, "editMessageText", {
      chat_id: callback.message.chat.id,
      message_id: callback.message.message_id,
      text: `Вподобання оновлено: ${PREFERENCE_LABELS[preferredGender]}.`,
    });
    return;
  }

  if (data === "admin:refresh") {
    if (!adminIds(env).has(telegramId)) {
      await answerCallback(env, callback.id, "У тебе немає доступу.", true);
      return;
    }
    await telegram(env, "editMessageText", {
      chat_id: callback.message.chat.id,
      message_id: callback.message.message_id,
      text: await statsText(env),
      parse_mode: "HTML",
      reply_markup: adminKeyboard(),
    });
    await answerCallback(env, callback.id, "Статистику оновлено.");
    return;
  }

  if (data === "profile_media:current" || data === "saved:current") {
    await answerCallback(env, callback.id);
    return;
  }

  if (data.startsWith("saved:")) {
    const [, collection, indexText] = data.split(":");
    const index = Number(indexText);
    if (!Number.isInteger(index)) {
      await answerCallback(env, callback.id, "Ця анкета більше недоступна.", true);
      return;
    }
    await editSavedProfile(env, callback, collection, index);
    return;
  }

  if (data.startsWith("profile_media:")) {
    const parts = data.split(":");
    const telegramIdToShow = Number(parts[1]);
    const mediaIndex = Number(parts[2]);
    const collection = parts.length === 5 ? parts[3] : null;
    const collectionIndex = parts.length === 5 ? Number(parts[4]) : 0;
    if (
      parts.length !== 3 && parts.length !== 5 ||
      !Number.isInteger(telegramIdToShow) ||
      !Number.isInteger(mediaIndex) ||
      !Number.isInteger(collectionIndex)
    ) {
      await answerCallback(env, callback.id, "Це фото більше недоступне.", true);
      return;
    }
    const profile = await getProfile(env, telegramIdToShow);
    const media = await getMedia(env, telegramIdToShow);
    const isOwnProfile = telegramIdToShow === telegramId;
    const canSwipe = !isOwnProfile && collection === null;
    if (
      !profile ||
      mediaIndex < 0 ||
      mediaIndex >= media.length ||
      (canSwipe && !(await isCandidate(env, telegramId, telegramIdToShow)))
    ) {
      await answerCallback(env, callback.id, "Це фото більше недоступне.", true);
      return;
    }
    const item = media[mediaIndex];
    const collectionCount =
      collection === "likes"
        ? (await getLikedProfiles(env, telegramId)).length
        : collection === "matches"
          ? (await getMatches(env, telegramId)).length
          : 0;
    await telegram(env, "editMessageMedia", {
      chat_id: callback.message.chat.id,
      message_id: callback.message.message_id,
      media: {
        type: item.kind,
        media: item.file_id,
        caption: profileText(profile),
        parse_mode: "HTML",
      },
      reply_markup: profileKeyboard(
        telegramIdToShow,
        media.length,
        mediaIndex,
        canSwipe,
        collection,
        collectionIndex,
        collectionCount,
        collection === "matches",
        isOwnProfile,
      ),
    });
    await answerCallback(env, callback.id);
    return;
  }

  if (data.startsWith("swipe:")) {
    const [, action, candidateIdText] = data.split(":", 3);
    const candidateId = Number(candidateIdText);
    if (!["like", "skip"].includes(action) || !Number.isInteger(candidateId)) {
      await answerCallback(env, callback.id, "Ця анкета більше недоступна.", true);
      return;
    }
    const candidate = await getProfile(env, candidateId);
    if (
      !candidate ||
      !(await getProfile(env, telegramId)) ||
      !(await isCandidate(env, telegramId, candidateId))
    ) {
      await answerCallback(env, callback.id, "Ця анкета більше недоступна.", true);
      return;
    }
    const result = await recordSwipe(env, telegramId, candidateId, action === "like");
    if (result === "invalid") {
      await answerCallback(env, callback.id, "Не вдалося обробити анкету.", true);
      return;
    }
    await answerCallback(
      env,
      callback.id,
      result === "already_swiped"
        ? "Цю анкету вже переглянуто."
        : action === "like"
          ? "Уподобання надіслано 💚"
          : "Анкету пропущено",
    );
    await editReplyMarkup(env, callback.message.chat.id, callback.message.message_id);
    if (result === "matched") {
      const currentProfile = await getProfile(env, telegramId);
      await sendMatchNotification(env, telegramId, candidate);
      await sendMatchNotification(env, candidateId, currentProfile);
    }
    await showNextCandidate(env, callback.message.chat.id, telegramId);
    return;
  }

  await answerCallback(env, callback.id, "Невідома дія.", true);
}

async function processUpdate(env, update) {
  if (update.callback_query) {
    await recordActivity(env, update.callback_query.from.id);
    await handleCallback(env, update.callback_query);
  } else if (update.message?.from) {
    await recordActivity(env, update.message.from.id);
    await handleMessage(env, update.message);
  }
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/") {
      return new Response("Telegram bot Worker is running.");
    }

    if (request.method === "POST" && url.pathname === "/register-webhook") {
      if (
        !env.WEBHOOK_SECRET ||
        request.headers.get("authorization") !== `Bearer ${env.WEBHOOK_SECRET}`
      ) {
        return new Response("Unauthorized", { status: 401 });
      }
      if (!/^[A-Za-z0-9_-]{1,256}$/.test(env.WEBHOOK_SECRET)) {
        return jsonResponse(
          { ok: false, error: "WEBHOOK_SECRET must use letters, numbers, _ or -." },
          400,
        );
      }
      try {
        const result = await telegram(env, "setWebhook", {
          url: `${url.origin}/telegram-webhook`,
          secret_token: env.WEBHOOK_SECRET,
          allowed_updates: ["message", "callback_query"],
        });
        return jsonResponse({ ok: true, result });
      } catch (error) {
        console.error("Webhook registration failed", error);
        return jsonResponse({ ok: false, error: error.message }, 502);
      }
    }

    if (request.method !== "POST" || url.pathname !== "/telegram-webhook") {
      return new Response("Not found", { status: 404 });
    }
    if (
      !env.WEBHOOK_SECRET ||
      request.headers.get("x-telegram-bot-api-secret-token") !== env.WEBHOOK_SECRET
    ) {
      return new Response("Unauthorized", { status: 401 });
    }
    if (!env.DB || !env.BOT_TOKEN) {
      console.error("Worker is missing the DB binding or BOT_TOKEN secret");
      return jsonResponse({ ok: false, error: "Worker configuration is incomplete." }, 500);
    }

    try {
      const update = await request.json();
      await processUpdate(env, update);
      return jsonResponse({ ok: true });
    } catch (error) {
      console.error("Telegram webhook update failed", error);
      return jsonResponse({ ok: false, error: "Update processing failed." }, 500);
    }
  },
};

export {
  adminIds,
  escapeHtml,
  findCandidate,
  getProfile,
  isCandidate,
  matchCaption,
  profileKeyboard,
  profileText,
  recordSwipe,
  saveProfile,
  setState,
};
