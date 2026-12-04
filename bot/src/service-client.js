// A thin client for the sync service's loopback HTTP API. The fetch function is injectable so tests need no network.

export class ServiceError extends Error {
  constructor(status, body) {
    super(`service returned ${status}: ${JSON.stringify(body)}`);
    this.status = status;
    this.body = body;
  }
}

export function createServiceClient(baseUrl, fetchImpl = globalThis.fetch) {
  const root = baseUrl.replace(/\/+$/u, "");

  async function call(method, path, body) {
    const response = await fetchImpl(`${root}${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(120_000),
    });
    let parsed = null;
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
    if (!response.ok) throw new ServiceError(response.status, parsed);
    return parsed;
  }

  return {
    fileIssue: (payload) => call("POST", "/v1/issues", payload),
    linkIssue: (threadUrl, issueUrl) => call("POST", "/v1/issues/link", { thread_url: threadUrl, issue_url: issueUrl }),
    queueContext: (threadUrl, newMessages) => call("POST", "/v1/issues/context", { thread_url: threadUrl, new_messages: newMessages }),
    nudge: (threadUrl, lastActivityAt, message) => call("POST", "/v1/issues/nudge", {
      thread_url: threadUrl, last_activity_at: lastActivityAt, ...(message ? { message } : {}),
    }),
    linkPr: (threadUrl, prUrl) => call("POST", "/v1/prs/link", { thread_url: threadUrl, pr_url: prUrl }),
    ack: (updateIds) => call("POST", "/v1/updates/ack", { update_ids: updateIds }),
    updates: () => call("GET", "/v1/updates"),
    health: () => call("GET", "/v1/health"),
  };
}
