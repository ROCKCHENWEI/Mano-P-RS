# 系统架构 / Architecture

> **EN summary** — Five layers: three frontends → one orchestrator → two execution backends →
> one on-device model → the desktop. Two invariants hold the design together: **the mouse is
> only touched after every guard passes**, and **no code path can move a frame off the device
> unless an operator explicitly unlocked the cloud backend**.

![架构图](../docs/img/architecture.png)

---

## ① 前端 / Frontends

三个前端,**零重复实现**:都只是把一次调用翻译成插件的 `handle_mano_p(args)`。

| 前端 | 位置 | 形态 |
|---|---|---|
| Claude Code 技能 | `~/.claude/skills/mano-cua/SKILL.md` | 一份给模型看的操作手册 + 命令模板 |
| Hermes 插件 | `~/.hermes/plugins/mano-p/` | `plugin.yaml` + 7 个 Python 模块 |
| MCP 服务器 | `mano-p-rs/mcp/mano_mcp_server.py` | 纯标准库 JSON-RPC over stdio,任意 MCP 客户端可接 |

它们共用同一个 CLI、同一份模型、同一个任务锁。因此**同一台设备上不能同时派 GUI 任务**——
两个 agent 会互相抢鼠标。MCP 服务器自己也带了一层凭据预检,但**权威规则在插件里**:
插件在展开模板之后、动鼠标之前,一定会再跑一次护栏。

## ② 编排 / Orchestrator

`tools.py` 是入口,`runtime.py` 是基础设施。这一层的职责只有一句话:**把一次调用变成一次
安全的、可验证的执行**。

执行顺序(顺序本身就是安全属性):

1. **平台检查** — 非 macOS 直接拒绝。
2. **模板展开** — `template` + `values` → 任务文本 + 断言;缺占位值即报错,
   不产出"没法校验的任务"。
3. **参数互斥** — `task` 与 `template` 二选一;`app` 与 `url` 二选一。
4. **凭据护栏** — 见下文「安全边界」。
5. **云端闸门** — `cloud=true` 默认拒绝。
6. **焦点预置** — 激活目标 App 并**校验它真的在前台**;失败则拒绝开跑。
7. **遮挡检测** — 读窗口 z 序与 AX frontmost,只报警告不拒绝
   (CG z 序与实际渲染可能不一致,曾误报)。
8. **单任务锁** — 进程内锁 + `~/.mano/task.lock` 上的跨进程 `flock`。
9. **执行** — 守护进程优先,不可用则回退 CLI。
10. **取证与判定** — 终态截图 → OCR 断言 → 归档 → 返回。

### 关键模块

| 文件 | 职责 |
|---|---|
| `tools.py` | 调度、参数校验、结果组装、schema(发给模型看的那份) |
| `runtime.py` | 配置、子进程、焦点、证据、诊断 |
| `guardrails.py` | 凭据检测与拒绝 |
| `verify.py` | 本地 OCR 与三种断言 |
| `archive.py` | 归档 + 日志保留期清理 |
| `templates.py` | 模板库读写与展开 |

## ③ 执行 / Execution

### 常驻守护进程(推荐)

`mano-cua` 每次调用都要重新导入 `mlx_vlm` 并加载 4.8GB 权重。守护进程把它常驻:

| 路径 | 单任务墙钟 |
|---|---|
| 常驻 daemon | **5.0 s** |
| 每次重载(CLI) | 16.6 s |
| 净收益 | **约 11.6 s / 任务** |

守护进程复用上游 `visual.agents.local.LocalAgent` 与 `visual.model.task_model.TaskModel`,
通过 Unix socket `~/.mano/daemon.sock` 以 JSON 行协议通信。**它额外装了一道焦点守卫**:
monkey-patch `screenshot_to_bytes` 与 `run_one`,让**每一步截图之前**都重新激活目标应用——
共享桌面上这是最有效的单一修复。

supervisor 循环会在 daemon 异常退出后自动重启(实测 `kill -9` 后约 10 秒恢复);
守护进程不在或不可用时插件自动回退到 CLI,功能不受影响。

> ⚠️ 守护进程继承**启动它的那个 App** 的 TCC 身份。若它报
> `CoreGraphics.CGWindowListCreateImage() failed`,说明启动它的终端没有屏幕录制授权,
> 在有授权的终端里 `daemonctl.sh restart` 即可。

### CLI 回退

`mano-cua run "<任务>" --local --minimize --max-steps N`。**永远带 `--local`**。
守护进程正在忙时**不回退**——两个进程同时操作鼠标比失败更糟。

## ④ 推理 / Inference

| 项 | 值 |
|---|---|
| 权重 | `Mano-CUA-4B-Thinking-1.1-MLX-8bit`(4.8 GB,Apache-2.0) |
| 架构 | `Qwen3VLForConditionalGeneration` / `model_type: qwen3_vl` |
| 推理栈 | `mlx-vlm` 0.7.6 + Cider 0.8.0(Cider 的 INT8 内核**仅 M5+**,M1 走 MLX 原生 W8A16) |
| 实测吞吐 | 91.7 tok/s(M1 Ultra,峰值约 6.5 GB 内存) |
| 坐标契约 | 0–1000 归一化 `(x,y)`,包在 `<\|box_start\|>…<\|box_end\|>` 里 |
| 输出格式 | `<think>` / `<action_desp>` / `<action>` 三段式 |

### 动作空间适配层 `agentbridge/`

把「模型输出格式」从上游硬编码里解耦,使换权重成为**配置项**而不是改代码:

- 注册表 `AGENT_SPACES = {"mano": …, "venus": …}`,经 `~/.mano/config.json` 的 `agent-space` 切换;
- 每个注册项声明 system prompt、`<action>` 解析器、坐标归一化规则;
- **解析失败显式抛异常**,并把模型原文写进 `~/.mano/raw_responses.jsonl`——
  **禁止静默降级为 `[0,0]`**。上游 `_parse_box` 匹配失败会返回 `[0,0]`,
  也就是"静默点屏幕左上角且不报错"。Venus 规格里"元素缺失"用 `[-1,-1]` 表示,
  换算后恰好就是 `[0,0]`,所以适配层显式拦截它。

解析测试 14/14 绿(`agentbridge/test_parsers.py`)。

## ⑤ 桌面 / Desktop

目标应用由插件**先激活再截图**,模型只面对它要操作的那个窗口。
支持的应用没有 API 也没 CLI:备忘录、WPS、微信、浏览器、访达、系统设置。

坐标契约是**权重侧约定**:上游按 `SCREEN_SCALE_WIDTH/HEIGHT = 1280/720` 换算,
所以模型看的是 1280×720 的画面,而实际屏幕是 2560×1440。

## ⑥ 校验与取证 / Verify & Evidence

这条旁路是本仓库与"直接跑个 CLI"的根本差别。详见
[`task-flow.md`](task-flow.md) 与 [`verification.md`](verification.md)。

## 边界与不变量

| 不变量 | 由谁保证 |
|---|---|
| 截图不外发 | `runtime._execute_task` 本地路径强制 `--local`;云端需显式授权 |
| 不代输凭据 | `guardrails._guard_task`,双向回归 |
| 不开错窗口 | 焦点预置 + 每步重新激活 + 激活失败拒绝 |
| 不并行抢鼠标 | 进程内锁 + 跨进程 `flock` |
| 失败可复盘 | 归档 log + 终态截图 + 元数据 + 步级诊断 |
| 换权重不改代码 | `agentbridge` 注册表 + 配置项 |
