# MemoFlow v0.6.0

适用于 Windows x64，运行需要 Microsoft Edge WebView2 Runtime。本次交付为 v0.6.0 验收版，暂未生成正式安装包。界面、图标和数据库操作都在本机完成，无须联网、账户或本地服务。支持跟随系统、浅色、深色三种模式。

## 桌面与快捷键

- 打开「⋯ → 桌面与快捷键」修改关闭到托盘、静默开机自启、贴边自动隐藏及快捷键。桌面配置保存在 %LOCALAPPDATA%\MemoFlow\desktop.json。本版沿用数据库版本 3 和已有主题配置。

- 默认点 × 保存标题和备注后隐藏。单击托盘图标切换窗口，右键可新建闪念或彻底退出。彻底退出前请先提交快速输入框里的新备忘。还可以从应用「⋯」底部退出。

- Ctrl + Alt + M 唤出窗口并聚焦输入。窗口在前台时再按一次隐藏，关闭到托盘选项关闭时改为最小化。自定义快捷键需按修饰键和字母、数字、空格或 F1–F12。在原快捷键与其他程序冲突时，可到设置中重新选择。

- 开启贴边自动隐藏后，将窗口拖到左右工作区边沿 16 像素内松手。离开约半秒收起，移动到露出的 6 像素边缘展开。拖离解除贴边。

- 仅手动开启开机自启时会注册当前用户 Run 项 MemoFlow，参数为 --tray。移动免安装程序或卸载前请关闭自启。新启动的同目录实例会唤醒现有窗口。

- 打包脚本 packaging/build-release.ps1 会在 Windows 创建单文件 EXE、MSI 和免安装 ZIP。工作流仅手动触发。

- 标题栏可移动，右下角可拖动调整大小。位置、尺寸和置顶独立保存，贴边时只记住展开位置。自启开关以当前用户注册表为准。

## 按住排序

在未完成列表里，轻点收起的卡片正文或留白即可展开。按住约 200 毫秒，看到描边和虚线槽后上下拖动，松手保存。原地松手只落下卡片。需要立即拖动时用左边的六点手柄。也可用 Tab 聚焦手柄，按 Alt + ↑ / ↓ 调整顺序。

- 浮起前，手指上下滑动照常滚动，左右滑动继续管理和完成。浮起后只跟随纵向位移。靠近列表边缘自动滚动，Esc 或窗口失焦取消。

- 置顶与普通卡片分组排序，组内仅一条时不浮起。新备忘排在普通区首位。排序不改变卡片的编辑时间。

- 使用场景图标、更多和完成按钮时不会触发排序。展开编辑、打开左滑操作槽、浮层或弹窗时暂停排序。已完成、搜索和最近删除视图不能排序。

- 当前版本与 v0.5.0 的数据库结构相同，SQLite user_version 保持 3。保留 v1、v2 和 v3 JSON 导入。

![从正文旁的留白按住并拖动](docs/previews/v0.5.1/01-hold-reorder.png)

## 截止日期与完成概览

展开未完成卡片，点「截止日」。今天、明天、3 天后、本周日可直接选定，周日当天「本周日」指今天。也可以自定义日期后点确定，或清除日期。日期仅按日历日记录，不设闹钟。收起后用日期标签替代创建时间。归档里隐藏截止提示，恢复时保留日期。Markdown 附带截止日，JSON 保留原始值。

![截止日期](docs/previews/v0.5.0/01-deadline.png)

「已完成」顶部汇总本机时区的今日和本周完成数，本周从周一开始。统计以当前仍处于完成状态的卡片为准，不含最近删除。撤回或恢复为待办会更新统计。完成后底栏显示绿色勾号与撤回入口，跟随系统的减少动态效果偏好。

![完成概览](docs/previews/v0.5.0/02-feedback.png)

## 全局搜索与定位

通过放大镜或 Ctrl + F 查找所有分类的标题和备注，包括已完成，排除最近删除。按 Esc 或点「返回」退出。支持中文输入法，英文不区分大小写，% 和 _ 按字面查找。点击结果或按 Enter 进入首条，定位高亮对应备忘。备注命中会展开卡片。

![全局搜索](docs/previews/v0.4.0/02-search.png)

## 最近删除

从「⋯」进入。删除后仍可在底栏限时撤回，超时后可在此查看备注和恢复。已删除的自定义分类会把记录转交给「以后再说」。彻底删除和清空需要确认，确认后从当前数据库删除对应行，无法再用撤回恢复。先前生成的备份仍会保留这些记录。

![最近删除](docs/previews/v0.4.0/01-trash.png)

## JSON 换机与回滚

1. 在旧电脑的「⋯」菜单导出 JSON，复制到新电脑。此文件包含完整备忘与回收站内容，请妥善保管。

2. 关闭其他 MemoFlow 窗口。点「⋯ → 从 JSON 导入恢复」，选择 MemoFlow 导出的 .json 文件，核对文件名和记录数。支持 schema_version 1、2、3。旧版缺少的截止日默认为空。版本 3 每条卡片必须有 due_date，值为合法 YYYY-MM-DD 或 null。Markdown 不用于恢复。

3. 「备份并恢复」会用快照替换当前分类与备忘，不合并。程序先创建并校验数据库副本，在一个事务中完成替换。取消、校验失败、备份失败或写入失败均保留当前数据。恢复后清空撤回记录，主题偏好不变。

4. 自动备份位于 `%LOCALAPPDATA%\MemoFlow\memo_flow-before-import-日期-时间-微秒.db`。需要撤销整库恢复时，先退出所有窗口，保留当前整个 MemoFlow 数据目录副本，在空目录中将所需 .db 备份的副本命名为 memo_flow.db，再启动程序。不要把 SQLite 文件当作 JSON 导入。

![导入确认](docs/previews/v0.4.0/03-import.png)

## 编辑与分类

1. 顶部「⋯」切换外观。选「跟随系统」后可实时响应 Windows 外观变化。程序把选择保存在 `%LOCALAPPDATA%\MemoFlow\appearance.json`，不写入数据库。窗口启动前先读取配色。

2. 展开未完成卡片，在原位置改标题。回车或失焦保存，Esc 放弃本次修改。中文输入法选词不提交。全空白时恢复原标题。归档卡片需恢复后再编辑。

3. 左滑或点击卡片「⋯」打开「移动到」，选择其他分类。撤回可恢复原分类及排序。删除自定义分类时，记录仍移入「以后再说」。

4. 分类栏「＋」打开管理窗口，点击自定义分类旁的「编辑」，修改名称、图标或配色。保存后保留原有 ID 和关联卡片。

[标题编辑](docs/previews/v0.3.1/02-title.png) · [移动与撤回](docs/previews/v0.3.1/03-move-undo.png) · [分类编辑](docs/previews/v0.3.1/04-category.png)

## 安装与升级

- 安装版面向当前用户，安装位置为 %LOCALAPPDATA%\Programs\MemoFlow，安装后从开始菜单启动。通过 Windows 的“已安装的应用”卸载。安装包不包含数据库，卸载保留用户数据。

- 免安装版与安装版使用相同的程序和数据目录，只需选一种。安装包和程序未做数字签名。

- v0.5.0 将旧库升级到 SQLite user_version = 3。相对版本 2 仅为 items 增加可空的 due_date TEXT。数据库版本高于 3 时停止启动并提示更新。

1. 先退出旧版。各版本共用 `%LOCALAPPDATA%\MemoFlow\memo_flow.db`，不要同时运行。

2. v0.6.0 检测到版本低于 3 的旧版数据库时，在原目录通过 SQLite 在线备份与 PRAGMA quick_check 写入并校验 `memo_flow-before-v3-日期-时间-微秒.db`，随后在事务中升级。若备份失败则不继续。不要用旧程序打开已升级的库，旧程序不能识别软删除。

3. 若需回到旧版，退出两个程序，先将整个数据目录复制到安全位置。另建空的 MemoFlow 数据目录，放入升级前的备份副本，改名为 `memo_flow.db` 后启动旧版。备份只包含升级前的数据。

4. 换机可用上述 JSON 方法，或在退出程序后复制整个数据目录。MSI 沿用原 UpgradeCode，更新了 ProductCode，目标升级范围为 0.0.0（含）至 0.6.0（不含），涵盖 0.3.x、0.4.0 和 0.5.x。检测到同系列 0.6.0 或更高版本时阻止重复覆盖或降级，保留原安装维护流程。

## 交互

- 按回车或点击右侧提交按钮添加，Ctrl + N 回到输入区。推荐图标会随提交自动写入，手动选择优先。点「不使用图标」后，本条不带图标。成功提交后恢复自动推荐。

- 点击图标修改，或展开卡片后添加。展开后可选择复制或修改标题，备注失焦保存，停顿半秒也会保存。

- 鼠标拖动、横向滚动或触控板可浏览分类，右边的 + 管理分类。删除自定义分类会把卡片移到「以后再说」，包括历史与软删除记录。

- 收起卡片后右滑 80 像素完成，左滑 80 像素展开管理。圆圈和省略号也可操作。展开备注和选中文字时停用横滑。

- 完成、删除、移至以后再说及从历史恢复均可撤回。底栏保留 8 秒，悬停暂停。连续操作按后进先出顺序撤回，最多 64 步。每次操作或撤回刷新计时，到期清空本次撤回记录。输入框内 Ctrl + Z 只撤销文字。

- 「已完成」跨分类显示，可随时恢复。超过 7 天未更新的待办淡化，「以后再说」除外。

- 标题栏省略号打开导出菜单。Markdown 不包含软删除记录，JSON 包含所有记录及原始字段。请留意备份文件的隐私。需永久删除时进入「最近删除」。

## 本地运行与打包

在解压的 memo_flow 目录下用 PowerShell 运行。构建环境为 Python 3.14 x64，运行依赖仅需 pywebview 及其自动安装的依赖。下面的命令默认使用系统安装的 Python 3。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install pywebview==6.2.1 pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py
```

从菜单彻底退出程序后可单独打包 EXE。验收通过后再运行 MSI 命令。

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --clean --onefile --windowed --name MemoFlow --version-file "packaging\version.txt" --icon "frontend\memo.ico" --add-data "frontend;frontend" main.py
.\dist\MemoFlow.exe
```

验收后构建 MSI。

```powershell
powershell.exe -NoProfile -File .\packaging\build-msi.ps1 -Exe .\dist\MemoFlow.exe -OutputPath .\dist\MemoFlow-v0.6.0-Setup-x64.msi
```

构建 MSI 使用 Windows 自带的 makecab 和 Windows Installer。脚本不会覆盖已有安装包，重复构建请换一个新的输出路径。版本资源与 MSI 产品版本分别维护在 packaging/version.txt 和 packaging/build-msi.ps1 中。

普通启动若 8 秒内没有连上前端，会关闭空白窗口，用兼容模式重试一次。自设 WebView2 启动参数时不自动重试。在需要兼容模式的机器上可以用 `.\dist\MemoFlow.exe --compat` 或 `.\.venv\Scripts\python.exe main.py --compat` 直接启动。此模式仅对本次进程生效，使用单进程和软件渲染。

### 用空白测试库验证

测试套件自动使用独立的临时目录。若要手动验收，又不想连接现有数据库，另开 PowerShell，进入 memo_flow 后执行以下命令，验证完退出这个 PowerShell。

```powershell
$env:LOCALAPPDATA = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
.\.venv\Scripts\python.exe main.py
```

依次验证三条记录。输入「取快递」点击右侧按钮，应带包裹图标。输入「调试代码」点「不使用图标」再回车，应无图标。输入「买牛奶」回车，应带购物车图标。新建 5 个以上分类并切换。展开编辑备注、选中文字，再收起并连续完成、移入暂存、删除。悬停撤回栏 8 秒，逐步撤回并比对数量。导出两种格式，退出重开检查数据。

### Windows 桌面验收

最终测试 EXE 已在 Windows x64 上以 Python 3.14 与 PyInstaller 6.22.3 原生构建。未签名，未生成 MSI 或正式发行包。Windows 本机单元测试 37 项全部通过，包含真实互斥体和唤醒事件。Chromium 联调通过，使用临时 SQLite 和模拟桌面接口。

Windows 隔离目录测试覆盖 --tray 启动、自动兼容重试、--compat 启动、第二实例退出并恢复同一窗口、关闭及释放句柄。在真实 WinForms 和 WebView2 中通过脚本验证编辑备注后关闭到托盘、读取已保存的备注、新建闪念回调聚焦输入框、热键注册及 WM_HOTKEY 消息处理、窗口位置尺寸与置顶重开恢复。左贴边实测 456 像素宽缩进 450 像素，设置弹窗打开时保持展开。[原生托盘菜单控件实截](docs/previews/v0.6.0/04-tray-native.png)

本机沙箱无法取得交互桌面的前台句柄，尚需人工验证真实组合键按下、再次收起、切换前台焦点、鼠标移入触发边以及通知区域的图标点击。HKCU Run 写入实测被沙箱拒绝（WinError 5），未留下项目。注册表写入、移除与引号处理由模拟测试覆盖。尚未执行真实登录自启与 MSI 升级。

如需复跑浏览器测试，只需在测试环境安装 Playwright。应用运行和打包均不需要它。

```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe tests\desktop_ui.py
```

Windows 原生验收时，先彻底退出其他版本。用上文的临时 LOCALAPPDATA，在同一 PowerShell 中启动两次同一份 EXE。不要在普通桌面上双击第二次进行隔离测试，因为它不会继承该终端的临时目录。

1. 点击 × 隐藏首个窗口，再次启动应唤醒同一个窗口。确认只有一个托盘图标。PyInstaller 单文件解压父进程和 WebView2 子进程可能同时存在，进程总数不能用于判断是否双开。
2. 在标题和备注中分别输入新文字，立即按 × 后从托盘恢复，再彻底退出重开，核对两处内容。关闭「关闭到系统托盘」后点 × 应退出，托盘图标随之消失。
3. 在搜索、归档、回收站中切到其他程序，按 Ctrl + Alt + M 后直接打字。再按一次应收起。关闭托盘选项后应改为最小化。检查自定义、冲突回滚和停用。
4. 从右下角调大小、拖动标题栏并置顶。彻底退出重开后核对位置、尺寸和置顶。断开副屏重启时确认窗口仍可见。
5. 在独立测试账户检查开机自启。临时 LOCALAPPDATA 不能隔离 HKCU 的 Run 项和系统热键。先读取原值，已有其他版本的同名值时请勿覆盖。开启后检查包含空格的路径是否有引号及末尾 --tray，重新登录确认仅显示托盘，关闭后确认该值已清除。也可以直接用 --tray 测试静默启动，不修改注册表。
6. 开启贴边，分别拖至左右边缘。在输入、按住排序、左滑、打开弹窗、打开导入或导出对话框的各个状态移出鼠标，窗口须保持展开。结束交互后移开鼠标应缩回，移入触发边应展开。缩回时从托盘彻底退出，重启应先恢复完整展开坐标。

```powershell
reg.exe query "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v MemoFlow
```

[桌面设置实截](docs/previews/v0.6.0/01-desktop-settings.png) · [托盘菜单示意](docs/previews/v0.6.0/02-tray-menu.png) · [贴边示意](docs/previews/v0.6.0/03-edge-dock.png)

### 既有功能回归检查

准备一条置顶、三条普通备忘。轻点正文和卡片内边距，确认都能展开。立即左右滑，确认管理与完成仍可用。按住普通卡片右上留白，等描边出现后拖到置顶卡片上，松手后应只到普通区第一位。按住后原地松手应保持收起，下一次点击正常。按住唯一的置顶卡片应不浮起。展开后分别编辑标题和备注，点击内边距，确认已保存并收起。

- `tests/test_memo.py` 共 37 项。临时库覆盖迁移备份、失败阻断、日期与本地统计、同组排序、重排后新增、旧版恢复及已有功能。

- 在编辑标题时选中文字、拖动和横向滚动。确认卡片保持原位，输入法确认候选词后继续输入。归档后检查只读状态。

- 跨分类移动后核对两个角标，用 Ctrl + Z 撤回，再试一次按钮撤回。切到深色，关闭重开后检查选择是否保留。

- 自定义分类改为与已有分类仅大小写不同的同名值应失败，保留原名只换色应成功。内置分类不显示编辑入口。

## 源码导航

- backend/desktop.py 处理桌面配置原子写入、工作区钳制、快捷键规范化与当前用户自启。
- backend/windows.py 管理目录隔离的互斥体与自动复位唤醒事件，借助隐藏消息窗口接收 WM_HOTKEY。
- backend/shell.py 在 WinForms UI 线程中管理托盘、窗口及定时器。工作线程通过 Invoke 交付操作，原生回调通过 WebView2 异步通知前端，保存完成后再隐藏或退出。
- frontend/desktop.js 和 desktop.css 管理设置、录键、缩放及带序号的防误缩状态。
- tests/desktop_ui.py 提供可选的浏览器回归测试。
- packaging/build-release.ps1 与 .github/workflows/release.yml 提供 Windows 手动构建入口，不自动发布。


- main.py 创建窗口、指定数据目录、处理启动兼容。

- backend/db.py 定义旧库基础表、迁移和备份。

- backend/api.py 管理事务、列表、撤回和窗口操作。

- backend/preferences.py 读写独立外观配置，计算启动背景色。

- backend/restore.py 负责原生选择、快照校验与事务恢复，backend/db.py 复用 SQLite 在线备份和 quick_check。

- frontend/library.js、library.css 管理搜索、回收站与导入的界面。

- backend/exports.py 生成两种快照并原子写入原生对话框选定的位置。

- frontend/index.html、style.css 定义窗口、山景、卡片与浮层，memo.ico 为应用图标。

- frontend/appearance.js 在首次绘制前设置外观，监听系统主题切换。

- frontend/editing.js 管理标题编辑、输入法状态和移动目标面板。

- frontend/icons.js 包含图标路径、色调与关键词映射。

- backend/rhythm.py 校验截止日期、按本地日历日汇总完成数。

- frontend/rhythm.js、rhythm.css 处理日期、轻反馈与排序样式，reorder.js 负责指针捕获、浮起、组内落位、边缘滚动和键盘排序。

- frontend/gestures.js 负责 200 毫秒计时、排序与横滑的互斥、方向锁定、取消与点击保护。

- frontend/app.js 连接界面状态、串行写入、备注、分类、撤回栈与导出。

- tests/test_memo.py 提供可重复运行的数据库与导出测试。
