// Run with a fresh --demo server. All requests stay on its loopback origin.
const { chromium, webkit } = require("playwright");
const assert = require("node:assert/strict");
async function verify(engine) {
  const b =
    engine === "webkit"
      ? await webkit.launch()
      : await chromium.launch({ channel: process.env.CHROME_CHANNEL });
  const context = await b.newContext({
    hasTouch: true,
    isMobile: true,
    locale: "zh-CN",
    viewport: { width: 393, height: 852 },
    deviceScaleFactor: 2,
    colorScheme: "light",
  });
  const p = await context.newPage();
  p.setDefaultTimeout(7500);
  const url = "http://127.0.0.1:" + (process.env.PORT || "18992");
  await context.route("**/*", (r) =>
    new URL(r.request().url()).origin === url ? r.continue() : r.abort(),
  );
  const tap = (s) => p.locator(s).first().tap();
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  try {
    await p.goto(url);
    await p.waitForSelector(".target");
    await p.waitForFunction(() => document.querySelector("#feed").naturalWidth);
    assert.equal(await p.innerText("#sample"), "演示");
    await p.evaluate(() => document.fonts.ready);
    if (engine === "chrome") {
      const c = await context.newCDPSession(p);
      async function swipe(x, y, dx, dy) {
        const send = (type, n) =>
          c.send("Input.dispatchTouchEvent", {
            type,
            touchPoints:
              type === "touchEnd"
                ? []
                : [
                    {
                      x: x + (n * dx) / 16,
                      y: y + (n * dy) / 16,
                      radiusX: 4,
                      radiusY: 4,
                      force: 0.8,
                      id: 1,
                    },
                  ],
          });
        await send("touchStart", 0);
        for (let i = 1; i <= 16; i++) await send("touchMove", i);
        await send("touchEnd", 16);
      }
      const zoom = await p.locator(".transport [data-act=zoom]").boundingBox();
      await c.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: zoom.x + 16, y: zoom.y + 14, id: 1 }],
      });
      await p.waitForSelector('#modal [data-tool="zoom"]');
      await c.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [],
      });
      assert.equal(await p.locator("#pic.zoomed").count(), 0);
      await tap('#modal [data-tool="zoom"]');
      await p.waitForSelector("#pic.zoomed");
      await tap(".transport [data-act=zoom]");
      await p.waitForSelector("#pic.zoomed", { state: "detached" });
      const nav = await p.locator("nav").boundingBox();
      await swipe(nav.x + nav.width / 6, nav.y + 27, (nav.width * 2) / 3, 0);
      await p.waitForSelector("#device");
      await tap('nav a[href="#live"]');
      await tap(".target");
      await p.waitForSelector("#modal[open]");
      await p.waitForTimeout(360);
      const sh = await p.locator(".sheet-head").boundingBox();
      await swipe(sh.x + sh.width / 2, sh.y + 6, 0, 148);
      await p.waitForSelector("#modal", { state: "hidden" });
      console.log(
        "PASS touch long press, horizontal tab drag and vertical sheet pull",
      );
    }
    await tap('nav a[href="#history"]');
    await p.waitForSelector("#results .event");
    await tap("#hour");
    await p.waitForSelector("#modal[open]");
    await tap("[data-act=chooseHour]");
    await p.waitForSelector("#hours .active");
    await tap("#hour");
    await p.waitForSelector("#hours .active", { state: "detached" });
    await tap('nav a[href="#device"]');
    await tap("[data-act=detection]");
    await p.waitForSelector("#modal[open]");
    await p.waitForTimeout(320);
    await tap("#modal [data-act=close]");
    await tap('.local-look [data-look="dark"]');
    await p.waitForSelector("html[data-mode=dark]");
    await tap('nav a[href="#live"]');
    await tap(".transport [data-act=zones]");
    await tap('[data-index="0"]');
    await p.waitForSelector("#draw");
    await p.waitForTimeout(350);
    await tap("#modal [data-act=close]");
    for (const [width, height] of [
      [740, 375],
      [768, 1024],
      [820, 1180],
      [852, 393],
      [1024, 768],
    ]) {
      await p.setViewportSize({ width, height });
      await p.waitForSelector("#feed");
      const hit = await p.locator(".transport [data-act=boxes]").boundingBox();
      assert.ok(hit.width >= 44 && hit.height >= 44);
      const bad = await p.evaluate(() =>
        ["body", "aside", ".transport", ".dashboard"].filter((q) => {
          const e = document.querySelector(q);
          return e.scrollWidth > e.clientWidth + 1;
        }),
      );
      assert.deepEqual(bad, [], String(width));
    }
    await p.setViewportSize({ width: 393, height: 852 });
    await tap("#power");
    await p.waitForSelector("#veil");
    await tap("#power");
    await p.waitForSelector("#modal[open]");
    await tap("#modal [type=submit]");
    await p.waitForSelector("#feed[src]");
    console.log(
      "PASS",
      engine,
      "phone taps, journal, hour selection, settings, dark mode, zone and demo off/on",
    );
    assert.deepEqual(errors, []);
  } finally {
    await b.close();
  }
}
verify("chrome")
  .then(() => verify("webkit"))
  .catch((e) => {
    console.error(e);
    process.exit(1);
  });
