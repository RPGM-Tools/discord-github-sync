import fs from "node:fs";
import path from "node:path";

// The bot's own small state file: which threads it has filed, which it has asked about tags, and the
// last message it relayed from each thread. Writes are atomic so a crash never leaves half a file.

const EMPTY = () => ({ filed: {}, prompted: {}, relayed: {} });

export function createStore(file) {
  let data = EMPTY();
  try {
    data = { ...EMPTY(), ...JSON.parse(fs.readFileSync(file, "utf8")) };
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }

  function save() {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const temp = `${file}.${process.pid}.tmp`;
    fs.writeFileSync(temp, JSON.stringify(data, null, 2));
    fs.renameSync(temp, file);
  }

  return {
    get: () => data,
    isFiled: (threadId) => Boolean(data.filed[threadId]),
    markFiled(threadId, record) {
      data.filed[threadId] = record;
      delete data.prompted[threadId];
      save();
    },
    wasPrompted: (threadId) => Boolean(data.prompted[threadId]),
    markPrompted(threadId, messageId) {
      data.prompted[threadId] = messageId;
      save();
    },
    clearPrompt(threadId) {
      delete data.prompted[threadId];
      save();
    },
    lastRelayed: (threadId) => data.relayed[threadId] ?? null,
    markRelayed(threadId, messageId) {
      data.relayed[threadId] = messageId;
      save();
    },
  };
}
