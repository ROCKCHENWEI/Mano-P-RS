#!/usr/bin/env python3
"""Report which on-screen windows sit in front of a target app.

Runs with the project venv (needs pyobjc-Quartz). Prints one JSON object:

    {"target": ["Notes", "备忘录"], "center": [1280, 720],
     "obstructions": [{"owner": "微信", "title": "微信", "layer": 0, "covers_center": true}],
     "floating": [{"owner": "听写", "layer": 1500}]}

``obstructions`` = windows from other apps covering the screen centre (the
model would drive them instead of the target). ``floating`` = always-on-top
layers (dictation, screen sharing, alerts) that sit above every normal window.
"""

from __future__ import annotations

import json
import sys

try:
    from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID,
                        kCGWindowListOptionOnScreenOnly)
except Exception as exc:  # pragma: no cover
    print(json.dumps({"error": f"Quartz unavailable: {exc}", "obstructions": [], "floating": []}))
    raise SystemExit(0)

#: Window layers at/above this float over every normal window (dictation,
#: screen sharing, system alerts) and visually block the GUI model.
FLOATING_LAYER = 100


#: Owner names that are system chrome — they float high but never block input.
_IGNORED_OWNERS = {
    "window server", "控制中心", "程序坞", "dock", "通知中心", "notification center",
    "搜狗输入法", "输入法", "输入法进程", "systemuiserver", "screenshot",
}


def _display_names(app_name: str) -> set:
    """Owner names that may belong to *app_name* (e.g. "Notes" -> "备忘录")."""
    key = app_name.strip().lower()
    names = {key}
    try:
        from AppKit import NSWorkspace
        for app in NSWorkspace.sharedWorkspace().runningApplications():
            localized = (app.localizedName() or "").strip()
            bundle = (app.bundleIdentifier() or "").strip().lower()
            if not localized:
                continue
            last = bundle.rsplit(".", 1)[-1] if bundle else ""
            # Substring match on the bundle id covers the common cases:
            # "Notes" -> com.apple.Notes, "WeChat" -> com.tencent.xinWeChat,
            # "wpsoffice" -> com.kingsoft.wpsoffice.mac.
            if (localized.lower() == key or bundle == key or last == key
                    or (key and key in bundle)):
                names.add(localized.lower())
    except Exception:
        pass
    return names


def _frontmost_app() -> str:
    """Name of the frontmost application (AX is reliable where CG z-order is not)."""
    try:
        import subprocess
        result = subprocess.run(
            ["osascript", "-e",
             'tell application "System Events" to get name of '
             'first application process whose frontmost is true'],
            capture_output=True, text=True, timeout=10)
        return (result.stdout or "").strip()
    except Exception:
        return ""


def main(argv: list) -> int:
    app_arg = argv[1] if len(argv) > 1 else ""
    targets = _display_names(app_arg) if app_arg else set()
    windows = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID)
    if not windows:
        print(json.dumps({"obstructions": [], "floating": [], "error": "no windows"}))
        return 0

    screen_w = 0
    screen_h = 0
    entries = []
    for win in windows:
        bounds = win.get("kCGWindowBounds") or {}
        width = int(bounds.get("Width", 0) or 0)
        height = int(bounds.get("Height", 0) or 0)
        if width <= 0 or height <= 0:
            continue
        screen_w = max(screen_w, width)
        screen_h = max(screen_h, height)
        entries.append({
            "owner": str(win.get("kCGWindowOwnerName") or ""),
            "title": str(win.get("kCGWindowName") or "")[:40],
            "layer": int(win.get("kCGWindowLayer") or 0),
            "x": int(bounds.get("X", 0) or 0),
            "y": int(bounds.get("Y", 0) or 0),
            "w": width, "h": height,
        })
    if not screen_w or not screen_h:
        print(json.dumps({"obstructions": [], "floating": [], "error": "no screen geometry"}))
        return 0

    center_x, center_y = screen_w // 2, screen_h // 2
    screen_area = screen_w * screen_h
    obstructions, floating = [], []

    # entries are front-to-back. Find the target's own window first; anything
    # listed BEFORE it (i.e. drawn on top of it) that covers the screen centre
    # is what the GUI model would actually see.
    target_index = None
    for index, entry in enumerate(entries):
        if entry["owner"].strip().lower() in targets and entry["layer"] == 0:
            target_index = index
            break

    for index, entry in enumerate(entries):
        owner_key = entry["owner"].strip().lower()
        if owner_key in _IGNORED_OWNERS:
            continue
        if entry["layer"] >= FLOATING_LAYER:
            # Well above normal windows: dictation, screen sharing, alerts.
            floating.append({k: entry[k] for k in ("owner", "title", "layer")})
            continue
        if entry["layer"] != 0:
            continue
        if entry["owner"].strip().lower() in targets:
            continue
        if target_index is not None and index > target_index:
            break  # behind the target — irrelevant
        covers_center = (entry["x"] <= center_x <= entry["x"] + entry["w"]
                          and entry["y"] <= center_y <= entry["y"] + entry["h"])
        area_ratio = (entry["w"] * entry["h"]) / screen_area if screen_area else 0
        if covers_center and area_ratio >= 0.05:
            obstructions.append({
                "owner": entry["owner"], "title": entry["title"],
                "layer": entry["layer"], "covers_center": True,
                "area_ratio": round(area_ratio, 3),
            })
            break  # the front-most covering window is the one that matters

    frontmost = _frontmost_app()
    print(json.dumps({
        "target": sorted(targets), "center": [center_x, center_y],
        "frontmost": frontmost,
        "frontmost_is_target": bool(frontmost) and frontmost.strip().lower() in targets,
        "obstructions": obstructions, "floating": floating,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
