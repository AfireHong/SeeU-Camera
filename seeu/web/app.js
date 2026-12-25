import { initInvar, markTab, closeCommands } from "./invar.js";
import { player } from "./player.js";
import { cameraPicker } from "./cameras.js";
import { recordings, loopLabel } from "./recordings.js";
import { icon } from "./icons.js";
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const apiRoot = "/api/seeu/",
  modal = $("#modal"),
  feed = $("#feed");
// QR payloads live in the fragment and are stripped before navigation.
// Pairing still requires an explicit confirmation in this browser.
const invite = location.hash.match(/^#pair=([A-Z2-9]{5}-[A-Z2-9]{5})$/);
if (invite) {
  history.replaceState(null, "", location.pathname);
  $("#pairForm input").value = invite[1];
}
const video = player(feed, download, toast);
const esc = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const kinds = { person: "人", cat: "猫", dog: "狗" };
const palette = { person: "--ink2", cat: "--accent", dog: "--ink3" };
const token = (key) =>
  getComputedStyle(document.documentElement).getPropertyValue(key).trim();
const speeds = {
  auto: "智能节能",
  fast: "优先响应",
  eco: "低功耗",
  view: "仅直播",
};
const pad = (n) => String(n).padStart(2, "0");
const when = (ts) => new Date((ts + S.offset * 60) * 1000).toISOString();
const clock = (ts) => when(ts).slice(11, 19);
const duration = (s) =>
  s >= 3600
    ? Math.floor(s / 3600) + " 小时 " + Math.floor((s / 60) % 60) + " 分"
    : s >= 60
      ? Math.floor(s / 60) +
        " 分" +
        (s % 60 ? " " + Math.floor(s % 60) + " 秒" : "")
      : Math.floor(s) + " 秒";
const size = (n) =>
  n > 1073741824
    ? (n / 1073741824).toFixed(1) + " GB"
    : Math.round(n / 1048576) + " MB";
const pct = (n) => (n == null ? "—" : Math.round(n * 10) / 10 + "%");
const button = (act, label, cls = "", attrs = "") =>
  `<button type="button" class="${cls}" data-act="${act}" ${attrs}>${label}</button>`;
const short = (act, ico, title) =>
  button(act, icon(ico), "icon", `aria-label="${title}"`);
const empty = (ico, msg) => `<div class="empty">${icon(ico)}${msg}</div>`;
const rendered = new WeakMap();
const set = (selector, html) => {
  const node = $(selector);
  if (rendered.get(node) === html) return;
  const focus = node.contains(document.activeElement)
    ? document.activeElement?.dataset
    : null;
  node.innerHTML = html;
  rendered.set(node, html);
  if (focus?.act)
    Array.from(node.querySelectorAll("button"))
      .find((el) => Object.keys(focus).every((k) => el.dataset[k] === focus[k]))
      ?.focus({ preventScroll: true });
};
const item = (act, ico, label, value = "", detail = "") =>
  button(
    act,
    `${icon(ico)}<span class="copy">${label}${detail ? `<small>${detail}</small>` : ""}</span><span class="value">${esc(value)}</span>${icon("right")}`,
    "item",
  );
// An immediate preference uses a switch. Rows opening a form keep the disclosure arrow.
const toggle = (act, ico, title) =>
  button(
    act,
    `${icon(ico)}<span class="copy">${title}</span><span class="switch" aria-hidden="true"></span>`,
    "item",
    `role="switch" aria-checked="false"`,
  );
const options = (values, current) =>
  Object.entries(values)
    .map(
      ([k, v]) =>
        `<option value="${esc(k)}" ${String(current) === k ? "selected" : ""}>${esc(v)}</option>`,
    )
    .join("");
let S,
  page,
  visible = true,
  lastRev = -1,
  historyKey = 0,
  selectedHour = "",
  filter = "",
  events = [],
  hourly = [],
  timer,
  toastTimer,
  seq = 0,
  blocks = 0;
let boxes = true,
  low = false,
  lastEvent,
  audio,
  alarm = false,
  fallback = 0;
for (const node of $$("[data-icon]")) {
  node.insertAdjacentHTML(
    "afterbegin",
    icon(node.dataset.icon, !!node.closest("nav")),
  );
}
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 2800);
}
async function api(path, body) {
  const controller = new AbortController();
  const timeout = setTimeout(
    () => controller.abort(),
    path.includes("export=") ? 30000 : 6000,
  );
  try {
    const response = await fetch(apiRoot + path, {
      cache: "no-store",
      signal: controller.signal,
      ...(body === undefined
        ? {}
        : {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-SeeU": "1" },
            body: JSON.stringify(body),
          }),
    });
    const value = await response.json();
    if (response.status === 401) {
      lock();
      throw Error("请先完成配对");
    }
    if (!response.ok) throw Error(value.error || "操作失败");
    return value;
  } finally {
    clearTimeout(timeout);
  }
}
function lock() {
  archive.leave(true);
  closeCommands();
  clearTimeout(debounce);
  $("#search").value = "";
  $("#date").value = "";
  filter = selectedHour = "";
  lastRev = -1;
  historyKey++;
  page = null;
  positions.clear();
  S = null;
  events = [];
  seq++;
  clearTimeout(timer);
  {
    video.reset();
    feed.removeAttribute("src");
  }
  $("#app").hidden = true;
  $("#boot").hidden = true;
  $("#pair").hidden = false;
  if (modal.open) modal.close();
}
$("#pairForm").onsubmit = async (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  try {
    await api("pair", { code: form.elements.code.value });
    form.reset();
    $("#pair").hidden = true;
    await refresh();
  } catch (error) {
    $("#pair .err").textContent = error.message;
  }
};
async function refresh() {
  const id = ++seq;
  clearTimeout(timer);
  try {
    const current = await api("state");
    if (seq !== id) return;
    if (S && current.stream !== S.stream) {
      video.reset();
      feed.removeAttribute("src");
    }
    S = current;
    if ($("#pairForm input").value) $("#pairForm").reset();
    $("#boot").hidden = true;
    $("#pair").hidden = true;
    $("#app").hidden = false;
    $("#offline").hidden = true;
    document.body.classList.remove("lost");
    $("#sample").hidden = !S.demo;
    if (!page) route();
    else render();
    if (
      alarm &&
      lastEvent !== undefined &&
      S.events[0]?.id > lastEvent &&
      S.events.some(
        (x) => x.id > lastEvent && ["zone_in", "zone_stay"].includes(x.action),
      )
    )
      chime();
    lastEvent = S.events[0]?.id ?? 0;
  } catch (error) {
    if (id !== seq) return;
    console.warn(error.message);
    $("#loading").textContent = "暂时无法连接，正在重试…";
    document.body.classList.add("lost");
    $("#offline").hidden = false;
    {
      video.reset();
      feed.removeAttribute("src");
    }
    $("#veil").hidden = false;
    $("#hud").hidden = true;
    $("#veilTitle").textContent = "连接中断";
    $("#veilNote").textContent = "";
    $("#overlay").hidden = true;
    $("#power").disabled = true;
  } finally {
    if (id === seq)
      timer = setTimeout(
        refresh,
        document.hidden ? 12000 : page === "history" ? 3000 : 1000,
      );
  }
}
async function send(path, body = {}) {
  const result = await api(path, body);
  if (path === "logout") {
    lock();
    return;
  }
  await refresh();
  return result;
}
const positions = new Map();
function route() {
  const key = location.hash.slice(1);
  if (page) positions.set(page, window.scrollY);
  if (page === "recordings") archive.leave();
  closeCommands();
  page = ["history", "recordings", "device"].includes(key) ? key : "live";
  markTab(page === "recordings" ? "history" : page);
  for (const section of $$("main>section"))
    section.hidden = section.id !== page;
  if (modal.open) modal.close();
  $("#viewer").classList.remove("expanded");
  lastRev = -1;
  if (S) render();
  window.scrollTo(0, positions.get(page) || 0);
}
if ("scrollRestoration" in history) history.scrollRestoration = "manual";
window.addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => {
  visible = !document.hidden;
  if (!visible) {
    video.reset();
    $("#clip-video").pause();
    feed.removeAttribute("src");
  } else if ($("#pair").hidden) refresh();
});
function render() {
  if (page !== "live" || !visible || S.status !== "online") {
    video.reset();
    feed.removeAttribute("src");
  }
  if (modal.open && modal.dataset.event) {
    const updated = S.events.find((e) => e.id === +modal.dataset.event);
    if (
      updated &&
      (JSON.stringify(updated) !== modal.dataset.entry ||
        modal.dataset.clipRev !== String(S.recording.revision))
    ) {
      const chosen = $("#modal [data-act=frame].primary")?.dataset.offset;
      showEvent(updated.id, chosen);
    }
  }
  if (page === "live") renderLive();
  if (page === "history" && lastRev !== S.revision) {
    $("#date").max = S.day;
    if (!$("#date").value) $("#date").value = S.day;
    lastRev = S.revision;
    loadLog(false, true).catch((e) => toast(e.message));
  }
  if (page === "device") renderDevice();
  if (page === "recordings") archive.render(S);
}
function label(t) {
  return (
    t.label ||
    (kinds[t.kind] || "") + " #" + (t.key || t.track || "").split("-").pop()
  );
}
function eventTitle(e) {
  const name = label(e);
  const action = {
    enter: "进入画面",
    leave: "离开画面",
    rest: e.kind === "person" ? "停下" : "安静下来",
    move: e.kind === "person" ? "开始走动" : "开始活动",
    stay: "停留 " + duration(e.duration),
    zone_in: "进入「" + e.zone + "」",
    zone_out: "离开「" + e.zone + "」",
    zone_stay: "在「" + e.zone + "」停留 " + duration(e.duration),
  };
  return e.action === "together" ? "人和猫同框" : name + " " + action[e.action];
}
function eventRow(e, compact = false) {
  const key = e.zone ? "zone" : e.action === "together" ? "cat" : e.action;
  const info =
    e.action === "leave" || e.action === "zone_out"
      ? "共 " + duration(e.duration)
      : kinds[e.kind] || "同框";
  const day = when(e.ts).slice(0, 10);
  const thumb =
    e.frames.includes(0) && !compact
      ? `<img loading="lazy" src="${apiRoot}frame.jpg?id=${e.id}" alt="">`
      : "";
  return button(
    "event",
    `${thumb || `<span class="symbol">${icon(key)}</span>`}<span class="copy">${esc(eventTitle(e))}${compact ? "" : `<small>${esc(info)}${e.score ? " · " + pct(e.score * 100) : ""}</small>`}</span>${e.star ? '<span class="fav">' + icon("star", true) + "</span>" : ""}<time>${compact && day !== S.day ? day.slice(5) + " " : ""}${clock(e.ts)}</time>`,
    "event",
    `data-id="${e.id}"`,
  );
}
function cameraItem() {
  return item("cameras", "camera", "摄像头", S.camera?.name || "自动识别");
}
function aspect() {
  return S.mode ? S.mode.width / S.mode.height : 16 / 9;
}
function renderLive() {
  const cfg = S.settings,
    online = S.status === "online",
    off = S.status === "off",
    closing = S.status === "closing";
  $("#room").textContent = cfg.name;
  $("#live").classList.toggle("shut", off);
  $("#shortcuts").hidden = !off;
  $("#today").hidden = !off;
  if (off) {
    set(
      "#shortcuts",
      cameraItem() +
        item(
          "quiet",
          "lock",
          "每日隐私时段",
          cfg.quiet ? cfg.quiet.join(" – ") : "未设置",
        ) +
        item(
          "storage",
          "photo",
          "事件存储",
          cfg.days + " 天 · " + (cfg.shots ? "含图片" : "仅文字"),
        ) +
        item("loop", "record", "循环录像", loopLabel(S)),
    );
    set(
      "#today",
      '<h2>今日概览</h2><div class="summary">' +
        [...cfg.kinds, "zone"]
          .map(
            (k) =>
              `<div><span>${k === "zone" ? "进入区域" : kinds[k] + "出现"}</span><b>${S.today[k] || 0}<small>次</small></b></div>`,
          )
          .join("") +
        "</div>",
    );
  }
  const power = $("#power");
  power.disabled = closing || (off && S.quiet);
  power.classList.toggle("primary", off);
  set(
    "#power",
    icon(off ? "power" : "off") +
      (off ? "开启镜头" : closing ? "关闭中" : "关闭镜头"),
  );
  $("#countdown").textContent = S.remaining
    ? Math.ceil(S.remaining / 60) + " 分后关闭"
    : "";
  $("#veil").hidden = online;
  $("#reselect").hidden = S.status !== "error";
  $("#hud").hidden = !online;
  $("#veilTitle").textContent =
    {
      off: "镜头已关闭",
      starting: "正在开启镜头",
      error: "相机暂不可用",
      closing: "正在释放镜头",
    }[S.status] || "";
  $("#veilNote").textContent =
    S.error ||
    (off
      ? S.quiet
        ? "隐私时段 · " + cfg.quiet.join(" – ")
        : "手动开启后才会采集"
      : "");
  $("#badge").textContent = S.demo
    ? "演示画面"
    : low || fallback > Date.now()
      ? "实时 · 省流"
      : "实时";
  $("#badge").classList.toggle("capturing", !!S.recording.current && cfg.loop);
  if (cfg.loop)
    $("#badge").textContent +=
      " · " +
      (S.recording.error
        ? "录像暂停"
        : S.recording.current
          ? "录像中"
          : "录像准备中");
  $("#clock").textContent = clock(S.now);
  $("#pic").style.setProperty("--aspect", aspect());
  $("#quality").textContent = online
    ? S.demo
      ? "样图 · 16:9"
      : low || fallback > Date.now()
        ? "省流 · 1 FPS"
        : `${S.mode?.height || "—"}p · ${S.fps} FPS`
    : S.camera?.driver || "自动识别";
  $("[data-act=boxes]").setAttribute("aria-pressed", boxes);
  for (const act of ["boxes", "snap", "full", "record", "zoom"])
    $("[data-act=" + act + "]").disabled = !online;
  if (online && visible) {
    if (S.demo) {
      if (!feed.hasAttribute("src")) feed.src = apiRoot + "snapshot.jpg";
    } else if (low || fallback > Date.now())
      feed.src = apiRoot + "snapshot.jpg?t=" + Date.now();
    else if (!feed.hasAttribute("src") || !feed.src.includes(apiRoot + "live?"))
      feed.src = apiRoot + "live?t=" + Date.now();
  }
  $("#overlay").hidden = !boxes || !online;
  if (online && boxes) paintOverlay();
  $("#num").textContent = S.tracks.length;
  set(
    "#tracks",
    S.tracks
      .map((t) =>
        button(
          "rename",
          `<span class="avatar">${icon(t.kind)}</span><span class="copy"><strong>${esc(label(t))}${t.auto ? '<span class="auto">外观匹配</span>' : ""}</strong><small>${esc(t.zones.join(" · "))}${t.zones.length ? " · " : ""}${t.moving ? "活动中" : t.kind === "person" ? "停留中" : "安静中"} · ${duration(t.duration)} · ${Math.round(t.score * 100)}%</small></span>${icon("edit")}`,
          "target",
          `data-key="${t.key}"`,
        ),
      )
      .join("") ||
      empty(
        "scan",
        !online
          ? "暂无画面"
          : S.visionError
            ? "识别异常，正在重试"
            : cfg.pace === "view"
              ? "仅直播，未开启识别"
              : "暂未检测到目标",
      ),
  );
  set(
    "#recent",
    S.events.map((e) => eventRow(e, true)).join("") ||
      empty("history", "暂无动态"),
  );
  set(
    "#counts",
    cfg.kinds
      .map(
        (k) =>
          `<span><i style="background:var(${palette[k]})"></i>${kinds[k]} <b>${online && cfg.pace !== "view" ? S.tracks.filter((t) => t.kind === k).length : "–"}</b></span>`,
      )
      .join(""),
  );
  if (!off) chart();
  const m = S.metrics;
  set(
    "#telemetry",
    `<span>${icon("cpu")} CPU <b>${pct(m.cpu)}</b></span><span>内存 <b>${m.memory ? pct(Math.round((m.memory[0] / m.memory[1]) * 100)) : "—"}</b></span><span>渲染 <b>${pct(m.render)}</b></span>${S.ms ? `<span>识别 <b>${S.infer} FPS · ${Math.round(S.ms)} ms</b></span>` : ""}<span>设备状态 ${icon("right")}</span>`,
  );
}
feed.onerror = () => {
  if (feed.hasAttribute("src") && !S?.demo) fallback = Date.now() + 12000;
};
function canvasSetup(el) {
  const { width: w, height: h } = el.getBoundingClientRect();
  const ratio = Math.min(devicePixelRatio || 1, 3);
  el.width = Math.round(w * ratio);
  el.height = Math.round(h * ratio);
  const ctx = el.getContext("2d");
  ctx.scale(ratio, ratio);
  return [ctx, w, h];
}
window.addEventListener("seeu:theme", () => {
  if (page === "live" && S?.status === "online") chart();
});
function chart() {
  if (!$("#trend").clientWidth) return;
  const [c, w, h] = canvasSetup($("#trend"));
  c.lineWidth = 1;
  c.strokeStyle = token("--rule");
  for (const y of [2, h / 2, h - 2]) {
    c.beginPath();
    c.moveTo(0, y);
    c.lineTo(w, y);
    c.stroke();
  }
  const max = Math.max(...S.series.flatMap((p) => p.slice(1)), 1);
  for (const k of S.settings.kinds) {
    const index = Object.keys(kinds).indexOf(k) + 1;
    let lastY, lastTime;
    c.beginPath();
    c.lineWidth = 1.7;
    c.strokeStyle = token(palette[k]);
    c.setLineDash(k === "dog" ? [4, 3] : []);
    for (const p of S.series) {
      const x = w * (1 - (S.now - p[0]) / 90),
        y = h - 4 - ((h - 12) * p[index]) / max;
      if (lastTime == null || p[0] - lastTime > 5) c.moveTo(x, y);
      else {
        c.lineTo(x, lastY);
        c.lineTo(x, y);
      }
      lastTime = p[0];
      lastY = y;
    }
    c.stroke();
  }
}
function overlay(c, w, h) {
  const unit = Math.max(1, w / 930);
  const fs = Math.max(12, Math.min(14, w / 56)) * unit;
  c.font = `500 ${fs}px Inter, -apple-system,system-ui,sans-serif`;
  for (const t of S.tracks) {
    const [a, b, r, d] = t.box,
      x = a * w,
      y = b * h,
      tw = (r - a) * w,
      th = (d - b) * h;
    c.lineWidth = 1.8 * unit;
    c.strokeStyle = "#fff";
    c.fillStyle = "#fffffff5";
    c.shadowColor = "#0008";
    c.shadowBlur = 3;
    c.beginPath();
    rounded(c, x, y, tw, th, 6 * unit);
    c.stroke();
    c.shadowBlur = 0;
    const txt = label(t) + "  " + Math.round(t.score * 100) + "%";
    const width = Math.min(w - 6, c.measureText(txt).width + 15 * unit),
      height = fs + 10 * unit;
    const left = Math.max(3, Math.min(x, w - width - 3)),
      top =
        y - height - 5 * unit > 2
          ? y - height - 5 * unit
          : Math.min(h - height - 3, y + 3);
    c.beginPath();
    rounded(c, left, top, width, height, 5 * unit);
    c.fill();
    c.fillStyle = "#0d0d0d";
    c.textBaseline = "middle";
    c.fillText(txt, left + 7 * unit, top + height / 2, width - 14 * unit);
  }
}
function rounded(c, x, y, w, h, r) {
  if (c.roundRect) c.roundRect(x, y, w, h, r);
  else c.rect(x, y, w, h);
}
function paintOverlay() {
  overlay(...canvasSetup($("#overlay")));
}
new ResizeObserver(() => {
  if (S && page === "live") {
    paintOverlay();
    chart();
  }
}).observe($("#pic"));
function download(blob, name) {
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(blob);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 15000);
}
async function snapshot() {
  const img = new Image();
  img.src = apiRoot + "snapshot.jpg?t=" + Date.now();
  await img.decode();
  if (S.status !== "online") return;
  const el = document.createElement("canvas");
  el.width = img.width;
  el.height = img.height;
  const c = el.getContext("2d");
  c.drawImage(img, 0, 0);
  if (boxes) overlay(c, img.width, img.height);
  el.toBlob(
    (blob) => {
      if (blob) download(blob, "SeeU-" + Date.now() + ".jpg");
    },
    "image/jpeg",
    0.94,
  );
}
function chime() {
  if (!audio) return;
  const o = audio.createOscillator(),
    gain = audio.createGain();
  o.frequency.value = 740;
  gain.gain.value = 0.09;
  gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.35);
  o.connect(gain).connect(audio.destination);
  o.start();
  o.stop(audio.currentTime + 0.4);
}
function logQuery() {
  return new URLSearchParams({
    day: $("#date").value,
    kind: filter,
    hour: selectedHour,
    search: $("#search").value.trim(),
  });
}
async function loadLog(more = false, auto = false) {
  const id = ++historyKey,
    query = logQuery();
  if (more && events.length) query.set("before", events.at(-1).id);
  if (
    auto &&
    events.length > 60 &&
    events[0]?.ts &&
    when(events[0].ts).startsWith(query.get("day"))
  )
    query.set("export", "1");
  const data = await api("events?" + query);
  if (id !== historyKey || page !== "history") return;
  const shown = query.has("export") ? Math.max(events.length, 60) : 60;
  events = [...(more ? events : []), ...data.items.slice(0, shown)];
  const total = data.hours.reduce((a, b) => a + b, 0),
    maximum = Math.max(...data.hours, 1);
  $("#daily").textContent = "全天 " + total + " 条动态";
  $("[data-act=next]").disabled = $("#date").value >= S.day;
  hourly = data.hours;
  $("#hour").hidden = !total && !selectedHour;
  $("#hour").setAttribute(
    "aria-label",
    selectedHour === "" ? "按小时筛选" : "清除小时筛选",
  );
  set(
    "#hour",
    selectedHour === ""
      ? "按小时" + icon("down")
      : pad(selectedHour) + " 时" + icon("close"),
  );
  set(
    "#hours",
    data.hours
      .map((n, h) =>
        button(
          "hour",
          `<i style="height:${Math.round((100 * n) / maximum)}%"></i>`,
          String(h) === selectedHour ? "active" : "",
          `data-h="${h}" aria-pressed="${String(h) === selectedHour}" aria-label="${h} 时，${n} 条" data-tip="${h} 时 · ${n} 条"`,
        ),
      )
      .join(""),
  );
  $("#daySummary").textContent = total
    ? "最活跃时段  " +
      pad(data.hours.indexOf(maximum)) +
      ":00 – " +
      pad(data.hours.indexOf(maximum) + 1) +
      ":00"
    : "当日暂无记录";
  set(
    "#highlights",
    data.highlights
      .map(
        (v) =>
          `<div class="highlight">${icon(v.zone ? "zone" : v.kind)}<div class="copy">${esc(v.label || kinds[v.kind])}${v.zone ? " · " + esc(v.zone) : ""}<small>${v.zone ? "进入" : "出现"} ${v.visits} 次</small></div><time>${clock(v.last).slice(0, 5)}</time></div>`,
      )
      .join(""),
  );
  set(
    "#filters",
    Object.entries({ "": "全部", ...kinds, zone: "区域", star: "收藏" })
      .map(([k, v]) =>
        button(
          "filter",
          v,
          k === filter ? "active" : "",
          `data-filter="${k}" aria-pressed="${k === filter}"`,
        ),
      )
      .join(""),
  );
  set(
    "#results",
    events.map((e) => eventRow(e)).join("") ||
      empty("history", "没有符合条件的动态"),
  );
  $("#more").hidden = !(data.more || data.items.length > shown);
}
function openHistory(kind, query = "") {
  clearTimeout(debounce);
  filter = kind;
  selectedHour = "";
  $("#search").value = query;
  if (!$("#date").value) $("#date").value = S.day;
  positions.delete("history");
  if (page === "history") {
    window.scrollTo(0, 0);
    loadLog().catch((e) => toast(e.message));
  } else location.hash = "history";
}
function changeDay(delta = 0) {
  const input = $("#date");
  if (!input.value) input.value = S.day;
  input.value = new Date(input.valueAsNumber + delta * 86400000)
    .toISOString()
    .slice(0, 10);
  if (input.value > S.day) input.value = S.day;
  selectedHour = "";
  loadLog().catch((e) => toast(e.message));
}
$("#date").onchange = () => changeDay();
let debounce;
$("#search").oninput = () => {
  clearTimeout(debounce);
  debounce = setTimeout(() => loadLog().catch((e) => toast(e.message)), 220);
};
function renderDevice() {
  const cfg = S.settings,
    m = S.metrics;
  $("#version").textContent = "SeeU " + S.version + " · 开源许可";
  $("#systemTag").textContent = S.demo
    ? "模拟数据"
    : m.temp >= 78
      ? "温度较高 · 已降频"
      : S.status === "off"
        ? "镜头已关闭"
        : S.status === "online"
          ? "运行中"
          : "连接中";
  const bar = (name, value, n) =>
    `<div class="stat"><div class="row between">${name}<b>${value}</b></div><i><i style="width:${Math.max(0, Math.min(n || 0, 100))}%"></i></i></div>`;
  const mem = (label, v) =>
    bar(
      label,
      v
        ? size(v[0]) +
            " / " +
            size(v[1]) +
            " · " +
            Math.round((100 * v[0]) / v[1]) +
            "%"
        : "—",
      v ? (100 * v[0]) / v[1] : 0,
    );
  const list = {
    温度: m.temp != null ? m.temp + " °C" : "—",
    "负载 · 1 分钟": m.load ?? "—",
    已运行: m.uptime
      ? Math.floor(m.uptime / 86400) +
        " 天 " +
        Math.floor((m.uptime / 3600) % 24) +
        " 时"
      : "—",
    采集帧率: S.fps ? S.fps + " FPS" : "—",
    识别帧率: S.infer ? S.infer + " FPS" : "—",
    单次推理: S.ms ? Math.round(S.ms) + " ms" : "—",
  };
  set(
    "#metrics",
    '<div class="stats">' +
      bar("CPU", pct(m.cpu), m.cpu) +
      mem("内存", m.memory) +
      mem("磁盘", m.disk) +
      bar(
        S.recording.current ? "渲染、识别与录像" : "渲染与识别",
        pct(m.render) + " · " + (m.rss ? size(m.rss) : "—"),
        m.render,
      ) +
      '</div><div class="numbers">' +
      Object.entries(list)
        .map(([k, v]) => `<span>${k}<strong>${v}</strong></span>`)
        .join("") +
      "</div>",
  );
  set(
    "#profiles",
    S.profiles
      .map((p) =>
        button(
          "forget",
          `${icon(p.kind)}<span class="copy">${esc(p.name)}</span>${icon("trash")}`,
          "item",
          `data-id="${p.id}"`,
        ),
      )
      .join("") || empty("person", "暂无档案"),
  );
  set(
    "#settings",
    cameraItem() +
      item("renameRoom", "edit", "相机名称", cfg.name) +
      item(
        "detection",
        "scan",
        "识别设置",
        speeds[cfg.pace] + " · " + cfg.kinds.map((k) => kinds[k]).join(" / "),
      ) +
      item("zones", "zone", "关注区域", cfg.zones.length + " 个") +
      toggle("sound", "sound", "本页区域提示音") +
      (S.demo ? "" : toggle("quality", "live", "本机省流预览")),
  );
  $("[data-act=sound]").setAttribute("aria-checked", alarm);
  $("[data-act=quality]")?.setAttribute("aria-checked", low);
  set(
    "#privacy",
    item(
      "quiet",
      "lock",
      "每日隐私时段",
      cfg.quiet ? cfg.quiet.join(" – ") : "未设置",
    ) +
      item(
        "storage",
        "photo",
        "事件存储",
        cfg.days + " 天 · " + (cfg.shots ? "含图片" : "仅文字"),
      ) +
      item("loop", "record", "循环录像", loopLabel(S)) +
      item("recordings", "history", "录像回看", S.recording.count + " 段") +
      item("clear", "trash", "清空动态"),
  );
  $("#connections").hidden = S.demo;
  if (!S.demo)
    set(
      "#access",
      item("code", "plus", "添加设备") +
        item(
          "integration",
          "cpu",
          "Home Assistant",
          S.integration ? "只读已开启" : "未开启",
        ) +
        item("revoke", "lock", "退出其他设备") +
        item("logout", "leave", "退出本机"),
    );
}
function dialog(
  title,
  fields,
  submit,
  confirm = "保存",
  wide = false,
  confirmation = false,
) {
  delete modal.dataset.event;
  delete modal.dataset.entry;
  modal.className = wide ? "wide" : confirmation ? "confirm" : "";
  const destructive = ["删除", "全部清空", "停用", "退出"].includes(confirm);
  modal.innerHTML = `<div class="row between sheet-head"><h2 id="dialogTitle">${esc(title)}</h2>${short("close", "close", "关闭")}</div><form>${fields}<p role="alert" class="err"></p>${submit ? `<div class="foot">${button("close", "取消")}<button class="primary${destructive ? " destructive" : ""}" type="submit">${confirm}</button></div>` : ""}</form>`;
  const form = modal.querySelector("form");
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (!submit || blocks) return;
    const error = form.querySelector(".err");
    error.textContent = "";
    try {
      blocks++;
      form.querySelector("button[type=submit]").disabled = true;
      const value = await submit(Object.fromEntries(new FormData(form)), form);
      if (modal.contains(form) && value !== false) modal.close();
    } catch (e) {
      error.textContent = e.message;
    } finally {
      blocks--;
      form.querySelector("button[type=submit]").disabled = false;
    }
  };
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  const input = form.querySelector("input[autofocus]");
  if (input) {
    input.focus();
    input.select();
  }
}
const confirmAction = (title, note, submit, ok = "确认") =>
  dialog(title, `<p>${esc(note)}</p>`, submit, ok, false, true);
const archive = recordings({
  state: () => S,
  apiRoot,
  api,
  send,
  dialog,
  confirmAction,
  button,
  options,
  clock,
  when,
  set,
  toast,
});
function showEvent(id, preferred) {
  const e = [...S.events, ...(page === "history" ? events : [])].find(
    (e) => e.id === id,
  );
  if (!e) return;
  const img = e.frames.length
    ? `<img id="photo" alt="事件图片"><div class="row">${e.frames.map((n) => button("frame", { "-1": "之前", 0: "当时", 1: "之后" }[n], "", `data-offset="${n}" data-id="${id}"`)).join("")}${short("savePhoto", "download", "下载图片")}</div>`
    : "";
  dialog(
    eventTitle(e),
    `<p>${when(e.ts).slice(0, 10)}　${clock(e.ts)}${e.score ? " · 置信度 " + Math.round(e.score * 100) + "%" : ""}${e.duration ? " · " + duration(e.duration) : ""}</p>${img}<div class="row between">${button("star", icon("star", true) + (e.star ? "取消收藏" : "收藏"), e.star ? "fav" : "", `data-id="${id}" data-star="${e.star}"`)}${button("delete", icon("trash") + "删除", "text danger", `data-id="${id}"`)}</div>`,
    null,
    "",
    !!img,
  );
  modal.dataset.event = id;
  modal.dataset.entry = JSON.stringify(e);
  modal.dataset.clipRev = S.recording.revision;
  archive.eventLink(e, modal);
  if (img)
    selectFrame(
      id,
      e.frames.includes(+preferred)
        ? +preferred
        : e.frames.includes(0)
          ? 0
          : e.frames[0],
    );
}
function selectFrame(id, offset) {
  $("#photo").src = apiRoot + "frame.jpg?id=" + id + "&offset=" + offset;
  for (const el of $$("[data-act=frame]"))
    el.classList.toggle("primary", +el.dataset.offset === +offset);
}
function zones() {
  const list = S.settings.zones;
  dialog(
    "关注区域",
    list
      .map((z, i) =>
        button(
          "editZone",
          `${icon("zone")}<span class="copy">${esc(z.name)}<small>${kinds[z.kind] || "全部"} · 停留 ${z.dwell} 秒</small></span>${icon("edit")}`,
          "item",
          `data-index="${i}"`,
        ),
      )
      .join("") +
      (list.length < 6
        ? button(
            "editZone",
            icon("plus") + "添加区域",
            "primary",
            'data-index="-1"',
          )
        : "") +
      "<p>目标底边中心连续两次进入区域后记录，可设置停留提醒。</p>",
    null,
  );
}
function editZone(index) {
  const current = S.settings.zones[index];
  let rect = current?.rect,
    start;
  const img = new Image();
  dialog(
    current ? "编辑区域" : "添加区域",
    `<canvas id="draw" width="1280" height="720" aria-label="拖动画出区域"></canvas>
  <small>${S.status === "online" ? "在画面上拖动，重新框选区域。" : "镜头已关闭，可按画面比例拖动框选。"}</small>
  <label>区域名称<input name="name" maxlength="16" placeholder="例如 猫碗" value="${esc(current?.name)}" required></label>
  <div class="row"><label>关注对象<select name="kind">${options({ all: "全部", ...kinds }, current?.kind || "all")}</select></label>
  <label>停留秒数<input name="dwell" type="number" required min="5" max="3600" value="${current?.dwell || 30}"></label></div>
  ${current ? button("deleteZone", "删除区域", "text danger", `data-index="${index}"`) : ""}`,
    async (d) => {
      if (!rect) throw Error("请先拖动画出区域");
      const zones = S.settings.zones.slice();
      zones[index < 0 ? zones.length : index] = {
        name: d.name,
        kind: d.kind,
        dwell: +d.dwell,
        rect,
      };
      await send("settings", { zones });
    },
    "保存",
    true,
  );
  const canvas = $("#draw"),
    c = canvas.getContext("2d");
  canvas.height = Math.round(canvas.width / aspect());
  const { width: w, height: h } = canvas;
  function paint() {
    c.clearRect(0, 0, w, h);
    if (img.naturalWidth) c.drawImage(img, 0, 0, w, h);
    else {
      c.strokeStyle = token("--rim-grid");
      c.lineWidth = 2;
      for (let i = 0; i < 16; i++)
        for (let j = 0; j < h / 80; j++) c.strokeRect(i * 80, j * 80, 80, 80);
    }
    if (!rect) return;
    const [a, b, x, y] = rect;
    c.fillStyle = token("--accent-fill") + "38";
    c.strokeStyle = token("--accent");
    c.lineWidth = 4;
    c.fillRect(a * w, b * h, (x - a) * w, (y - b) * h);
    c.strokeRect(a * w, b * h, (x - a) * w, (y - b) * h);
  }
  if (S.status === "online") {
    img.onload = paint;
    img.src = apiRoot + "snapshot.jpg";
  }
  paint();
  const clamp = (n) => Math.max(0, Math.min(1, n));
  function point(e) {
    const b = canvas.getBoundingClientRect();
    return [
      clamp((e.clientX - b.left) / b.width),
      clamp((e.clientY - b.top) / b.height),
    ];
  }
  canvas.onpointerdown = (e) => {
    start = point(e);
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if (!start) return;
    const [x, y] = point(e),
      [a, b] = start;
    rect = [Math.min(a, x), Math.min(b, y), Math.max(a, x), Math.max(b, y)];
    paint();
  };
  canvas.onlostpointercapture = () => (start = null);
}
const actions = {
  cameras: cameraPicker({
    api,
    send,
    dialog,
    esc,
    options,
    toast,
    state: () => S,
  }),
  ...archive.actions,
  close: () => modal.close(),
  history: () => {
    $("#date").value = S.day;
    openHistory("");
  },
  favorites: () => openHistory("star"),
  device: () => (location.hash = "device"),
  tools: () => {
    const controls = $$(".transport button:not([hidden])")
      .map((el) => {
        const action = el.dataset.act;
        const label =
          action === "boxes" && boxes
            ? "隐藏识别框"
            : el.getAttribute("aria-label");
        return button(
          "useTool",
          `${icon(el.dataset.icon)}<span class="copy">${esc(label)}</span>`,
          "item",
          `data-tool="${action}" ${el.disabled ? "disabled" : ""}`,
        );
      })
      .join("");
    dialog("画面工具", `<div>${controls}</div>`, null);
  },
  useTool: (el) => {
    modal.close();
    $(`.transport [data-act="${el.dataset.tool}"]`)?.click();
  },
  boxes: () => {
    boxes = !boxes;
    renderLive();
  },
  snap: snapshot,
  zoom: video.zoom,
  record: () =>
    video.active()
      ? video.record()
      : confirmAction(
          "录制到本机？",
          "保存完整画面，最长 2 分钟，无声音。切换页面或关闭镜头会结束录制。",
          () => video.record(),
          "开始录制",
        ),
  detach: async (el) => {
    await send("tracks/detach", { key: el.dataset.key });
    modal.close();
  },
  zones,
  editZone: (el) => editZone(+el.dataset.index),
  deleteZone: (el) =>
    confirmAction(
      "删除这个区域？",
      "以往的动态会继续保留。",
      () =>
        send("settings", {
          zones: S.settings.zones.filter((_, i) => i !== +el.dataset.index),
        }),
      "删除",
    ),
  full: async () => {
    const viewer = $("#viewer");
    if (document.fullscreenElement) await document.exitFullscreen();
    else if (viewer.requestFullscreen)
      try {
        await viewer.requestFullscreen();
      } catch {
        viewer.classList.toggle("expanded");
      }
    else viewer.classList.toggle("expanded");
  },
  power: async () => {
    if (S.status !== "off") {
      {
        video.reset();
        feed.removeAttribute("src");
      }
      await send("power", { on: false });
      return;
    }
    const stream = S.stream;
    dialog(
      "开启镜头",
      cameraItem() +
        `<label>开启时长<select name="minutes">${options({ 0: "直到手动关闭", 15: "15 分钟", 30: "30 分钟", 60: "1 小时", 120: "2 小时", 240: "4 小时", 480: "8 小时" }, 60)}</select></label><p>${S.demo ? "演示仅使用样图。" : S.settings.loop ? "将同时开启循环录像，无声视频保存在设备上。关闭网页后仍会录像。" : S.settings.pace === "view" ? "仅直播，不记录动态。" : S.settings.shots ? "动态和事件图片将保存在本机。" : "仅记录文字动态，不保存画面。"}</p>`,
      (d) => send("power", { on: true, minutes: +d.minutes, stream }),
      "开启",
    );
  },
  renameRoom: () =>
    dialog(
      "相机名称",
      `<label>名称<input autofocus name="name" maxlength="24" value="${esc(S.settings.name)}" required></label>`,
      (d) => send("settings", { name: d.name }),
    ),
  rename: (el) => {
    const t = S.tracks.find((v) => v.key === el.dataset.key);
    if (!t) return;
    dialog(
      "标记" + kinds[t.kind],
      `<label>名字<input autofocus name="name" maxlength="24" placeholder="输入名字" value="${esc(t.label)}"></label>
    <p>依据外观匹配，可能认错。${t.label ? "留空保存会删除该档案，并移除记录中的名字。" : ""}</p>${t.auto ? button("detach", "认错了，仅移除本次标记", "text", `data-key="${t.key}"`) : ""}`,
      (d) => send("tracks/name", { key: t.key, name: d.name }),
    );
  },
  forget: (el) =>
    confirmAction(
      "删除这份档案？",
      "外观特征会被删除，历史动态将恢复为编号。",
      () => send("profiles/forget", { id: +el.dataset.id }),
      "删除",
    ),
  event: (el) => showEvent(+el.dataset.id),
  frame: (el) => selectFrame(+el.dataset.id, +el.dataset.offset),
  savePhoto: async () => {
    const r = await fetch($("#photo").src);
    if (!r.ok) throw Error("图片不可用");
    download(await r.blob(), "SeeU-" + Date.now() + ".jpg");
  },
  star: async (el) => {
    await send("events/star", {
      id: +el.dataset.id,
      star: el.dataset.star === "0",
    });
    modal.close();
    toast(el.dataset.star === "0" ? "已收藏 · 随保存期限清理" : "已取消收藏");
  },
  delete: (el) =>
    confirmAction(
      "删除这条动态？",
      "对应的事件图片也会删除。",
      () => send("events/delete", { id: +el.dataset.id }),
      "删除",
    ),
  clear: () =>
    confirmAction(
      "清空全部动态？",
      "将删除全部日期的动态、收藏、事件图片和曲线。保留录像、识别档案与区域。",
      async () => {
        await send("events/clear", { confirm: true });
        toast("动态已清空");
      },
      "全部清空",
    ),
  more: () => loadLog(true),
  prev: () => changeDay(-1),
  next: () => changeDay(1),
  filter: (el) => {
    filter = el.dataset.filter;
    return loadLog();
  },
  hour: (el) => {
    selectedHour = selectedHour === el.dataset.h ? "" : el.dataset.h;
    return loadLog();
  },
  hourChoice: () => {
    if (selectedHour) {
      selectedHour = "";
      return loadLog();
    }
    const choices = hourly
      .map((count, h) =>
        count
          ? button(
              "chooseHour",
              `<span class="copy">${pad(h)}:00 – ${pad(h + 1)}:00</span><span class="value">${count} 条</span>`,
              "item",
              `data-h="${h}"`,
            )
          : "",
      )
      .join("");
    dialog("按小时筛选", `<div class="hour-list">${choices}</div>`, null);
  },
  chooseHour: (el) => {
    selectedHour = el.dataset.h;
    modal.close();
    return loadLog();
  },
  export: async () => {
    const q = logQuery();
    q.set("export", "1");
    const data = await api("events?" + q);
    if (!data.items.length) return toast("没有可导出的动态");
    const csv = (v) =>
      '"' +
      String(v)
        .replace(/^[=+@-]/, "'$&")
        .replaceAll('"', '""') +
      '"';
    const rows = data.items.map((e) =>
      [
        when(e.ts).slice(0, 19).replace("T", " "),
        eventTitle(e),
        kinds[e.kind] || "同框",
        e.zone,
        e.duration,
        e.score ?? "",
        e.star ? "是" : "否",
      ]
        .map(csv)
        .join(","),
    );
    download(
      new Blob(
        [
          "\uFEFF时间,动态,类别,区域,时长（秒）,置信度,收藏\r\n" +
            rows.join("\r\n"),
        ],
        { type: "text/csv;charset=utf-8" },
      ),
      "SeeU-" + q.get("day") + ".csv",
    );
  },
  detection: () => {
    const cfg = S.settings;
    dialog(
      "识别设置",
      `<label>运行模式<select name="pace">${options(speeds, cfg.pace)}</select></label>
    <small id="speedHint"></small><div class="row choices">${Object.entries(
      kinds,
    )
      .map(
        ([k, name]) =>
          `<label><input type="checkbox" name="kinds" value="${k}" ${cfg.kinds.includes(k) ? "checked" : ""}>${name}</label>`,
      )
      .join("")}</div>
    <label>置信度阈值 <output id="threshold">${Math.round(cfg.threshold * 100)}%</output><input name="threshold" type="range" min="30" max="85" step="5" value="${cfg.threshold * 100}"></label>
    <small>提高阈值可减少误报，也可能漏检。</small>`,
      (d, f) =>
        send("settings", {
          pace: d.pace,
          kinds: new FormData(f).getAll("kinds"),
          threshold: +d.threshold / 100,
        }),
    );
    const speed = $("[name=pace]");
    speed.onchange = () =>
      ($("#speedHint").textContent = {
        auto: "有目标时加快识别，空闲时降低频率。",
        eco: "减少识别次数，适合长时间运行。",
        fast: "连续分析新画面，占用更高。",
        view: "停用识别和事件记录，保留实时画面。",
      }[speed.value]);
    speed.onchange();
    $("[name=threshold]").oninput = (e) =>
      ($("#threshold").textContent = e.target.value + "%");
  },
  storage: () => {
    const cfg = S.settings;
    dialog(
      "事件存储",
      `<label>本地保留<select name="days">${options({ 1: "24 小时", 3: "3 天", 7: "7 天", 14: "14 天", 30: "30 天" }, cfg.days)}</select></label>
    <div class="row choices"><label><input type="checkbox" name="shots" ${cfg.shots ? "checked" : ""}>保存事件图片</label></div>
    <p>每条动态最多保存前、中、后 3 张图片。最多 2 万条动态、1,500 张图片，收藏也受限。缩短期限会立即清理过期记录。</p>${S.demo ? "<small>演示版不写入图片。</small>" : ""}`,
      (d) => send("settings", { days: +d.days, shots: !!d.shots }),
    );
  },
  quiet: () => {
    const quiet = S.settings.quiet;
    dialog(
      "每日隐私时段",
      `<div class="row choices"><label><input type="checkbox" name="enabled" ${quiet ? "checked" : ""}>每天自动关闭</label></div>
    <div class="row"><label>从<input type="time" name="start" required value="${quiet?.[0] || "23:00"}"></label><label>到<input type="time" name="end" required value="${quiet?.[1] || "07:00"}"></label></div>
    <p>以设备时间为准。时段内无法开启，结束后仍需手动开启。</p>`,
      (d) => send("settings", { quiet: d.enabled ? [d.start, d.end] : null }),
    );
  },
  sound: async () => {
    if (!alarm) {
      audio = audio || new AudioContext();
      await audio.resume();
      chime();
    }
    alarm = !alarm;
    renderDevice();
    toast(alarm ? "本页打开时，进入区域和超时停留会响铃" : "已关闭提示音");
  },
  quality: () => {
    low = !low;
    renderDevice();
    toast(low ? "每秒刷新一帧" : "原画直播");
  },
  code: async () => {
    const { code } = await api("access/code", {});
    dialog(
      "添加设备",
      `<p>在同一局域网打开 ${esc(S.lan || location.origin)}，输入以下配对码。</p><div class="code">${code}</div><small>10 分钟内有效，仅可使用一次。</small>`,
    );
  },
  integration: () => {
    if (S.integration)
      return confirmAction(
        "停用 Home Assistant？",
        "当前只读密钥将立即失效。",
        () => send("integration", { active: false }),
        "停用",
      );
    confirmAction(
      "开启只读接口？",
      "仅提供镜头状态、目标数量和所在区域。",
      async () => {
        const { token } = await send("integration", { active: true });
        dialog(
          "只读密钥",
          `<p>GET ${esc(S.lan || location.origin)}${apiRoot}summary</p><div class="code" style="font-size:13px">Authorization: Bearer ${token}</div><small>仅显示一次，请妥善保存。</small>`,
        );
      },
      "开启",
    );
  },
  revoke: () =>
    confirmAction(
      "退出其他设备？",
      "所有其他设备需要重新配对，未使用的配对码也会失效。",
      () => send("access/revoke"),
      "退出",
    ),
  logout: () =>
    confirmAction(
      "退出本机？",
      "再次访问需要新配对码。请保留另一台已配对的设备或主机登录权限。",
      () => send("logout"),
      "退出",
    ),
};
async function invoke(action, el) {
  if (!S || el?.disabled) return;
  try {
    await actions[action](el);
  } catch (error) {
    if (modal.open) modal.querySelector(".err").textContent = error.message;
    else toast(error.message);
  }
}
initInvar(invoke, (query) => openHistory("", query));
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-act]");
  if (el) invoke(el.dataset.act, el);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") $("#viewer").classList.remove("expanded");
});
modal.addEventListener("close", () => {
  if (!modal.open) modal.innerHTML = "";
});
refresh();
