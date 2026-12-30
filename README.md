# MemoFlow v0.3.1

适用于 Windows x64，运行需要 Microsoft Edge WebView2 Runtime。可安装 MSI，或解压免安装版双击 MemoFlow.exe。界面、图标和数据库操作都在本机完成，无须联网、账户或本地服务。支持跟随系统、浅色、深色三种模式。

![浅色与深色主题切换](docs/previews/v0.3.1/01-theme.png)

## v0.3.1 使用指南

1. 顶部「⋯」切换外观。选「跟随系统」后可实时响应 Windows 外观变化。程序把选择保存在 `%LOCALAPPDATA%\MemoFlow\appearance.json`，不写入数据库。窗口启动前先读取配色。
2. 展开未完成卡片，在原位置改标题。回车或失焦保存，Esc 放弃本次修改。中文输入法选词不提交。全空白时恢复原标题。归档卡片需恢复后再编辑。
3. 左滑或点击卡片「⋯」打开「移动到」，选择其他分类。撤回可恢复原分类及排序。删除自定义分类时，记录仍移入「以后再说」。
4. 分类栏「＋」打开管理窗口，点击自定义分类旁的「编辑」，修改名称、图标或配色。保存后保留原有 ID 和关联卡片。

[标题编辑](docs/previews/v0.3.1/02-title.png) · [移动与撤回](docs/previews/v0.3.1/03-move-undo.png) · [分类编辑](docs/previews/v0.3.1/04-category.png)

## 安装与升级

- 安装版面向当前用户，安装位置为 %LOCALAPPDATA%\Programs\MemoFlow，安装后从开始菜单启动。通过 Windows 的“已安装的应用”卸载。安装包不包含数据库，卸载保留用户数据。
- 免安装版与安装版使用相同的程序和数据目录，只需选一种。安装包和程序未做数字签名。
- v0.3.1 与 v0.3 使用完全相同的 SQLite 结构和 user_version = 2，不执行结构迁移。最初的 V1 需要执行一次自动迁移。

1. 先退出旧版。各版本共用 `%LOCALAPPDATA%\MemoFlow\memo_flow.db`，不要同时运行。
2. v0.3.1 检测到原版数据库时，在原目录写入并校验 `memo_flow-before-v2-日期-时间-微秒.db`，随后在事务中升级。若备份失败则不继续。不要用旧程序打开已升级的库，旧程序不能识别软删除。
3. 若需回到 V1，退出两个程序，先将整个数据目录复制到安全位置。另建空的 MemoFlow 数据目录，放入升级前的备份副本，改名为 `memo_flow.db` 后启动旧版。备份只包含升级前的数据。
4. 更换电脑时关闭程序，复制完整数据目录，再在目标电脑相同位置使用 v0.3.1 打开。JSON 是完整快照，目前没有从 JSON 导入的按钮。

## 交互

- 按回车或点击右侧提交按钮添加，Ctrl + N 回到输入区。推荐图标会随提交自动写入，手动选择优先。点「不使用图标」后，本条不带图标。成功提交后恢复自动推荐。
- 点击图标修改，或展开卡片后添加。展开后可选择复制或修改标题，备注失焦保存，停顿半秒也会保存。
- 鼠标拖动、横向滚动或触控板可浏览分类，右边的 + 管理分类。删除自定义分类会把卡片移到「以后再说」，包括历史与软删除记录。
- 收起卡片后右滑 80 像素完成，左滑 80 像素展开管理。圆圈和省略号也可操作。展开备注和选中文字时停用横滑。
- 完成、删除、移至以后再说及从历史恢复均可撤回。底栏保留 8 秒，悬停暂停。连续操作按后进先出顺序撤回，最多 64 步。每次操作或撤回刷新计时，到期清空本次撤回记录。输入框内 Ctrl + Z 只撤销文字。
- 「已完成」跨分类显示，可随时恢复。超过 7 天未更新的待办淡化，「以后再说」除外。
- 标题栏省略号打开导出菜单。Markdown 不包含软删除记录，JSON 包含所有记录及原始字段。请留意备份文件的隐私。软删除到期后记录仍保留在本地数据库中，没有永久清理入口。

## 本地运行与打包

在解压的 memo_flow 目录下用 PowerShell 运行。构建环境为 Python 3.14 x64，运行依赖仅需 pywebview 及其自动安装的依赖。下面的命令默认使用系统安装的 Python 3。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install pywebview==6.2.1 pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py
```

关闭程序，继续打包。

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --clean --onefile --windowed --name MemoFlow --version-file "packaging\version.txt" --icon "frontend\memo.ico" --add-data "frontend;frontend" main.py
powershell.exe -NoProfile -File .\packaging\build-msi.ps1 -Exe .\dist\MemoFlow.exe -OutputPath .\dist\MemoFlow-v0.3.1-Setup-x64.msi
.\dist\MemoFlow.exe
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

### 本版回归检查

- `tests/test_memo.py` 共 11 项。使用临时目录，覆盖标题和空白保护、移动与撤回、分类编辑与冲突保护、偏好文件与数据库隔离，以及原有 7 项。
- 在编辑标题时选中文字、拖动和横向滚动。确认卡片保持原位，输入法确认候选词后继续输入。归档后检查只读状态。
- 跨分类移动后核对两个角标，用 Ctrl + Z 撤回，再试一次按钮撤回。切到深色，关闭重开后检查选择是否保留。
- 自定义分类改为与已有分类仅大小写不同的同名值应失败，保留原名只换色应成功。内置分类不显示编辑入口。

## 源码导航

- main.py 创建窗口、指定数据目录、处理启动兼容。
- backend/db.py 定义旧库基础表、迁移和备份。
- backend/api.py 管理事务、列表、撤回和窗口操作。
- backend/preferences.py 读写独立外观配置，计算启动背景色。
- backend/exports.py 生成两种快照并原子写入原生对话框选定的位置。
- frontend/index.html、style.css 定义窗口、山景、卡片与浮层，memo.ico 为应用图标。
- frontend/appearance.js 在首次绘制前设置外观，监听系统主题切换。
- frontend/editing.js 管理标题编辑、输入法状态和移动目标面板。
- frontend/icons.js 包含图标路径、色调与关键词映射。
- frontend/gestures.js 负责方向锁定、阈值、取消与点击保护。
- frontend/app.js 连接界面状态、串行写入、备注、分类、撤回栈与导出。
- tests/test_memo.py 提供可重复运行的数据库与导出测试。
