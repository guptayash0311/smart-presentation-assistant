/**
 * Background service worker — session lifecycle, tabCapture → offscreen, WS bridge.
 */

const DEFAULT_API = "http://localhost:8001";
const DEFAULT_DECK_API = "http://localhost:8003";
const DEFAULT_REPORT_API = "http://localhost:8005";

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.set({
    apiBase: DEFAULT_API,
    deckApiBase: DEFAULT_DECK_API,
    reportApiBase: DEFAULT_REPORT_API,
    userId: null,
  });
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  handleMessage(message, sender)
    .then(sendResponse)
    .catch((err) => sendResponse({ ok: false, error: String(err.message || err) }));
  return true; // async
});

async function handleMessage(message, sender) {
  switch (message.type) {
    case "START_SESSION":
      return startSession(message.payload || {});
    case "STOP_SESSION":
      return stopSession();
    case "GET_STATE":
      return getState();
    case "SCORE_EVENT":
      await broadcastToTabs(message.payload);
      return { ok: true };
    case "OFFSCREEN_START":
    case "OFFSCREEN_STOP":
      // Handled by the offscreen document
      return { ok: true, forwarded: true };
    default:
      return { ok: false, error: `unknown message ${message.type}` };
  }
}

async function getConfig() {
  const data = await chrome.storage.local.get([
    "apiBase",
    "deckApiBase",
    "reportApiBase",
    "userId",
    "deckId",
    "session",
  ]);
  return {
    apiBase: data.apiBase || DEFAULT_API,
    deckApiBase: data.deckApiBase || DEFAULT_DECK_API,
    reportApiBase: data.reportApiBase || DEFAULT_REPORT_API,
    userId: data.userId || "local-dev-user",
    deckId: data.deckId || null,
    session: data.session || null,
  };
}

async function getState() {
  const cfg = await getConfig();
  const scores = (await chrome.storage.local.get("liveScores")).liveScores || null;
  const report = (await chrome.storage.local.get("lastReport")).lastReport || null;
  return {
    ok: true,
    userId: cfg.userId,
    deckId: cfg.deckId,
    session: cfg.session,
    liveScores: scores,
    lastReport: report,
  };
}

async function startSession({ tabId, deckId } = {}) {
  const cfg = await getConfig();
  const activeDeck = deckId || cfg.deckId;

  // Resolve tab to capture
  let targetTabId = tabId;
  if (!targetTabId) {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id) throw new Error("No active tab to capture");
    targetTabId = tab.id;
  }

  const res = await fetch(`${cfg.apiBase}/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: cfg.userId, deck_id: activeDeck }),
  });
  if (!res.ok) {
    const err = await res.text();
    throw new Error(`session start failed: ${err}`);
  }
  const session = await res.json();
  await chrome.storage.local.set({
    session,
    liveScores: null,
    lastReport: null,
  });

  await ensureOffscreen();

  // Get MediaStream id via tabCapture
  const streamId = await new Promise((resolve, reject) => {
    chrome.tabCapture.getMediaStreamId({ targetTabId }, (id) => {
      if (chrome.runtime.lastError || !id) {
        reject(new Error(chrome.runtime.lastError?.message || "tabCapture failed"));
      } else {
        resolve(id);
      }
    });
  });

  // Tell offscreen doc to open mic/tab stream + WS
  await chrome.runtime.sendMessage({
    type: "OFFSCREEN_START",
    payload: {
      streamId,
      wsUrl: session.ws_url,
      sessionId: session.session_id,
      token: session.token,
      userId: cfg.userId,
    },
  });

  return { ok: true, session };
}

async function stopSession() {
  const cfg = await getConfig();
  if (!cfg.session?.session_id) {
    return { ok: true, report: null };
  }

  try {
    await chrome.runtime.sendMessage({ type: "OFFSCREEN_STOP" });
  } catch (_) {
    /* offscreen may already be closed */
  }

  const res = await fetch(`${cfg.apiBase}/sessions/${cfg.session.session_id}/end`, {
    method: "POST",
  });
  const body = res.ok ? await res.json() : { report: null };
  await chrome.storage.local.set({
    session: null,
    lastReport: body.report || null,
  });
  await broadcastToTabs({ type: "session_ended", report: body.report });
  return { ok: true, report: body.report };
}

async function ensureOffscreen() {
  const existing = await chrome.runtime.getContexts({
    contextTypes: ["OFFSCREEN_DOCUMENT"],
  });
  if (existing.length > 0) return;
  await chrome.offscreen.createDocument({
    url: "background/offscreen.html",
    reasons: ["USER_MEDIA"],
    justification: "Capture tab audio for real-time speech coaching",
  });
}

async function broadcastToTabs(payload) {
  await chrome.storage.local.set({ liveScores: payload });
  const tabs = await chrome.tabs.query({});
  for (const tab of tabs) {
    if (!tab.id) continue;
    try {
      await chrome.tabs.sendMessage(tab.id, { type: "LIVE_UPDATE", payload });
    } catch (_) {
      /* tab without content script */
    }
  }
}
