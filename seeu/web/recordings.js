import { icon } from "./icons.js";

const $ = (selector) => document.querySelector(selector);
const GiB = 1024 ** 3;
const pad = (n) => String(n).padStart(2, "0");
const length = (seconds) => {
  const s = Math.max(1, Math.round(seconds));
  return Math.floor(s / 60) + ":" + pad(s % 60);
};
function volume(n) {
  if (!n) return "0 MiB";
  if (n < 1024 ** 2) return Math.ceil(n / 1024) + " KiB";
  if (n < GiB) return (n / 1024 ** 2).toFixed(1) + " MiB";
  return (n / GiB).toFixed(2) + " GiB";
}

export function loopLabel({ settings, status, recording }) {
  if (!settings.loop) return recording.current ? "正在保存" : "已关闭";
  if (recording.error) return "已暂停";
  if (status === "off") return "开启镜头后录制";
  if (!recording.current) return "等待画面";
  return "录像中 · " + settings.loopGiB + " GiB";
}

export function recordings({
  state,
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
}) {
  const day = $("#clip-day"),
    hour = $("#clip-hour"),
    video = $("#clip-video");
  const endpoint = (id) =>
    apiRoot + "recordings/file?id=" + encodeURIComponent(id);
  const date = (ts) => when(ts).slice(0, 10);
  const range = (clip) =>
    clock(clip.start) + " – " + clock(clip.start + clip.seconds);
  let revision = -1,
    request = 0,
    loading = false,
    entries = [],
    pages = [""],
    selected = null,
    jump = null;

  hour.innerHTML =
    '<option value="">全天</option>' +
    Array.from(
      { length: 24 },
      (_, i) => `<option value="${i}">${pad(i)} 时</option>`,
    ).join("");
  day.onchange = hour.onchange = () => resetList();
  day.onclick = () => {
    // Use the native date sheet on touch devices and the full field as a desktop target.
    try {
      day.showPicker?.();
    } catch {}
  };
  video.onerror = () => {
    if (!video.hasAttribute("src")) return;
    $("#clip-error").hidden = false;
    $("#clip-error").textContent =
      "无法播放，录像可能已被覆盖。也可以尝试下载。";
  };

  function settings() {
    const { settings: cfg, recording: rec, demo, metrics } = state();
    const choices = (values, suffix, value) =>
      options(Object.fromEntries(values.map((n) => [n, n + suffix])), value);
    dialog(
      "循环录像",
      `<div class="row choices"><label><input type="checkbox" name="loop" ${cfg.loop ? "checked" : ""}>随镜头自动录像</label></div>
      <p>无声视频保存在设备上。关闭网页后继续录制，关镜头或进入隐私时段即停。</p>
      <div class="row">
        <label>每段时长<select name="loopMinutes">${choices([1, 3, 5], " 分钟", cfg.loopMinutes)}</select></label>
        <label>容量上限<select name="loopGiB">${choices([1, 2, 4, 8, 16, 32, 64, 128], " GiB", cfg.loopGiB)}</select></label>
      </div>
      <p>录满后覆盖最早的录像，预留 1 GiB 磁盘空间。停用录像会保留已存片段。</p>
      <small id="loop-space"></small>
      <small id="loop-estimate" hidden></small>
      ${demo ? "<small>演示使用样图，每 8 秒模拟一段，只保留最近 6 段。</small>" : ""}
      ${button("recordings", icon("history") + "录像回看 · " + rec.count + " 段", "text")}`,
      async (d) => {
        await send("settings", {
          loop: !!d.loop,
          loopMinutes: +d.loopMinutes,
          loopGiB: +d.loopGiB,
        });
        toast(
          d.loop
            ? state().status === "off"
              ? "已设置，开启镜头后自动录像"
              : "循环录像已开启"
            : "循环录像已关闭",
        );
      },
    );
    const field = $("[name=loopGiB]");
    field.onchange = () => {
      const used = rec.bytes + (rec.current?.size || 0);
      const available =
        metrics.free ??
        (metrics.disk ? metrics.disk[1] - metrics.disk[0] : null);
      const limit = +field.value * GiB;
      const note = $("#loop-space");
      note.classList.toggle("capacity-warning", used > limit);
      note.textContent =
        "录像已用 " +
        volume(used) +
        (available !== null ? " · 磁盘可用 " + volume(available) : "") +
        (used > limit
          ? "。下次录制会清理超出额度的旧录像。"
          : available !== null && limit > available + used - GiB
            ? "。磁盘空间有限，可能提前覆盖。"
            : "");
      const estimate = $("#loop-estimate");
      if (!demo && rec.seconds >= 60 && rec.bytes > 0) {
        const budget = Math.max(
          0,
          Math.min(limit, available === null ? limit : available + used - GiB) -
            4 * 1024 ** 2,
        );
        const minutes = Math.floor(((budget / rec.bytes) * rec.seconds) / 60);
        estimate.hidden = minutes < 1;
        estimate.textContent =
          "按现有录像大小估算，可保留约 " +
          (minutes >= 60
            ? (minutes / 60).toFixed(1) + " 小时"
            : minutes + " 分钟") +
          "。";
      }
    };
    field.onchange();
  }

  function show(clip, seconds = 0) {
    if (selected && clip?.id === selected.id && !seconds) return;
    selected = clip;
    video.pause();
    $("#clip-error").hidden = true;
    $("#clip-details").hidden = video.hidden = !clip;
    $("#clip-placeholder").hidden = !!clip;
    const link = $("#clip-download");
    if (!clip) {
      video.removeAttribute("src");
      video.load();
      link.removeAttribute("href");
      return;
    }
    const url = endpoint(clip.id);
    video.src = url + "#t=" + Math.max(0.001, seconds);
    link.href = url + "&download=1";
    $("#clip-title").textContent = range(clip);
    $("#clip-info").textContent =
      date(clip.start) +
      " · " +
      length(clip.seconds) +
      " · " +
      volume(clip.size);
  }

  function drawList() {
    set(
      "#clip-list",
      entries
        .map((clip) =>
          button(
            "chooseClip",
            `<span class="copy"><strong>${range(clip)}</strong><small>${date(clip.start)} · ${volume(clip.size)}</small></span>
        <span class="value">${length(clip.seconds)}</span>${icon("right")}`,
            "item",
            `data-id="${clip.id}" aria-pressed="${clip.id === selected?.id}"`,
          ),
        )
        .join("") ||
        `<div class="empty">${day.value || hour.value ? "该时段暂无录像" : "暂无已保存的录像"}</div>`,
    );
  }

  async function load(reset = false) {
    const id = ++request;
    loading = true;
    $("#clip-day-label").textContent = day.value || "全部日期";
    $('[data-act="allClips"]').disabled =
      !day.value && !hour.value && pages.length === 1;
    try {
      const query = new URLSearchParams({
        day: day.value,
        hour: hour.value,
        before: pages[pages.length - 1],
      });
      const result = await api("recordings?" + query);
      if (id !== request) return;
      if (!result.items.length && pages.length > 1) {
        pages.pop();
        return load(true);
      }
      // A new segment must not interrupt playback, even when it moves the
      // selected row onto the next page. Verify it still exists after eviction.
      if (
        !reset &&
        selected &&
        !result.items.some((c) => c.id === selected.id)
      ) {
        const previous = selected;
        const match = await api("recordings/at?t=" + previous.start);
        if (id !== request) return;
        if (previous === selected && match.clip?.id !== previous.id) {
          show(null);
          toast("这段录像已删除或被覆盖");
        }
      }
      revision = result.revision;
      entries = result.items;
      const seekRow = !!jump;
      if (jump) {
        if (!entries.some((c) => c.id === jump.clip.id) && result.more) {
          pages.push(entries[entries.length - 1].id);
          return load(true);
        }
        show(jump.clip, jump.seconds);
        jump = null;
      } else if (reset || !selected) show(entries[0] || null);
      $("#clip-pages").hidden = !result.more && pages.length < 2;
      $('[data-act="newerClips"]').disabled = pages.length < 2;
      $('[data-act="olderClips"]').disabled = !result.more;
      drawList();
      if (reset) $("#clip-list").scrollTop = 0;
      const active = $('#clip-list [aria-pressed="true"]');
      if (active && seekRow) {
        const list = $("#clip-list");
        const distance =
          active.getBoundingClientRect().top - list.getBoundingClientRect().top;
        if (distance >= list.clientHeight) list.scrollTop += distance;
      }
    } catch (err) {
      if (id === request) {
        revision = -1;
        toast(err.message);
      }
    } finally {
      if (id === request) loading = false;
    }
  }

  function resetList(all = false) {
    if (all) day.value = hour.value = "";
    pages = [""];
    jump = null;
    return load(true);
  }

  function leave(lock = false) {
    request++;
    revision = -1;
    loading = false;
    entries = [];
    pages = [""];
    jump = null;
    day.value = hour.value = "";
    show(null);
    set("#clip-list", "");
    if (lock) {
      $("#clip-title").textContent = $("#clip-info").textContent = "";
      $("#clip-usage").textContent = $("#clip-count").textContent = "";
    }
  }

  function render(S) {
    const { recording: rec, settings: cfg, demo } = S;
    const current = rec.current;
    const active = current && cfg.loop && S.status === "online";
    const used = rec.bytes + (current?.size || 0);
    day.max = S.day;
    $("#clip-state").classList.toggle("capturing", !!active);
    $("#clip-state").textContent =
      rec.error || (active ? "录像中" : "循环录像 · " + loopLabel(S));
    $("#clip-engine").textContent = current
      ? {
          mpp: S.mode ? `${S.mode.height}p · 硬件编码` : "硬件编码",
          cpu: "540p · 软件编码",
          demo: "演示 · 8 秒分段",
        }[current.engine]
      : cfg.loopMinutes + " 分钟分段";
    $("#clip-usage").textContent = volume(used) + " / " + cfg.loopGiB + " GiB";
    $("#clip-count").textContent = "已保存 " + rec.count + " 段";
    $(".clip-meter i").style.width =
      Math.min(100, (100 * used) / (cfg.loopGiB * GiB)) + "%";
    $('[data-act="clearClips"]').disabled = !rec.count;
    if (!selected || !rec.count) {
      const hint = rec.count
        ? day.value || hour.value
          ? "该时段暂无录像"
          : "请选择录像"
        : active
          ? "第一段保存后可回看"
          : cfg.loop
            ? "等待录像"
            : "未开启循环录像";
      set(
        "#clip-placeholder",
        icon("record") +
          `<span>${hint}</span>` +
          (!cfg.loop && !rec.count
            ? button("loop", "设置循环录像")
            : active && !rec.count
              ? `<small>${demo ? "演示 · 8 秒" : cfg.loopMinutes + " 分钟"}分段</small>`
              : ""),
      );
    }
    if (!loading && revision !== rec.revision) load();
  }

  async function eventLink(event, modal) {
    const { recording } = state();
    const anchor = modal.querySelector("form > .row.between");
    if (recording.current && event.ts >= recording.current.start) {
      anchor.insertAdjacentHTML(
        "beforebegin",
        "<small>这段录像保存后可回看</small>",
      );
      return;
    }
    if (!recording.count) return;
    try {
      const { clip } = await api("recordings/at?t=" + event.ts);
      if (clip && anchor.isConnected) {
        anchor.insertAdjacentHTML(
          "beforebegin",
          button(
            "clipAt",
            icon("record") + "回看当时录像",
            "",
            `data-ts="${event.ts}"`,
          ),
        );
      }
    } catch {
      // Access and network errors are handled by the normal state poll.
    }
  }

  const actions = {
    loop: settings,
    recordings: () => {
      if ($("#modal").open) $("#modal").close();
      if (location.hash === "#recordings") return resetList(true);
      location.hash = "recordings";
    },
    backToHistory: () => (location.hash = "history"),
    allClips: () => resetList(true),
    olderClips: () => {
      if (!entries.length || loading) return;
      pages.push(entries[entries.length - 1].id);
      return load(true);
    },
    newerClips: () => {
      if (pages.length < 2 || loading) return;
      pages.pop();
      return load(true);
    },
    chooseClip: (el) => {
      const clip = entries.find((c) => c.id === el.dataset.id);
      if (!clip) return;
      show(clip);
      drawList();
      if (video.getBoundingClientRect().top < 0)
        video.scrollIntoView({ block: "start" });
    },
    clipAt: async (el) => {
      const t = +el.dataset.ts;
      const { clip } = await api("recordings/at?t=" + t);
      if (!el.isConnected) return;
      if (!clip) throw Error("这段录像已被覆盖");
      jump = { clip, seconds: Math.max(0, t - clip.start - 2) };
      day.value = date(clip.start);
      hour.value = String(+clock(clip.start).slice(0, 2));
      location.hash = "recordings";
    },
    deleteClip: () => {
      if (!selected) return;
      const clip = selected;
      confirmAction(
        "删除这段录像？",
        date(clip.start) + "　" + range(clip) + "。删除后无法恢复。",
        async () => {
          await send("recordings/delete", { id: clip.id, confirm: true });
          toast("录像已删除");
        },
        "删除",
      );
    },
    clearClips: () =>
      confirmAction(
        "清空全部录像？",
        "所有日期已保存的录像都会删除，无法恢复。正在录制的片段和文字动态会保留。",
        async () => {
          await send("recordings/clear", { confirm: true });
          toast("已清空保存的录像");
        },
        "全部清空",
      ),
  };
  return { actions, render, leave, eventLink };
}
