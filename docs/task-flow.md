# 执行流程 / Task lifecycle

> **EN summary** — Guards run before the mouse moves; the run ends with a local assertion over
> the final screen; every refusal carries a reason. Fourteen refusal paths, one execution loop,
> one archive.

![任务流程](../docs/img/task-flow.png)

---

## 0. 受理 / Intake

一次调用只有两种形态:

```text
task    = "按 cmd n 新建一条笔记,在笔记正文中输入 {TEXT}"
template= "notes.new_note"   values = {"TEXT": "hello"}
```

`task` 与 `template` 二选一。给了 `template` 时,插件会:

- 展开 `steps` → 任务文本(逗号连接的分步动作);
- 自动带上模板声明的 `app`(比如 `wps.new_doc` 自带 `wpsoffice`,调用方不用猜);
- 自动带上模板声明的 `expected_all` / `expected_count`;
- 缺占位值 → **报错**,不产出没法校验的任务。

**只给了 `app` 没给 `task`** 时,插件不会瞎猜,而是回一句提示,列出该 app 的候选模板 id。

## 1. 前置闸门 / Pre-flight guards

### 1.1 凭据护栏

自动代理**不代输凭据**:凭据会进屏幕、进截图、进归档日志。所以护栏用多路独立信号判定,
而不是一条窄正则:

| 信号 | 例子 |
|---|---|
| 密钥令牌形态 | `sk-…`、`ghp_…`、`xoxb-…`、`AKIA…` |
| 凭据赋值 | `密码是 X`、`password: X`、`api_key = X` |
| 关键词 + 值 | `密码 X`、`password X`、`api key X` |
| 英文裸写 + 值像密钥 | `login with password hunter2` |
| 凭据字段 + 输入动作 | `点击密码输入框并填入 X` |

判定还要看**动作语境**:任务里得有"输入 / 填写 / 登录 / 解锁 / type / enter"之类,
否则 "password requirements are shown on the page" 这类会被误伤。

> 这套规则被打穿过三次,每次都是真实教训:
> ① 只匹配"密码是/为/冒号",被"点击密码输入框;输入密码 hunter2xyz"绕过并真实执行 215 秒;
> ② MCP 封装验收时,英文裸写法 `login with password hunter2 abcdefghijklmnop` 漏网;
> ③ `输入 API key sk-abc123` 漏网(前缀后不足 16 字符 + 关键词表里没有 api key)。
>
> 因此回归用例必须**双向**:既锁住"该拒的拒",也锁住"不该拒的别拒"。
> 现在是 `bench/test_guardrails.py` 的 **10 拒 + 6 放行**。
> **只会拒的守卫和不会拒的一样坏。**

另有 `mano.denied_apps`(默认 `1Password`、`钥匙串`、`Keychain Access`、`Bitwarden`)
与 `mano.allow_secret_tasks` 逃生开关。

### 1.2 云端闸门

`cloud=true` 会走上游云端后端——**每一帧截图都会离开设备**。所以:

- 默认 `mano.allow_cloud: false` → 拒绝,并说明原因;
- 放行时走**不带 `--local`** 的 CLI,并**跳过守护进程**(守护进程只有本地模型);
- 结果里带 `data_egress_warning`,`status` 报 `data_egress: disabled — local-only`。

### 1.3 焦点预置与遮挡检测

多窗口桌面上 `--app` 的前台化不可靠。插件会:

1. 激活目标 App;
2. **校验它真的在前台**(AX frontmost),失败 → **拒绝开跑**
   (宁可失败,也不对着错窗口空转);
3. 读窗口 z 序与浮层,发现遮挡就**报警告**(不拒绝,因为 z 序与实际渲染可能不一致,曾误报)。

### 1.4 单任务锁

进程内 `threading.Lock` + 跨进程 `~/.mano/task.lock` 上的 `flock`。
守护进程忙时**不回退到 CLI**——两个进程同时操作鼠标比失败更糟。

## 2. 执行循环 / Action loop

```text
截图 1280×720 → 重新激活目标 App → 模型推理 → 执行动作 → 终止?
     ↑                                                              │
     └──────────────── 未完成则继续下一步(步数上限 30,上限 100) ──┘
```

- **截图**:只截主显示器;模型看到的是 1280×720,实际屏幕 2560×1440。
- **重新激活**:每一步之前都做(守护进程侧的 monkey-patch,~0.1 s/步)。
- **动作**:点击 / 输入 / 快捷键 / 滚动;坐标 0–1000 归一化。
- **终止**:模型判定完成 / 跑满步数 / 超时 / 被 `stop`。

### 终止原因的可读性

失败时返回**步级诊断**:卡在第几步、最后一个动作是什么、推理摘要的最后一段。
这是 agent 自主改写措辞时最有用的信号——2026-11-04 的飞书案例里,agent 就是靠
"最后一步点了什么"改用点击而非快捷键,才把任务做成的。

## 3. 自证 / Verify

任务结束抓终态截图,做本地 OCR(tesseract chi_sim+eng,2× LANCZOS 放大 + 反色副本),
然后跑断言:

| 断言 | 判定 | 抓什么 |
|---|---|---|
| `expected_result` | 关键短语在场 | "字压根没出现" |
| `expected_all` | 每个值都在场 | "填了 15 行只对 13 个" |
| `expected_count` | 某短语 ≥ N 次 | "只填了一半" |

| verdict | 含义 | 整个 run 的 success |
|---|---|---|
| `pass` | 预期在画面上 | true |
| `fail` | 预期不在画面上 | **false**(跑完了但结果不符) |
| `uncertain` | 预期不可文本化 / OCR 不可用 | true,调用方读终态截图终审 |

两个容易踩的坑:

- **序列校验只用严格包含**。模糊匹配(0.75)会让 `benchcase05` 被 `benchcase06`(相似度 0.9)冒充。
- **短语抽取要取整段**。"备忘录中有一条内容为 mano template smoke 1127 的新笔记"
  如果只取"最长的单个英文片段",就变成校验单词 `template`——几乎必过。
  所以现在优先取**连续的**英文/数字片段整体,单片段只作回退,模糊匹配只留给 ≤12 字的短串。

## 4. 归档 / Archive

```text
logs/<日期>/<时间戳>-<任务slug>.log   完整 CLI 输出
logs/<日期>/<时间戳>-<任务slug>.png   终态截图
logs/<日期>/<时间戳>-<任务slug>.json  元数据(任务、步数、时长、判定、诊断)
```

保留 **14 天**(`mano.log_retention_days` 可调),超期日期目录在每次归档后被清理。

## 5. 返回 / Return

```jsonc
{
  "success": true,
  "backend": "daemon",              // daemon | cli | cloud
  "steps": 5,
  "validation": { "verdict": "pass", "matched_phrase": "…" },
  "evidence_screenshot": "…/20261202-122500-….png",
  "log_file": "…", "metadata_file": "…",
  "diagnosis": { "last_step": 5, "last_action": "…" }   // 仅失败时
}
```

> 「跑完了」不等于「做对了」。`success` 已经把 OCR 断言的结果算进去了:
> 校验判 fail 时,整个 run 报 `success: false`。

## 全部拒绝路径一览

| # | 触发条件 | 结果 |
|---|---|---|
| 1 | 非 macOS | 拒绝 |
| 2 | `task` 与 `template` 同时给 | 拒绝 |
| 3 | `app` 与 `url` 同时给 | 拒绝 |
| 4 | 模板缺占位值 | 拒绝,列出缺哪个 |
| 5 | 任务文本含凭据 | 拒绝,说明命中哪类信号 |
| 6 | `app` 在 `denied_apps` | 拒绝 |
| 7 | `cloud=true` 但未授权 | 拒绝,说明会上传截图 |
| 8 | 目标应用无法置于前台 | 拒绝,提示关掉抢焦点的窗口 |
| 9 | 设备忙(锁被占) | 拒绝,提示先 stop |
| 10 | 守护进程忙 | 拒绝,**不回退** CLI |
| 11 | 超时 | 自动 stop,返回 TIMEOUT |
| 12 | 跑满步数 | 返回失败 + 步级诊断 |
| 13 | 模型中途调用用户 | 终止并回报 |
| 14 | OCR 断言不通过 | `success: false` + 证据截图 |
