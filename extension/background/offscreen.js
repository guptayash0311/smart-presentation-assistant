/**
 * Offscreen document — owns MediaStream from tabCapture and WebSocket to gateway.
 * Raw audio is never persisted; chunks are streamed and discarded.
 */

let mediaStream = null;
let mediaRecorder = null;
let socket = null;
let audioContext = null;
let processor = null;

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.type === "OFFSCREEN_START") {
    start(message.payload)
      .then(() => sendResponse({ ok: true }))
      .catch((e) => sendResponse({ ok: false, error: String(e.message || e) }));
    return true;
  }
  if (message.type === "OFFSCREEN_STOP") {
    stop().then(() => sendResponse({ ok: true }));
    return true;
  }
});

async function start({ streamId, wsUrl, sessionId, token, userId }) {
  await stop();

  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: streamId,
      },
    },
    video: false,
  });

  socket = new WebSocket(wsUrl);
  await waitOpen(socket);
  socket.send(JSON.stringify({ type: "auth", user_id: userId, token }));

  socket.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data);
      if (data.type === "live_score" || data.type === "transcript") {
        chrome.runtime.sendMessage({ type: "SCORE_EVENT", payload: data });
      }
    } catch (_) {
      /* ignore */
    }
  };

  // Prefer MediaRecorder webm/opus chunks for simpler transport
  const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
    ? "audio/webm;codecs=opus"
    : "audio/webm";

  mediaRecorder = new MediaRecorder(mediaStream, { mimeType: mime, audioBitsPerSecond: 24000 });
  mediaRecorder.ondataavailable = async (e) => {
    if (!e.data || e.data.size === 0 || !socket || socket.readyState !== WebSocket.OPEN) return;
    const buf = await e.data.arrayBuffer();
    const b64 = arrayBufferToBase64(buf);
    socket.send(JSON.stringify({ type: "audio", data: b64, mime }));
    // discard — no local persistence of raw audio
  };
  mediaRecorder.start(250); // 250ms chunks
}

async function stop() {
  if (mediaRecorder && mediaRecorder.state !== "inactive") {
    try {
      mediaRecorder.stop();
    } catch (_) {}
  }
  mediaRecorder = null;

  if (processor) {
    try {
      processor.disconnect();
    } catch (_) {}
    processor = null;
  }
  if (audioContext) {
    try {
      await audioContext.close();
    } catch (_) {}
    audioContext = null;
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  if (socket && socket.readyState === WebSocket.OPEN) {
    try {
      socket.send(JSON.stringify({ type: "control", action: "end" }));
      socket.close();
    } catch (_) {}
  }
  socket = null;
}

function waitOpen(ws) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("WS timeout")), 10000);
    ws.onopen = () => {
      clearTimeout(t);
      resolve();
    };
    ws.onerror = () => {
      clearTimeout(t);
      reject(new Error("WS error"));
    };
  });
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}
