// Non-destructive interface checks against a fresh, isolated --demo instance.
// Run before ui.cjs on that port. All fixtures and images are synthetic.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
async function verify() {
  const browser = process.env.WS
    ? await chromium.connectOverCDP(process.env.WS)
    : await chromium.launch();
  const context = browser.contexts()[0] || (await browser.newContext());
  const page = await context.newPage();
  const base = "http://127.0.0.1:" + (process.env.PORT || "18992");
  page.setDefaultTimeout(6500);
  const errors = [];
  const press = (key) => page.keyboard.press(key);
  const click = (query) => page.locator(query).first().click();
  const tab = async (id) => {
    await click('nav [href="#' + id + '"]');
    await page.waitForSelector("#" + id + ":visible");
  };
  const width = (w) => page.setViewportSize({ width: w, height: 852 });
  const mode = (name) => page.waitForSelector('html[data-mode="' + name + '"]');
  const drag = async (x, y, dx, dy) => {
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + dx, y + dy, { steps: 10 });
    await page.mouse.up();
  };
  const bounds = (s) => page.locator(s).first().boundingBox();
  const noOverflow = async () => {
    const bad = await page.evaluate(() =>
      [
        document.body,
        ...document.querySelectorAll(
          "main>section:not([hidden]),.dashboard,.transport,aside,.heading,.toolbar,dialog[open]",
        ),
      ]
        .filter(
          (e) =>
            e.clientWidth &&
            (e.scrollWidth > e.clientWidth + 1 ||
              e.getBoundingClientRect().right > innerWidth + 1),
        )
        .map((e) => e.id || e.className || e.tagName),
    );
    assert.deepEqual(bad, []);
  };
  try {
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url().startsWith("http") && !r.url().startsWith(base + "/"))
        errors.push("unexpected network host");
      if (r.method() !== "GET") errors.push("unexpected write");
    });
    page.on("response", (r) => {
      if (r.status() >= 400)
        errors.push(r.status() + " " + new URL(r.url()).pathname);
    });
    await width(1440);
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.goto(base + "/");
    await page.waitForSelector("#sample:visible");
    assert.equal(await page.textContent("#sample"), "演示");
    await page.evaluate(() => {
      localStorage.removeItem("seeu:rail");
      localStorage.removeItem("seeu:appearance");
    });
    await page.reload();
    await page.waitForSelector(".target");
    await page.evaluate(() => document.fonts.ready);
    assert.equal(
      await page.evaluate(() => document.fonts.check("13px Inter")),
      true,
    );
    assert.equal((await bounds("#side")).width, 244);
    await mode("light");
    await page.emulateMedia({ colorScheme: "dark" });
    await mode("dark");
    await click('.prefs [data-look="light"]');
    await mode("light");
    await press("Control+b");
    assert.equal((await bounds("#side")).width, 46);
    await page.reload();
    await page.waitForSelector(".target");
    await mode("light");
    assert.equal((await bounds("#side")).width, 46);
    await press("Control+b");
    await press("Control+k");
    await page.waitForSelector("#commands[open]");
    await press("ArrowDown");
    assert.equal(
      await page.innerText("[role=option][aria-selected=true]"),
      "足迹",
    );
    await press("Escape");
    await page.waitForSelector("#commands", { state: "hidden" });
    await click(".finder");
    await page.fill("#command-search", "隐私");
    await press("Enter");
    await page.waitForSelector("#modal[open]");
    assert.equal(await page.innerText("#dialogTitle"), "每日隐私时段");
    await press("Escape");
    await press("Control+k");
    await page.fill("#command-search", "年糕");
    await press("Enter");
    await page.waitForSelector("#results .event");
    assert.equal(await page.inputValue("#search"), "年糕");
    assert.ok(!(await page.innerText("#results")).includes("访客"));
    await click("[data-act=favorites]");
    await page.waitForSelector(
      "#filters [data-filter=star][aria-pressed=true]",
    );
    await page.waitForSelector("#results .fav");
    await click("#hour");
    await click("[data-act=chooseHour]");
    await page.waitForSelector("#hours .active");
    await click("#hour");
    await page.waitForSelector("#hours .active", { state: "detached" });
    await tab("live");
    await page.focus("[data-act=boxes]");
    await press("ArrowRight");
    assert.equal(
      await page.evaluate(() => document.activeElement.dataset.act),
      "zones",
    );
    await page.waitForSelector(".tooltip");
    assert.equal(await page.innerText(".tooltip"), "关注区域");
    await press("Escape");
    await page.waitForSelector(".tooltip", { state: "detached" });
    for (const w of [
      320, 375, 393, 414, 660, 739, 740, 768, 820, 1024, 1099, 1100, 1440,
    ]) {
      await width(w);
      for (const name of ["device", "history", "live"]) {
        await tab(name);
        await noOverflow();
        assert.equal(await page.locator("nav a[aria-current]").count(), 1);
        if (w <= 739) {
          assert.equal((await bounds("nav")).height, 56);
          assert.equal(await page.locator("nav .solid:visible").count(), 1);
          assert.equal(await page.locator("nav .outline:visible").count(), 2);
        }
      }
      if (w <= 739) assert.ok((await bounds("[data-act=boxes]")).width >= 44);
      else if (w <= 1099) assert.ok(await page.isVisible(".brandline .brand"));
    }
    await width(393);
    await page.emulateMedia({ reducedMotion: "no-preference" });
    // Exercise the lost-capture event that bubbles when a finger starts on a link.
    await page.evaluate(() => {
      const anchor = document.querySelector("nav a");
      anchor.addEventListener(
        "pointerdown",
        (e) => anchor.setPointerCapture(e.pointerId),
        { once: true },
      );
    });
    const nav = await bounds("nav");
    await drag(nav.x + nav.width / 6, nav.y + 28, (nav.width * 2) / 3, 0);
    await page.waitForSelector("#device:visible");
    await click('.local-look [data-look="dark"]');
    await mode("dark");
    await page.evaluate(() => window.scrollTo(0, 280));
    await tab("live");
    await tab("device");
    assert.ok(
      (await page.evaluate(() => scrollY)) >= 260,
      "Keep scroll position per tab",
    );
    await tab("live");
    await click(".target");
    await page.waitForSelector(".sheet-head");
    const title = await bounds(".sheet-head");
    await drag(title.x + 40, title.y + 16, 0, 120);
    await page.waitForSelector("#modal", { state: "hidden" });
    await click(".transport [data-act=zones]");
    await click('[data-index="0"]');
    await page.waitForSelector("#draw");
    for (const w of [320, 360, 393, 428, 740]) {
      await width(w);
      await noOverflow();
      const sheet = await bounds("#modal");
      assert.ok(sheet.x >= 7 && sheet.x + sheet.width <= w - 7);
    }
    await press("Escape");
    await width(375);
    await tab("history");
    await click("[data-act=clear]");
    await page.waitForSelector("#modal.confirm");
    await press("Escape");
    assert.deepEqual(errors, []);
    console.log(
      "PASS offline assets, colour preference, keyboard, search, hour, tabs, sheets and 13 widths",
    );
  } finally {
    await page.close();
    await browser.close();
  }
}
verify().catch((e) => {
  console.error(e);
  process.exit(1);
});
