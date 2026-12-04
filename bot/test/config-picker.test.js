import test from "node:test";
import assert from "node:assert/strict";
import { familyByForum, projectEntry, routeTags, tagNameForTrigger, validateConfig } from "../src/config.js";
import { parseTagPick, tagPrompt } from "../src/picker.js";

const config = {
  families: {
    fam: {
      feedbackForumId: "10",
      categoryTags: { Bug: "bug_report", "Feature Request": "feature_request" },
      products: { one: { name: "App One", tag: "App One" }, two: { name: "App Two", tag: "App Two" } },
    },
  },
};

test("config validation names the missing piece", () => {
  validateConfig(config);
  assert.throws(() => validateConfig({}), /families/);
  assert.throws(() => validateConfig({ families: { f: { feedbackForumId: "1", categoryTags: { Bug: "other" }, products: { a: { name: "A", tag: "A" } } } } }), /bug_report or feature_request/);
});

test("routing reads category and project from tag names", () => {
  const family = config.families.fam;
  assert.deepEqual(routeTags(family, ["Bug", "App Two"]), { trigger: "bug_report", productKey: "two" });
  assert.deepEqual(routeTags(family, ["App One"]), { trigger: undefined, productKey: "one" });
  assert.equal(familyByForum(config.families, "10")[0], "fam");
  assert.equal(projectEntry(config.families, "two").product.tag, "App Two");
  assert.equal(projectEntry(config.families, "nope"), null);
  assert.equal(tagNameForTrigger(family, "feature_request"), "Feature Request");
});

test("the picker asks only for what is missing", () => {
  const family = config.families.fam;
  assert.equal(tagPrompt(family, { trigger: "bug_report", productKey: "one" }, "5"), null);
  const both = tagPrompt(family, {}, "5");
  assert.equal(both.components.length, 2);
  const projectOnly = tagPrompt(family, { trigger: "bug_report" }, "5");
  assert.equal(projectOnly.components.length, 1);
  assert.equal(projectOnly.components[0].components[0].type, 3);
  assert.ok(both.components[0].components.every((b) => b.custom_id.length <= 100));
});

test("tag picks parse from buttons and menus", () => {
  assert.deepEqual(parseTagPick("tagpick:55:Feature Request"), { threadId: "55", tagName: "Feature Request" });
  assert.deepEqual(parseTagPick("tagpick:55", ["App Two"]), { threadId: "55", tagName: "App Two" });
  assert.equal(parseTagPick("tagpick:55", []), null);
  assert.equal(parseTagPick("other:1"), null);
});
