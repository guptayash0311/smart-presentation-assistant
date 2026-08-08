const $ = (id) => document.getElementById(id);

async function init() {
  const state = await chrome.runtime.sendMessage({ type: "GET_STATE" });
  if (state?.userId) $("userId").value = state.userId;
  if (state?.deckId) {
    $("deckStatus").textContent = `Deck ready: ${state.deckId.slice(0, 8)}…`;
  }
  if (state?.session) {
    setRunning(true);
    $("live").classList.remove("hidden");
  }
  if (state?.liveScores) applyScore(state.liveScores);
  if (state?.lastReport) showReport(state.lastReport);

  $("userId").addEventListener("change", async () => {
    await chrome.storage.local.set({ userId: $("userId").value.trim() || "local-dev-user" });
  });

  $("deckFile").addEventListener("change", uploadDeck);
  $("startBtn").addEventListener("click", start);
  $("stopBtn").addEventListener("click", stop);

  chrome.storage.onChanged.addListener((changes) => {
    if (changes.liveScores?.newValue) applyScore(changes.liveScores.newValue);
    if (changes.lastReport?.newValue) showReport(changes.lastReport.newValue);
  });
}

async function uploadDeck() {
  const file = $("deckFile").files?.[0];
  if (!file) return;
  const { deckApiBase, userId } = await chrome.storage.local.get(["deckApiBase", "userId"]);
  const uid = $("userId").value.trim() || userId || "local-dev-user";
  await chrome.storage.local.set({ userId: uid });

  const form = new FormData();
  form.append("file", file);
  form.append("user_id", uid);

  $("deckStatus").textContent = "Uploading…";
  try {
    const base = deckApiBase || "http://localhost:8003";
    const res = await fetch(`${base}/decks`, { method: "POST", body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "upload failed");
    await chrome.storage.local.set({ deckId: data.deck_id });
    $("deckStatus").textContent = `${data.slide_count} slides ingested · ${data.filename}`;
  } catch (e) {
    $("deckStatus").textContent = `Upload error: ${e.message}`;
  }
}

async function start() {
  const uid = $("userId").value.trim() || "local-dev-user";
  await chrome.storage.local.set({ userId: uid });
  $("startBtn").disabled = true;
  try {
    const result = await chrome.runtime.sendMessage({ type: "START_SESSION" });
    if (!result?.ok) throw new Error(result?.error || "start failed");
    setRunning(true);
    $("live").classList.remove("hidden");
    $("report").classList.add("hidden");
  } catch (e) {
    alert(e.message);
    $("startBtn").disabled = false;
  }
}

async function stop() {
  $("stopBtn").disabled = true;
  try {
    const result = await chrome.runtime.sendMessage({ type: "STOP_SESSION" });
    setRunning(false);
    if (result?.report) showReport(result.report);
  } catch (e) {
    alert(e.message);
  } finally {
    $("stopBtn").disabled = false;
  }
}

function setRunning(running) {
  $("startBtn").disabled = running;
  $("stopBtn").disabled = !running;
}

function applyScore(ev) {
  if (!ev || ev.type === "transcript") return;
  $("live").classList.remove("hidden");
  if (ev.wpm != null) $("wpm").textContent = Math.round(ev.wpm);
  if (ev.fillers_per_min != null) $("fillers").textContent = ev.fillers_per_min.toFixed(1);
  if (ev.clarity != null) $("clarity").textContent = pct(ev.clarity);
  if (ev.energy != null) $("energy").textContent = pct(ev.energy);

  const flag = $("flag");
  if (ev.flag === "off_topic") {
    flag.textContent = "Off-topic vs your deck";
    flag.classList.remove("hidden");
  } else {
    flag.classList.add("hidden");
  }

  if (ev.current_slide_match != null) {
    $("slideMatch").textContent = `Matching slide ${ev.current_slide_match}`;
  }
}

function showReport(report) {
  $("report").classList.remove("hidden");
  $("summary").textContent = report.summary || "";
  const tips = $("tips");
  tips.innerHTML = "";
  for (const t of report.tips || []) {
    const li = document.createElement("li");
    li.textContent = t;
    tips.appendChild(li);
  }
  const deltas = report.trend_deltas || {};
  $("trends").textContent = deltas.message || "";
}

function pct(v) {
  return `${Math.round(v * 100)}%`;
}

init();
