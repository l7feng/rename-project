# AGENTS.md — Rename Project 协作与发版约定

本文件给后续接手的人/Agent 使用，只写现状与硬约束；面向使用者的口径见 [`README.md`](README.md)。

音效/影视交付目录的批量改名与归位工具：识别「目标（MIX / BUS / STEM / AIFX）+ 轨道信息」两段命名，预览计划后执行，保留操作日志并支持撤销。仓内并存两套实现——`src/rename-project/`（Tk 版主工具）与 `src/v4/`（H 版 Web 外壳，与 JY Tools 共用）。当前交付版本 `4.3.16`（`VERSION`）。

## 目录职责

- `src/rename-project/code/`：Tk 版主工具（`main.py` 入口、`core_rules.py` 规则识别、`naming_formats.py` 命名格式、`config.py` 配置与 `APP_VERSION`、`theme.py` / `widgets.py` / `scrollable.py` / `foldertree.py` / `columns.py` 界面件）；`scripts/按集归位.ps1` 为附带的 PowerShell 助手。
- `src/v4/api/`：H 版后端接口（`re_api.py`、`jy_api.py`、`h_preferences.py`、`ofx_manager.py`）。
- `src/v4/shell/`：H 版外壳（`re_desktop.py` / `jy_desktop.py` 窗口、`httpd.py` 本地服务、`app_version.py` 读版本、`window_memory.py`、`re_folder_drop.py`）。
- `web/`：内嵌界面（`re.html` / `jy.html` 入口页、`js/` 交互、`assets/` 样式与品牌图、`app-versions.json` 各工具版本清单）。
- `tests/`：识别与分组回归（`test_master_group.py`、`test_episode_recognition.py`、`test_group_dir_naming.py`）。
- `tools/`：`build.py`（经典版统一打包入口，含出口目录解析）、`v4_pack/build_v4.py`（H 版打包）、`v4_pack/finish_distribution.py`、`verify_exe.py`（构建后校验）、`sync_scrollable.py`。
- `packaging/`：`build-requirements.txt`（锁定依赖）、`Install-Dependencies.cmd` / `.ps1`、`使用说明.md`。
- `docs/user-manual/`：`quick-guide.txt`、`user-manual.txt`。
- `Temp/`：一次性产物（忽略，仅 `.gitkeep`）；`release/exe/`、`tools/v4_pack/_build_*/`、`build/`、`dist/`、`__pycache__/` 为生成物。
- 仓库根只放 `README.md`、`CHANGELOG.md`、`VERSION`、`LICENSE`、`.gitignore`。

## 命名

- 仓名 `rename-project`；产品名 `Rename Project`；交付 exe `Rename Project.exe`（PyInstaller `--name` 保持 ASCII，完成后加中文 T 版名）。
- `web/app-versions.json` 用短键：`re` = Rename Project、`jy` = JY Tools。
- 主分支 `main`，发版标签 `vX.Y.Z`。
- 版本号不写进目录名与文件名；出口目录名带版本（`rename-project-T-v<版本>`），由打包脚本生成。

## 分支与提交信息

- trunk-based：改动直接提交到 `main`；一次提交只含一个完整目的，可单独回滚。
- 提交信息 `<type>: <主题>`，主题用中文；格式化/搬文件不与功能混提。
- 远端为 `origin` → `https://github.com/l7feng/rename-project.git`。**未获用户授权不 push、不改写历史、不 force push**。

## 开发与运行

- 环境：Windows 10/11 x64；Python（本机 `.venv`；无 venv 时用 `D:\Ai-Files\Tools\BuildEnv\py312\python.exe`）；界面需要 Microsoft Edge WebView2 Runtime（H 版必需，缺失时用 `packaging\Install-Dependencies.cmd` 补装）。
- 依赖：按 `packaging/build-requirements.txt` 精确版本安装（含 tkinterdnd2、pywebview 等），不随手升级。
- 跑主工具（Tk 版）：`python src\rename-project\code\main.py`。
- 操作顺序固定三步：选目录 → 生成计划 → 核对预览后执行；界面记忆与配置落 `D:/Apps/renameproject/data/`。
- H 版界面真源在本仓之外（`D:/Ai-Files/Tools/Html/pt-audio-toolkit/source`），只 clone 本仓不能完整复现 H 版界面。
- 本仓与 JY Tools 共用 `web/`、`tools/`；`tests/` 同时引用 `src/v4` 与 `src/rename-project` 两侧代码，单工具独立运行未验证。
- 同机协作：不自动开 GUI、不抢前台与键鼠、不结束用户正在运行的工具进程；必须目视确认的界面项写进回报待办。

## 构建与打包

- Python 包栈用 PyInstaller onedir（`windowed`），入口统一走脚本，不直接敲 PyInstaller 命令行：
  - 经典版：`python tools\build.py re`；出口 `<out-root>/03-Rename Project/rename-project-T-v<仓库VERSION>/`。
  - H 版：`python tools\v4_pack\build_v4.py re`；出口 `<out-root>/<编号-显示名>/<英文名-H>-v<仓库VERSION>/`。
  - 构建后校验：`python tools\verify_exe.py`。
- `--out-root` 解析链：`PT_EXE_ROOT` 环境变量 → `tools\build.local.json` 的 `out_root`（本机覆盖文件，`*.local.json` 不入库，当前不存在）→ `%USERPROFILE%\pt-toolkit\exe`。
- 同版本重建前，旧包整体移入 `<out-root>/00-归档/<原目录名>-重建前-<时间戳>/`。
- 交付位置 `D:\Apps\renameproject\app\`：`Rename Project.exe`、`_internal\`、`rename-project\`、`THIRD_PARTY`、`Install-Dependencies.cmd` / `.ps1`、`LICENSE`、`README.md`、`使用说明.md`、`SHA256SUMS.txt`；ZIP 必须完整解压后运行（保留 `_internal`）。
- 各工具目录下的 `build.ps1` 只是转发 `tools/build.py` 的薄壳，PowerShell 把 PyInstaller 的 stderr 当错误流的坑由 Python 脚本规避，不要绕回手工调用。

## 版本与发版

- SemVer（`MAJOR.MINOR.PATCH`）：日常开发不动版本号，更新交付版才发版。
- 版本同步点：`VERSION`、`web/app-versions.json` 的 `re` 键、`src/rename-project/code/config.py::APP_VERSION`（Tk 版自有版本号，与交付版本不同源）、`packaging/使用说明.md` 的标题版本、`CHANGELOG.md`。
- `CHANGELOG.md` 为表格形态（日期 / 提交 / 说明），最新在上；未提交条目以"未提交"标注。
- 发布顺序：`python -m pytest tests -q` → 打包 → `tools/verify_exe.py` → 校验产物（退出码、字节数、时间戳、SHA256）→ 备份旧版 → 覆盖 `D:\Apps\renameproject\app\` → 重算 `SHA256SUMS.txt` → 回报。
- 覆盖失败或 exe 被占用时中止并如实回报，不结束用户进程。

## 运行数据落点

- 界面记忆与配置根固定 `D:/Apps/renameproject/data/`：`re.preferences.local.json`、`config.json`、`config.local.json`。
- 覆盖方式：环境变量 `PT_H_PREFS_ROOT`（H 版偏好根）、`PT_APP_DIR`（应用目录）。
- 改名对象是用户交付目录：执行前必须先生成计划并预览；撤销只覆盖最近一次操作，回溯日志随本次操作产生。
- 源码仓内不落运行数据；`build/`、`dist/`、`release/exe/`、`tools/v4_pack/_build_*/` 只放构建中间物。

## 禁止进仓与禁止改动

- 禁止进仓（`.gitignore` 已覆盖）：`__pycache__/`、`*.py[cod]`、`*.egg-info/`、`dist/`、`build/`、`*.spec`（由 `build.ps1` 自动重生成）、`.venv/`、`venv/`、`.env`、`*.local.json`、`config.local.json`、各工具 `code/` 与 `pt-tools/` 下的 `config.json` 与日志、`release/exe/`、`tools/v4_pack/_build_*/`、`**/_build_*/`、`*.log`、`*.toc`、`*.bak-*`、`Temp/*`。
- 不手改：`web/app-versions.json` 以外的构建产物；`*.spec` 视为生成物，不手工维护。
- 例外：`src/jy-tools/tools/jy-draftc/jy-draftc-amd64-windows/jy-draftc.exe` 是刻意入仓的第三方 exe，不得删除。
- 个人运行期配置（`config.json` 等）一律不入库，工具首次运行会自行生成。
- 判据：一条路径能否进仓，看它能否由仓库内容确定性重建。

## 常用命令

- 测试：`.\.venv\Scripts\python.exe -m pytest tests -q`；当前基线：31 passed + 22 subtests passed（约 0.2 秒）。
- 跑主工具：`python src\rename-project\code\main.py`。
- 打包经典版：`python tools\build.py re`；打包 H 版：`python tools\v4_pack\build_v4.py re`；构建后校验：`python tools\verify_exe.py`。
- 指定出口：在上述命令后加 `--out-root <目录>`，或先设 `PT_EXE_ROOT`。
- 测试基线边界：回归只覆盖识别与集数分组，**不覆盖真实目录的批量改名**。
- 收尾：清掉 `build\`、`dist\`、`_build_*` 与一次性日志，仓库内不留构建产物。
