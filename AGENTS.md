# 生死狙击全地图自动化 — 项目说明

Windows 桌面自动化工具,控制《生死狙击》冒险模式按章节顺序通关。

## 这份文档与 skill 是给 ZCode 读的

`AGENTS.md` 和 `.zcode/skills/` 是**给 ZCode(也就是我)看的说明**:让助手一打开这个项目就知道它的分层、硬性规则和验证方式。**程序本身不会加载它们**,`app/` `core/` `engine/` `vision/` `desktop/` `ui/` 里没有一行代码读这两个文件。

## 目录里只有一份代码


**唯一的一份就在这里**:`C:\Users\你雄哥\Desktop\ssjj\生死狙击全地图自动化（开发版）`,带 git 历史(GitHub 远端 `05H-chouwenzi/ssjj-saas`)。

以前 ZCode 在自己的草稿工作区里改代码、你在这里跑代码,两边长期不一致,导致"改了没效果"。**以后就改这一份。** ZCode 的工作区是临时草稿,关掉就没了,不要把代码放在那里。

`..\备份\` 是历次同步前的备份,确认新版本没问题后可以删。

## 架构

代码按依赖方向分层,越靠下越稳定:

```
ui/       界面层:进度窗口(progress)、登录框(login_dialog)、全局热键(hotkeys)
app/      装配层:入口(main)、实时适配器(game_adapter)、预览替身(guarded)
engine/   引擎层:决策(controller)与循环(runner)、诊断码表(trace)
core/     领域层:章节与房间规则(model)、文本解析(parsing)、数据路径(paths) —— 纯逻辑,不做 IO
vision/   识别层:战场页(battle)、房间表(room_table)、结算(settlement)、
                 登录导航(login)、锚点引擎(anchors)
desktop/  平台层:窗口与截图(window)、鼠标键盘(input)、进程(client)、
                 凭据(credentials)、权限(privileges)
```

依赖方向:`ui → app → engine → core`,`vision → core`,`desktop` 不依赖任何上层。
`core/model.py` 放规则,`engine/controller.py` 放调度 —— 分开是为了让规则能脱离画面单测。

`legacy/` 是改版前的旧实现,不再维护,也不参与测试和打包。`tmp/` 放诊断产生的临时文件。

## 硬性规则(违反就会出线上事故)

1. **不使用固定像素坐标。** 客户端会改版、换分辨率、换窗口大小。坐标一律由画面上的文字推出(`vision/anchors.py`)。
2. **挑战次数 ≠ 剩余次数。** 决定跳关的是地图信息区域右下方的 `挑战次数:N`;战地功勋箱下方的 `剩余次数:10` 与关卡场次无关。锚点见 `config/ui_layout.json` 的 `attempts_pattern`。
3. **「房间列表」是开关。** 面板已经打开时不能重复点它,否则会把面板关掉。用 `Observation.room_panel_open` 判断。
4. **房间列表按当前关卡过滤**,但仍要逐行核对「地图」列,只有与目标关卡一致的房间才可加入。
5. **不确定就等待,不猜。** 字段读不出来时保持 None,由控制器等待;不要用默认值顶替。
6. **工具必须以管理员身份运行。** 游戏启动器会提权拉起客户端,Windows 不允许低权限进程在高权限窗口上移动鼠标(`SetCursorPos` 返回 False 且错误码为 0)。`desktop/privileges.py` 负责判定,启动时会检查并拒绝运行。
7. **点击前必须复核画面。** `app/game_adapter.py` 的 `execute()` 会重新观察一次,状态变了就跳过这次动作。
8. **两条路线不要并行控制同一个客户端。** 程序自己点击时,agent 就不要同时用 MCP 点,否则鼠标和键盘互相打架——这是运行期冲突,比文件冲突更难查。

## 给 agent 的手(Windows-MCP)

程序自己就能通关。`desktop/agent.py` 让 agent 也能操作客户端,用于诊断、临时点击、
以及重新标定时核对画面。

- 启动:`启动MCP服务.bat`(提权,监听 `http://127.0.0.1:8000/mcp`,端点无尾斜杠)。
- ZCode 的 MCP 配置在 `~/.zcode/cli/config.json`,**不要写进仓库**。
- **MCP 服务必须提权**:游戏由 4399 启动器提权拉起,低权限进程移动鼠标会被系统静默拒绝。
- **传逻辑坐标**:游戏窗口 DPI-Unaware(96)、服务端 PerMonitor(144),Windows 按 96/144 虚拟化,直接给物理坐标会偏 1/3。`desktop/agent.py` 内部已换算。
- **游戏在前台会自己锁光标**(实测锁在渲染中心),此时谁都移不动;把焦点切走即可。这不是权限问题。

完整步骤与排查见 `.zcode/skills/ssjj-desktop-control/SKILL.md`。

## 改动后的验证顺序

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v   # 单元 + 真实截图回归
.venv\Scripts\python.exe check_live.py                        # 实机只读诊断
```

真实截图回归在 `tests/test_real_screenshots.py`,素材在 `samples/`。**改识别逻辑后必须补一张真实截图的断言**,否则下次改版又会静默退化。

## 需求以文档为准

`docs/全地图自动化需求.docx` 是权威需求(用 zipfile 读 `word/document.xml`)。
代码和文档冲突时**以文档为准** —— 之前"读错挑战次数字段"就是没读文档造成的。

## 素材来源

`docs/所有图片.docx` 内嵌 32 张实机截图,用 zipfile 取 `word/media/`。
需要新素材时从这里裁模板,不要凭印象画坐标。
