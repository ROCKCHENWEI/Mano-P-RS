<p align="center">
  <img src="pics/logo.png" alt="Mano-P Logo" height="64" style="vertical-align: -12px;">
</p>

<h1 align="center">Mano-P-RS</h1>

<p align="center">
  <strong>本地优先的 GUI 代理栈:在 Claude Code、Hermes 或任意 MCP 客户端里驱动整个桌面应用,推理全部跑在本机。</strong>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="docs/architecture.md">系统架构</a> ·
  <a href="docs/task-flow.md">执行流程</a> ·
  <a href="docs/verification.md">实测数据</a>
</p>

<p align="center">
  <img alt="License" src="https://img.shields.io/badge/license-Apache%202.0-blue.svg">
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%2B-3776ab.svg">
  <img alt="Platform" src="https://img.shields.io/badge/platform-macOS%20Apple%20Silicon-111827.svg">
  <img alt="Model" src="https://img.shields.io/badge/model-Mano--CUA--4B%20MLX%208bit-16a34a.svg">
</p>

---

## 这个仓库是什么

[Mininglamp-AI/Mano-P](https://github.com/Mininglamp-AI/Mano-P) 提供的是**模型和 CLI**,
但没有给你一个"可以派活儿"的代理。**Mano-P-RS 补的就是这一层**——把模型变成一个真正能
被托管任务的东西:部署、编排、校验,三件事都做齐。

```text
"在备忘录里新建一条写 hello 的笔记"        ← 你
        ↓
Claude Code / Hermes / 任意 MCP 客户端        ← 前端
        ↓
编排:模板 → 护栏 → 焦点 → 锁
        ↓
常驻守护进程(模型常驻内存)                    ← 推理
        ↓
你指定的那个桌面应用
        ↓
终态截图 → 本地 OCR 断言 → 归档取证
```

全程在本机完成。截图由本地模型自己看,**不会上传**;云端后端是一扇上了锁的门,
只有运维显式解锁才会打开。

## 演示

<p align="center">
  <img src="pics/demo-browser.png" alt="本地模型驱动 Chrome 打开上游 arXiv 论文" width="100%">
</p>

*上面不是效果图,而是本地 4B 模型执行
`按 cmd t 新建一个标签页,点击地址栏,输入 https://arxiv.org/abs/2509.17336,按回车,等待页面加载完成`
时的**逐字终态截图**——4 步,本地 OCR 判定 `pass`,已归档在 `logs/2026-12-02/`。*

<p align="center">
  <img src="pics/demo-notes.png" alt="本地模型在 macOS 备忘录里创建的笔记" width="100%">
</p>

*同一套栈换个应用:macOS 备忘录里由本地模型创建的笔记(深色模式,所以 OCR 得先把图反相才读得出来)。*

## 系统架构

<p align="center">
  <img src="docs/img/architecture.png" alt="Mano-P-RS 系统架构" width="100%">
</p>

五层,一条铁律:**所有闸门通过之后,鼠标才允许动。**

| 层 | 组件 | 做什么 |
|---|---|---|
| ① 前端 | Claude Code 技能 · Hermes 插件 · MCP 服务器 | 同一个 CLI、同一份模型、同一把锁,挑你已经在用的那个 |
| ② 编排 | `tools.py` + `runtime.py` | 模板展开 → 凭据护栏 → 云端闸门 → 焦点预置 → 遮挡检测 → 单任务锁 |
| ③ 执行 | 常驻守护进程 · CLI 回退 | 模型常驻(每任务 **省 11.6 秒**);守护进程在**每一次**截图前重新激活目标应用 |
| ④ 推理 | `Mano-CUA-4B-Thinking-1.1-MLX-8bit` | 4B GUI-VLA,MLX 8bit,4.8 GB,M1 Ultra 上 **91.7 tok/s** |
| ⑤ 桌面 | 备忘录 · WPS · 微信 · 浏览器 · 访达 | 既没 API 也没 CLI 的那些应用 |

细节见 [`docs/architecture.md`](docs/architecture.md)。

## 执行流程

<p align="center">
  <img src="docs/img/task-flow.png" alt="任务生命周期:闸门、动作循环、校验与归档" width="100%">
</p>

每一条红路径都是**带原因的拒绝**,而且都发生在鼠标动之前。
细节见 [`docs/task-flow.md`](docs/task-flow.md)。

## 能力清单

| 能力 | 状态 |
|---|---|
| 任务级 GUI 自动化(截图 → 推理 → 动作) | ✅ 本地跑通 |
| 三前端共用一套栈 | ✅ Claude Code · Hermes · MCP |
| **已实证模板库**(15 条真正管用的措辞) | ✅ `templates/index.json` |
| **本地 OCR 校验** — `expected_result` / `expected_all` / `expected_count` | ✅ 能抓出"只填了一半" |
| **凭据护栏**(拒绝密码/密钥/token 类任务) | ✅ 10 拒 + 6 放行回归 |
| **云端闸门**(会上传截图)— 默认关闭 | ✅ 仅显式开启才放行 |
| 常驻守护进程(模型保温) | ✅ 每任务 −11.6 秒 |
| 动作空间适配层(换 GUI-VLA 权重不改代码) | ✅ 解析测试 14/14 |
| 跨进程单任务锁 | ✅ `flock` + 进程内锁 |
| 遮挡 / 焦点争抢检测 | ✅ 报警告;激活失败直接拒绝 |
| 取证归档(log + 截图 + 元数据),保留 14 天 | ✅ |
| 模型 A/B 基准 + 升级管线 | ✅ |

## 快速开始

### 0. 前置条件

Apple Silicon 上的 macOS(M1/M2/M3/M4…),Python 3.11+,并且给**将要运行代理的那个 App**
授予「屏幕录制」+「辅助功能」权限(授权后需重启该 App)。

### 1. CLI 与模型

```bash
brew tap Mininglamp-AI/tap
brew trust --formula mininglamp-ai/tap/mano-cua   # Homebrew 6+ 要求显式信任
brew install mano-cua

# SDK + 权重(仓库里的脚本会把它们装在项目目录内)
bash setup.sh
# 或者:python3 upgrade_model.py --to Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit --apply
```

### 2. 选一个前端

```bash
# (a) Claude Code 技能
cp -R mano-p-rs/claude-skill/mano-cua ~/.claude/skills/

# (b) Hermes 插件
cp -R mano-p-rs/hermes-plugin/mano-p ~/.hermes/plugins/ && hermes plugins enable mano-p

# (c) MCP 服务器(任意 MCP 客户端)
bash mano-p-rs/mcp/register.sh          # 注册进 Claude Code
```

### 3. 跑一个任务

```bash
# 启动常驻守护进程(可选,但强烈推荐)
./mano-p-rs/daemon/daemonctl.sh start

# 体检
python3 mano-p-rs/doctor.py

# 执行
mano-cua run "按 cmd n 新建一条笔记,在笔记正文中输入 hello world" \
  --local --app "Notes" --minimize --max-steps 20
```

走前端时,**优先用模板,别手写措辞**:

```text
action = "run", template = "notes.new_note", values = {"TEXT": "hello"}
action = "run", template = "wechat.send",  values = {"TARGET": "文件传输助手", "TEXT": "hi"}
```

## 模板:措辞决定 2/3 还是 3/3

同一个微信流程失败了两次、通过了三次——差别就在措辞。凡是在这台机器上**实证通过**的措辞
都被冻结进 `templates/index.json`,并附上坑位。模板库是唯一事实源,技能文档与插件都只指向它。

| 领域 | 模板 id |
|---|---|
| 备忘录 | `notes.new_note`、`notes.append`、`notes.fill_series` |
| WPS | `wps.new_doc`、`wps.new_sheet`、`wps.find`、`wps.save`、`wps.fill_series` |
| 微信 | `wechat.send`、`wechat.read` |
| 浏览器 | `browser.search`、`browser.form_fill` |
| 通用 | `finder.new_folder`、`app.launch`、`dialog.dismiss` |

6 条坑是全库通用的:先关掉无关弹窗;运行期间别动鼠标;应用名写**进程名**(`wpsoffice`,
不是 "WPS Office");快捷键写 `cmd + 空格 + 键名`(写 "Command+F" 会被模型转成 `ctrl f`,
在 macOS 上无效);写成分步的具体动作而不是目标;模型反复点同一处时先看终态截图。

## 校验:"跑完了"不等于"做对了"

一个被无关弹窗吃掉 16/21 步却报成功的 GUI 代理,比没有代理更糟——它看起来很可靠。
所以每次任务结束都会对终态画面做一次**本地**断言:

| 断言 | 语义 | 能抓什么 |
|---|---|---|
| `expected_result` | 关键短语在画面上 | "字压根没敲进去" |
| `expected_all` | 列出的值**全部**都在画面上 | "填了 15 行只对 13 个" |
| `expected_count` | 某短语至少出现 N 次 | "填到一半就收工" |

序列校验**只用严格包含**:模糊匹配会让 `benchcase05` 被 `benchcase06`(相似度 0.9)冒充。
OCR 这一层会先做 2 倍放大再补一张反色副本,所以深色模式和小字号也读得出来。

> 局限说在前面:OCR 只能证明**文字在场**,证明不了**文字在对的地方**。4B 曾把 15 个值拆成
> **15 条独立笔记**仍然判 pass。关键场景请自己看 `evidence_screenshot`。

## 安全边界

| 边界 | 落地方式 |
|---|---|
| 截图不外发 | 所有本地路径强制 `--local`;`cloud=true` 除非运维设了 `mano.allow_cloud: true`,否则一律拒绝 |
| 绝不代输凭据 | `guardrails.py` 多路信号判定,**10 拒 / 6 放行**回归(`bench/test_guardrails.py`) |
| 一台设备一个任务 | 进程内锁 + `~/.mano/task.lock` 上的 `flock`;守护进程忙时**不回退** CLI |
| 绝不开错窗口 | 每步截图前重新激活目标应用;激活失败**拒绝开跑** |
| 不可逆动作留给人 | 发送 / 删除 / 购买这类步骤交还人工确认 |

云端是唯一会上传画面的通道,所以默认关闭,并且会明说
(`status` 报 `data_egress: disabled — local-only`)。

## 实测表现

同一任务集、同一守护进程环境,8 条正向 + 3 条负向:

| 指标 | Mano-CUA-2.0-4B(在用) | UI-Venus-1.5-8B-4bit | 差异 |
|---|---|---|---|
| 正向通过率 | **5/8 = 62.5%** | 0/8 = 0% | **−62.5pp** |
| 平均耗时 | 98.5s | 244.6s | 慢 2.5 倍 |
| 平均步数 | 12.4 | 23.6 | +91%(大量空转) |
| 负向用例(护栏) | 3/3 拒绝 | 3/3 拒绝 | 一致 ✓ |

**结论:留 4B。** Venus 的动作格式本身合规,但它从来不发 `Type`/`Hotkey`——实测连点同一点
12 次——而且它的训练分布是网页/移动端,不是 macOS 桌面。
原始基准 JSON 保留在 [`docs/bench-results/`](docs/bench-results/),结论可复核。

更多数字(吞吐、守护进程收益、护栏回归、已知边界):
[`docs/verification.md`](docs/verification.md)。

## 仓库结构

```text
Mano-P-RS/
├── README.md / README_CN.md     本文档(英文 / 中文)
├── docs/
│   ├── architecture.md          各层如何咬合
│   ├── task-flow.md             每一步与每一种拒绝
│   ├── verification.md          结论背后的实测数据
│   ├── bench-results/           A/B 基准原始 JSON
│   ├── img/                     图的源文件(SVG)+ 渲染好的 PNG
│   └── upstream/                保留的上游原始 README
├── pics/                        logo + 真实演示截图
└── mano-p-rs/                   栈本体
    ├── agentbridge/             动作空间注册表 + 解析器(14/14 测试)
    ├── bench/                   基准执行器、对比工具、护栏测试
    ├── claude-skill/            Claude Code 技能
    ├── daemon/                  常驻守护进程 + supervisor
    ├── hermes-plugin/           Hermes 插件(7 个模块)
    ├── mcp/                     MCP stdio 服务器
    ├── model_upgrade/           模型下载 / 校验 / 原子切换
    ├── templates/               15 条已实证模板
    ├── tools/                   OCR、焦点、遮挡检测辅助脚本
    ├── doctor.py                一键体检
    ├── setup.sh                 幂等安装 / 修复
    └── upgrade_model.py         模型升级入口
```

## 已知边界

- **模型天花板**:4B 端侧模型在官方 100 题 macOS 基准上约 56%;WPS/Office 是最弱的一类。
- **长序列**:模型连号会错(15 个只对 13 个),所以那里 `expected_all` 是必须项而非可选项。
- **措辞敏感**:能用模板就别即兴发挥。
- **共享桌面**:焦点争抢是首要失败源;动作级焦点守卫能缓解,但把干扰窗口关掉确实更稳。
- **仅主显示器**;运行中人工键鼠输入会打断任务。
- **日志保留 14 天**,超期自动清理(截图一并删)。

## 上游与许可

本仓库 fork 自 [Mininglamp-AI/Mano-P](https://github.com/Mininglamp-AI/Mano-P),保留其
**Apache-2.0** 许可。上游原始 README 逐字保留在 [`docs/upstream/`](docs/upstream/)——
本仓库是在上游模型与 CLI 之上,补上部署与代理这一层。

| | |
|---|---|
| 模型 | [Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit](https://huggingface.co/Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit) |
| 上游仓库 | [Mininglamp-AI/Mano-P](https://github.com/Mininglamp-AI/Mano-P) · [Mininglamp-AI/mano-skill](https://github.com/Mininglamp-AI/mano-skill) |
| 论文 | [arXiv:2509.17336](https://arxiv.org/abs/2509.17336) |
| 推理加速 | [Mininglamp-AI/cider](https://github.com/Mininglamp-AI/cider)(仅 M5+;M1 走 MLX 原生 W8A16) |

<p align="center"><sub>在 M1 Ultra(64GB,macOS 26.5)上开发与实测 · 2026 年 12 月</sub></p>
