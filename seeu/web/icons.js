import { sprite, touch, filled } from "./invar-icons.js";

// One local atlas per document, including the filled twins used by TabBar.
document.body.insertAdjacentHTML("afterbegin", sprite);
const glyph = (key, variant) => {
  const pair = touch.has(key);
  return `<svg class="ico ${variant}" width="16" height="16" aria-hidden="true" focusable="false"><use ${pair ? 'class="pointer"' : ""} href="#iv-${key}"/>${pair ? `<use class="touch" href="#iv-touch-${key}"/>` : ""}</svg>`;
};
export const icon = (key, active = false) =>
  active && filled.has(key)
    ? glyph(key, "outline") + glyph(key + "-filled", "solid")
    : glyph(key, "");
