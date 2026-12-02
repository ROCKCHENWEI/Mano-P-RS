#!/usr/bin/env python3
"""Parser tests for the action-space adapters.

The Venus cases use the exact signatures published in the UI-Venus-1.5
technical report (arXiv:2602.09082, Appendix A / Table 8):

    Click(box=(x, y))            Drag(start=(x1,y1), end=(x2,y2))
    Scroll(start=, end=, direction='')   Type(content='')   Launch(app='')
    Wait()   Finished(content='')   CallUser(content='')   LongPress(box=)
    PressBack() / PressHome() / PressEnter() / PressRecent()
    Hover(box=)   DoubleClick(box=)   Hotkey(keys=['ctrl','c'])

Output shape: <think>...</think> <action>...</action> <conclusion>...</conclusion>
Coordinates are normalised to [0, 1000]; a missing element is reported as
[-1, -1].

Run: python3 agentbridge/test_parsers.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from parsers import SpaceParseError, parse_venus  # noqa: E402

FAILURES = []


def expect(label, condition, detail=""):
    if condition:
        print("  ✓ {}".format(label))
    else:
        print("  ✗ {} {}".format(label, detail))
        FAILURES.append(label)


def venus(action_body):
    return ("<think>先观察屏幕</think>\n"
            "<action>{}</action>\n"
            "<conclusion>执行完成</conclusion>".format(action_body))


def main():
    print("Venus 动作解析(Table 8 原文签名):")

    def one(body):
        """Parse a single-call Venus response and return its action dict."""
        parsed = parse_venus(venus(body))
        actions = parsed.get("actions") or []
        return actions[0] if actions else {}

    a = one("Click(box=(123, 456))")
    expect("Click(box=) → click + coords", a.get("action") == "click" and a.get("coords") == [123, 456], a)

    a = one("Type(content='hello world')")
    expect("Type(content=) → type + text", a.get("action") == "type" and a.get("text") == "hello world", a)

    a = one("Launch(app='Notes')")
    expect("Launch(app=) → open_app + app_name", a.get("action") == "open_app" and a.get("app_name") == "Notes", a)

    a = one("Hotkey(keys=['cmd', 'n'])")
    expect("Hotkey(keys=) → hotkey + key", a.get("action") == "hotkey" and "cmd" in (a.get("key") or ""), a)

    a = one("Scroll(start=(1, 2), end=(3, 4), direction='down')")
    expect("Scroll(...) → scroll + direction", a.get("action") == "scroll" and a.get("direction") == "down", a)

    a = one("Drag(start=(10, 20), end=(30, 40))")
    expect("Drag(...) → drag + start/end", a.get("action") == "drag" and a.get("start") == [10, 20], a)

    a = one("Finished(content='done')")
    expect("Finished(content=) → finish + reason", a.get("action") == "finish" and a.get("reason") == "done", a)

    a = one("CallUser(content='need you')")
    expect("CallUser(content=) → call_user", a.get("action") == "call_user", a)

    a = one("DoubleClick(box=(10, 20))")
    expect("DoubleClick(box=) → doubleclick", a.get("action") == "doubleclick", a)

    a = one("Hover(box=(10, 20))")
    expect("Hover(box=) → hover", a.get("action") == "hover", a)

    print("\n安全关键路径(必须显式失败,禁止静默坐标):")
    for label, body in [
        ("缺失元素哨兵 [-1,-1]", "Click(box=(-1, -1))"),
        ("空坐标", "Click(box=)"),
        ("未知动作", "Teleport(box=(1, 2))"),
        ("无 action 标签", "just prose"),
    ]:
        try:
            result = parse_venus(venus(body))
            expect(label, False, "未报错,返回了 {}".format(result))
        except SpaceParseError as exc:
            expect(label, True)
        except Exception as exc:
            expect(label, False, "抛出了非 SpaceParseError: {}".format(exc))

    print()
    if FAILURES:
        print("{} 项失败".format(len(FAILURES)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
