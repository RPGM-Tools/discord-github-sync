import { MessageFlags } from "discord.js";
import { familyByForum, routeTags } from "./config.js";
import { parseTagPick, tagPrompt } from "./picker.js";
import { followUpContent, trackedLine } from "./wording.js";
import { startWithProject } from "./text.js";

const NO_PINGS = { parse: [] };
const SILENT = MessageFlags.SuppressNotifications;

export function threadUrl(thread) {
  return `https://discord.com/channels/${thread.guildId}/${thread.id}`;
}

function attachmentUrls(message) {
  return [...message.attachments.values()].map((a) => a.url);
}

/** The bodies sent to the service: people's messages only, each with its attachment links. */
export function toServiceMessages(messages, botId) {
  return messages
    .filter((m) => !m.author.bot && m.author.id !== botId)
    .map((m) => ({
      author: m.author.username,
      content: followUpContent(m.content, attachmentUrls(m)),
      timestamp: m.createdAt.toISOString(),
    }));
}

export function buildFilingPayload({ thread, projectKey, trigger, author, messages }) {
  return {
    thread_url: threadUrl(thread),
    project: projectKey,
    trigger,
    author,
    messages,
    title_hint: thread.name,
  };
}

async function fetchThreadMessages(thread) {
  const collected = [];
  let before;
  for (let page = 0; page < 3; page++) {
    const batch = await thread.messages.fetch({ limit: 100, ...(before ? { before } : {}) });
    if (!batch.size) break;
    collected.push(...batch.values());
    before = batch.last().id;
    if (batch.size < 100) break;
  }
  return collected.sort((a, b) => a.createdTimestamp - b.createdTimestamp);
}

export function createIntake({ client, families, service, store, delayMs, log = console }) {
  const timers = new Map();

  function schedule(thread, delay = delayMs) {
    clearTimeout(timers.get(thread.id));
    timers.set(thread.id, setTimeout(() => {
      timers.delete(thread.id);
      fileThread(thread).catch((error) => log.error(`filing ${thread.id} failed:`, error.message));
    }, delay));
  }

  async function react(message, emoji) {
    try {
      await message.react(emoji);
    } catch (error) {
      log.warn(`could not react in ${message.channelId}: ${error.message}`);
    }
  }

  /** Files the thread once it has a category and a project. Returns a short result word for tests and logs. */
  async function fileThread(thread) {
    if (store.isFiled(thread.id)) return "already_filed";
    const found = familyByForum(families, thread.parentId);
    if (!found) return "not_a_forum";
    const [, family] = found;
    const parent = thread.parent;
    const names = thread.appliedTags.map((id) => parent.availableTags.find((tag) => tag.id === id)?.name).filter(Boolean);
    const route = routeTags(family, names);

    const prompt = tagPrompt(family, route, thread.id);
    if (prompt) {
      if (!store.wasPrompted(thread.id)) {
        const sent = await thread.send({ content: prompt.content, components: prompt.components, allowedMentions: NO_PINGS });
        store.markPrompted(thread.id, sent.id);
      }
      return "asked_for_tags";
    }

    const messages = await fetchThreadMessages(thread);
    const people = toServiceMessages(messages, client.user.id);
    if (!people.length) return "no_text";
    const starter = messages.find((m) => !m.author.bot) ?? messages[0];
    const author = starter.author.username;
    const result = await service.fileIssue(buildFilingPayload({
      thread, projectKey: route.productKey, trigger: route.trigger, author, messages: people,
    }));

    if (result.blocked) {
      log.warn(`thread ${thread.id} was blocked by the screen hook: ${result.reason}`);
      return "blocked";
    }
    if (result.junk) {
      await thread.send({ content: startWithProject(family.products[route.productKey].name, result.reply), allowedMentions: NO_PINGS });
      store.markFiled(thread.id, { issue_urls: [], junk: true });
      return "junk";
    }
    const urls = (result.issues ?? []).map((issue) => issue.issue_url).filter(Boolean);
    store.markFiled(thread.id, { issue_urls: urls, project: route.productKey });
    if (urls.length && !result.existing) {
      await thread.send({
        content: startWithProject(family.products[route.productKey].name, trackedLine(urls)),
        allowedMentions: NO_PINGS,
        flags: SILENT,
      });
    }
    await react(starter, "✅");
    return "filed";
  }

  async function onThreadCreate(thread, newlyCreated) {
    if (!newlyCreated || !familyByForum(families, thread.parentId)) return;
    if (thread.ownerId === client.user.id) return;
    schedule(thread);
  }

  /** A reply in a filed thread goes to the service as context; in an unfiled thread it restarts the wait. */
  async function onMessage(message) {
    if (message.author.bot || !message.channel.isThread?.()) return;
    const thread = message.channel;
    if (!familyByForum(families, thread.parentId)) return;
    if (!store.isFiled(thread.id)) {
      if (thread.ownerId !== client.user.id) schedule(thread);
      return;
    }
    const [forwarded] = toServiceMessages([message], client.user.id);
    if (!forwarded) return;
    try {
      await service.queueContext(threadUrl(thread), [forwarded]);
      store.markRelayed(thread.id, message.id);
    } catch (error) {
      log.warn(`could not relay a reply from ${thread.id}: ${error.message}`);
    }
  }

  async function onInteraction(interaction) {
    if (!interaction.isButton?.() && !interaction.isStringSelectMenu?.()) return false;
    const pick = parseTagPick(interaction.customId, interaction.values);
    if (!pick) return false;
    const thread = await client.channels.fetch(pick.threadId).catch(() => null);
    const found = thread && familyByForum(families, thread.parentId);
    if (!found) {
      await interaction.reply({ content: "That post is gone, so there is nothing to tag.", ephemeral: true });
      return true;
    }
    const [, family] = found;
    const tag = thread.parent.availableTags.find((t) => t.name === pick.tagName);
    const allowed = pick.tagName in family.categoryTags || Object.values(family.products).some((p) => p.tag === pick.tagName);
    if (!tag || !allowed) {
      await interaction.reply({ content: "I could not find that tag on this forum.", ephemeral: true });
      return true;
    }
    // Only the post's author or someone who can manage threads may tag it.
    const allowedUser = thread.ownerId === interaction.user.id || interaction.memberPermissions?.has("ManageThreads");
    if (!allowedUser) {
      await interaction.reply({ content: "Only the author of the post can pick its tags.", ephemeral: true });
      return true;
    }
    await thread.setAppliedTags([...new Set([...thread.appliedTags, tag.id])]);
    await interaction.reply({ content: `Tagged ${pick.tagName}.`, ephemeral: true });
    store.clearPrompt(thread.id);
    schedule(thread, 2_000);
    return true;
  }

  /** After a restart, anything that was waiting on the debounce is looked at again. */
  async function catchUp() {
    for (const [, family] of Object.entries(families)) {
      const forum = await client.channels.fetch(family.feedbackForumId).catch(() => null);
      if (!forum) continue;
      const active = await forum.threads.fetchActive().catch(() => null);
      let waiting = 0;
      for (const thread of active?.threads.values() ?? []) {
        if (thread.ownerId === client.user.id || store.isFiled(thread.id)) continue;
        schedule(thread, 5_000 + waiting * 1_500);
        waiting++;
      }
      log.log(`catch-up for ${forum.name}: ${waiting} thread(s) to look at`);
    }
  }

  return { fileThread, onThreadCreate, onMessage, onInteraction, catchUp, schedule };
}
