import test from "node:test";
import assert from "node:assert/strict";
import { buildPayload, selectNewReleases, threadName, tidyNotes } from "../lib.mjs";

const release = (tag, extra = {}) => ({ tag_name: tag, draft: false, prerelease: false, published_at: "2026-06-01T00:00:00Z", html_url: `https://github.com/o/r/releases/tag/${tag}`, body: "", ...extra });

test("only new stable published releases after enrollment are selected, oldest first", () => {
  const picked = selectNewReleases(
    [release("v1.2.0", { published_at: "2026-06-03T00:00:00Z" }), release("v1.1.0"), release("v1.0.0", { published_at: "2025-01-01T00:00:00Z" }),
      release("v1.3.0-beta.1", { prerelease: true }), release("v1.4.0", { draft: true }), release("nightly")],
    { enrolledAt: "2026-01-01T00:00:00Z", announced: [] },
  );
  assert.deepEqual(picked.map((r) => r.tag_name), ["v1.1.0", "v1.2.0"]);
  assert.deepEqual(selectNewReleases([release("v1.1.0")], { enrolledAt: "2026-01-01T00:00:00Z", announced: ["v1.1.0"] }), []);
});

test("thread names carry the project and a v-prefixed version within the limit", () => {
  assert.equal(threadName("App One", "1.2.0"), "App One v1.2.0");
  assert.equal(threadName("App One", "v1.2.0"), "App One v1.2.0");
  assert.ok(threadName("x".repeat(200), "1.0.0").length <= 100);
});

test("notes are rejoined, lists are kept, and long notes are trimmed", () => {
  assert.equal(tidyNotes("Fixed a\ncrash on save.\n\n- one\n- two"), "Fixed a crash on save.\n\n- one\n- two");
  const long = tidyNotes("word ".repeat(1000));
  assert.ok(long.length <= 1503 && long.endsWith("..."));
});

test("the payload pings only the configured role", () => {
  const withRole = buildPayload({ displayName: "App One", roleId: "42", tagId: "7" }, release("v1.0.0", { body: "Notes" }));
  assert.deepEqual(withRole.allowed_mentions, { roles: ["42"] });
  assert.deepEqual(withRole.applied_tags, ["7"]);
  assert.match(withRole.content, /^<@&42> \*\*App One\*\* v1.0.0 is out\./u);
  const plain = buildPayload({ displayName: "App One" }, release("v1.0.0"));
  assert.deepEqual(plain.allowed_mentions, { parse: [] });
  assert.match(plain.content, /No release notes were published\./u);
  assert.ok(buildPayload({ displayName: "A" }, release("v1.0.0", { body: "x".repeat(5000) })).content.length <= 2000);
});
