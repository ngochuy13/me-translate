const $ = (id) => document.getElementById(id);
const feeds = { them: $("feedThem"), me: $("feedMe") };
const nodes = {}; // segment id -> {tl, meta, side, data}
let state = "stopped";
let cfg = {};
let languages = {};

const STATE_TEXT = { stopped: "Đang dừng", loading: "Đang khởi động", running: "Đang dịch" };

function api(path, body) {
  return fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).then((r) => r.json());
}

function setState(s, detail) {
  state = s;
  $("pill").className = "pill " + s;
  $("pillText").textContent = STATE_TEXT[s] || s;
  const b = $("btnStart");
  b.textContent = s === "stopped" ? "Bắt đầu" : "Dừng";
  b.classList.toggle("stop", s !== "stopped");
  if (detail) $("statusText").textContent = detail;
}

function label(code) { return code ? code.toUpperCase() : "?"; }

function updateDirections(partnerNow) {
  const p = cfg.partner_language === "auto" ? `auto (${label(partnerNow)})` : label(cfg.partner_language);
  $("dirThem").textContent = `${p} → ${label(cfg.my_language)}`;
  $("dirMe").textContent = `${label(cfg.my_language)} → ${label(partnerNow)}`;
}

function nearBottom(el) { return el.scrollHeight - el.scrollTop - el.clientHeight < 80; }

// live "still talking" bubble, one per column, always last
function showPartial(ev) {
  const feed = feeds[ev.side];
  feed.querySelector(".empty")?.remove();
  const stick = nearBottom(feed);
  let box = feed.querySelector(".msg.live");
  if (!box) {
    box = document.createElement("div");
    box.className = "msg live";
    box.innerHTML = `<div class="livetag">đang nói…</div><div class="livetl"></div><div class="livetext"></div>`;
  }
  box.querySelector(".livetext").textContent = ev.text;
  feed.appendChild(box); // keep it at the bottom
  if (stick) feed.scrollTop = feed.scrollHeight;
}

function showPartialTl(ev) {
  const box = feeds[ev.side].querySelector(".msg.live");
  if (box) box.querySelector(".livetl").textContent = ev.text;
}

function clearPartial(side) { feeds[side].querySelector(".msg.live")?.remove(); }

function addSegment(ev) {
  const feed = feeds[ev.side];
  feed.querySelector(".empty")?.remove();
  clearPartial(ev.side);
  const stick = nearBottom(feed);
  const box = document.createElement("div");
  box.className = "msg";
  box.innerHTML = `<div class="tl pending">đang dịch…</div><div class="src"></div><div class="meta"></div>`;
  box.querySelector(".src").textContent = ev.text;
  const meta = box.querySelector(".meta");
  meta.textContent = `${label(ev.src)} → ${label(ev.dst)} · ${ev.dur}s · ASR ${ev.asr_ms} ms`;
  if (ev.side === "me") {
    const c = document.createElement("button");
    c.className = "copy"; c.textContent = "Copy"; c.title = "Copy bản dịch";
    c.onclick = () => {
      navigator.clipboard.writeText(box.querySelector(".tl").textContent);
      c.textContent = "Đã copy"; setTimeout(() => (c.textContent = "Copy"), 1200);
    };
    box.appendChild(c);
  }
  feed.appendChild(box);
  nodes[ev.id] = { tl: box.querySelector(".tl"), meta, side: ev.side };
  if (stick) feed.scrollTop = feed.scrollHeight;
}

function addDelta(ev) {
  const n = nodes[ev.id];
  if (!n || !ev.text) return;
  const feed = feeds[n.side];
  const stick = nearBottom(feed);
  n.tl.classList.remove("pending");
  n.tl.textContent = ev.text;
  if (stick) feed.scrollTop = feed.scrollHeight;
}

function addTranslation(ev) {
  const n = nodes[ev.id];
  if (!n) return;
  const feed = feeds[n.side];
  const stick = nearBottom(feed);
  n.tl.classList.remove("pending");
  if (ev.error) {
    n.tl.classList.add("error");
    n.tl.textContent = "Lỗi dịch: " + ev.error;
  } else {
    n.tl.textContent = ev.text;
    if (ev.tl_ms) n.meta.textContent += ` · dịch ${ev.tl_ms} ms`;
  }
  if (stick) feed.scrollTop = feed.scrollHeight;
}

// ---- display: font size, translation-only, floating window ----
const main = $("main");
const view = { fs: +(localStorage.fs || 18), tlOnly: localStorage.tlOnly === "1" };

function applyView() {
  main.style.setProperty("--fs", view.fs);
  main.classList.toggle("tl-only", view.tlOnly);
  $("btnView").textContent = view.tlOnly ? "Chỉ bản dịch" : "Cả câu gốc";
  $("btnView").classList.toggle("on", view.tlOnly);
  localStorage.fs = view.fs; localStorage.tlOnly = view.tlOnly ? "1" : "0";
}

function scrollAll() { for (const f of Object.values(feeds)) f.scrollTop = f.scrollHeight; }

let pipWin = null;
async function toggleFloat() {
  if (pipWin) { pipWin.close(); return; }
  if (!("documentPictureInPicture" in window)) {
    alert("Trình duyệt này không có cửa sổ nổi. Mở trang bằng Chrome hoặc Edge (bản 116 trở lên).");
    return;
  }
  pipWin = await documentPictureInPicture.requestWindow({ width: 460, height: 560 });
  for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
    const l = pipWin.document.createElement("link");
    l.rel = "stylesheet"; l.href = link.href;
    pipWin.document.head.appendChild(l);
  }
  pipWin.document.title = "me-translate";
  pipWin.document.body.className = "pip";
  const note = document.createElement("p");
  note.className = "pip-note"; note.id = "pipNote";
  note.textContent = "Hội thoại đang hiện ở cửa sổ nổi. Đóng cửa sổ đó để đưa về đây.";
  main.before(note);
  pipWin.document.body.appendChild(main);
  $("btnFloat").classList.add("on");
  setTimeout(scrollAll, 50);
  pipWin.addEventListener("pagehide", () => {
    note.remove();
    document.body.appendChild(main);
    document.body.appendChild(document.querySelector("script[src$='app.js']"));
    $("btnFloat").classList.remove("on");
    pipWin = null;
    setTimeout(scrollAll, 50);
  });
}

function handle(ev) {
  switch (ev.type) {
    case "transcript": $("statusText").textContent = "Đang lưu bản ghi: " + ev.path; break;
    case "state": setState(ev.state, ev.detail); break;
    case "status": $("statusText").textContent = ev.text; break;
    case "segment":
      addSegment(ev);
      if (ev.side === "them" && cfg.partner_language === "auto") refreshPartner();
      break;
    case "partial": showPartial(ev); break;
    case "partial_tl": showPartialTl(ev); break;
    case "translation_delta": addDelta(ev); break;
    case "translation": addTranslation(ev); break;
    case "level":
      $("lvThem").style.width = Math.round((ev.them || 0) * 100) + "%";
      $("lvMe").style.width = Math.round((ev.me || 0) * 100) + "%";
      break;
  }
}

function refreshPartner() {
  api("/api/state").then((s) => updateDirections(s.partner_now));
}

function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (m) => handle(JSON.parse(m.data));
  ws.onclose = () => {
    setState("stopped", "Mất kết nối tới server, đang thử lại…");
    setTimeout(connect, 2000);
  };
  ws.onopen = () => api("/api/state").then((s) => setState(s.state, ""));
}

function fillSelect(sel, items, value) {
  sel.innerHTML = "";
  for (const [v, text] of items) {
    const o = document.createElement("option");
    o.value = v; o.textContent = text;
    sel.appendChild(o);
  }
  sel.value = value;
}

async function save(key, value) {
  cfg[key] = value;
  const r = await api("/api/settings", { [key]: value });
  updateDirections(r.partner_now);
  if (r.restart_needed) $("statusText").textContent = "Bấm Dừng rồi Bắt đầu lại để áp dụng thiết bị mới.";
}

async function init() {
  const s = await api("/api/state");
  cfg = s.config; languages = s.languages;
  const langItems = Object.entries(languages).map(([k, v]) => [k, `${v} (${k})`]);
  fillSelect($("my_language"), langItems, cfg.my_language);
  fillSelect($("partner_language"), [["auto", "Tự nhận diện"], ...langItems], cfg.partner_language);
  $("glossary").value = cfg.glossary || "";
  $("save_transcripts").checked = cfg.save_transcripts !== false;
  $("them_enabled").checked = cfg["them.enabled"];
  $("me_enabled").checked = cfg["me.enabled"];
  setState(s.state, "");
  updateDirections(s.partner_now);
  for (const ev of s.history) handle(ev);

  const d = await api("/api/devices");
  fillSelect($("them_device"), [["default", `Mặc định (${d.default_loopback || "?"})`], ...d.loopback.map((n) => [n, n])], cfg["them.device"]);
  fillSelect($("me_device"), [["default", `Mặc định (${d.default_mic || "?"})`], ...d.mic.map((n) => [n, n])], cfg["me.device"]);

  $("my_language").onchange = (e) => save("my_language", e.target.value);
  $("partner_language").onchange = (e) => save("partner_language", e.target.value);
  $("them_enabled").onchange = (e) => save("them.enabled", e.target.checked);
  $("me_enabled").onchange = (e) => save("me.enabled", e.target.checked);
  $("them_device").onchange = (e) => save("them.device", e.target.value);
  $("me_device").onchange = (e) => save("me.device", e.target.value);
  $("glossary").onchange = (e) => save("glossary", e.target.value);
  $("save_transcripts").onchange = (e) => save("save_transcripts", e.target.checked);
  $("btnTranscripts").onclick = () => api("/api/open_transcripts", {});
  $("btnSmaller").onclick = () => { view.fs = Math.max(12, view.fs - 2); applyView(); };
  $("btnBigger").onclick = () => { view.fs = Math.min(64, view.fs + 2); applyView(); };
  $("btnView").onclick = () => { view.tlOnly = !view.tlOnly; applyView(); };
  $("btnFloat").onclick = toggleFloat;
  applyView();
  $("btnSettings").onclick = () => ($("settings").hidden = !$("settings").hidden);
  $("btnClear").onclick = () => {
    api("/api/clear", {});
    for (const k of ["them", "me"]) feeds[k].innerHTML = "";
  };
  $("btnStart").onclick = () => api(state === "stopped" ? "/api/start" : "/api/stop", {});
  connect();
}

init();
