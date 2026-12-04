#!/usr/bin/env node
// Posts each new stable GitHub release to a Discord forum channel through a webhook.
// Usage: node announce.mjs [--config repos.json] [--state announced.json] [--dry-run]
// The first run for a repo records its existing releases without posting them, so enrolling a
// repo never floods the forum with old news.

import fs from "node:fs";
import { buildPayload, selectNewReleases } from "./lib.mjs";

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const index = args.indexOf(name);
  return index === -1 ? fallback : args[index + 1];
};
const configFile = option("--config", "repos.json");
const stateFile = option("--state", "announced.json");
const dryRun = args.includes("--dry-run");

const config = JSON.parse(fs.readFileSync(configFile, "utf8"));
const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : {};
const headers = {
  Accept: "application/vnd.github+json",
  "User-Agent": "discord-github-sync-announcer",
  ...(process.env.GITHUB_TOKEN ? { Authorization: `Bearer ${process.env.GITHUB_TOKEN}` } : {}),
};

function save() {
  fs.writeFileSync(`${stateFile}.tmp`, `${JSON.stringify(state, null, 2)}\n`);
  fs.renameSync(`${stateFile}.tmp`, stateFile);
}

let failures = 0;
for (const entry of config.repos) {
  try {
    const response = await fetch(`https://api.github.com/repos/${entry.repo}/releases?per_page=15`, { headers });
    if (!response.ok) throw new Error(`GitHub returned ${response.status}`);
    const releases = await response.json();

    if (!state[entry.repo]) {
      state[entry.repo] = releases.map((r) => r.tag_name);
      console.log(`${entry.repo}: baselined ${state[entry.repo].length} existing release(s)`);
      if (!dryRun) save();
      continue;
    }

    const webhook = process.env[entry.webhookEnv];
    if (!webhook) throw new Error(`environment variable ${entry.webhookEnv} is not set`);
    for (const release of selectNewReleases(releases, { enrolledAt: entry.enrolledAt, announced: state[entry.repo] })) {
      const payload = buildPayload(entry, release);
      if (dryRun) {
        console.log(`[dry run] ${entry.repo}: would post "${payload.thread_name}"`);
        continue;
      }
      const posted = await fetch(`${webhook}?wait=true`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!posted.ok) throw new Error(`Discord returned ${posted.status} for ${release.tag_name}`);
      state[entry.repo].push(release.tag_name);
      save();
      console.log(`${entry.repo}: announced ${release.tag_name}`);
    }
  } catch (error) {
    failures++;
    console.error(`${entry.repo}: ${error.message}`);
  }
}
process.exit(failures ? 1 : 0);
