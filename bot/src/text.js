// Pure text helpers for Discord. Nothing here touches the network.

function joinWrapped(text, next) {
  return text.endsWith("/") ? text + next : `${text} ${next}`;
}

/**
 * Discord renders every newline as a hard break, so text that arrives wrapped at a fixed
 * column shows as a ragged column of short lines. This rejoins each paragraph and list item
 * into one line. Blank lines, headings, list boundaries and fenced code are left alone.
 */
export function reflow(markdown) {
  const lines = markdown.split(/\r?\n/u);
  const out = [];
  let inFence = false;
  let i = 0;
  const isBullet = (line) => /^\s*(?:[-*]|\d+[.)])\s+/u.test(line);
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/u.test(line)) {
      inFence = !inFence;
      out.push(line);
      i++;
      continue;
    }
    if (inFence || line.trim() === "" || /^#{1,6}\s/u.test(line)) {
      out.push(line);
      i++;
      continue;
    }
    const bullet = line.match(/^(\s*(?:[-*]|\d+[.)])\s+)(.*)$/u);
    if (bullet) {
      const indent = " ".repeat(bullet[1].length);
      let text = bullet[2];
      i++;
      while (i < lines.length && lines[i].trim() !== "" && lines[i].startsWith(indent) && !isBullet(lines[i])) {
        text = joinWrapped(text, lines[i].trim());
        i++;
      }
      out.push(bullet[1] + text);
      continue;
    }
    let text = line.trim();
    i++;
    while (i < lines.length && lines[i].trim() !== "" && !/^#{1,6}\s/u.test(lines[i]) && !isBullet(lines[i]) && !/^\s*```/u.test(lines[i])) {
      text = joinWrapped(text, lines[i].trim());
      i++;
    }
    out.push(text);
  }
  return out.join("\n");
}

/** Discord caps a message at 2000 characters. Split on paragraphs, then hard-slice an oversize one. */
export function chunkForDiscord(text, maxLen = 2000) {
  const chunks = [];
  let current = "";
  for (const paragraph of text.split(/\n\n+/u)) {
    const candidate = current ? `${current}\n\n${paragraph}` : paragraph;
    if (candidate.length <= maxLen) {
      current = candidate;
      continue;
    }
    if (current) chunks.push(current);
    current = "";
    let rest = paragraph;
    while (rest.length > maxLen) {
      chunks.push(rest.slice(0, maxLen));
      rest = rest.slice(maxLen);
    }
    current = rest;
  }
  if (current) chunks.push(current);
  return chunks.length ? chunks : [""];
}

/**
 * Puts the project name first so a reader never has to follow a link to learn what a message
 * is about. Text that already opens with the name is left alone, and a markdown block gets
 * the name on its own line so the block still renders.
 */
export function startWithProject(name, text) {
  const plain = text.replace(/^[\s*_[>]+/u, "").toLowerCase();
  if (plain.startsWith(name.toLowerCase())) return text;
  return /^\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|>|```)/u.test(text) ? `**${name}**\n${text}` : `**${name}**: ${text}`;
}

export function titleWithProject(name, title) {
  return (title.toLowerCase().startsWith(name.toLowerCase()) ? title : `${name}: ${title}`).slice(0, 100);
}

/** `https://discord.com/channels/<guild>/<channel>[/<message>]` to ids. */
export function parseDiscordUrl(url) {
  const match = url.match(/\/channels\/(\d+)\/(\d+)(?:\/(\d+))?/);
  if (!match) throw new Error(`Unrecognized Discord URL: ${url}`);
  return { guildId: match[1], channelId: match[2], messageId: match[3] };
}

export function sourceLine(update) {
  const label = (update.labels || []).find((name) => typeof name === "string" && name.startsWith("source:"));
  if (label) {
    const [platform, reporter] = label.slice("source:".length).split("|");
    if (platform && reporter) return `Source: ${platform.charAt(0).toUpperCase()}${platform.slice(1)}, reported by ${reporter}`;
  }
  return `Source: GitHub, opened by ${update.author || "unknown"}`;
}
