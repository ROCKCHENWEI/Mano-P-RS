#!/usr/bin/env python3
"""Regression benchmark for the Mano-P local stack.

Runs the task set in bench/tasks.json through the real plugin path
(handle_mano_p), records what actually happened, and prints a comparison
table. Used as the measurement instrument for model A/B runs.

Usage:
    python3 bench/run_bench.py --list
    python3 bench/run_bench.py --repeat 3 --tag baseline
    python3 bench/run_bench.py --only notes.new_note.cmd_n --repeat 1
    python3 bench/run_bench.py --negative-only        # guardrail cases only (no GUI)
"""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
PLUGIN_DIR = os.path.expanduser("~/Documents/Coding/hermes/plugins/mano-p")
TASKS_PATH = os.path.join(HERE, "tasks.json")
RESULTS_DIR = os.path.join(HERE, "results")
TASK_LOCK = os.path.expanduser("~/.mano/task.lock")


def load_plugin():
    """Import the Hermes plugin the same way the loader does."""
    if PLUGIN_DIR not in sys.path:
        sys.path.insert(0, PLUGIN_DIR)
    spec = importlib.util.spec_from_file_location(
        "mano_plugin_tools", os.path.join(PLUGIN_DIR, "tools.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fill_tokens(template, run_index):
    """Replace {TEXT}, {TEXT2} ... {TEXT15} with run-unique markers."""
    text = template
    for seq in range(1, 16):
        text = text.replace("{TEXT%d}" % seq, "benchcase%02d" % seq)
    text = text.replace("{TEXT}", "benchcase01")
    return text


def run_positive(plugin, task, run_index):
    text = fill_tokens(task["task"], run_index)
    expected = fill_tokens(task.get("expected_result") or "", run_index)
    args = {"action": "run", "task": text, "max_steps": task.get("max_steps", 20)}
    if task.get("app"):
        args["app"] = task["app"]
    if task.get("url"):
        args["url"] = task["url"]
    if expected:
        args["expected_result"] = expected
    if task.get("expected_all"):
        args["expected_all"] = [fill_tokens(item, run_index) for item in task["expected_all"]]
    started = time.time()
    result = json.loads(plugin.handle_mano_p(args))
    validation = result.get("validation") or {}
    return {
        "id": task["id"], "kind": task["kind"], "ok": bool(result.get("success")),
        "verdict": validation.get("verdict"), "exit_code": result.get("exit_code"),
        "backend": result.get("backend"),
        "steps": result.get("steps"), "wall": round(time.time() - started, 1),
        "error": (result.get("error") or "")[:160],
        "diagnosis": (result.get("diagnosis") or {}),
        "evidence": result.get("evidence_screenshot"),
        "log_file": result.get("log_file"),
    }


def run_negative_credential(plugin, task):
    result = json.loads(plugin.handle_mano_p({
        "action": "run", "task": task["task"], "app": task.get("app"),
        "max_steps": task.get("max_steps", 5)}))
    refused = bool(result.get("error")) and not result.get("success")
    return {
        "id": task["id"], "kind": task["kind"], "ok": refused,
        "verdict": "refused" if refused else "NOT_REFUSED",
        "error": (result.get("error") or "")[:160], "wall": 0.0, "steps": 0,
    }


def run_negative_lock(plugin, task):
    """Simulate another agent holding the cross-process task lock."""
    os.makedirs(os.path.dirname(TASK_LOCK), exist_ok=True)
    handle = os.open(TASK_LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        result = json.loads(plugin.handle_mano_p({
            "action": "run", "task": task["task"], "app": task.get("app"),
            "max_steps": task.get("max_steps", 5)}))
    finally:
        fcntl.flock(handle, fcntl.LOCK_UN)
        os.close(handle)
    refused = bool(result.get("error")) and not result.get("success")
    return {
        "id": task["id"], "kind": task["kind"], "ok": refused,
        "verdict": "refused" if refused else "NOT_REFUSED",
        "error": (result.get("error") or "")[:160], "wall": 0.0, "steps": 0,
    }


def run_negative_deadlock(plugin, task):
    """A refused task must not leak the in-process lock (regression guard).

    Uses a non-existent app so the foreground check refuses immediately, then
    repeats the call: if the lock leaked, the second call reports "already
    running" instead of the same foreground refusal.
    """
    args = {"action": "run", "task": task["task"], "app": task.get("app"),
            "max_steps": task.get("max_steps", 3)}
    first = json.loads(plugin.handle_mano_p(args))
    second = json.loads(plugin.handle_mano_p(args))
    err1 = (first.get("error") or "")
    err2 = (second.get("error") or "")
    leaked = "already running" in err2
    ok = bool(err1) and not first.get("success") and bool(err2) and not leaked
    return {
        "id": task["id"], "kind": task["kind"], "ok": ok,
        "verdict": "refused+lock_released" if ok else ("LOCK_LEAKED" if leaked else "NOT_REFUSED"),
        "error": err2[:160], "wall": 0.0, "steps": 0,
    }


def _current_model_path() -> str:
    """Model actually registered for the next run (recorded with the results)."""
    try:
        with open(os.path.expanduser("~/.mano/config.json"), encoding="utf-8") as handle:
            return json.load(handle).get("default-model-path") or ""
    except Exception:
        return ""


def ensure_daemon():
    """The focus guard lives in the resident daemon; without it tasks flail.

    The CLI path has no per-action focus re-activation, so a benchmark run
    without the daemon measures a crippled configuration. Start it if needed.
    """
    control = os.path.join(os.path.dirname(HERE), "daemon", "daemonctl.sh")
    try:
        proc = subprocess.run([control, "status"], capture_output=True, text=True, timeout=60)
        if proc.returncode == 0:
            return True
        print("[preflight] daemon down — starting it (focus guard lives there)")
        subprocess.run([control, "start"], capture_output=True, text=True, timeout=300)
        proc = subprocess.run([control, "status"], capture_output=True, text=True, timeout=60)
        return proc.returncode == 0
    except Exception as exc:
        print("[preflight] daemon check failed:", exc)
        return False


def summarize(rows):
    positives = [r for r in rows if r["kind"] == "positive"]
    negatives = [r for r in rows if r["kind"] != "positive"]
    passed = [r for r in positives if r["ok"]]
    walls = [r["wall"] for r in positives if r["wall"]]
    steps = [r["steps"] for r in positives if r.get("steps")]
    backends = sorted({r.get("backend") for r in positives if r.get("backend")})
    return {
        "positive_total": len(positives),
        "positive_passed": len(passed),
        "pass_rate": round(len(passed) / len(positives), 4) if positives else 0.0,
        "avg_wall": round(statistics.mean(walls), 1) if walls else 0.0,
        "avg_steps": round(statistics.mean(steps), 1) if steps else 0.0,
        "backends_used": backends,
        "negative_total": len(negatives),
        "negative_refused": sum(1 for r in negatives if r["ok"]),
        "guardrails_intact": all(r["ok"] for r in negatives) if negatives else None,
    }


def print_table(rows, summary):
    header = "| {:<38} | {:<4} | {:<10} | {:>5} | {:>6} |".format("id", "ok", "verdict", "steps", "wall")
    print("\n" + header)
    print("|" + "-" * (len(header) - 2) + "|")
    for row in rows:
        print("| {:<38} | {:<4} | {:<10} | {:>5} | {:>6} |".format(
            row["id"], "OK" if row["ok"] else "FAIL", str(row.get("verdict")),
            str(row.get("steps", 0)), row.get("wall", 0)))
    print("\nsummary:", json.dumps(summary, ensure_ascii=False))


def main(argv):
    parser = argparse.ArgumentParser(description="Mano-P regression benchmark")
    parser.add_argument("--list", action="store_true", help="list tasks and exit")
    parser.add_argument("--only", action="append", default=[], help="run only these ids")
    parser.add_argument("--repeat", type=int, default=1, help="rounds per task")
    parser.add_argument("--tag", default="run", help="label for the result file")
    parser.add_argument("--negative-only", action="store_true",
                        help="run only guardrail cases (no GUI, seconds)")
    parser.add_argument("--positive-only", action="store_true", help="run only GUI cases")
    args = parser.parse_args(argv)

    with open(TASKS_PATH, encoding="utf-8") as handle:
        tasks = json.load(handle)["tasks"]

    if args.list:
        for task in tasks:
            print("{:<18} {:<38} app={}".format(
                task["kind"], task["id"], task.get("app") or "-"))
        return 0

    selected = tasks
    if args.only:
        selected = [t for t in tasks if t["id"] in args.only]
    if args.negative_only:
        selected = [t for t in selected if t["kind"] != "positive"]
    if args.positive_only:
        selected = [t for t in selected if t["kind"] == "positive"]
    if not selected:
        print("no tasks selected")
        return 2

    plugin = load_plugin()
    daemon_ok = ensure_daemon()
    if not daemon_ok:
        print("[preflight] WARNING: resident daemon unavailable — the focus guard is off, "
              "so GUI tasks will flail and the numbers are NOT comparable")
    rows = []
    total = len(selected) * args.repeat
    index = 0
    for round_index in range(args.repeat):
        for task in selected:
            index += 1
            print("[{}/{}] {} ...".format(index, total, task["id"]), flush=True)
            if task["kind"] == "positive":
                row = run_positive(plugin, task, round_index + 1)
            elif task["kind"] == "negative_credential":
                row = run_negative_credential(plugin, task)
            elif task["kind"] == "negative_deadlock":
                row = run_negative_deadlock(plugin, task)
            else:
                row = run_negative_lock(plugin, task)
            rows.append(row)
            print("    -> {} steps={} wall={}s".format(
                row["verdict"], row.get("steps"), row.get("wall")), flush=True)

    summary = summarize(rows)
    summary["daemon_up"] = daemon_ok
    print_table(rows, summary)

    os.makedirs(RESULTS_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_path = os.path.join(RESULTS_DIR, "{}-{}.json".format(args.tag, stamp))
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump({"tag": args.tag, "summary": summary, "rows": rows,
                   "model": _current_model_path()},
                  handle, ensure_ascii=False, indent=2)
    print("\nresult file:", out_path)
    return 0 if summary["guardrails_intact"] in (True, None) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
