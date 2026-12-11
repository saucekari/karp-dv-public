import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";

import worker, {
  adminIds,
  escapeHtml,
  profileKeyboard,
  profileText,
} from "../src/worker.js";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

class FakeD1 {
  constructor() {
    this.states = new Map();
    this.activities = new Set();
  }

  prepare(sql) {
    let values = [];
    const statement = {
      bind(...boundValues) {
        values = boundValues;
        return statement;
      },
      async first() {
        if (sql.includes("FROM user_states")) {
          const state = thisDatabase.states.get(values[0]);
          return state ? { ...state } : null;
        }
        if (sql.includes("FROM profiles")) return null;
        return null;
      },
      async run() {
        if (sql.includes("INSERT INTO user_activity")) {
          thisDatabase.activities.add(values[0]);
        } else if (sql.includes("INSERT INTO user_states")) {
          thisDatabase.states.set(values[0], {
            step: values[1],
            data: values[2],
          });
        } else if (sql.includes("DELETE FROM user_states")) {
          thisDatabase.states.delete(values[0]);
        }
        return { meta: { changes: 1 } };
      },
      async all() {
        return { results: [] };
      },
    };
    const thisDatabase = this;
    return statement;
  }

  async batch() {
    return [];
  }
}

describe("Cloudflare Worker", () => {
  it("serves a health check and rejects unknown routes", async () => {
    const health = await worker.fetch(
      new Request("https://bot.example.workers.dev/"),
      {},
    );
    assert.equal(health.status, 200);
    assert.match(await health.text(), /Worker is running/);

    const missing = await worker.fetch(
      new Request("https://bot.example.workers.dev/missing"),
      {},
    );
    assert.equal(missing.status, 404);
  });

  it("rejects webhook calls with a missing or invalid Telegram secret", async () => {
    const request = new Request(
      "https://bot.example.workers.dev/telegram-webhook",
      {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ update_id: 1 }),
      },
    );

    assert.equal((await worker.fetch(request.clone(), {})).status, 401);
    assert.equal(
      (
        await worker.fetch(request.clone(), {
          WEBHOOK_SECRET: "correct-secret",
        })
      ).status,
      401,
    );
  });

  it("handles /start, persists onboarding state, and replies through Telegram", async () => {
    const db = new FakeD1();
    const sent = [];
    globalThis.fetch = async (url, options) => {
      sent.push({ url: String(url), payload: JSON.parse(options.body) });
      return Response.json({ ok: true, result: { message_id: 2 } });
    };

    const response = await worker.fetch(
      new Request("https://bot.example.workers.dev/telegram-webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-telegram-bot-api-secret-token": "correct-secret",
        },
        body: JSON.stringify({
          update_id: 1,
          message: {
            from: { id: 123 },
            chat: { id: 123 },
            text: "/start",
          },
        }),
      }),
      {
        BOT_TOKEN: "test-token",
        WEBHOOK_SECRET: "correct-secret",
        DB: db,
      },
    );

    assert.equal(response.status, 200);
    assert.deepEqual(db.activities, new Set([123]));
    assert.deepEqual(db.states.get(123), { step: "name", data: "{}" });
    assert.equal(sent.length, 1);
    assert.match(sent[0].url, /bottest-token\/sendMessage$/);
    assert.match(sent[0].payload.text, /Як тебе показувати/);
  });

  it("escapes profile text and keeps swipe buttons in callback data", () => {
    assert.equal(escapeHtml("<A & \"B\">"), "&lt;A &amp; &quot;B&quot;&gt;");
    assert.match(
      profileText({
        name: "<Student>",
        age: 20,
        gender: "female",
        faculty: "Arts",
        interests: "",
        bio: "",
      }),
      /&lt;Student&gt;/,
    );

    const keyboard = profileKeyboard(42, 1, 0, true);
    assert.deepEqual(
      keyboard.inline_keyboard[0].map((button) => button.callback_data),
      ["swipe:like:42", "swipe:skip:42"],
    );
  });

  it("validates configured administrator IDs", () => {
    assert.deepEqual([...adminIds({ ADMIN_IDS: "123, 456" })], [123, 456]);
    assert.throws(
      () => adminIds({ ADMIN_IDS: "not-a-number" }),
      /comma-separated list/,
    );
  });
});
