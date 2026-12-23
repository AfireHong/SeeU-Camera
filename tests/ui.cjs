// Run against a fresh local --demo server only. No production data or sensor access.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
async function verify() {
  const browser = process.env.WS
    ? await chromium.connectOverCDP(process.env.WS)
    : await chromium.launch();
  const context = browser.contexts()[0] || (await browser.newContext());
  const page = await context.newPage();
  page.setDefaultTimeout(5500);
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const click = (s) => page.locator(s).first().click();
  const act = (name) => click('[data-act="' + name + '"]:visible');
  const ok = async () => {
    await click("dialog [type=submit]");
    await page.waitForSelector("#modal", { state: "hidden" });
  };
  try {
    await page.addInitScript(() => {
      window.downloads = [];
      const create = URL.createObjectURL.bind(URL);
      URL.createObjectURL = (b) => {
        window.downloads.push(b);
        return create(b);
      };
      HTMLAnchorElement.prototype.click = function () {
        if (!this.download) throw Error("unexpected navigation");
      };
    });
    await page.goto("http://127.0.0.1:" + (process.env.PORT || "18992") + "/");
    await page.waitForSelector("#sample:visible");
    assert.equal(await page.locator("#sample").innerText(), "演示");
    await page.waitForFunction(
      () => document.querySelector("#feed").naturalWidth > 0,
    );
    for (const width of [320, 375, 393, 660, 768, 820, 1024, 1440]) {
      await page.setViewportSize({ width, height: 852 });
      const oversized = await page.evaluate(() =>
        ["body", ".transport", "#viewer", ".dashboard", "aside"].filter((s) => {
          const el = document.querySelector(s);
          return el.scrollWidth > el.clientWidth + 1;
        }),
      );
      assert.deepEqual(oversized, [], String(width));
    }
    await act("boxes");
    assert.equal(await page.locator("#overlay").isVisible(), false);
    await act("boxes");
    await act("zoom");
    await page.waitForSelector(".zoomed");
    await act("zoom");
    await act("snap");
    await page.waitForFunction(() =>
      window.downloads.some((b) => b.type === "image/jpeg" && b.size > 1000),
    );
    if (await page.locator("[data-act=record]").isVisible()) {
      await act("record");
      await ok();
      await page.waitForFunction(() =>
        document.querySelector("#recording").textContent.includes("0:01"),
      );
      await act("record");
      await page.waitForFunction(() =>
        window.downloads.some(
          (b) => b.type.startsWith("video/") && b.size > 1000,
        ),
      );
    }
    await act("rename");
    await page.fill("dialog input[name=name]", "云朵");
    await ok();
    await page.reload();
    await page.waitForSelector('#tracks :text("云朵")');
    assert.ok((await page.locator("#recent").innerText()).includes("云朵"));
    assert.ok(!(await page.locator("#recent").innerText()).includes("年糕"));
    await act("zones");
    await click('[data-index="-1"]');
    const box = await page.locator("#draw").boundingBox();
    await page.mouse.move(box.x + box.width * 0.42, box.y + box.height * 0.31);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.92, box.y + box.height * 0.94, {
      steps: 5,
    });
    await page.mouse.up();
    await page.fill("dialog input[name=name]", "地毯");
    await page.fill("dialog input[name=dwell]", "5");
    await ok();
    await page.waitForSelector('#recent :text("进入「地毯」")', {
      timeout: 7000,
    });
    await act("history");
    await page.waitForSelector("#results button");
    await click("[data-filter=zone]");
    await page.fill("#search", "地毯");
    await page.waitForFunction(
      () => document.querySelectorAll("#results button").length === 1,
    );
    await click("#results button");
    await act("star");
    await page.waitForSelector("#modal", { state: "hidden" });
    await click("[data-filter=star]");
    await page.waitForSelector("#results .fav");
    await act("export");
    await page.waitForFunction(() =>
      window.downloads.some((b) => b.type.startsWith("text/csv")),
    );
    await click('nav a[href="#device"]');
    await act("detection");
    await page.check("[value=dog]");
    await ok();
    await act("storage");
    await page.selectOption("select[name=days]", "3");
    await ok();
    await act("quiet");
    await act("close");
    await page.setViewportSize({ width: 375, height: 812 });
    await click('nav a[href="#live"]');
    await act("power");
    await page.waitForSelector("#veil");
    await act("power");
    await ok();
    await page.waitForSelector("#feed[src]");
    await click('nav a[href="#history"]');
    await act("clear");
    await ok();
    assert.equal(
      await page.evaluate(
        async () =>
          (await (await fetch("/api/seeu/events")).json()).items.length,
      ),
      0,
    );
    assert.deepEqual(errors, []);
    console.log(
      "PASS widths, zoom, downloads, labels, zone, filters, star, settings, power, erase",
      await page.evaluate(() => window.downloads.map((b) => [b.type, b.size])),
    );
  } catch (e) {
    console.error(
      errors,
      await page.evaluate(() => document.body.innerText.slice(-600)),
    );
    throw e;
  } finally {
    await page.close();
    await browser.close();
  }
}
verify().catch((e) => {
  console.error(e);
  process.exit(1);
});
