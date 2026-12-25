// Run against a fresh --demo server on this computer. Never use real device credentials.
const { chromium, webkit } = require("playwright");
const assert = require("node:assert/strict");
const base = "http://127.0.0.1:" + (process.env.PORT || "18992");

async function verify(engine) {
  const phone = engine === "webkit";
  const browser = phone
    ? await webkit.launch()
    : await chromium.launch({ channel: process.env.CHROME_CHANNEL });
  const context = await browser.newContext({
    hasTouch: phone,
    isMobile: phone,
    locale: "zh-CN",
    viewport: { width: phone ? 393 : 1280, height: 852 },
    colorScheme: phone ? "dark" : "light",
  });
  const api = (path) => base + "/api/seeu/" + path;
  const request = context.request;
  const state = async () => (await request.get(api("state"))).json();
  const errors = [];
  let page;
  const open = async (hash) => {
    page = await context.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(14000);
    await page.goto(base + "/#" + hash);
    await page.waitForSelector("#sample:visible");
  };
  const click = (s) => page.locator(s).first().click();
  const ok = async () => {
    await click("#modal [type=submit]");
    await page.waitForSelector("#modal", { state: "hidden" });
  };
  const settings = async (changes) => {
    const response = await request.post(api("settings"), {
      data: changes,
      headers: { "X-SeeU": "1" },
    });
    assert.equal(response.status(), 200);
  };
  try {
    const initial = await state();
    assert.equal(initial.demo, true);
    assert.equal(initial.settings.loop, false);
    assert.equal(initial.recording.count, 0);
    await open("device");
    await click("#privacy [data-act=loop]");
    await page.check("[name=loop]");
    await page.selectOption("[name=loopGiB]", "2");
    await page.selectOption("[name=loopMinutes]", "3");
    await ok();
    await page.waitForFunction(() =>
      document
        .querySelector("#privacy [data-act=loop]")
        .textContent.includes("录像中"),
    );
    const recording = await state();
    assert.equal(recording.settings.loopGiB, 2);
    assert.equal(recording.settings.loopMinutes, 3);
    assert.equal(recording.recording.current.engine, "demo");
    const zone = phone ? "触屏回放" : "桌面回放";
    await settings({
      zones: [
        { kind: "cat", name: zone, dwell: 5, rect: [0.1, 0.1, 0.9, 0.95] },
      ],
    });
    await page.close();
    // Poll the in-memory archive without a tab, live stream or camera.
    const end = Date.now() + 14000;
    while (!(await state()).recording.count) {
      assert.ok(Date.now() < end, "no closed sample after leaving");
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    await open("history");
    await click("#history [data-act=recordings]");
    await page.waitForSelector("#clip-video:visible");
    const video = page.locator("#clip-video");
    const playable = await video.evaluate((v) =>
      v.canPlayType('video/mp4; codecs="avc1.4D401F"'),
    );
    if (playable) {
      await page.waitForFunction(
        () => document.querySelector("video").readyState >= 1,
      );
      assert.equal(await video.evaluate((v) => v.duration), 8);
      await video.evaluate((v) => {
        v.currentTime = 3;
      });
      await page.waitForFunction(
        () => Math.abs(document.querySelector("video").currentTime - 3) < 0.2,
      );
      await video.evaluate(async (v) => {
        v.muted = true;
        await v.play();
      });
      await page.waitForFunction(
        () => document.querySelector("video").currentTime > 3.1,
      );
      await video.evaluate((v) => v.pause());
    }
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      click("#clip-download"),
    ]);
    assert.match(download.suggestedFilename(), /^SeeU-.*\.mp4$/);
    assert.equal(await download.failure(), null);
    await download.delete();
    for (const width of [320, 375, 393, 414, 739, 768, 920, 1160, 1440]) {
      await page.setViewportSize({ width, height: 852 });
      const bad = await page.evaluate(() =>
        [
          document.body,
          ...document.querySelectorAll(
            "#recordings, #recordings .heading, .clip-grid, .clip-filters, #clip-details, #clip-list",
          ),
        ]
          .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
          .map((e) => e.id || e.className),
      );
      assert.deepEqual(bad, [], String(width));
    }
    await page.setViewportSize({ width: phone ? 393 : 1280, height: 852 });
    await click("[data-act=backToHistory]");
    await page.waitForSelector("#history:visible");
    assert.equal(await video.getAttribute("src"), null);
    await page
      .locator("#results [data-act=event]")
      .filter({ hasText: zone })
      .last()
      .click();
    await click("#modal [data-act=clipAt]");
    await page.waitForSelector("#clip-video:visible");
    assert.ok(await page.inputValue("#clip-day"));
    assert.ok(await page.inputValue("#clip-hour"));
    await page.fill("#clip-day", "2000-01-01");
    await page.waitForSelector("#clip-list .empty");
    await click("[data-act=allClips]");
    await page.waitForSelector("#clip-list .item");
    await click('nav a[href="#live"]');
    await click("#power");
    await page.waitForSelector("#live.shut");
    const off = await state();
    assert.equal(off.recording.current, null);
    assert.ok(off.recording.count >= 1);
    await click('nav a[href="#history"]');
    await click("#history [data-act=recordings]");
    await click("[data-act=deleteClip]");
    await click("#modal .foot [data-act=close]");
    assert.equal((await state()).recording.count, off.recording.count);
    await click("[data-act=deleteClip]");
    await ok();
    assert.equal((await state()).recording.count, off.recording.count - 1);
    if (off.recording.count > 1) {
      await click("[data-act=clearClips]");
      await ok();
    }
    await page.waitForSelector("#clip-details", { state: "hidden" });
    assert.equal((await state()).recording.count, 0);
    await click("#recordings .heading [data-act=loop]");
    await page.uncheck("[name=loop]");
    await ok();
    assert.equal((await state()).settings.loop, false);
    await settings({
      zones: initial.settings.zones,
      loopMinutes: initial.settings.loopMinutes,
      loopGiB: initial.settings.loopGiB,
    });
    await click('nav a[href="#live"]');
    await click("#power");
    await ok();
    assert.deepEqual(errors, []);
    console.log(
      "PASS",
      engine,
      "record after tab close, event link, date, MP4",
      playable ? "seek and play" : "download only",
      "widths, stop and delete",
    );
  } finally {
    await browser.close();
  }
}
verify("chrome")
  .then(() => verify("webkit"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
