// Browser-only tools. Live preview and recording share one MJPEG connection.
export function player(feed, save, notify) {
  const pic = document.querySelector("#pic"),
    annotation = document.querySelector("#overlay");
  const button = document.querySelector("[data-act=record]"),
    zoomButton = document.querySelector("[data-act=zoom]");
  const badge = document.querySelector("#recording");
  let recorder,
    zoom = 1,
    dx = 0,
    dy = 0,
    drag;
  const canRecord =
    !!window.MediaRecorder && !!HTMLCanvasElement.prototype.captureStream;
  button.hidden = !canRecord;
  function changeZoom(value) {
    zoom = value;
    if (value === 1) {
      dx = dy = 0;
      drag = null;
    }
    const bounds = pic.getBoundingClientRect();
    const clamp = (v) => Math.min((zoom - 1) / 2, Math.max(-(zoom - 1) / 2, v));
    dx = clamp(dx);
    dy = clamp(dy);
    for (const el of [feed, annotation])
      el.style.transform = `translate(${dx * bounds.width}px,${dy * bounds.height}px) scale(${zoom})`;
    pic.classList.toggle("zoomed", zoom > 1);
    zoomButton.setAttribute("aria-pressed", zoom > 1);
    zoomButton.setAttribute("aria-label", zoom === 1 ? "放大画面" : "还原画面");
  }
  pic.onpointerdown = (e) => {
    if (zoom === 1) return;
    pic.setPointerCapture(e.pointerId);
    drag = [e.clientX, e.clientY, dx, dy];
  };
  pic.onpointermove = (e) => {
    if (!drag) return;
    const [x, y, a, b] = drag;
    dx = a + (e.clientX - x) / pic.clientWidth;
    dy = b + (e.clientY - y) / pic.clientHeight;
    changeZoom(zoom);
  };
  pic.onlostpointercapture = () => (drag = null);
  feed.ondragstart = () => false;
  new ResizeObserver(() => {
    if (zoom > 1) changeZoom(zoom);
  }).observe(pic);
  function stop() {
    if (recorder?.state === "recording") recorder.stop();
  }
  function record() {
    if (recorder) return stop();
    if (!canRecord || !feed.naturalWidth) throw Error("当前画面无法录制");
    const canvas = document.createElement("canvas");
    const ratio = feed.naturalWidth / feed.naturalHeight;
    canvas.width = 2 * Math.round(Math.min(1280, 720 * ratio) / 2);
    canvas.height = 2 * Math.round(Math.min(720, 1280 / ratio) / 2);
    const ctx = canvas.getContext("2d"),
      stream = canvas.captureStream(15);
    const chunks = [];
    const start = performance.now();
    try {
      recorder = new MediaRecorder(stream, { videoBitsPerSecond: 2500000 });
    } catch (e) {
      stream.getTracks().forEach((t) => t.stop());
      throw e;
    }
    const draw = () => {
      if (
        !feed.hasAttribute("src") ||
        !feed.naturalWidth ||
        document.hidden ||
        performance.now() - start >= 120000
      )
        return stop();
      ctx.drawImage(feed, 0, 0, canvas.width, canvas.height);
      if (!annotation.hidden && annotation.width)
        ctx.drawImage(annotation, 0, 0, canvas.width, canvas.height);
      const sec = Math.floor((performance.now() - start) / 1000);
      badge.textContent =
        "录制 " +
        Math.floor(sec / 60) +
        ":" +
        String(sec % 60).padStart(2, "0");
    };
    const interval = setInterval(draw, 1000 / 15);
    recorder.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data);
    };
    recorder.onstop = () => {
      clearInterval(interval);
      stream.getTracks().forEach((t) => t.stop());
      const mime = recorder.mimeType || chunks[0]?.type || "video/webm";
      recorder = null;
      badge.hidden = true;
      button.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-label", "录制到本机");
      if (chunks.length)
        save(
          new Blob(chunks, { type: mime }),
          "SeeU-" + Date.now() + (mime.includes("mp4") ? ".mp4" : ".webm"),
        );
      else notify("片段过短，未生成视频");
    };
    try {
      recorder.start(1000);
    } catch (error) {
      recorder.onstop();
      throw error;
    }
    button.setAttribute("aria-label", "停止并保存");
    button.setAttribute("aria-pressed", "true");
    badge.hidden = false;
    draw();
  }
  return {
    record,
    zoom: () => changeZoom(zoom === 1 ? 2 : 1),
    reset: () => {
      stop();
      changeZoom(1);
    },
    active: () => !!recorder,
  };
}
