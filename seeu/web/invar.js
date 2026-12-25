// DOM counterparts of Invar's sidebar, command palette, tab bar and sheet.
// The application owns routes, data and permissions. These controls only dispatch intent.
import { icon } from "./icons.js";

const $ = (query) => document.querySelector(query);
const phone = matchMedia("(max-width: 739px)");
const compact = matchMedia("(max-width: 1099px)");
const dock = $("nav");
const tabs = [...dock.querySelectorAll("a")];
const sidebar = $("[data-collapse]");
const palette = $("#commands");
const field = $("#command-search");
const list = $("#command-list");
const sheet = $("#modal");
const cmd = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl ";
const key = "seeu:rail";
let collapsed = false;
try {
  collapsed = localStorage.getItem(key) === "true";
} catch {}

function updateRail() {
  const rail = collapsed || compact.matches;
  document.documentElement.classList.toggle("rail", rail);
  sidebar.setAttribute("aria-expanded", !rail);
  sidebar.setAttribute("aria-label", rail ? "展开侧栏" : "收起侧栏");
  sidebar.dataset.tip = sidebar.getAttribute("aria-label") + " · " + cmd + "B";
}
function toggleRail() {
  if (compact.matches) return;
  collapsed = !collapsed;
  updateRail();
  try {
    localStorage.setItem(key, String(collapsed));
  } catch {}
}
export function markTab(id) {
  const pos = tabs.findIndex((tab) => tab.hash === "#" + id);
  tabs.forEach((tab, i) => {
    if (i === pos) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  });
  dock.style.setProperty("--index", String(pos));
}
function setupTabs() {
  // Defer capture until horizontal movement passes the tap slop. Normal links
  // still open from a tap, keyboard or long-press, including the same tab.
  let drag;
  let swallowClick = false;
  const clear = () => {
    drag = null;
    dock.classList.remove("dragging");
    dock.style.removeProperty("--drag");
  };
  dock.addEventListener("pointerdown", (e) => {
    swallowClick = false;
    if (!e.isPrimary || e.button !== 0 || !phone.matches) return;
    drag = { id: e.pointerId, x: e.clientX };
  });
  dock.addEventListener("pointermove", (e) => {
    if (!drag || drag.id !== e.pointerId) return;
    if (!drag.moving && Math.abs(e.clientX - drag.x) < 6) return;
    if (!drag.moving) {
      drag.moving = true;
      dock.setPointerCapture(drag.id);
      dock.classList.add("dragging");
    }
    const start = tabs[0].getBoundingClientRect().left;
    const w = tabs[0].getBoundingClientRect().width;
    const x = Math.max(
      0,
      Math.min(tabs.length - 1, (e.clientX - start) / w - 0.5),
    );
    drag.selection = Math.round(x);
    dock.style.setProperty("--drag", String(x));
  });
  dock.addEventListener("pointerup", (e) => {
    if (!drag || drag.id !== e.pointerId) return;
    if (drag.moving) {
      swallowClick = true;
      const hash = tabs[drag.selection].hash;
      markTab(hash.slice(1));
      location.hash = hash;
    }
    clear();
  });
  // Touch starts with implicit capture on the anchor. Its capture loss
  // bubbles here as the tab bar takes over and must not cancel the drag.
  dock.addEventListener("pointercancel", (e) => {
    if (e.pointerId === drag?.id) clear();
  });
  dock.addEventListener("lostpointercapture", (e) => {
    if (e.target === dock && e.pointerId === drag?.id) clear();
  });
  phone.addEventListener("change", clear);
  dock.addEventListener("dragstart", (e) => {
    if (phone.matches) e.preventDefault();
  });
  dock.addEventListener("click", (e) => {
    if (swallowClick && e.detail) {
      swallowClick = false;
      e.preventDefault();
      return;
    }
    if (e.target.closest("[aria-current]")) window.scrollTo(0, 0);
  });
}

function setupSheet() {
  let start;
  function reset() {
    start = null;
    sheet.style.removeProperty("--dy");
    sheet.classList.remove("dragging");
  }
  sheet.addEventListener("pointerdown", (e) => {
    if (
      !phone.matches ||
      !e.isPrimary ||
      e.button ||
      sheet.classList.contains("confirm") ||
      !e.target.closest(".sheet-head") ||
      e.target.closest("button")
    )
      return;
    start = { y: e.clientY, t: e.timeStamp, id: e.pointerId };
    sheet.setPointerCapture(e.pointerId);
    sheet.classList.add("dragging");
  });
  sheet.addEventListener("pointermove", (e) => {
    if (start?.id !== e.pointerId) return;
    sheet.style.setProperty("--dy", Math.max(0, e.clientY - start.y) + "px");
  });
  sheet.addEventListener("pointerup", (e) => {
    if (start?.id !== e.pointerId) return;
    const dy = e.clientY - start.y;
    if (
      dy > Math.min(128, sheet.clientHeight * 0.27) ||
      (dy > 36 && dy / (e.timeStamp - start.t) > 0.7)
    )
      sheet.close();
    reset();
  });
  sheet.addEventListener("close", reset);
  sheet.addEventListener("pointercancel", (e) => {
    if (e.pointerId === start?.id) reset();
  });
  sheet.addEventListener("lostpointercapture", (e) => {
    if (e.target === sheet && e.pointerId === start?.id) reset();
  });
  for (const dialog of [sheet, palette]) {
    // A drag ending on the backdrop must never dismiss an edited form.
    let down;
    const outside = (e) => {
      const r = dialog.getBoundingClientRect();
      return (
        e.target === dialog &&
        (e.clientX < r.left ||
          e.clientX > r.right ||
          e.clientY < r.top ||
          e.clientY > r.bottom)
      );
    };
    dialog.addEventListener("pointerdown", (e) => {
      down = outside(e);
    });
    dialog.addEventListener("click", (e) => {
      if (down && outside(e)) dialog.close();
      down = false;
    });
  }
}
export function closeCommands() {
  if (palette.open) palette.close();
  field.value = "";
  list.replaceChildren();
}
function setupCommands(invoke, search) {
  const routes = tabs.map((tab) => [
    tab.dataset.icon,
    tab.getAttribute("aria-label"),
    () => {
      location.hash = tab.hash;
    },
  ]);
  const actions = [
    ...routes,
    ["star", "收藏的动态", () => invoke("favorites")],
    ["zone", "关注区域", () => invoke("zones")],
    ["camera", "选择摄像头", () => invoke("cameras")],
    ["scan", "识别设置", () => invoke("detection")],
    ["lock", "每日隐私时段", () => invoke("quiet")],
    ["photo", "事件存储", () => invoke("storage")],
    ["record", "录像回看", () => invoke("recordings")],
    ["server", "循环录像", () => invoke("loop")],
    ["edit", "更改相机名称", () => invoke("renameRoom")],
  ];
  let rows = [],
    index = 0;
  function select(next, scroll = true) {
    index = (next + rows.length) % rows.length;
    for (let i = 0; i < rows.length; i++)
      list.children[i].setAttribute("aria-selected", i === index);
    field.setAttribute("aria-activedescendant", list.children[index].id);
    if (scroll) list.children[index].scrollIntoView({ block: "nearest" });
  }
  function update() {
    const q = field.value.trim();
    rows = actions.slice();
    if (!compact.matches)
      rows.push([
        "panel",
        collapsed ? "展开侧栏" : "收起侧栏",
        toggleRail,
        cmd + "B",
      ]);
    if (q) {
      rows = rows.filter(([, title]) => title.includes(q));
      rows.push(["search", `在足迹中查找「${q}」`, () => search(q)]);
    }
    list.replaceChildren(
      ...rows.map(([name, title, run, keys], i) => {
        const row = document.createElement("div");
        row.id = "command-" + i;
        row.setAttribute("role", "option");
        row.innerHTML = icon(name) + "<span></span>";
        row.querySelector("span").textContent = title;
        if (keys) {
          const kbd = document.createElement("kbd");
          kbd.textContent = keys;
          row.append(kbd);
        }
        row.onpointermove = () => select(i, false);
        row.onmousedown = (e) => e.preventDefault();
        row.onclick = () => {
          closeCommands();
          run();
        };
        return row;
      }),
    );
    list.scrollTop = 0;
    select(0, false);
  }
  function open() {
    if (palette.open) return closeCommands();
    if (sheet.open || $("#app").hidden || document.fullscreenElement) return;
    field.value = "";
    update();
    palette.showModal();
    field.focus();
  }
  field.oninput = update;
  field.onkeydown = (e) => {
    if (e.isComposing) return;
    if (["ArrowUp", "ArrowDown", "Enter"].includes(e.key)) {
      e.preventDefault();
      if (e.key === "Enter") list.children[index].click();
      else select(index + (e.key === "ArrowDown" ? 1 : -1));
    }
  };
  for (const b of document.querySelectorAll("[data-command]")) b.onclick = open;
  for (const k of document.querySelectorAll("[data-combo]"))
    k.textContent = cmd + k.dataset.combo;
  document.addEventListener("keydown", (e) => {
    if (
      $("#app").hidden ||
      e.isComposing ||
      e.repeat ||
      e.altKey ||
      !(e.metaKey || e.ctrlKey)
    )
      return;
    const k = e.key.toLowerCase();
    if (sheet.open) {
      if (
        k === "enter" &&
        sheet.querySelector('[type="submit"]:enabled') &&
        !sheet.classList.contains("confirm")
      ) {
        e.preventDefault();
        sheet.querySelector("form").requestSubmit();
      }
      return;
    }
    if (k === "k") {
      e.preventDefault();
      open();
    }
    if (
      k === "b" &&
      !compact.matches &&
      !palette.open &&
      !e.target.closest("input,select,textarea")
    ) {
      e.preventDefault();
      toggleRail();
    }
  });
}
export function initInvar(invoke, search) {
  updateRail();
  sidebar.onclick = toggleRail;
  compact.addEventListener("change", updateRail);
  setupGroups();
  setupTooltips();
  setupToolMenu(invoke);
  setupTabs();
  setupSheet();
  setupCommands(invoke, search);
}

// A toolbar occupies a single tab stop. Keep the chosen control reachable
// after a state refresh rebuilds the histogram, filters or theme buttons.
function setupGroups() {
  for (const group of document.querySelectorAll("[data-roving]")) {
    const available = () => [
      ...group.querySelectorAll("button:not([hidden],:disabled)"),
    ];
    const sync = () => {
      const options = available();
      const preferred = options.includes(document.activeElement)
        ? document.activeElement
        : options.find((b) => b.getAttribute("aria-pressed") === "true") ||
          options.find((b) => b.tabIndex === 0) ||
          options[0];
      for (const option of options)
        option.tabIndex = option === preferred ? 0 : -1;
    };
    group.addEventListener("focusin", sync);
    group.addEventListener("keydown", (e) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
      const items = available();
      if (!items.length) return;
      const i = items.indexOf(e.target);
      const next = {
        Home: 0,
        End: items.length - 1,
        ArrowLeft: i - 1,
        ArrowRight: i + 1,
      }[e.key];
      e.preventDefault();
      items[(next + items.length) % items.length].focus();
    });
    new MutationObserver(sync).observe(group, {
      subtree: true,
      childList: true,
      attributeFilter: ["aria-pressed", "hidden", "disabled"],
    });
    sync();
  }
}

function setupTooltips() {
  const tip = document.createElement("div");
  tip.className = "tooltip";
  tip.setAttribute("aria-hidden", "true"); // the control already owns its accessible label
  let wake, owner;
  const hide = () => {
    owner = null;
    clearTimeout(wake);
    tip.remove();
  };
  function show(e) {
    const target = e.target.closest(
      "[data-tip],.icon[aria-label],.rail #side [aria-label]",
    );
    if (
      phone.matches ||
      !target ||
      target.matches(":disabled") ||
      e.pointerType === "touch" ||
      (e.type === "focusin" && !target.matches(":focus-visible"))
    )
      return;
    if (target === owner || target.matches("nav,[role=group]")) return;
    hide();
    owner = target;
    wake = setTimeout(
      () => {
        if (
          !target.isConnected ||
          !target.clientWidth ||
          (document.querySelector("dialog[open]") && !target.closest("dialog"))
        )
          return;
        tip.textContent =
          target.dataset.tip || target.getAttribute("aria-label");
        if (!tip.textContent) return;
        (
          target.closest("dialog") ||
          document.fullscreenElement ||
          document.body
        ).append(tip);
        const rect = target.getBoundingClientRect();
        const left = Math.max(
          6,
          Math.min(
            innerWidth - tip.offsetWidth - 6,
            rect.x + (rect.width - tip.offsetWidth) / 2,
          ),
        );
        const top =
          rect.top > tip.offsetHeight + 12
            ? rect.top - tip.offsetHeight - 6
            : rect.bottom + 6;
        tip.style.left = left + "px";
        tip.style.top = top + "px";
      },
      e.type === "focusin" ? 150 : 450,
    );
  }
  for (const name of ["pointerover", "focusin"])
    document.addEventListener(name, show);
  for (const name of [
    "pointerdown",
    "pointerout",
    "focusout",
    "keydown",
    "scroll",
  ])
    document.addEventListener(name, hide, true);
  window.addEventListener("blur", hide);
  window.addEventListener("resize", hide);
}

// Long press is an optional way to reach named, larger versions of the
// same tools. A hold must never start recording or download an image.
function setupToolMenu(invoke) {
  const bar = $(".transport");
  let hold, suppress;
  const clear = () => {
    clearTimeout(hold?.timer);
    hold = null;
  };
  bar.addEventListener("pointerdown", (e) => {
    suppress = false;
    clear();
    const button = e.target.closest("button:enabled");
    if (!e.isPrimary || e.pointerType !== "touch" || !button) return;
    hold = { x: e.clientX, y: e.clientY, id: e.pointerId };
    hold.timer = setTimeout(() => {
      suppress = true;
      clear();
      invoke("tools");
    }, 480);
  });
  bar.addEventListener("pointermove", (e) => {
    if (
      hold?.id === e.pointerId &&
      Math.hypot(e.clientX - hold.x, e.clientY - hold.y) > 8
    )
      clear();
  });
  for (const type of ["pointercancel", "pointerup", "lostpointercapture"])
    bar.addEventListener(type, clear);
  window.addEventListener("blur", clear);
  bar.addEventListener("contextmenu", (e) => {
    if (hold || suppress) e.preventDefault();
  });
  bar.addEventListener(
    "click",
    (e) => {
      if (suppress && e.detail) {
        suppress = false;
        e.preventDefault();
        e.stopPropagation();
      }
    },
    true,
  );
}
