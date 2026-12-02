# mano-p-rs · the stack itself

> **EN** — This directory holds the implementation of the Mano-P-RS stack: the orchestrator,
> the resident daemon, the MCP server, the template library, the verification layer and the
> frontends that expose them. For the project story, the architecture and the measurements, read
> the [repository README](../README.md).
> **[中文完整技术文档 →](README.zh-CN.md)**

This is the code that turns the [Mano-CUA](https://github.com/Mininglamp-AI/Mano-P) GUI-VLA model
into something you can hand a task to. The model and the CLI come from upstream; **everything in
this directory is the agent layer on top of them**.

```text
Claude Code skill  ┐
Hermes plugin      ├─► orchestrator ─► resident daemon ─► local 4B VLA ─► desktop app
MCP server        ┘     (guards,      (model resident,      (MLX 8bit)      │
                          templates,     focus guard)                       │
                          locks)                                          ▼
                                                            screenshot ─► OCR assertions ─► archive
```

## Layout

| Path | What it is |
|---|---|
| `hermes-plugin/mano-p/` | The Hermes plugin — 7 modules: `tools` (dispatch + schema), `runtime` (config, subprocess, focus, evidence), `guardrails` (credential refusal), `verify` (OCR assertions), `archive` (run archive + retention), `templates` (library), `plugin.yaml` |
| `claude-skill/mano-cua/` | The Claude Code skill: when to use the stack, how to phrase a task, what the pitfalls are |
| `mcp/` | MCP stdio server (pure standard library JSON-RPC) + an idempotent registration script |
| `daemon/` | Resident daemon + supervisor loop — keeps the model in memory between tasks |
| `agentbridge/` | Action-space registry and parsers, so a different GUI-VLA weight is a config change, not a code change |
| `templates/` | 15 verified task phrasings + the pitfalls each one hits (`index.json` is the single source of truth) |
| `bench/` | Benchmark harness, side-by-side comparison tool, guardrail regression tests |
| `tools/` | Helpers: `ocr.py` (2× upscale + inverted pass), `focus.py` (AppKit focus check), `window_check.py` (z-order + obstruction) |
| `model_upgrade/` | Model download → verify → atomic switch, with automatic backup of `~/.mano/config.json` |
| `doctor.py` | One-shot health check (21 items) |
| `setup.sh` | Idempotent install / repair |
| `upgrade_model.py` | Entry point for the model upgrade pipeline |

## Install

```bash
# 1. upstream CLI
brew tap Mininglamp-AI/tap
brew trust --formula mininglamp-ai/tap/mano-cua
brew install mano-cua

# 2. this stack's SDK + weights
bash setup.sh
#   (or: python3 upgrade_model.py --to Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit --apply)

# 3. pick a frontend
cp -R claude-skill/mano-cua ~/.claude/skills/                                  # Claude Code
cp -R hermes-plugin/mano-p ~/.hermes/plugins/ && hermes plugins enable mano-p  # Hermes
bash mcp/register.sh                                                           # any MCP client
```

Nothing in this tree assumes a particular install location: the scripts locate the project
themselves, and the plugin resolves the project through `$MANO_PROJECT_ROOT`, then through the
CLI's registered model path in `~/.mano/config.json`.

```bash
python3 doctor.py       # exit code 0 = every critical check passed
./daemon/daemonctl.sh start
```

## Using it

```text
# through a frontend — prefer a template over an improvised phrasing
action = "run", template = "notes.new_note", values = {"TEXT": "hello"}
action = "run", template = "wechat.send",  values = {"TARGET": "文件传输助手", "TEXT": "hi"}

# raw CLI
mano-cua run "按 cmd n 新建一条笔记,在笔记正文中输入 hello world" \
  --local --app "Notes" --minimize --max-steps 20
```

Assertions turn "it finished" into "it worked":

| Parameter | Checks |
|---|---|
| `expected_result` | the key phrase is on the final screen |
| `expected_all` | **every** listed value is on the final screen |
| `expected_count` | a phrase appears at least N times |

## Configuration

`~/.hermes/config.yaml`, under the `mano:` section:

| Key | Default | Meaning |
|---|---|---|
| `allow_cloud` | `false` | allow the cloud backend. **Off by default — it uploads every screenshot.** |
| `allow_secret_tasks` | `false` | escape hatch for credential tasks (think twice) |
| `denied_apps` | `1Password`, `钥匙串`, `Keychain Access`, `Bitwarden` | apps the agent refuses to drive |
| `log_retention_days` | `14` | how long `logs/` (with screenshots) is kept |
| `default_max_steps` | `30` | step budget per task (ceiling 100) |
| `timeout_seconds` | `600` | wall-clock budget per task |

`~/.mano/config.json` (owned by the upstream CLI) holds `python-path` and `default-model-path`;
the upgrade pipeline rewrites it atomically and backs it up first.

## Tests

```bash
python3 bench/test_guardrails.py      # 10 refuse + 6 allow  (credential guardrails)
python3 agentbridge/test_parsers.py    # 14/14                (action-space parsers)
python3 bench/run_bench.py --repeat 3  # end-to-end, needs the daemon running
```

## Requirements & caveats

- **macOS on Apple Silicon**, Python 3.11+, and **Screen Recording + Accessibility** granted to
  the app that runs the agent (grant, then restart that app).
- **Primary display only.** Manual mouse/keyboard input during a run interrupts it.
- The 4B model is a *weak* GUI model: ~56 % on the official 100-task macOS suite, and it
  miscounts long series. Templates and `expected_all` exist because of that, not despite it.
- OCR verification proves *the text is on screen*, not *the text is in the right place*.
- One task per device — three frontends share one CLI, one model and one lock.

## License

Apache-2.0, inherited from the upstream project. Model weights carry their own license
([Apache-2.0](https://huggingface.co/Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit)).
