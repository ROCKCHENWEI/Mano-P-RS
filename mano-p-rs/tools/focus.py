#!/usr/bin/env python3
"""Focus helpers that do not depend on Apple Events.

`osascript ... System Events` needs an Automation (TCC) grant, which can be
missing or revoked for the host process — and a silent -1743 there makes every
app-scoped GUI task look like "cannot bring the app to the foreground".

AppKit's NSWorkspace / NSRunningApplication answer the same questions with no
TCC dependency, so this helper is the preferred path.

Usage:
    python3 focus.py frontmost [app]   # {"frontmost":..,"bundle":..,"matches":bool}
    python3 focus.py activate  <app>    # {"ok":bool,"name":..,"bundle":..}
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from AppKit import NSWorkspace

APP_DIRS = ("/Applications", os.path.expanduser("~/Applications"))
#: NSApplicationActivateAllWindows | NSApplicationActivateIgnoringOtherApps
ACTIVATE_ALL_WINDOWS = 1 << 0
ACTIVATE_IGNORING_OTHERS = 1 << 1
ACTIVATE_OPTIONS = ACTIVATE_ALL_WINDOWS | ACTIVATE_IGNORING_OTHERS


def _text(value) -> str:
    return (value or "").strip()


def _bundle_stem(app) -> str:
    url = app.bundleURL()
    if not url:
        return ""
    return _text(url.lastPathComponent()).replace(".app", "")


def _matches(app, name: str) -> bool:
    key = _text(name).lower()
    if not key:
        return False
    return key in (
        _text(app.localizedName()).lower(),
        _text(app.bundleIdentifier()).lower(),
        _bundle_stem(app).lower(),
    )


def _match_running(workspace, name: str):
    for app in workspace.runningApplications():
        if _matches(app, name):
            return app
    return None


def _find_on_disk(name: str) -> str:
    key = _text(name).lower()
    for directory in APP_DIRS:
        try:
            entries = os.listdir(directory)
        except OSError:
            continue
        for entry in entries:
            if not entry.lower().endswith(".app"):
                continue
            if entry.lower() == key + ".app" or entry.lower() == key:
                return os.path.join(directory, entry)
    return ""


def _describe(app) -> dict:
    return {
        "name": _text(app.localizedName()),
        "bundle": _text(app.bundleIdentifier()),
    }


def _front_window(app) -> dict:
    """Largest on-screen window of *app*: title + share of the screen.

    Also flags ``modal_like``: a window that covers (almost) the whole screen
    while the app shows no other sizeable window — i.e. the app is presenting a
    sheet/dialog instead of its content, so a GUI agent cannot work with it.
    """
    info = {"title": "", "area_ratio": 0.0, "modal_like": False}
    try:
        from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID,
                            kCGWindowListOptionOnScreenOnly)
        owner = (_text(app.localizedName()) if app is not None else "").lower()
        bundle = (_text(app.bundleIdentifier()) if app is not None else "").lower()
        screen_w = screen_h = 0
        windows = []
        for window in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID):
            window_owner = _text(window.get("kCGWindowOwnerName")).lower()
            if window_owner != owner and window_owner != bundle:
                continue
            bounds = window.get("kCGWindowBounds") or {}
            width = int(bounds.get("Width", 0) or 0)
            height = int(bounds.get("Height", 0) or 0)
            screen_w = max(screen_w, width)
            screen_h = max(screen_h, height)
            windows.append((_text(window.get("kCGWindowName")), width, height))
        if not screen_w or not screen_h:
            return info
        sizeable = [w for w in windows if w[1] * w[2] >= 0.05 * screen_w * screen_h]
        if not sizeable:
            return info
        title, width, height = max(sizeable, key=lambda w: w[1] * w[2])
        ratio = (width * height) / (screen_w * screen_h)
        info["title"] = title
        info["area_ratio"] = round(ratio, 3)
        others = [w for w in sizeable if (w[1] * w[2]) < 0.9 * screen_w * screen_h]
        info["modal_like"] = bool(ratio >= 0.9 and not others)
    except Exception:
        pass
    return info


def cmd_frontmost(name: str) -> dict:
    workspace = NSWorkspace.sharedWorkspace()
    app = workspace.frontmostApplication()
    info = {"frontmost": "", "bundle": "", "name": ""}
    if app is not None:
        described = _describe(app)
        info["frontmost"] = described["name"]
        info["bundle"] = described["bundle"]
        info["name"] = described["name"]
        info.update(_front_window(app))
    if name:
        info["matches"] = bool(app is not None and _matches(app, name))
    return info


def cmd_activate(name: str) -> dict:
    workspace = NSWorkspace.sharedWorkspace()
    app = _match_running(workspace, name)
    launched = False
    if app is None:
        path = _find_on_disk(name)
        if not path:
            return {"ok": False, "error": f"application {name!r} not found"}
        subprocess.run(["open", "-a", path], capture_output=True, timeout=20)
        launched = True
        for _ in range(40):
            time.sleep(0.25)
            app = _match_running(workspace, name)
            if app is not None:
                break
        if app is None:
            return {"ok": False, "error": f"application {name!r} did not start"}
    else:
        # Running but possibly without a visible window: `open -a` surfaces one
        # (activating the process alone leaves the screen showing another app).
        bundle_path = app.bundleURL().path() if app.bundleURL() else ""
        if bundle_path:
            subprocess.run(["open", "-a", bundle_path], capture_output=True, timeout=20)
            time.sleep(0.5)
    ok = bool(app.activateWithOptions_(ACTIVATE_OPTIONS))
    info = _describe(app)
    info.update({"ok": ok, "launched": launched})
    return info


def main(argv: list) -> int:
    if len(argv) < 2:
        print(json.dumps({"error": "usage: focus.py frontmost|activate [app]"}))
        return 2
    command = argv[1].strip().lower()
    argument = argv[2] if len(argv) > 2 else ""
    if command == "frontmost":
        print(json.dumps(cmd_frontmost(argument), ensure_ascii=False))
        return 0
    if command == "activate":
        result = cmd_activate(argument)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    print(json.dumps({"error": f"unknown command {command!r}"}))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
