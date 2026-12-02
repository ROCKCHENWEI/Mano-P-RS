---
name: mano-cua
description: >
  用本地 Mano-P VLA 模型做任务级桌面 GUI 自动化(仅本地推理,截图零外发)。
  把一个完整的桌面操作子任务用自然语言托管出去,本地 4B 视觉模型自主跑完
  截图→推理→点击/输入 的完整循环。适用于无 API 的应用:微信/企微/飞书发消息、
  浏览器网页操作、WPS/Office、Finder/备忘录/系统设置等。
  Use when: (1) 用户要把一整个多步桌面操作交给 AI 自主完成;
  (2) 目标应用没有 API/CLI(微信、WPS 等);(3) 强调隐私、要求本地运行、
  不联网、截图不外发;(4) 需要 10+ 步的连续 GUI 流程;(5) 重复性点击流程、
  填表、批量操作;(6) 需要在任务结束后核对结果是否达成。
  Triggers: "用 mano", "桌面自动化", "操作微信", "帮我点", "自动操作",
  "GUI 自动化", "控制桌面软件", "替我操作", "帮我操作电脑", "自动填表",
  "批量点", "点一下那个", "在微信里发", "打开网页点", "模拟人工操作",
  "不联网操作", "本地跑模型操作界面", "mano", "cua"。
---

# mano-cua:任务级桌面 GUI 自动化(本地 VLA)

> 路径约定:`<PROJECT>` 指 Mano-P 项目根目录(脚本会自动定位,插件侧可用
> `MANO_PROJECT_ROOT` 覆盖)。完整说明见仓库根目录 README。

## 何时用本技能(vs 其他工具)

| 场景 | 用 |
|---|---|
| 整个子任务托管出去,本地 VLA 自主跑完(多步、无 API 应用、隐私敏感) | **本技能 mano-cua** |
| 我自己逐点击、需要精确控制每一步(cmux-cua MCP) | cmux-cua 的 get_window_state/click 等 |

**分工原则**:mano-cua 是"任务粒度进、动作粒度不出"——只给它完整子任务,不要试图逐步遥控。

## 命令(Bash 执行)

> ⚠️ **优先使用 `mano_p` 工具**(Hermes 插件),或 MCP 服务器的 `mano_run` / `mano_list_templates`,它一次调用就返回 **verdict(pass/fail/uncertain)+ 终态截图路径 + 归档位置**,并自带跨进程单任务锁。裸 CLI 路线**没有 verdict**,而本地模型**偶尔会在任务被弹窗阻断时仍乐观报 DONE**——2026-11-04 飞书渠道实测:一个无关应用的"Python 扩展模块被禁用"安全弹窗吃掉 16/21 步,模型照样报成功,文字实际没落地。只有插件的 OCR 校验才能识破这种情况。

```bash
# 0) 焦点预置(强烈建议):--app 的前台化在多窗口桌面不可靠,先强制激活目标 app
osascript -e 'tell application "Notes" to activate'

# 1) 执行任务(唯一形式:永远带 --local,截图零外发)
mano-cua run "<分步任务描述>" --local --minimize --max-steps 30 [--app "<App名>" | --url "<URL>"]

# 2) 停止当前任务(发起新任务前若上一个可能未清,先跑这个)
mano-cua stop

# 3) 检查本地模型就绪状态(顺带发现 venv/模型路径漂移)
mano-cua check
```

**跑前清场**:其他应用的系统弹窗(安全通知、权限请求、"扩展模块被禁用"等)会**遮挡目标窗口并阻断整个任务**——模型可能绕着弹窗耗掉几十步。开始前请关闭无关应用的弹窗;若任务日志里反复出现"对话框挡住了",先清场再重试。

**快捷键**:macOS 必须用 `cmd`(不是 `ctrl`)——写 `cmd n` / `cmd f` / `cmd c`。已知失败案例:写 "Command+F" 被模型转成 `ctrl f`;`ctrl n` 也无效。

- `--app` 与 `--url` 二选一;`--app` 场景先做步骤 0 的 AppleScript 激活,否则模型会从错误窗口出发、步数空耗;
- `--max-steps` 默认 30,上限 100;长流程给足,便宜重试给小;
- **每台设备同一时刻只能跑一个任务**,冲突时报错并提示先 stop;
- 跑任务前确认 `~/.mano/stop.flag` 不存在(陈旧 flag 会让任务一步即停)。

## 任务描述写法(决定成功率的关键)

**首选:调用 `action="list_templates"` 取模板库**,再用 `action="run"` + `template=<id>` + `values={...}` 执行。模板库在 `<PROJECT>/templates/index.json`,是唯一事实源,每条都带"已实证通过"的措辞与已知坑位。**共 15 条**:

| 分类 | 模板 id |
|---|---|
| 备忘录 | `notes.new_note`、`notes.append`、`notes.fill_series` |
| WPS | `wps.new_doc`、`wps.new_sheet`、`wps.find`、`wps.save`、`wps.fill_series` |
| 微信 | `wechat.send`、`wechat.read` |
| 浏览器 | `browser.search`、`browser.form_fill` |
| 通用 | `finder.new_folder`、`app.launch`、`dialog.dismiss` |

模板会自动带上它声明的 `expected_all` / `expected_count`(填表类因此自动获得完整性校验),
也会自动带上所属应用作为 `app`(不用自己猜 `wpsoffice`)。只给了 `app` 没给 `task` 时,
插件会回一句提示列出该 app 的候选模板 id。

**全库通用坑**(每条模板都会返回):
1. 运行前先关掉其它应用的系统/权限弹窗——它们浮在目标窗口之上,会挡住模型(实测一次无关弹窗吃掉 16/21 步);
2. 任务运行期间不要动鼠标键盘,人工输入会被当成抢焦点而打断动作;
3. 应用名写**进程名**:Notes / wpsoffice / WeChat / Safari,不是商店显示名;
4. 快捷键一律写 `cmd + 空格 + 键名`(cmd n、cmd f、cmd s),写 "Command+F" 会被模型转成 `ctrl f` 而在 macOS 上无效;
5. 把"做什么"写成分步的具体动作(点哪里→输入什么→点哪里),不要写目标性描述;
6. 模型若反复点同一处,说明它没理解目标或被遮挡了——先看终态截图 `evidence_screenshot` 再改写措辞。

需要自己写任务时,遵循同样的原则——本地模型对**显式分步描述**的遵循远好于模糊目标。**已实证通过**的模板:

- **百度搜索流**(`--url https://www.baidu.com`):"点击页面中间的搜索框,输入 python 教程,点击百度一下搜索按钮,等结果出来后点击第一条搜索结果的标题" → COMPLETED(14 步);末步若未命中,精确重试:"在当前百度搜索结果页面中,找到第一条搜索结果的蓝色大标题链接,点击它打开该网页" → 4 步 COMPLETED;
- **备忘录建笔记**(`--app "Notes"`):"点击备忘录工具栏的新建笔记按钮,然后输入:迁移验证OK" ——菜单栏兜底版:"点击菜单栏的文件菜单,点击新建笔记,然后输入 …";
- **WPS 新建文档并输入**(`--app "wpsoffice"`):"点击左上角的'新建'按钮,在弹出的菜单中点击'新建文字',等待空白文档打开后,在文档正文区域点击一下,然后输入:WPS自动化测试" → COMPLETED(54s,OCR 校验 pass)。**WPS 的应用名是 `wpsoffice`**(不是"WPS Office"),`--app` 传错会失败;
- **WPS 新建表格并输入**:"点击左上角的新建按钮,在弹出的菜单中点击新建表格,等待空白表格打开后,点击左上角第一个单元格,输入 20261104" → COMPLETED(60s,pass);
- **WPS 查找(cmd+f)**:"…新建文字…按 **cmd f** 打开查找输入框,输入 findtest2026,按回车" → COMPLETED(79s,pass)。⚠️ **快捷键必须写成 `cmd f`**,写 "Command+F" 会被模型转成 Windows 的 `ctrl f`(在 macOS 上无效,实测失败);
- **微信发消息**(`--app "WeChat"`):"在微信窗口左上角的搜索框(放大镜图标)点击一下,输入 文件传输助手,在搜索结果中选择**'联系人'分类**下的 文件传输助手(**不要点击视频号、公众号、小程序等条目**),打开聊天窗口后确认标题是 文件传输助手,点击聊天窗口底部的消息输入框,输入 <内容>,点击发送按钮" → **实测 COMPLETED(169s,截图铁证:标题=文件传输助手 + 绿色气泡)**。⚠️ 应用名是 `WeChat`;⚠️ 搜索结果里混着同名视频号/公众号,不排除就会点进视频窗口(曾发生);⚠️ 测试请发"文件传输助手",勿发真人。

**WPS/Office 三个典型任务实测 3/3 通过**(新建文档输入 / 新建表格输入 / 快捷键查找)——与官方"Office 类通过率 0-40%"的评测结论相比,基础操作明显可用;复杂排版、公式、批量编辑仍属弱项,建议拆细、给足 max_steps。

## 执行纪律

1. **运行期间用户不能碰键鼠**(人工输入会中断任务);任务前提醒用户;
2. 任务文本里**绝不包含密码、验证码、密钥**;
3. 结果判读:exit 0 = 完成;exit 1 = 失败,读 stdout 尾部判断卡在哪一步;长任务卡死 → `mano-cua stop` 后重试;
4. 高危操作(发送/删除/购买)模型自身会弹确认框,让用户人工点击;
5. 仅主显示器;macOS 需已授予宿主终端"屏幕录制 + 辅助功能"权限;
6. **判成败别只信 exit code**:任务报 COMPLETED 后用 `screencapture -x` 或浏览器 URL(`osascript` 读活动标签页)取证——模型偶尔会在末步未命中时乐观报 DONE(Hermes 插件版已内建:成功返回 `evidence_screenshot` 路径,失败返回 `diagnosis` 步级诊断)。
7. **始终带 `expected_result`**:这是唯一能识破"假成功"的机制(2026-11-04 实测:任务被弹窗阻断、模型仍报 DONE,带 expected_result 的 OCR 校验会判 fail)。长序列任务(如填 15 行序号)更要逐项校验——实测 4B 模型会连续计数出错(填 15 个只对 13 个)。

## 结果校验(expected_result / expected_all / expected_count)

传 `expected_result` 时,插件会在任务结束后**抓取终态截图并做本地 OCR 校验**(tesseract chi_sim+eng,语言包在 `mano-P/tessdata/`),把"预期文字是否出现在画面上"作为判定:

- `verdict: pass` — 预期文字在屏幕上(OCR 容忍 P0/Po 之类噪声,支持近似匹配);
- `verdict: fail` — 预期文字不在屏幕上 → **整个 run 报 success=false**(任务执行完但结果不符,不会被当成成功);
- `verdict: uncertain` — 预期不可文本化(如"窗口已关闭")或本地 OCR 不可用 → **需要你自己看 `evidence_screenshot` 做语义终审**(你比工具更有判断力)。

**两种更强的断言**(填表/批量任务必用):

| 参数 | 判定 | 抓什么 |
|---|---|---|
| `expected_all` | 列出的**每一个**值都必须在画面上 | "填了 15 行只对 13 个"(实测 4B 的已知弱点) |
| `expected_count` | 某短语至少出现 N 次 | "只填了一半就收工" |

序列校验只用**严格包含**:模糊匹配(0.75)会让 "benchcase05" 被 "benchcase06" 冒充。
期望串里的中英文混排会被拆片,优先取"连续的英文/数字片段"整体,所以
"备忘录中有一条内容为 mano template smoke 1127 的新笔记"校验的是**整串**而不是某个单词。

⚠️ 注意:CLI 自带的 `--expected-result` 评测**只在云端模式生效**,本地模式是空转的;上面这套是插件自己实现的本地校验。另:本地模型是 GUI 动作模型,问它"是否满足"它会回 `<action>` 指令——**不要拿它当裁判**。

⚠️ **OCR 只证明"文字在场",不证明"结构正确"**:实测 4B 曾把 15 个值拆成 15 条独立笔记仍判 pass;
`expected_all` 解决"少填",不解决"填错地方"——结构仍要看终态截图。

## 环境(本机已部署)

- 模型:`<PROJECT>/Model/Mano-CUA-4B-Thinking-1.1-MLX-8bit`(4B,MLX 8bit,M1 Ultra 实测冷启动约 32s,之后每步 2-6s);**这是本机唯一在用的权重**——A/B 落选的 UI-Venus-1.5-8B-4bit(0/8 通过率)已于 2026-11-30 删除,详见项目 README §11
- SDK venv:`<PROJECT>/venv`;CLI:brew 装的 `mano-cua` 1.1.4;路径注册在 `~/.mano/config.json`
- OCR:`tesseract`(brew)+ 中文语言包 `<PROJECT>/tessdata/`
- **常驻守护进程**(可选但强烈推荐):`<PROJECT>/daemon/daemonctl.sh start` — 让模型常驻内存,每个任务**省约 12s**(实测 daemon 5.0s vs 每次重载 16.6s);守护进程不在时自动回退到 CLI,功能不受影响
- ⚠️ 守护进程若报 `CoreGraphics.CGWindowListCreateImage() failed`,是**启动它的终端没有屏幕录制授权**——在有授权的终端里 `daemonctl.sh restart` 即可(守护进程继承启动它的 App 的 TCC 身份)
- **云端默认关闭**:`cloud=true` 会被插件拒绝,除非运维在 `~/.hermes/config.yaml` 写了 `mano.allow_cloud: true`(云端会把每帧截图上传到 mano.mininglamp.com)。本技能一律本地。
- **日志保留 14 天**:`logs/<日期>/` 超期自动清理(`mano.log_retention_days` 可调),归档截图一并删
- Hermes 侧同名插件 `mano_p`(toolset)与本项目共用同一 CLI/模型/单任务锁——**两个 agent 不要同时派 GUI 任务**。

## 关于 --url 的焦点问题

`--url` 会**用当前前台的浏览器**打开链接(不是系统默认浏览器)——否则模型会对着错误的窗口操作。若目标页没有出现,先关闭干扰窗口再试。
