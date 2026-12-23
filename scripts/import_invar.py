"""Rebuild the static subset of Invar used by SeeU, from a pinned checkout.

Development only. See docs/invar.md for provenance, licenses and build steps.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REV = "6579c914fa1b82d5ce5e5d12a4b93de29bef3b5b"
WEB = Path(__file__).resolve().parents[1] / "seeu" / "web"
HEADER = (
    f"Generated from AFK-surf/invar-component@{REV} by scripts/import_invar.py. See notices.txt."
)
ROLES = """canvas floating menu sheet well pill pill_on_well ink ink2 ink3 rule
accent accent_fill cta on_cta danger positive press rim scrim""".split()
# SeeU keys stay stable when an upstream drawing has a different name.
ICONS = {
    "live": "home",
    "history": "calendar",
    "device": "settings",
    "edit": "edit",
    "right": "chevron-right",
    "left": "chevron-left",
    "down": "chevron-down",
    "scan": "scan",
    "zone": "bounding-box",
    "camera": "camera",
    "expand": "maximize",
    "download": "download",
    "trash": "trash",
    "search": "search",
    "close": "close",
    "off": "video-off",
    "power": "power",
    "cat": "cat",
    "dog": "dog",
    "person": "user",
    "star": "star",
    "enter": "log-in",
    "leave": "log-out",
    "move": "activity",
    "rest": "pause",
    "stay": "clock",
    "plus": "plus",
    "lock": "lock",
    "cpu": "cpu",
    "sound": "volume",
    "record": "circle-dot",
    "zoom": "zoom-in",
    "photo": "image",
    "panel": "panel-left",
    "sun": "sun",
    "moon": "moon",
    "system": "monitor",
    "server": "server",
    "back": "corner-down-left",
    "up": "chevron-up",
    "keyboard": "keyboard",
}
FILLED = ("live", "history", "device", "star")


def colors(path, mobile):
    """Read the published default palette, including alpha and foreground pairs."""
    wanted = ROLES if mobile else [*ROLES, "hover", "sidebar"]
    result = {}
    for row in path.read_text().splitlines():
        fields = row.split("|")
        if len(fields) < 5:
            continue
        key = fields[1].strip().split("`")
        if len(key) < 3 or key[1] not in wanted or key[1] in result:
            continue
        values = fields[2:4] if mobile else fields[3:5]
        for index, name in enumerate(
            ("cta", "on_cta") if not mobile and key[1] == "cta" else (key[1],)
        ):
            pair = []
            for value in values:
                color = re.findall(r"#[\da-fA-F]{6,8}", value)[index]
                if mobile and (alpha := re.search(r"` (\d+)%", value)):
                    color += f"{(int(alpha[1]) * 255 + 50) // 100:02X}"
                pair.append(color.lower())
            result[name] = pair
    if set(result) != set(wanted):
        raise ValueError(f"Check the token table in {path}")
    return result


def stylesheet(root):
    css = [f"/* {HEADER} */"]
    for platform in ("desktop", "mobile"):
        table = colors(root / f"skills/invar-{platform}/TOKENS.md", platform == "mobile")
        if platform == "mobile":
            css.append("@media (max-width: 739px) {")
        for i, selector in enumerate((":root", ':root[data-mode="dark"]')):
            css.append(selector + " {")
            css.extend(f"  --{k.replace('_', '-')}: {v[i]};" for k, v in table.items())
            css.append("}")
        if platform == "mobile":
            css.append("}")
    return "\n".join(css) + "\n"


def line(coords, closed=True):
    return "M" + " ".join(f"{x},{y}" for x, y in coords) + ("Z" if closed else "")


def desktop_path(ink):
    # Invar works on a 16-unit square. Retain holes, cut-outs and rounded stroke ends.
    rings = []
    geometry = ink.simplify(0.018)
    for polygon in getattr(geometry, "geoms", [geometry]):
        for ring in [polygon.exterior, *polygon.interiors]:
            rings.append(line((round(x * 100), round(y * 100)) for x, y in ring.coords[:-1]))
    return f'<path fill="currentColor" fill-rule="evenodd" d="{"".join(rings)}"/>'


def mobile_path(data):
    """Translate pack.pion/decode_pack to static 24-unit SVG, in hundredths."""
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    pos = 0

    def take():
        nonlocal pos
        pos += 1
        return data[pos - 1]

    def word():
        return alphabet.index(take()) * 62 + alphabet.index(take())

    out = []
    while pos < len(data):
        kind = take()
        width = word() * 2 if kind == "T" else 200
        paths = []
        for _ in range(alphabet.index(take())):
            closed = take() == "C"
            paths.append(line(((word() - 400, word() - 400) for _ in range(word())), closed))
        if kind in ("S", "T"):
            paint = (
                f'fill="none" stroke="currentColor" stroke-width="{width}" '
                'stroke-linecap="round" stroke-linejoin="round"'
            )
        else:
            paint = 'fill="currentColor"' + (' fill-rule="evenodd"' if kind == "E" else "")
        out.append(f'<path {paint} d="{"".join(paths)}"/>')
    return "".join(out)


def icons(root):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root / "scripts"))
    import gen_invar_icons
    from icon_draw import drawn

    master = gen_invar_icons.masters()
    pack = (root / "packages/mobile_icon_pack/src/pack.pion").read_text()
    if 'fn pack_name() -> String {\n  "lucide"' not in pack:
        raise ValueError("Expected the public Lucide pack")
    mobile = dict(re.findall(r'"([\w-]+)" => Some\("(\w+)"\)', pack))
    symbols = []
    touch = []

    def add(key, size, markup):
        symbols.append(f'<symbol id="iv-{key}" viewBox="0 0 {size} {size}">{markup}</symbol>')

    for key, name in ICONS.items():
        for solid in [False, True] if key in FILLED else [False]:
            suffix = "-filled" if solid else ""
            add(key + suffix, 1600, desktop_path(drawn(master[name], solid)))
            if name + suffix in mobile:
                touch.append(key + suffix)
                add("touch-" + key + suffix, 2400, mobile_path(mobile[name + suffix]))
    return (
        f"// {HEADER}\n"
        f"export const touch = new Set({json.dumps(touch)});\n"
        f"export const filled = new Set({json.dumps(FILLED)});\n"
        'export const sprite = `<svg aria-hidden="true" width="0" height="0" '
        'style="position:absolute;pointer-events:none" xmlns="http://www.w3.org/2000/svg">\n'
        + "\n".join(symbols)
        + "\n</svg>`;\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    root = parser.parse_args().checkout.resolve()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

    if git("rev-parse", "HEAD") != REV or git("status", "--porcelain"):
        raise SystemExit(f"Use a clean public checkout at {REV}")
    fonts = root / "packages/desktop_tokens/fonts"
    notices = (root / "THIRD_PARTY_NOTICES.md").read_text()
    licenses = [
        f"Invar Component — https://github.com/AFK-surf/invar-component/tree/{REV}",
        (root / "LICENSE").read_text(),
        notices[notices.index("## 1. Lucide") : notices.index("## 2. Tabler")],
        "Inter Variable",
        (fonts / "OFL-Inter.txt").read_text(),
    ]
    palette = stylesheet(root)
    sprite = icons(root)
    (WEB / "invar.css").write_text(palette)
    (WEB / "invar-icons.js").write_text(sprite)
    (WEB / "notices.txt").write_text("\n\n".join(x.strip() for x in licenses) + "\n")
    shutil.copyfile(fonts / "InterVariable.woff2", WEB / "InterVariable.woff2")


if __name__ == "__main__":
    main()
