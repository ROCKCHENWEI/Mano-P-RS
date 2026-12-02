<p align="center">
  <img src="pics/logo.png" alt="Mano-P Logo" height="64" style="vertical-align: -12px;">
</p>

<h1 align="center">Mano-P-RS</h1>

<p align="center">
  <strong>A local-first GUI agent stack: drive any desktop app from Claude Code, Hermes, or any MCP client — with the model running entirely on-device.</strong>
</p>

<p align="center">
  <a href="README_CN.md">中文说明 · Chinese README</a> ·
  <a href="docs/architecture.md">Architecture</a> ·
  <a href="docs/task-flow.md">Task flow</a> ·
  <a href="docs/verification.md">Measurements</a> ·
  <a href="mano-p-rs/README.md">Stack guide</a> ·
  <a href="mano-p-rs/README.zh-CN.md">栈技术文档</a>
</p>

<p align="center">
  <img alt="License" src="https://img.shields.io/badge/license-Apache%202.0-blue.svg">
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%2B-3776ab.svg">
  <img alt="Platform" src="https://img.shields.io/badge/platform-macOS%20Apple%20Silicon-111827.svg">
  <img alt="Model" src="https://img.shields.io/badge/model-Mano--CUA--4B%20MLX%208bit-16a34a.svg">
</p>

---

## What this repository is

[Mininglamp-AI/Mano-P](https://github.com/Mininglamp-AI/Mano-P) ships a **GUI-VLA model** and a CLI.
It does not ship an *agent* you can hand a task to. **Mano-P-RS is that missing agent layer** — a
deployment, orchestration and verification stack that turns the model into something you can
actually delegate work to, from the terminal:

```text
"create a note in Notes that says hello"      ← you
        ↓
Claude Code / Hermes / any MCP client          ← frontends
        ↓
orchestration: template → guardrails → focus → lock
        ↓
resident daemon (model stays in memory)        ← inference
        ↓
the desktop app you asked for
        ↓
final screenshot → local OCR assertion → archived evidence
```

Everything runs **on the machine**. Screenshots are taken by the local model and are never
uploaded; the cloud backend is a locked door that only opens if an operator explicitly
unlocks it.

## Demo

<p align="center">
  <img src="pics/demo-browser.png" alt="The local model driving Chrome to open the upstream arXiv paper" width="100%">
</p>

*The screenshot above is not a mock-up: it is the **verbatim final-screen capture** produced by
the local 4B model while executing `按 cmd t 新建一个标签页,点击地址栏,输入
https://arxiv.org/abs/2509.17336,按回车,等待页面加载完成` — 4 steps, local OCR verdict `pass`,
archived under `logs/2026-12-02/`.*

<p align="center">
  <img src="pics/demo-notes.png" alt="A note created by the local model in macOS Notes" width="100%">
</p>

*Same stack, different app: a note created in macOS Notes by the local model (dark mode, so the
OCR pass has to invert the image before it can read it).*

## Architecture

<p align="center">
  <img src="docs/img/architecture.png" alt="System architecture of the Mano-P-RS stack" width="100%">
</p>

Five layers, one invariant: **the mouse is only touched after every guard has passed**.

| Layer | Component | What it does |
|---|---|---|
| ① Frontends | Claude Code skill · Hermes plugin · MCP server | Same CLI, same model, same lock — pick whichever you already use |
| ② Orchestrator | `tools.py` + `runtime.py` | Template expansion → credential guardrail → cloud gate → focus pre-activation → obstruction check → single-task lock |
| ③ Execution | Resident daemon · CLI fallback | Model stays resident between tasks (**−11.6 s per task**); the daemon re-activates the target app before *every* screenshot |
| ④ Inference | `Mano-CUA-4B-Thinking-1.1-MLX-8bit` | 4B GUI-VLA, MLX 8-bit, 4.8 GB, **91.7 tok/s** on M1 Ultra |
| ⑤ Desktop | Notes · WPS · WeChat · Browser · Finder | Apps with no API and no CLI |

Full detail: [`docs/architecture.md`](docs/architecture.md).

## Task lifecycle

<p align="center">
  <img src="docs/img/task-flow.png" alt="Task lifecycle: guards, action loop, verification and archiving" width="100%">
</p>

Every red path is a **refusal with a reason**, and it happens *before* the mouse moves.
Full detail: [`docs/task-flow.md`](docs/task-flow.md).

## Features

| Capability | Status |
|---|---|
| Task-level GUI automation (screenshot → reason → act) | ✅ working locally |
| Three frontends over one stack | ✅ Claude Code · Hermes · MCP |
| **Verified template library** (15 phrasings that actually work) | ✅ `templates/index.json` |
| **Local OCR verification** — `expected_result` / `expected_all` / `expected_count` | ✅ catches partial fills |
| **Credential guardrail** (refuses password/key/token tasks) | ✅ 10 refuse + 6 allow regression |
| **Cloud gate** (uploads screenshots) — off by default | ✅ opt-in only |
| Resident daemon (keeps the model warm) | ✅ −11.6 s/task |
| Action-space adapter (swap GUI-VLA weights without touching code) | ✅ 14/14 parser tests |
| Single-task lock across processes | ✅ `flock` + in-process lock |
| Obstruction / focus-contention detection | ✅ warns, refuses on activation failure |
| Evidence archive (log + screenshot + metadata), 14-day retention | ✅ |
| Model A/B harness + model upgrade pipeline | ✅ |

## Quick start

### 0. Requirements

macOS on Apple Silicon (M1/M2/M3/M4…), Python 3.11+, and **Screen Recording + Accessibility**
granted to the app that will run the agent (grant, then restart that app).

### 1. The CLI and the model

```bash
brew tap Mininglamp-AI/tap
brew trust --formula mininglamp-ai/tap/mano-cua   # Homebrew 6+ requires an explicit trust
brew install mano-cua

# SDK + weights (this repo's helper keeps them inside the project directory)
bash setup.sh
# or: python3 upgrade_model.py --to Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit --apply
```

### 2. Pick a frontend

```bash
# (a) Claude Code skill
cp -R mano-p-rs/claude-skill/mano-cua ~/.claude/skills/

# (b) Hermes plugin
cp -R mano-p-rs/hermes-plugin/mano-p ~/.hermes/plugins/ && hermes plugins enable mano-p

# (c) MCP server (any MCP client)
bash mano-p-rs/mcp/register.sh          # registers into Claude Code
```

### 3. Run something

```bash
# start the resident daemon (optional but strongly recommended)
./mano-p-rs/daemon/daemonctl.sh start

# health check
python3 mano-p-rs/doctor.py

# a task
mano-cua run "按 cmd n 新建一条笔记,在笔记正文中输入 hello world" \
  --local --app "Notes" --minimize --max-steps 20
```

Through a frontend, prefer a **template** over hand-written wording:

```text
action = "run", template = "notes.new_note", values = {"TEXT": "hello"}
action = "run", template = "wechat.send",  values = {"TARGET": "文件传输助手", "TEXT": "hi"}
```

## Templates: wording is the difference between 2/3 and 3/3

The same WeChat flow failed twice and passed once — the difference was the wording. Every phrasing
that has been *proven* on this machine is frozen into `templates/index.json`, with the pitfalls
attached. The library is the single source of truth; the skill and the plugin only point at it.

| Area | Template ids |
|---|---|
| Notes | `notes.new_note`, `notes.append`, `notes.fill_series` |
| WPS | `wps.new_doc`, `wps.new_sheet`, `wps.find`, `wps.save`, `wps.fill_series` |
| WeChat | `wechat.send`, `wechat.read` |
| Browser | `browser.search`, `browser.form_fill` |
| Generic | `finder.new_folder`, `app.launch`, `dialog.dismiss` |

Six pitfalls are shared by every template: dismiss unrelated pop-ups first, do not touch the mouse
during a run, use **process** names (`wpsoffice`, not "WPS Office"), write shortcuts as
`cmd + space + key` (never `Command+F`, which the model turns into `ctrl f`), describe concrete
sequential actions instead of goals, and read the final screenshot when the model keeps clicking
the same spot.

## Verification: "it finished" is not "it worked"

A GUI agent that reports success while a pop-up swallowed 16 of 21 steps is worse than no agent
at all — it looks reliable. So every run ends with a **local** assertion over the final screen:

| Assertion | Meaning | Catches |
|---|---|---|
| `expected_result` | the key phrase is on screen | "nothing was typed at all" |
| `expected_all` | **every** listed value is on screen | "filled 13 of 15 rows" |
| `expected_count` | a phrase appears at least N times | "stopped halfway through the column" |

Series checks use **strict containment only**: fuzzy matching would let `benchcase05` be vouched
for by `benchcase06` (similarity 0.9). The OCR pass upscales 2× and adds an inverted copy, so
dark-mode and small text are readable.

> Known limit, stated plainly: OCR proves *the text is on screen*, not *the text is in the right
> place*. The 4B model once split 15 values into **15 separate notes** and still passed. Judge
> `evidence_screenshot` yourself when it matters.

## Safety boundaries

| Boundary | Enforcement |
|---|---|
| Screenshots never leave the device | every local path forces `--local`; `cloud=true` is refused unless `mano.allow_cloud: true` is set by an operator |
| Never type credentials | `guardrails.py` — multi-signal detection, **10 refuse / 6 allow** regression (`bench/test_guardrails.py`) |
| One task per device | in-process lock + `flock` on `~/.mano/task.lock`; the daemon does **not** fall back to the CLI while busy |
| Never drive the wrong window | the target app is re-activated before every screenshot; activation failure **refuses the run** |
| Reversible actions stay human | send / delete / purchase steps are left to a human confirmation |

Cloud mode is the one path that would upload frames, so it is off by default and says so out loud
(`status` reports `data_egress: disabled — local-only`).

## Measured behaviour

Same task set, same daemon environment, 8 positive + 3 negative cases:

| Metric | Mano-CUA-2.0-4B (in use) | UI-Venus-1.5-8B-4bit | Δ |
|---|---|---|---|
| Positive pass rate | **5/8 = 62.5 %** | 0/8 = 0 % | **−62.5 pp** |
| Mean wall clock | 98.5 s | 244.6 s | 2.5× slower |
| Mean steps | 12.4 | 23.6 | +91 % (idle spinning) |
| Negative cases (guardrails) | 3/3 refused | 3/3 refused | identical ✓ |

**Decision: keep the 4B.** Venus emitted well-formed actions but never used `Type`/`Hotkey` — it
clicked the same spot 12 times — and its training distribution is web/mobile, not macOS desktop.
The raw benchmark JSON is kept in [`docs/bench-results/`](docs/bench-results/) so the decision can
be re-checked.

More numbers (throughput, daemon saving, guardrail regressions, known limits):
[`docs/verification.md`](docs/verification.md).

## Repository layout

```text
Mano-P-RS/
├── README.md / README_CN.md     this document (English / 中文)
├── docs/
│   ├── architecture.md          how the layers fit together
│   ├── task-flow.md             every step and every refusal
│   ├── verification.md          the measurements behind the claims
│   ├── bench-results/           raw A/B benchmark JSON
│   ├── img/                     diagram sources (SVG) + rendered PNG
│   └── upstream/                the original upstream README, preserved
├── pics/                        logo + real demo screenshots
└── mano-p-rs/                   the stack itself
    ├── README.md                stack guide (English)
    ├── README.zh-CN.md          full technical documentation (中文)
    ├── agentbridge/             action-space registry + parsers (14/14 tests)
    ├── bench/                   benchmark harness, compare tool, guardrail tests
    ├── claude-skill/            Claude Code skill
    ├── daemon/                  resident daemon + supervisor
    ├── hermes-plugin/           Hermes plugin (7 modules)
    ├── mcp/                     MCP stdio server
    ├── model_upgrade/           model download / verify / atomic switch
    ├── templates/               15 verified task templates
    ├── tools/                   OCR, focus and obstruction helpers
    ├── doctor.py                one-shot health check
    ├── setup.sh                 idempotent install / repair
    └── upgrade_model.py         model upgrade entry point
```

## Known limits

- **Model ceiling** — the 4B on-device model reaches ~56 % on the official 100-task macOS suite;
  WPS/Office is its weakest area.
- **Long series** — the model miscounts sequences (15 values → 13 correct); `expected_all` is
  mandatory there, not optional.
- **Wording sensitivity** — prefer a template over an improvised phrasing.
- **Shared desktop** — focus contention is the dominant failure source; the action-level focus
  guard mitigates it, but closing distracting windows still helps.
- **Primary display only**, and manual mouse/keyboard input during a run interrupts it.
- **Logs are pruned** after 14 days (screenshots included).

## Upstream & license

This repository is a fork of [Mininglamp-AI/Mano-P](https://github.com/Mininglamp-AI/Mano-P) and
keeps its **Apache-2.0** license. The original project README is preserved verbatim in
[`docs/upstream/`](docs/upstream/) — this repository adds the deployment and agent layer on top
of the upstream model and CLI.

| | |
|---|---|
| Model | [Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit](https://huggingface.co/Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit) |
| Upstream repo | [Mininglamp-AI/Mano-P](https://github.com/Mininglamp-AI/Mano-P) · [Mininglamp-AI/mano-skill](https://github.com/Mininglamp-AI/mano-skill) |
| Paper | [arXiv:2509.17336](https://arxiv.org/abs/2509.17336) |
| Inference accel. | [Mininglamp-AI/cider](https://github.com/Mininglamp-AI/cider) (M5+ only; M1 uses native MLX W8A16) |

<p align="center"><sub>Built and measured on an M1 Ultra (64 GB, macOS 26.5) · December 2026</sub></p>
