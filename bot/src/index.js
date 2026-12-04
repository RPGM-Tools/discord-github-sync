import { Client, Events, GatewayIntentBits, Partials } from "discord.js";
import { loadConfig } from "./config.js";
import { createStore } from "./store.js";
import { createServiceClient } from "./service-client.js";
import { createIntake } from "./intake.js";
import { createUpdateHandler } from "./updates.js";

const token = process.env.DISCORD_BOT_TOKEN;
if (!token) {
  console.error("DISCORD_BOT_TOKEN is not set. Copy .env.example to .env and fill it in.");
  process.exit(1);
}

const families = loadConfig();
const store = createStore(process.env.STATE_FILE || "./data/bot-state.json");
const service = createServiceClient(process.env.SERVICE_URL || "http://127.0.0.1:8787");
const pollMs = Number(process.env.POLL_INTERVAL_MS || 120_000);
const delayMs = Number(process.env.FILING_DELAY_MS || 300_000);

const client = new Client({
  intents: [
    GatewayIntentBits.Guilds,
    GatewayIntentBits.GuildMessages,
    GatewayIntentBits.MessageContent,
  ],
  partials: [Partials.Channel],
});

const intake = createIntake({ client, families, service, store, delayMs });
const updates = createUpdateHandler({ client, families, service, store });

client.once(Events.ClientReady, async (ready) => {
  console.log(`Signed in as ${ready.user.tag}`);
  await intake.catchUp();
  let running = false;
  const tick = async () => {
    if (running) return;
    running = true;
    try {
      const handled = await updates.poll();
      if (handled) console.log(`handled ${handled} update(s)`);
    } catch (error) {
      console.error("update poll failed:", error.message);
    } finally {
      running = false;
    }
  };
  setInterval(tick, pollMs);
  tick();
});

client.on(Events.ThreadCreate, (thread, newlyCreated) => {
  intake.onThreadCreate(thread, newlyCreated).catch((error) => console.error("threadCreate:", error.message));
});
client.on(Events.MessageCreate, (message) => {
  intake.onMessage(message).catch((error) => console.error("messageCreate:", error.message));
});
client.on(Events.InteractionCreate, (interaction) => {
  intake.onInteraction(interaction).catch((error) => console.error("interaction:", error.message));
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, async () => {
    await client.destroy();
    process.exit(0);
  });
}

client.login(token);
