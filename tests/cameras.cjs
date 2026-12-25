// Against a loopback --demo only. No camera permissions or external requests.
const { chromium, webkit } = require("playwright");
const assert = require("node:assert/strict");
const base = "http://127.0.0.1:" + (process.env.PORT || "18992");
const root = base + "/api/seeu/";
const folder = process.env.SHOTS;
async function verify(phone) {
  const browser = phone
    ? await webkit.launch()
    : await chromium.launch({ channel: process.env.CHROME_CHANNEL });
  const context = await browser.newContext({
    isMobile: phone,
    hasTouch: phone,
    locale: "zh-CN",
    deviceScaleFactor: 2,
    viewport: phone
      ? { width: 393, height: 852 }
      : { width: 1366, height: 900 },
    colorScheme: phone ? "dark" : "light",
    reducedMotion: "reduce",
  });
  const p = await context.newPage();
  p.setDefaultTimeout(6000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(String(e)));
  let offline = false;
  await context.route("**/*", async (r) => {
    const url = new URL(r.request().url());
    if (url.origin !== base) return r.abort();
    if (offline && url.pathname === "/api/seeu/cameras") {
      const obj = await (await r.fetch()).json();
      obj.cameras = obj.cameras.filter((c) => c.id !== obj.selected.id);
      obj.cameras.push({
        id: "other",
        name: "External <em>Input</em>",
        node: "/dev/video5",
        driver: "capture",
        version: "",
        modes: [],
      });
      return r.fulfill({ json: obj });
    }
    return r.continue();
  });
  const call = async (path, data) => {
    const response = data
      ? await context.request.post(root + path, {
          data,
          headers: { "X-SeeU": "1" },
        })
      : await context.request.get(root + path);
    assert.equal(response.status(), 200, path);
    return response.json();
  };
  const pick = "#settings [data-act=cameras]";
  const submit = "#modal [type=submit]";
  const click = (s) => (phone ? p.tap(s) : p.click(s));
  const close = async () => {
    await click("#modal .sheet-head button");
    await p.waitForSelector("#modal", { state: "hidden" });
  };
  const shot = async (kind) => {
    await p.evaluate(() => document.fonts.ready);
    if (folder)
      await p.screenshot({
        path: folder + "/" + kind + (phone ? "-phone" : "-desktop") + ".png",
      });
    assert.ok(
      await p.evaluate(() => {
        const el = document.querySelector("#modal");
        return (
          el.clientWidth + 1 >= el.scrollWidth &&
          document.documentElement.scrollWidth <= innerWidth
        );
      }),
    );
  };
  try {
    const initial = await call("state");
    assert.equal(initial.demo, true);
    assert.equal(initial.status, "online");
    assert.equal(initial.camera.id, "demo-front");
    await p.goto(base + "/#device");
    await click(pick);
    await p.waitForSelector("#camera-list input:checked");
    assert.equal(await p.locator(".camera-row").count(), 2);
    assert.match(await p.innerText("#camera-list"), /uvcvideo/);
    assert.ok(await p.isDisabled(submit));
    await click(".camera-row:nth-child(2)");
    assert.match(await p.innerText("select[name=mode]"), /YUYV/);
    await shot("cameras");
    await p.selectOption("select[name=mode]", { index: 2 });
    await click(submit);
    await p.waitForSelector("#modal", { state: "hidden" });
    const live = await call("state");
    assert.equal(live.status, "online");
    assert.equal(live.camera.id, "demo-back");
    assert.equal(live.mode.width, 640);
    assert.ok(live.stream > initial.stream);
    await p.reload();
    await p.waitForSelector(pick);
    assert.match(await p.innerText(pick), /书房/);
    await click(pick);
    await p.waitForSelector(".camera-row");
    assert.match(await p.inputValue("select[name=mode]"), /640x360/);
    await click(".camera-row:first-child");
    // Another viewer shuts the camera while this picker is open.
    await call("power", { on: false });
    await click(submit);
    await p.waitForSelector("#modal .err:not(:empty)");
    assert.equal((await call("state")).status, "off");
    await close();
    await click("nav [href='#live']");
    await click("#shortcuts [data-act=cameras]");
    await p.waitForSelector(".camera-row");
    offline = true;
    await click("#camera-refresh");
    await p.waitForSelector("#camera-notes:visible");
    assert.match(await p.innerText("#camera-notes"), /未连接/);
    assert.equal(await p.locator("#camera-list em").count(), 0);
    assert.ok(await p.isDisabled(".camera-row:nth-child(2) input"));
    assert.equal(await p.locator("#camera-list :checked").count(), 0);
    assert.ok(await p.isDisabled(submit));
    if (phone) await p.setViewportSize({ width: 320, height: 704 });
    await shot("disconnected");
    offline = false;
    await click("#camera-refresh");
    await p.waitForSelector("#camera-list :checked");
    await click(".camera-row:first-child");
    await click(submit);
    await p.waitForSelector("#modal", { state: "hidden" });
    const off = await call("state");
    assert.equal(off.camera.id, "demo-front");
    assert.equal(off.status, "off");
    await click("#power");
    await p.waitForSelector("#modal [data-act=cameras]");
    await click(submit);
    await p.waitForSelector("#feed[src]");
    const state = await call("state");
    assert.equal(state.status, "online");
    assert.ok(state.remaining > 3500);
    if (!phone) {
      await p.keyboard.press("Control+k");
      await p.fill("#command-search", "摄像头");
      await p.keyboard.press("Enter");
      await p.waitForSelector(".camera-row");
      await close();
    }
    assert.deepEqual(errors, []);
    console.log(
      "PASS",
      phone ? "WebKit phone" : "Chrome desktop",
      "picker, mode, live switch, reload, stale close, unplug, save while off, power",
    );
  } finally {
    await browser.close();
  }
}
verify(false)
  .then(() => verify(true))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
