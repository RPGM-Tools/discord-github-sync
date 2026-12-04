import { MessageFlags } from "discord.js";
import { projectEntry, tagNameForTrigger, triggerForCategory } from "./config.js";
import { chunkForDiscord, parseDiscordUrl, reflow, sourceLine, startWithProject, titleWithProject } from "./text.js";
import {
  PR_TAG_NAME, commentText, issueNoticeLine, prStateLine, prThreadName, prThreadText,
} from "./wording.js";
import { threadUrl } from "./intake.js";

const NO_PINGS = { parse: [] };
const SILENT = MessageFlags.SuppressNotifications;

function tagIds(forum, names) {
  return names.map((name) => forum.availableTags.find((tag) => tag.name === name)?.id).filter(Boolean);
}

/** The first message of a thread built from GitHub: source line, the text, and the link. */
export function announceText(update, projectName) {
  const body = update.body ? `\n\n${reflow(update.body)}` : "";
  const text = `${sourceLine(update)}\n<${update.issue_url}>${body}`;
  return startWithProject(projectName, text);
}

export function createUpdateHandler({ client, families, service, store, log = console }) {
  async function sendChunks(channel, text, silent = true) {
    for (const chunk of chunkForDiscord(text)) {
      await channel.send({ content: chunk, allowedMentions: NO_PINGS, ...(silent ? { flags: SILENT } : {}) });
    }
  }

  async function threadFromUrl(url) {
    if (!url) return null;
    const { channelId } = parseDiscordUrl(url);
    return client.channels.fetch(channelId).catch(() => null);
  }

  async function newForumThread(entry, name, text, extraTagNames) {
    const forum = await client.channels.fetch(entry.family.feedbackForumId);
    const chunks = chunkForDiscord(text);
    const thread = await forum.threads.create({
      name,
      appliedTags: tagIds(forum, extraTagNames),
      message: { content: chunks[0], allowedMentions: NO_PINGS, flags: SILENT },
    });
    for (const chunk of chunks.slice(1)) {
      await thread.send({ content: chunk, allowedMentions: NO_PINGS, flags: SILENT });
    }
    return thread;
  }

  const handlers = {
    async github_issue_announce(update) {
      const entry = projectEntry(families, update.project);
      if (!entry) throw new Error(`no family configured for project '${update.project}'`);
      const category = tagNameForTrigger(entry.family, triggerForCategory(update.category));
      const thread = await newForumThread(
        entry,
        titleWithProject(entry.product.name, update.title),
        announceText(update, entry.product.name),
        [entry.product.tag, ...(category ? [category] : [])],
      );
      await service.linkIssue(threadUrl(thread), update.issue_url);
      store.markFiled(thread.id, { issue_urls: [update.issue_url], project: update.project, announced: true });
    },

    async close_out(update) {
      const thread = await threadFromUrl(update.thread_url);
      if (!thread) throw new Error(`thread for ${update.thread_url} is gone`);
      const entry = projectEntry(families, update.project);
      const text = entry ? startWithProject(entry.product.name, update.message) : update.message;
      await sendChunks(thread, text, false);
    },

    async needs_info_nudge(update) {
      const thread = await threadFromUrl(update.thread_url);
      if (!thread) throw new Error(`thread for ${update.thread_url} is gone`);
      await sendChunks(thread, update.message, false);
    },

    async github_comment(update) {
      const thread = await threadFromUrl(update.thread_url);
      if (!thread) throw new Error(`thread for ${update.thread_url} is gone`);
      await sendChunks(thread, commentText(update, reflow));
    },

    async github_pr_open(update) {
      const entry = projectEntry(families, update.project);
      if (!entry) throw new Error(`no family configured for project '${update.project}'`);
      const category = tagNameForTrigger(entry.family, triggerForCategory(update.category));
      const text = startWithProject(entry.product.name, prThreadText(update, reflow));
      const thread = await newForumThread(
        entry,
        titleWithProject(entry.product.name, prThreadName(update)),
        text,
        [entry.product.tag, PR_TAG_NAME, ...(category ? [category] : [])],
      );
      await service.linkPr(threadUrl(thread), update.pr_url);
      store.markFiled(thread.id, { issue_urls: [], project: update.project, pr: update.pr_url });
      for (const linked of update.issue_threads ?? []) {
        const issueThread = await threadFromUrl(linked.thread_url);
        if (issueThread) await sendChunks(issueThread, issueNoticeLine(update, threadUrl(thread)));
      }
    },

    async github_pr_state(update) {
      const thread = await threadFromUrl(update.thread_url);
      if (thread) await sendChunks(thread, prStateLine(update));
      for (const linked of update.issue_threads ?? []) {
        const issueThread = await threadFromUrl(linked.thread_url);
        if (issueThread) await sendChunks(issueThread, issueNoticeLine(update));
      }
    },
  };

  /** Handles every queued update, acknowledging each as it succeeds so a failure retries next poll. */
  async function poll() {
    const updates = await service.updates();
    for (const update of updates) {
      const handler = handlers[update.type];
      if (!handler) {
        log.warn(`unknown update type '${update.type}'; acknowledging so it does not block the queue`);
        await service.ack([update.update_id]);
        continue;
      }
      try {
        await handler(update);
        await service.ack([update.update_id]);
      } catch (error) {
        log.error(`update ${update.update_id} (${update.type}) failed, will retry:`, error.message);
      }
    }
    return updates.length;
  }

  return { poll, handlers };
}
