import fs from "node:fs";

export function loadConfig(file = process.env.CONFIG_FILE || "./config.json") {
  const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
  validateConfig(parsed);
  return parsed.families;
}

export function validateConfig(parsed) {
  if (!parsed || typeof parsed.families !== "object" || !Object.keys(parsed.families).length) {
    throw new Error("config needs a non-empty 'families' object");
  }
  for (const [key, family] of Object.entries(parsed.families)) {
    if (!family.feedbackForumId) throw new Error(`family '${key}' needs feedbackForumId`);
    if (!family.categoryTags || !Object.keys(family.categoryTags).length) throw new Error(`family '${key}' needs categoryTags`);
    if (!family.products || !Object.keys(family.products).length) throw new Error(`family '${key}' needs products`);
    for (const [productKey, product] of Object.entries(family.products)) {
      if (!product.tag || !product.name) throw new Error(`product '${productKey}' needs name and tag`);
    }
    for (const trigger of Object.values(family.categoryTags)) {
      if (!["bug_report", "feature_request"].includes(trigger)) {
        throw new Error(`family '${key}' categoryTags values must be bug_report or feature_request`);
      }
    }
  }
}

export function familyByForum(families, forumId) {
  return Object.entries(families).find(([, family]) => family.feedbackForumId === forumId) || null;
}

/** The family and product for a service project key, or null. */
export function projectEntry(families, projectKey) {
  for (const [familyKey, family] of Object.entries(families)) {
    if (family.products[projectKey]) return { familyKey, family, productKey: projectKey, product: family.products[projectKey] };
  }
  return null;
}

/** Reads the category and project from a post's tag names. */
export function routeTags(family, tagNames) {
  const trigger = tagNames.map((name) => family.categoryTags[name]).find(Boolean);
  const productKey = Object.keys(family.products).find((key) => tagNames.includes(family.products[key].tag));
  return { trigger, productKey };
}

/** The forum tag name that carries a trigger such as bug_report. */
export function tagNameForTrigger(family, trigger) {
  return Object.keys(family.categoryTags).find((name) => family.categoryTags[name] === trigger) ?? null;
}

export function triggerForCategory(category) {
  return category === "bug" ? "bug_report" : "feature_request";
}
