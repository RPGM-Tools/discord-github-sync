// The words the bot writes about GitHub activity. Every function is pure, so the exact text is easy to test.

export const PR_TAG_NAME = "Pull Request";

const REVIEW_VERBS = {
  APPROVED: "approved the pull request",
  CHANGES_REQUESTED: "asked for changes on the pull request",
  COMMENTED: "reviewed the pull request",
  DISMISSED: "had a review dismissed on the pull request",
};

export function commentHeader(update) {
  const author = update.author ?? "someone";
  if (update.kind === "review") return `${author} ${REVIEW_VERBS[update.review_state] ?? "reviewed the pull request"} on GitHub:`;
  if (update.kind === "review_comment") return `${author} commented on ${update.path ? `\`${update.path}\`` : "the code"} on GitHub:`;
  return `${author} commented on the ${update.subject ?? "issue"} on GitHub:`;
}

/** The link is wrapped in angle brackets so Discord does not unfurl a card under every comment. */
export function commentText(update, reflow) {
  const link = update.html_url ? `\n\n<${update.html_url}>` : "";
  return `${commentHeader(update)}\n${reflow(update.body || "(no text)")}${link}`;
}

export function prThreadName(update) {
  return `PR #${update.number}: ${update.title || "Untitled pull request"}`;
}

export function prThreadText(update, reflow) {
  const lines = [`${update.author ?? "Someone"} opened ${update.draft ? "a draft " : "a "}pull request on GitHub: <${update.pr_url}>`];
  if (update.head && update.base) lines.push(`Branch \`${update.head}\` into \`${update.base}\`.`);
  const issues = (update.issue_threads ?? []).map((t) => `<${t.issue_url}>`);
  if (issues.length) lines.push(`References: ${issues.join(", ")}`);
  const body = update.body?.trim();
  return `${lines.join("\n")}${body ? `\n\n${reflow(body)}` : ""}`;
}

export function prStateLine(update) {
  const by = update.actor ? ` by ${update.actor}` : "";
  if (update.state === "merged") return `The pull request was merged${by}: <${update.pr_url}>`;
  if (update.state === "closed") return `The pull request was closed without merging: <${update.pr_url}>`;
  return `The pull request was reopened: <${update.pr_url}>`;
}

/** Posted in the thread of each issue a pull request references. */
export function issueNoticeLine(update, prThreadUrl) {
  const verb = { merged: "was merged", closed: "was closed without merging", reopened: "was reopened" }[update.state];
  if (verb) return `The pull request that references this issue ${verb}: ${update.title}\n<${update.pr_url}>`;
  return `A pull request that references this issue was opened: ${update.title}\n<${update.pr_url}>${prThreadUrl ? `\nDiscussion: ${prThreadUrl}` : ""}`;
}

/** A reply that is safe to post under a GitHub account. Attachment links ride along so a screenshot is not lost. */
export function followUpContent(text, attachmentUrls) {
  const parts = [text?.trim(), ...attachmentUrls].filter(Boolean);
  return parts.length ? parts.join("\n") : "(no text content)";
}

export function trackedLine(issueUrls) {
  return `Tracked as ${issueUrls.map((u) => `<${u}>`).join(", ")}`;
}
