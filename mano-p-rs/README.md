# Mano-P · 本地 GUI 自动化栈

在 **Apple Silicon(M1 Ultra / 64GB)** 上完全本地运行的桌面 GUI 代理：**Mano-CUA-4B-Thinking-1.1-MLX-8bit**(4B,MLX 8bit)+ **mano-cua** CLI + **Cider** 推理加速底座,面向 **Claude Code** 与 **Hermes** 两个 agent 前端提供"任务级"桌面操作能力。

三个前端共用**同一个本地 CLI、同一份模型、同一个单任务锁**——同一台设备上不要同时派 GUI 任务(见 §9)。

> 推理全部在本机完成,**截图与任务描述零外发**。

---

## 1. 它能做什么

| 能力 | 说明 | 状态 |
|---|---|---|
| 任务级 GUI 自动化 | 给出完整子任务,本地 VLA 自主跑完"截图→推理→点击/输入"循环 | ✅ 实测通过 |
| 浏览器操作 | 打开/搜索/点击/填表,复用浏览器登录态 | ✅ 实测通过(搜索+点开结果) |
| 桌面应用操作 | 备忘录/Finder/微信/WPS 等无 API 应用 | ✅ 备忘录实测通过;微信待验证 |
| **分步模板库** | 15 条"已实证通过"的任务措辞 + 坑位,`template` 参数一步到位 | ✅ 扩充到 15 条,实测通过 |
| 结果校验 | 任务结束后 OCR 终态截图,判定预期是否达成 | ✅ 实测通过(预期对→pass / 预期错→fail) |
| **完整性断言** | `expected_all`(全部值在场)/ `expected_count`(出现≥N 次) | ✅ 实测通过(抓"只填了 13/15") |
| 失败步级诊断 | 失败时回传卡在第几步、最后动作、推理摘要 | ✅ 实测立功(agent 据此自主改用点击而非快捷键) |
| 终态取证 | 成功/失败均留终态截图 + 完整日志 | ✅ 已归档到 `logs/`(默认保留 14 天) |
| MCP 封装 | 纯标准库 MCP 服务器,任意 MCP 客户端可调用 | ✅ 协议冒烟 + status 实测通过 |

**架构分工**

```
Claude Code (技能)  ┐
MCP 客户端 (任意)    ├─► mano-cua run "<任务>" --local ─► 本地 4B VLA ─► 桌面软件
Hermes (插件)       ┘        │                                  ▲
                            ├─ 焦点预置 (AppleScript activate)      │
                            ├─ 结果校验 (OCR + 关键词匹配)          │
                            └─ 归档 (log/png/json) ──────────────┘
```

---

## 2. 目录布局

```
mano-P/
├── Model/
│   └── Mano-CUA-4B-Thinking-1.1-MLX-8bit/       4.8 GB 权重(在用)
├── venv/                                        推理环境(mlx-vlm + torch + cider)
├── tessdata/                                    tesseract 中文/英文语言包
├── templates/index.json                         分步模板库(15 条,唯一事实源)
├── templates/_verified.jsonl                    成功任务自动回写的措辞语料
├── logs/<日期>/<时间戳>-<任务>.{log,png,json}    任务归档(自动清理,默认 14 天)
├── tools/                                       ocr.py / window_check.py / focus.py
├── agentbridge/                                 动作空间适配层(mano / venus 解析器)
│   └── test_parsers.py                          动作空间解析单测(14/14 绿)
├── bench/                                       回归基准集 + 对比工具
│   ├── tasks.json                               11 条(8 正向 + 3 负向)
│   ├── run_bench.py                             走插件真实链路,带 daemon 预检
│   ├── compare.py                               两个模型结果的并排对比
│   └── test_guardrails.py                       凭据守卫回归(10 拒 + 6 放行)
├── mcp/mano_mcp_server.py                       MCP 服务器(纯标准库,JSON-RPC over stdio)
├── mcp/register.sh                              把 MCP 服务器注册进 Claude Code(幂等)
├── doctor.py                                    一键体检(21 项)
├── setup.sh                                     幂等安装/修复脚本
├── upgrade_model.py                             模型升级管线入口(薄壳,只负责重入 venv + 转发)
├── model_upgrade/                               升级管线实现
│   ├── hub.py                                   Hub 查询(镜像/超时/降级)
│   ├── local.py                                 本地模型目录 + ~/.mano/config.json 原子写
│   └── cli.py                                   参数解析与命令
└── .gitignore
```

**目录外的两处(不可移动)**

| 位置 | 内容 | 原因 |
|---|---|---|
| `~/.mano/config.json` | `python-path` / `default-model-path` 注册表 | CLI 源码硬编码读此路径 |
| `/opt/homebrew/Cellar/mano-cua/` | CLI 本体 | brew 管辖 |

**前端入口**

| 前端 | 位置 |
|---|---|
| Hermes 插件 | `~/Documents/Coding/hermes/plugins/mano-p/`(`hermes plugins enable mano-p`) |
| Claude Code 技能 | `~/.claude/skills/mano-cua/SKILL.md` |
| MCP 服务器 | `~/Documents/Coding/mano-P/mcp/mano_mcp_server.py`(见 §9) |

---

## 3. 快速开始

```bash
# 一键安装/修复(幂等,可重复执行)
bash ~/Documents/Coding/mano-P/setup.sh

# 体检
python3 ~/Documents/Coding/mano-P/doctor.py          # 退出码 0 = 全部关键项通过

# 冒烟(注意:期间接管键鼠,勿手动操作)
mano-cua run "点击菜单栏的文件菜单,点击新建笔记,然后输入 hello world" \
  --local --app "Notes" --minimize --max-steps 20
```

**权限(硬前提)**:系统设置 → 隐私与安全性 → **屏幕录制** + **辅助功能** → 授予运行 agent 的终端 App;屏幕录制授权后需重启该 App。

**三个前端**

```bash
# Claude Code:直接说"用 mano 在备忘录新建一条笔记…"或 /mano-cua
# Hermes:
hermes -t mano_p -z "用 mano 工具在备忘录新建一条笔记,内容 hello"
# 任意 MCP 客户端(见 §9):
bash ~/Documents/Coding/mano-P/mcp/register.sh
```

⚠️ 三个前端共用 CLI 的单任务锁,**不要同时派 GUI 任务**。

---

## 4. 任务描述决定成败

本地模型对**显式分步**的遵循远好于模糊目标:

```bash
# ✅ 好:逐步、可执行
mano-cua run "点击页面中间的搜索框,输入 python 教程,点击百度一下搜索按钮,
              等结果出来后点击第一条搜索结果的标题" --local --url https://www.baidu.com

# ❌ 差:目标性描述,模型需要自行规划
mano-cua run "在百度上搜 python" --local --url https://www.baidu.com
```

### 4.1 优先用模板,别手写措辞

措辞是本系统最大的敏感点(同一微信流程 3 次:失败→失败→通过)。已实证通过的措辞
固化在**模板库**里,三个前端共用同一份(`templates/index.json`,唯一事实源):

```bash
# Hermes / MCP:传 template + values,不要传 task
action="run", template="notes.new_note", values={"TEXT": "hello"}
action="run", template="wechat.send", values={"TARGET": "文件传输助手", "TEXT": "hi"}

# 只给了 app 没给 task 时,插件会回一句提示,列出该 app 的候选模板 id
```

| 分类 | 模板 id |
|---|---|
| 备忘录 | `notes.new_note`、`notes.append`、`notes.fill_series` |
| WPS | `wps.new_doc`、`wps.new_sheet`、`wps.find`、`wps.save`、`wps.fill_series` |
| 微信 | `wechat.send`、`wechat.read` |
| 浏览器 | `browser.search`、`browser.form_fill` |
| 通用 | `finder.new_folder`、`app.launch`、`dialog.dismiss` |

每条模板都带 `pitfalls`(已知坑位),其中 6 条是全库通用坑(弹窗遮挡、运行期间别动鼠标、
应用名写进程名、快捷键写 `cmd + 空格 + 键名`、写成具体分步动作、模型空转时先看终态截图)。
`expected_all` / `expected_count` 也会随模板一起带出,填表类任务因此自动获得完整性校验。

---

## 5. 结果校验(expected_result / expected_all / expected_count)

插件自带**本地 OCR 校验**(tesseract chi_sim+eng):任务结束抓终态截图 → OCR → 关键词匹配。

| 参数 | 判定语义 | 能抓住什么 |
|---|---|---|
| `expected_result` | 提取出的关键短语在画面上 | "文字完全没出现" |
| `expected_all` | **每一个**列出的值都必须在画面上 | "填了 15 行只对 13 个" |
| `expected_count` | 某短语至少出现 N 次 | "只填了一半就收工" |

| verdict | 含义 | success |
|---|---|---|
| `pass` | 预期文字出现在画面上 | true |
| `fail` | 预期文字**未**出现 | **false**(任务跑完但结果不符) |
| `uncertain` | 预期不可文本化 / OCR 不可用 | true,需调用方读 `evidence_screenshot` 终审 |

**短语抽取**:期望串会被切成片段,优先取"连续的中英文/数字片段"整体,其次取最长的单个片段。
所以"备忘录中有一条内容为 mano template smoke 1127 的新笔记"校验的是**整串**,不是某个单词。

**序列校验只用严格包含**:模糊匹配(0.75)会让 "benchcase05" 被 "benchcase06" 冒充,
所以 `expected_all` 走严格包含;模糊匹配只留给短短语兜底。

> CLI 自带的 `--expected-result` 评测**只在云端生效**,本地是空转;上面这套是插件自己实现的。
> 本地模型是 GUI 动作模型,问它"是否满足"它会回 `<action>` 指令——**不能拿它当裁判**。

⚠️ **OCR 只证明"文字在场",不证明"结构正确"**:实测 4B 曾把 15 个值拆成 **15 条独立笔记**
仍被判 pass。`expected_all` 解决"少填",不解决"填错地方"——结构仍需人工/agent 看终态截图。

---

## 6. 已知边界

- **模型天花板**:4B 端侧模型真机通过率约 56%(官方 100 题基准);浏览器类 ~68-74%,模糊描述 ~30%,WPS/Office 最弱;
- **长序列计数**:4B 连号会错(实测 15 个只对 13 个)→ 必须用 `expected_all` 逐项校验;
- **桌面焦点**:多窗口/全屏应用会抢焦点 → 插件已做 AppleScript 预激活 + 每步截图前重新激活,仍建议先关掉干扰窗口;
- **单任务串行**:每台设备同时只能跑一个任务(插件内锁 + `~/.mano/task.lock` 跨进程锁);
- **仅主显示器**;运行中人工键鼠输入会中断任务;
- **OCR 判定**只覆盖"文字是否可见",语义与结构判定交给调用方 agent;
- **凭据任务被拒**:任务文本含密码/密钥/API key 会直接拒绝执行(插件与 MCP 共用同一套守卫,
  `bench/test_guardrails.py` 锁住 10 拒 / 6 放行两类用例);
- **云端默认关闭**:`cloud=true` 会被拒绝,除非运维在 `~/.hermes/config.yaml` 里显式写
  `mano.allow_cloud: true`——云端会把每一帧截图上传到 mano.mininglamp.com;
- **日志保留 14 天**:`logs/<日期>/` 目录超过保留期会被清理(`mano.log_retention_days` 可调),
  归档里的截图也一并删。

---

## 7. 故障排查

| 症状 | 原因与处理 |
|---|---|
| `Local mode is not ready` | `doctor.py` 定位是 sdk 还是 model;`install-sdk` 后需重指 `python-path` 回本项目 venv |
| 截图为黑/空 | 未授屏幕录制,或授权后未重启终端 App |
| 看得见但点不动 | 未授辅助功能 |
| 任务起步即停 | 残留 `~/.mano/stop.flag`(插件会自动清理) |
| 跑满步数仍未完成 | 焦点被抢/描述不够分步 → 先 `osascript` 激活目标 App,再拆细任务 |
| `CoreGraphics.CGWindowListCreateImage() failed` | 常驻守护进程启动时所在终端没有**屏幕录制**授权 → 在有授权的终端里 `daemonctl.sh restart`(守护进程会继承启动它的 App 的 TCC 身份) |
| 报 `No module named 'mlx_lm'` | 补装:`venv/bin/pip install mlx-lm` |

---

## 8. 模型升级

`upgrade_model.py` 把"跟进官方新模型"从手工操作变成可重复、可回滚的脚本:
**查询候选 → 下载 → 校验 → 原子切换**。

```bash
# 1. 看官方有哪些 MLX-8bit 版本 + 本机是否已经有
python3 ~/Documents/Coding/mano-P/upgrade_model.py --list

# 2. 演练:显示将要做什么,不下载、不改配置(默认行为)
python3 ~/Documents/Coding/mano-P/upgrade_model.py --to Mininglamp-2718/Mano-CUA-2.0-4B-MLX-8bit

# 3. 执行:下载 + 校验 + 原子切换 ~/.mano/config.json
python3 ~/Documents/Coding/mano-P/upgrade_model.py --to Mininglamp-2718/Mano-CUA-2.0-4B-MLX-8bit --apply

# 4. 体检(切换后建议跑一次)
python3 ~/Documents/Coding/mano-P/doctor.py
```

| 参数 | 作用 |
|---|---|
| `--list` | 列出 `Mininglamp-2718` 下所有 `Mano-CUA-*-MLX-8bit` 仓库 + 本地状态(在用 / 已下载 / 内容一致) |
| `--to <repo_id>` | 指定目标仓库(只接受 MLX-8bit 命名) |
| `--dry-run` | 只演练,**默认行为** |
| `--apply` | 真正下载权重并切换配置 |
| `--endpoint <url>` | 覆盖镜像地址(默认取 `HF_ENDPOINT`,未设置则 `https://hf-mirror.com`) |

退出码:`0` 成功 / `1` 失败 / `2` 参数错误。HF API 不可达时脚本不会崩,会打印真实报错并降级为"手动指定仓库 ID"。

### 代码结构

入口 `upgrade_model.py` 是薄壳(只做两件事:把项目 venv 里的 `huggingface_hub` 用起来、转发到 `cli.main()`),
实现拆在 `model_upgrade/` 包里:

| 文件 | 职责 |
|---|---|
| `model_upgrade/__init__.py` | 部署路径常量(`Model/`、`venv/`、`~/.mano/config.json`)与 `human_bytes` |
| `model_upgrade/hub.py` | Hub 查询:镜像端点、HfApi + urllib 双后端、45s 调用超时、429 退避 |
| `model_upgrade/local.py` | 本地模型目录校验、`~/.mano/config.json` 备份与原子写、`hf download` 调用 |
| `model_upgrade/cli.py` | 参数解析、`--list` / `--to` 命令、升级计划与切换 |

命令行用法与行为完全不变;想直接调用内部接口可以从 `model_upgrade.cli` 导入。

### 两个必须知道的陷阱

**陷阱A:官方已弃用 `Mininglamp-2718/Mano-P`**

该仓库 README 顶部带 deprecated 提示,但 `mano-cua install-model` 仍然默认指向它。
脚本会直接拒绝这个仓库 ID(退出码 2),只接受 `Mano-CUA-<版本>-MLX-8bit`。

**陷阱B:`mano-cua install-sdk` 会覆写 `python-path`**

`install-sdk` 会重建 `~/.mano/venv`,同时把 `~/.mano/config.json` 的 `python-path`
覆写回 `~/.mano/venv/bin/python3`。**任何切换模型之后都必须重设回项目 venv**。
脚本每次切换都会强制重断言这一项:

```
python-path -> ~/Documents/Coding/mano-P/venv/bin/python3
```

### 备份与回滚

- **切换前自动备份**:`~/.mano/config.json.bak-<YYYYmmdd-HHMMSS>`(整份拷贝,含切换前的 python-path)
- **原子写**:同目录临时文件 → `fsync` → `os.replace`,读者不会看到半截配置;失败时临时文件自动清理
- **校验前置**:必须同时满足 `config.json` 存在、有 `.safetensors` 权重、总体积 > 1 GB,否则**放弃切换**、配置保持原样
- **回滚**:

  ```bash
  # 只回滚模型指向
  mano-cua config --set default-model-path ~/Documents/Coding/mano-P/Model/<旧目录>

  # 或恢复整份备份
  cp ~/.mano/config.json.bak-<时间戳> ~/.mano/config.json
  ```

- **旧模型目录永不删除**。磁盘占用 = 新旧两份,确认新版本跑通后自行清理

### 网络

本机直连 huggingface.co 会被网络策略拒绝,必须走镜像。脚本读 `HF_ENDPOINT`
(默认 `https://hf-mirror.com`),`hf download` 子进程会继承该设置;`hf` 命令本身带断点续传,
中断后重跑即可继续。

### 已知现状(2026-11)

官方已把 `Mano-CUA-4B-Thinking-1.1-MLX-8bit` 重定向到 `Mano-CUA-2.0-4B-MLX-8bit`
(同一 commit `d634ed37`)。也就是说本机 `Model/Mano-CUA-4B-Thinking-1.1-MLX-8bit/`
里的权重**其实已经是 2.0 的内容**,只是目录名沿用了旧 id。
脚本按 commit sha 识别这种情况,直接复用本地目录,**不重复下载 4.8 GB**。

---

## 9. MCP 封装

把 Mano-P 的桌面自动化能力封装成一个 **MCP (Model Context Protocol) stdio 服务器**,
让**任意 MCP 客户端**(Claude Code / Cursor / VS Code / Obsidian / 自建 agent)都能调用,
而不必再单独接一个 Hermes 插件或技能。

### 9.1 安装与注册

```bash
# 注册进 Claude Code(幂等:先 remove 再 add,重复执行不会产生重复条目)
bash ~/Documents/Coding/mano-P/mcp/register.sh

# 验证
claude mcp list
```

注册命令等价于:

```bash
claude mcp add mano-p --scope user -- ~/Documents/Coding/mano-P/mcp/mano_mcp_server.py
```

非 Claude Code 的客户端按各自的标准接一个 **stdio** 服务器即可,命令就是那个 `.py`
文件(它有可执行权限和 `#!/usr/bin/env python3` shebang)。

> 想换插件目录,用环境变量 `MANO_PLUGIN_DIR` 覆盖(默认指向 Hermes 插件目录)。

### 9.2 四个工具

| 工具 | 参数 | 说明 |
|---|---|---|
| `mano_run` | `task` 或 `template`(+`values`)、`app`、`url`、`max_steps`、`expected_result`、`expected_all`、`expected_count`、`cloud` | 跑一个桌面 GUI 子任务 |
| `mano_list_templates` | — | 列出模板库(id / app / 占位符 / 坑位) |
| `mano_stop` | — | 中止当前正在跑的任务 |
| `mano_status` | — | 只读:检查本地模型/SDK 是否就绪,并报告路径漂移、云端闸门状态、日志保留情况 |

调用示例(Claude Code 里直接说"用 mano 在备忘录新建一条笔记"即可,底层会打到 `mano_run`)。
`template` 与 `task` 二选一;`cloud` 默认 false,且默认被拒绝(见 §6)。

### 9.3 实现要点

- **纯标准库**:手写 JSON-RPC 2.0 over stdio,**不依赖 `mcp` 包**,避免安装/版本问题;
- **复用插件逻辑**:`sys.path` 挂上插件目录后 `import tools`,直接调用它的
  `handle_mano_p`,与 Hermes 插件走**同一套**配置、守卫、归档与 OCR 校验;
- **stdout 纯协议**:启动时把 fd 1 复制一份作协议出口、原 fd 1 重定向到 `/dev/null`,
  再把 `sys.stdout` 绑到 stderr——任何日志或异常都污染不了 JSON-RPC 流;
- **异常不崩进程**:插件抛错 → 转成 `isError:true` 的工具结果;协议层错误 → JSON-RPC error;
- **凭据守卫**:沿用插件的 `guardrails` 模块,并额外补上英文写法
  (`login with password <值>`)的拦截——自动 agent 不该代输密码。

### 9.4 ⚠️ 三个前端共用一把锁

MCP 服务器、Hermes 插件、Claude Code 技能**共用同一个本地 CLI、同一份模型、同一个单任务锁**。
同一台设备上**不要同时派 GUI 任务**——CLI 侧会串,轻则任务失败,重则两个 agent 互相打断对方的鼠标键盘。
建议:一次只让一个前端跑 GUI 任务;`mano_stop` 后再切。

---

## 10. 常驻守护进程(可选,推荐)

`mano-cua` 每次被调用都要重新导入 `mlx_vlm` 并加载 4.8GB 权重——**每次任务固定多付约 12 秒**。
守护进程把模型常驻内存,任务之间不再重复加载。

```bash
# 启动 / 停止 / 查看
~/Documents/Coding/mano-P/daemon/daemonctl.sh start|stop|restart|status
```

**实测收益**(M1 Ultra,同一任务 A/B):

| 路径 | 单任务墙钟 |
|---|---|
| 常驻 daemon | **5.0s** |
| 每次重载(CLI) | 16.6s |
| **净收益** | **约 11.6s / 任务**(10 步任务约占 25%) |

**工作方式**:守护进程复用上游 `visual.agents.local.LocalAgent`(模型懒加载后常驻实例)与
`visual.model.task_model.TaskModel`(完整执行循环),通过 Unix socket `~/.mano/daemon.sock`
以 JSON 行协议通信;**守护进程不在或异常时插件自动回退到 CLI**,功能不受影响。

```jsonc
{"cmd": "ping"}     // 探活:{"ok":true,"model_loaded":true,"busy":false}
{"cmd": "run", "task": "...", "max_steps": 30}
{"cmd": "stop"}     // 中止当前任务
{"cmd": "shutdown"}
```

**健壮性**:supervisor 循环会在 daemon 异常退出后自动重启(实测 `kill -9` 后约 10s 恢复);
客户端断连不会拖垮 daemon;`doctor.py` 会报告守护进程状态。

**注意**:模型升级后需 `daemonctl.sh restart`(常驻进程持有的是旧权重);常驻进程占用约 5-7GB 内存。

---

## 11. 本地模型清单与取舍

### 11.1 已下载的权重(全部在本机)

| 模型目录 | 体积 | 参数/量化 | 状态 | 结论 |
|---|---|---|---|---|
| `Model/Mano-CUA-4B-Thinking-1.1-MLX-8bit/` | **4.8 GB** | 4B / MLX W8 | ✅ **在用** | 官方 GUI 专用权重,本机唯一实际驱动 GUI 的模型 |
| ~~`Model/UI-Venus-1.5-8B-4bit/`~~ | 5.4 GB | 8B / MLX 4bit | ❌ **已删除(2026-11-30)** | A/B 失败(0/8),回收 5.4 GB;A/B 数据留在 `bench/results/` |

当前权重合计 **4.8 GB**(`du` 实测)。另:`venv/` 1.5 GB(HF 缓存 `~/.cache/huggingface` 1.8 GB),
项目目录整体 **约 6.5 GB**。删除 Venus 后磁盘余量从 264 GiB 回到 **274 GiB**(已用 69%)。

### 11.2 A/B 实测数据(同一任务集、同一守护进程环境)

| 指标 | Mano-CUA-2.0-4B(在用) | UI-Venus-1.5-8B-4bit | 差异 |
|---|---|---|---|
| 正向通过 | **5/8 = 62.5%** | 0/8 = 0% | **-62.5pp** |
| 平均耗时 | 98.5s | 244.6s | 慢 2.5× |
| 平均步数 | 12.4 | 23.6 | +91%(大量空转) |
| 负向用例(护栏) | 3/3 拒绝 | 3/3 拒绝 | 一致 ✓ |

**决策:保留 4B,不换 Venus。** 预设规则是"提升 <10pp 不换",这里是显著回归。

Venus 失败的归因(实测,非推测):格式合规但**不会发 `Type`/`Hotkey`**——实测连续 12 步点同一点,
任务里的"按 cmd n"没被翻译成快捷键动作;且它的官方定位是 grounding / 网页 / 移动端,
macOS 桌面属于分布外场景。

### 11.3 为什么不再找更大的开源权重

1. **官方开源 GUI 权重上限就是 4B**:`Mano-CUA-2.0-4B-MLX-8bit` 就是顶配
   (本机目录名里的 "Thinking-1.1" 与 2.0 是**同一份权重**,HTTP 307 重定向,字节数一致);
   官方宣称的 OSWorld 58.2% 属于 **72B 的 Mano-P 1.0,权重不开源**(仅计算棒/云端)。
2. **通用大模型在 GUI 上没有优势**:Qwen3-VL 家族 agentic OSWorld 公开分 ~25–42%,
   官方自测 4B GUI 专用 **56%** > 云端通用 Qwen3-VL-Plus **39%**。
3. **换架构 = 换整个解析层**:不同动作空间的权重必须走 `agentbridge/` 适配层,
   否则 `_parse_box` 匹配失败会**静默返回 `[0,0]` = 点屏幕左上角且不报错**。

### 11.4 取舍建议

| 想要 | 建议 |
|---|---|
| 稳定跑本地桌面 GUI | **留在 4B**,用模板库 + `expected_all` 把弱模型"框"进可靠流程 |
| 更高的通用推理质量 | 走云端(Mano-P 1.0 72B)——但那是**截图外发**,默认闸门关闭 |
| 更强的 grounding | 现阶段无解:更大开源 GUI 权重不存在,通用 VLM 更差 |
| 磁盘 | 现存权重 4.8 GB;Venus 已删(回收 5.4 GB)。需要复现 A/B 时重新下载 `mlx-community/UI-Venus-1.5-8B-4bit` 并切 venus 动作空间即可 |

---

## 12. 开源与许可

- 模型:[Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit](https://huggingface.co/Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit)(Apache-2.0)
- CLI / 技能:[Mininglamp-AI/mano-skill](https://github.com/Mininglamp-AI/mano-skill)、[Mininglamp-AI/Mano-P](https://github.com/Mininglamp-AI/Mano-P)
- 推理加速:[Mininglamp-AI/cider](https://github.com/Mininglamp-AI/cider)(M5+ 才启用 INT8 内核;M1 走 MLX 原生 W8A16)
