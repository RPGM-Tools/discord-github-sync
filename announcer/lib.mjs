// Pure helpers for the release announcer. Nothing here touches the network or the disk.

const STABLE_TAG = /^v?\d+\.\d+\.\d+$/u;

/** Releases worth announcing: published, stable, newer than enrollment, and not announced before. */
export function selectNewReleases(releases, { enrolledAt, announced }) {
  const since = enrolledAt ? Date.parse(enrolledAt) : 0;
  return releases
    .filter((r) => !r.draft && !r.prerelease && STABLE_TAG.test(r.tag_name))
    .filter((r) => Date.parse(r.published_at) >= since)
    .filter((r) => !announced.includes(r.tag_name))
    .sort((a, b) => Date.parse(a.published_at) - Date.parse(b.published_at));
}

export function threadName(displayName, tag) {
  const version = tag.startsWith("v") ? tag : `v${tag}`;
  return `${displayName} ${version}`.slice(0, 100);
}

/** Release notes arrive in Markdown wrapped at a fixed column; Discord shows each newline, so paragraphs are rejoined. */
export function tidyNotes(notes, limit = 1500) {
  const paragraphs = (notes ?? "").replace(/\r\n/gu, "\n").split(/\n{2,}/u).map((p) => {
    const lines = p.split("\n");
    return lines.some((line) => /^\s*(?:[-*]|\d+[.)]|#|```)/u.test(line)) ? p : lines.map((l) => l.trim()).join(" ");
  });
  const text = paragraphs.join("\n\n").trim();
  if (text.length <= limit) return text;
  return `${text.slice(0, limit).replace(/\s+\S*$/u, "")}...`;
}

export function buildPayload(entry, release) {
  const notes = tidyNotes(release.body);
  const ping = entry.roleId ? `<@&${entry.roleId}> ` : "";
  const content = `${ping}**${entry.displayName}** ${release.tag_name} is out.\n\n${notes || "No release notes were published."}\n\n<${release.html_url}>`;
  return {
    thread_name: threadName(entry.displayName, release.tag_name),
    content: content.slice(0, 2000),
    ...(entry.tagId ? { applied_tags: [entry.tagId] } : {}),
    allowed_mentions: entry.roleId ? { roles: [entry.roleId] } : { parse: [] },
  };
}
