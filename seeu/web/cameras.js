// Camera inventory belongs to the host. Never request the browser's camera.
export function cameraPicker({
  api,
  send,
  dialog,
  esc,
  options,
  toast,
  state,
}) {
  const modeLabel = (m) =>
    `${m.width} × ${m.height} · ${m.fps ? m.fps + " FPS · " : ""}${m.format}`;

  return function openPicker() {
    let listing,
      loading = false,
      saving = false,
      timer;
    dialog(
      "摄像头",
      `<div class="row between"><span role="status" id="camera-count">正在检测…</span>
        <button type="button" class="text" id="camera-refresh">重新检测</button></div>
        <div id="camera-list" role="radiogroup" aria-label="视频输入"></div>
        <div id="camera-notes" hidden></div>
        <label hidden>画面模式<select name="mode"></select></label>
        <p id="camera-hint"></p>`,
      async (data) => {
        if (!listing || !data.camera || !data.mode) throw Error("请选择摄像头");
        saving = true;
        try {
          await send("cameras/select", {
            id: data.camera,
            mode: data.mode,
            stream: listing.stream,
          });
          toast(
            state()?.status === "off"
              ? "已保存，镜头保持关闭"
              : "已切换摄像头设置",
          );
        } finally {
          saving = false;
        }
      },
    );
    const list = document.querySelector("#camera-list"),
      form = list.closest("form"),
      modal = form.closest("dialog"),
      refresh = form.querySelector("#camera-refresh"),
      status = form.querySelector("#camera-count"),
      notes = form.querySelector("#camera-notes"),
      hint = form.querySelector("#camera-hint"),
      submit = form.querySelector("[type=submit]"),
      mode = form.elements.mode;
    submit.disabled = true;

    function describe() {
      if (!listing) return;
      const id = list.querySelector("input:checked")?.value;
      const current = listing.selected;
      const camera = listing.cameras.find((c) => c.id === id);
      const valid = !!camera?.modes.length && !!mode.value;
      const change = id !== current?.id || mode.value !== current?.mode;
      submit.disabled = !valid || !change;
      submit.textContent = listing.running ? "确认切换" : "保存";
      const demo = state().demo ? "演示使用同一张样图。" : "";
      const notice = state().settings.loop
        ? "切换会另起一段录像"
        : "切换对所有观看者生效";
      hint.textContent =
        demo +
        (listing.running
          ? notice + (state().remaining != null ? "，定时不变。" : "。")
          : "保存后镜头仍然关闭。");
    }
    function showModes(keep) {
      if (!listing) return;
      const key = list.querySelector("input:checked")?.value;
      const camera = listing.cameras.find((c) => c.id === key);
      const modes = camera?.modes || [];
      const previous =
        keep || (listing.selected?.id === key && listing.selected.mode);
      mode.parentElement.hidden = mode.disabled = !modes.length;
      mode.innerHTML = modes.length
        ? options(
            {
              auto: "自动 · " + modeLabel(modes[0]),
              ...Object.fromEntries(modes.map((m) => [m.id, modeLabel(m)])),
            },
            previous || "auto",
          )
        : "";
      describe();
    }
    function display(data) {
      const selected = data.selected;
      const usable = data.cameras.filter((c) => c.modes.length);
      const draft = list.querySelector("input:checked")?.value;
      const chosen =
        draft || selected?.id || (usable.length === 1 ? usable[0].id : "");
      const priorMode = draft && mode.value;
      listing = data;
      status.textContent = data.cameras.length
        ? `${usable.length} 个可用摄像头`
        : "未发现摄像头";
      const messages = [...data.notes];
      if (data.cameras.length && !usable.length)
        messages.push(
          "请使用支持 MJPEG 或 YUYV 等原始格式的摄像头，分辨率不超过 1920 × 1080。",
        );
      if (selected && !data.cameras.some((c) => c.id === selected.id))
        messages.unshift(
          `${selected.name} 未连接。请接回原接口或选择其他摄像头。`,
        );
      notes.hidden = !messages.length;
      notes.innerHTML = messages.map((m) => `<p>${esc(m)}</p>`).join("");
      list.hidden = !data.cameras.length;
      list.innerHTML = data.cameras
        .map((c) => {
          const driver = [c.driver ? "驱动 " + c.driver : "未知驱动", c.version]
            .filter(Boolean)
            .join(" ");
          const tag = !c.modes.length
            ? "格式不支持"
            : c.id === selected?.id
              ? data.running
                ? "当前"
                : "已保存"
              : "";
          return `<label class="camera-row">
            <input type="radio" name="camera" value="${esc(c.id)}" ${!c.modes.length ? "disabled" : chosen === c.id ? "checked" : ""} required>
            <span>${esc(c.name)}<small>${esc(driver)} · ${esc(c.node)}</small></span>
            ${tag ? `<small>${tag}</small>` : ""}
          </label>`;
        })
        .join("");
      showModes(priorMode);
    }
    async function scan(force = false) {
      if (loading || !list.isConnected || !modal.open) return;
      clearTimeout(timer);
      loading = refresh.disabled = true;
      const error = form.querySelector(".err");
      if (force) error.textContent = "";
      try {
        if (!saving && !document.hidden) {
          const data = await api(force ? "cameras?refresh=1" : "cameras");
          if (!list.isConnected || !modal.open || saving) return;
          if (force || JSON.stringify(data) !== JSON.stringify(listing)) {
            // A background update must never turn an off-line preference save
            // into a live switch in a different session.
            if (!force && listing && listing.stream !== data.stream) {
              submit.disabled = true;
              error.textContent = "镜头状态已变化，请重新检测";
              return;
            }
            display(data);
          }
        }
      } catch (e) {
        error.textContent = e.message;
        status.textContent = "检测失败";
        submit.disabled = true;
        listing = null;
      } finally {
        refresh.disabled = loading = false;
        if (list.isConnected && modal.open) timer = setTimeout(scan, 4000);
      }
    }
    list.onchange = () => showModes();
    mode.onchange = describe;
    refresh.onclick = () => scan(true);
    modal.addEventListener("close", () => clearTimeout(timer), { once: true });
    scan();
  };
}
