/**
 * Floating in-page sidebar for Meet / Zoom / Teams web.
 */
(function () {
  if (document.getElementById("poised-coach-root")) return;

  const root = document.createElement("div");
  root.id = "poised-coach-root";
  root.innerHTML = `
    <button id="poised-toggle" title="Poised Coach">P</button>
    <aside id="poised-panel" class="poised-hidden" aria-label="Poised live coaching">
      <header>
        <strong>Poised</strong>
        <span class="poised-pill">live</span>
      </header>
      <div class="poised-metrics">
        <div><span>WPM</span><b id="poised-wpm">—</b></div>
        <div><span>Fillers</span><b id="poised-fillers">—</b></div>
        <div class="thoughtful"><span>Clarity</span><b id="poised-clarity">—</b></div>
        <div class="thoughtful"><span>Energy</span><b id="poised-energy">—</b></div>
      </div>
      <p id="poised-flag" class="poised-flag poised-hidden"></p>
      <p id="poised-slide" class="poised-slide"></p>
    </aside>
  `;
  document.documentElement.appendChild(root);

  const panel = root.querySelector("#poised-panel");
  root.querySelector("#poised-toggle").addEventListener("click", () => {
    panel.classList.toggle("poised-hidden");
  });

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type !== "LIVE_UPDATE") return;
    const ev = msg.payload;
    if (!ev || ev.type === "transcript") return;
    panel.classList.remove("poised-hidden");
    if (ev.wpm != null) set("poised-wpm", Math.round(ev.wpm));
    if (ev.fillers_per_min != null) set("poised-fillers", ev.fillers_per_min.toFixed(1));
    if (ev.clarity != null) set("poised-clarity", `${Math.round(ev.clarity * 100)}%`);
    if (ev.energy != null) set("poised-energy", `${Math.round(ev.energy * 100)}%`);
    const flag = root.querySelector("#poised-flag");
    if (ev.flag === "off_topic") {
      flag.textContent = "Off-topic vs deck";
      flag.classList.remove("poised-hidden");
    } else {
      flag.classList.add("poised-hidden");
    }
    if (ev.current_slide_match != null) {
      root.querySelector("#poised-slide").textContent = `Slide ${ev.current_slide_match}`;
    }
  });

  function set(id, val) {
    const el = root.querySelector("#" + id);
    if (el) el.textContent = val;
  }
})();
