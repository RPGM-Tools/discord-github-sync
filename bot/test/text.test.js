import test from "node:test";
import assert from "node:assert/strict";
import { chunkForDiscord, parseDiscordUrl, reflow, sourceLine, startWithProject, titleWithProject } from "../src/text.js";

test("reflow joins wrapped paragraphs and keeps fences and headings", () => {
  const input = "First line\nsecond line\n\n# Heading\n\n- item one\n  continued\n- item two\n\n```\nkeep\nthis\n```";
  assert.equal(reflow(input), "First line second line\n\n# Heading\n\n- item one continued\n- item two\n\n```\nkeep\nthis\n```");
});

test("chunkForDiscord never exceeds the limit and keeps all text", () => {
  const text = Array.from({ length: 30 }, (_, i) => `paragraph ${i} ${"x".repeat(150)}`).join("\n\n");
  const chunks = chunkForDiscord(text, 500);
  assert.ok(chunks.every((chunk) => chunk.length <= 500));
  assert.equal(chunks.join("\n\n").replace(/\n+/gu, ""), text.replace(/\n+/gu, ""));
  assert.deepEqual(chunkForDiscord("a".repeat(1200), 500).map((c) => c.length), [500, 500, 200]);
});

test("startWithProject leads with the name once", () => {
  assert.equal(startWithProject("App One", "Fixed a crash"), "**App One**: Fixed a crash");
  assert.equal(startWithProject("App One", "**App One**: Fixed"), "**App One**: Fixed");
  assert.equal(startWithProject("App One", "- a list"), "**App One**\n- a list");
  assert.equal(titleWithProject("App One", "Crash on save"), "App One: Crash on save");
  assert.equal(titleWithProject("App One", "App One crashes").startsWith("App One crashes"), true);
  assert.ok(titleWithProject("App One", "x".repeat(300)).length <= 100);
});

test("parseDiscordUrl reads ids and rejects other text", () => {
  assert.deepEqual(parseDiscordUrl("https://discord.com/channels/1/2/3"), { guildId: "1", channelId: "2", messageId: "3" });
  assert.equal(parseDiscordUrl("https://discord.com/channels/1/2").messageId, undefined);
  assert.throws(() => parseDiscordUrl("https://example.com"));
});

test("sourceLine names the platform and reporter", () => {
  assert.equal(sourceLine({ labels: ["bug", "source:discord|sam"] }), "Source: Discord, reported by sam");
  assert.equal(sourceLine({ labels: [], author: "lee" }), "Source: GitHub, opened by lee");
});
