import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createIntake } from "../src/intake.js";
import { createUpdateHandler } from "../src/updates.js";
import { createStore } from "../src/store.js";
import { createServiceClient, ServiceError } from "../src/service-client.js";

const families = {
  fam: {
    feedbackForumId: "10",
    categoryTags: { Bug: "bug_report", "Feature Request": "feature_request" },
    products: { one: { name: "App One", tag: "App One" } },
  },
};
const tags = [
  { id: "t1", name: "Bug" }, { id: "t2", name: "Feature Request" }, { id: "t3", name: "App One" }, { id: "t4", name: "Pull Request" },
];

function fakeThread({ id = "100", appliedTags = [], text = "It crashes on save" } = {}) {
  const sent = [];
  const reactions = [];
  const message = {
    id: "m1", content: text, author: { id: "u1", username: "sam", bot: false }, attachments: new Map(),
    createdAt: new Date("2026-12-04T10:00:00Z"), createdTimestamp: 1, channelId: id, react: async (e) => reactions.push(e),
  };
  const thread = {
    id, guildId: "9", name: "Crash", parentId: "10", ownerId: "u1", appliedTags,
    parent: { availableTags: tags },
    messages: { fetch: async () => { const m = new Map([["m1", message]]); m.last = () => message; return m; } },
    send: async (payload) => { sent.push(payload); return { id: `s${sent.length}` }; },
    setAppliedTags: async (ids) => { thread.appliedTags = ids; },
  };
  return { thread, sent, reactions };
}

function setup(serviceOverrides = {}) {
  const store = createStore(path.join(fs.mkdtempSync(path.join(os.tmpdir(), "dgs-")), "state.json"));
  const calls = [];
  const service = {
    fileIssue: async (payload) => { calls.push(["fileIssue", payload]); return { issues: [{ issue_url: "https://github.com/o/r/issues/7" }] }; },
    queueContext: async (url, messages) => { calls.push(["queueContext", url, messages]); },
    linkIssue: async (...args) => { calls.push(["linkIssue", ...args]); },
    linkPr: async (...args) => { calls.push(["linkPr", ...args]); },
    ack: async (ids) => { calls.push(["ack", ids]); },
    updates: async () => [],
    ...serviceOverrides,
  };
  const client = { user: { id: "bot" }, channels: { fetch: async () => null } };
  const quiet = { log() {}, warn() {}, error() {} };
  return { store, service, calls, client, quiet };
}

test("a fully tagged post is filed once and acknowledged in the thread", async () => {
  const { store, service, calls, client, quiet } = setup();
  const intake = createIntake({ client, families, service, store, delayMs: 0, log: quiet });
  const { thread, sent, reactions } = fakeThread({ appliedTags: ["t1", "t3"] });
  assert.equal(await intake.fileThread(thread), "filed");
  const [, payload] = calls[0];
  assert.equal(payload.project, "one");
  assert.equal(payload.trigger, "bug_report");
  assert.equal(payload.author, "sam");
  assert.equal(payload.thread_url, "https://discord.com/channels/9/100");
  assert.equal(payload.messages[0].content, "It crashes on save");
  assert.match(sent[0].content, /^\*\*App One\*\*: Tracked as <https:\/\/github.com\/o\/r\/issues\/7>/u);
  assert.deepEqual(reactions, ["✅"]);
  assert.equal(await intake.fileThread(thread), "already_filed");
  assert.equal(calls.filter(([name]) => name === "fileIssue").length, 1);
});

test("a post without tags gets one prompt, never two", async () => {
  const { store, service, calls, client, quiet } = setup();
  const intake = createIntake({ client, families, service, store, delayMs: 0, log: quiet });
  const { thread, sent } = fakeThread();
  assert.equal(await intake.fileThread(thread), "asked_for_tags");
  assert.equal(await intake.fileThread(thread), "asked_for_tags");
  assert.equal(sent.length, 1);
  assert.equal(calls.length, 0);
});

test("junk and blocked results never create a tracked record for a blocked post", async () => {
  const blocked = setup({ fileIssue: async () => ({ blocked: true, reason: "unsafe" }) });
  const intakeBlocked = createIntake({ client: blocked.client, families, service: blocked.service, store: blocked.store, delayMs: 0, log: blocked.quiet });
  const a = fakeThread({ appliedTags: ["t1", "t3"] });
  assert.equal(await intakeBlocked.fileThread(a.thread), "blocked");
  assert.equal(blocked.store.isFiled("100"), false);
  assert.equal(a.sent.length, 0);

  const junk = setup({ fileIssue: async () => ({ junk: true, reply: "Thanks, but nothing specific here." }) });
  const intakeJunk = createIntake({ client: junk.client, families, service: junk.service, store: junk.store, delayMs: 0, log: junk.quiet });
  const b = fakeThread({ appliedTags: ["t1", "t3"] });
  assert.equal(await intakeJunk.fileThread(b.thread), "junk");
  assert.match(b.sent[0].content, /nothing specific/u);
});

test("replies in a filed thread are relayed as context, bots are not", async () => {
  const { store, service, calls, client, quiet } = setup();
  const intake = createIntake({ client, families, service, store, delayMs: 0, log: quiet });
  const { thread } = fakeThread({ appliedTags: ["t1", "t3"] });
  await intake.fileThread(thread);
  const reply = { id: "m2", content: "Version 1.2", author: { id: "u2", username: "kim", bot: false }, attachments: new Map(), createdAt: new Date(), channel: { ...thread, isThread: () => true } };
  await intake.onMessage(reply);
  const botReply = { ...reply, id: "m3", author: { id: "bot", username: "bot", bot: true } };
  await intake.onMessage(botReply);
  const relays = calls.filter(([name]) => name === "queueContext");
  assert.equal(relays.length, 1);
  assert.equal(relays[0][2][0].author, "kim");
});

test("updates are acknowledged only after they are handled", async () => {
  const sentTo = [];
  const channel = { send: async (p) => sentTo.push(p) };
  const harness = setup();
  harness.client.channels.fetch = async (id) => (id === "55" ? channel : null);
  const queue = [
    { update_id: "a", type: "close_out", thread_url: "https://discord.com/channels/9/55", project: "one", message: "Fixed in the next release." },
    { update_id: "b", type: "close_out", thread_url: "https://discord.com/channels/9/404", project: "one", message: "Gone" },
    { update_id: "c", type: "mystery" },
  ];
  harness.service.updates = async () => queue;
  const handler = createUpdateHandler({ client: harness.client, families, service: harness.service, store: harness.store, log: harness.quiet });
  await handler.poll();
  assert.match(sentTo[0].content, /^\*\*App One\*\*: Fixed/u);
  const acked = harness.calls.filter(([name]) => name === "ack").map(([, ids]) => ids[0]);
  assert.deepEqual(acked, ["a", "c"]);
});

test("a GitHub issue becomes a tagged forum thread linked back to the service", async () => {
  const harness = setup();
  const created = [];
  const forum = {
    availableTags: tags,
    threads: { create: async (options) => { created.push(options); return { id: "777", guildId: "9", send: async () => ({}) }; } },
  };
  harness.client.channels.fetch = async () => forum;
  const handler = createUpdateHandler({ client: harness.client, families, service: harness.service, store: harness.store, log: harness.quiet });
  await handler.handlers.github_issue_announce({
    update_id: "x", type: "github_issue_announce", issue_url: "https://github.com/o/r/issues/9", title: "Crash on save",
    body: "Steps\nto repro", author: "lee", category: "bug", project: "one", labels: ["bug"],
  });
  assert.equal(created[0].name, "App One: Crash on save");
  assert.deepEqual(created[0].appliedTags, ["t3", "t1"]);
  assert.match(created[0].message.content, /Source: GitHub, opened by lee/u);
  assert.deepEqual(harness.calls[0], ["linkIssue", "https://discord.com/channels/9/777", "https://github.com/o/r/issues/9"]);
  assert.equal(harness.store.isFiled("777"), true);
});

test("the service client reports failures with the status", async () => {
  const client = createServiceClient("http://127.0.0.1:1/", async (url, options) => ({
    ok: url.endsWith("/v1/health"),
    status: url.endsWith("/v1/health") ? 200 : 400,
    json: async () => (url.endsWith("/v1/health") ? { ok: true } : { error: "invalid_request" }),
    options,
  }));
  assert.deepEqual(await client.health(), { ok: true });
  await assert.rejects(() => client.ack(["a"]), (error) => error instanceof ServiceError && error.status === 400);
});
