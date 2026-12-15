# 变更记录

> 2026-11-09 建立。按时间倒序记录提交；当前版本见 `VERSION`，标签以 `git tag` 为准。建立前的逐版说明未单独保留，回溯以 `git log` 为唯一来源。
>
> 2026-11-10：项目更名 `rename-project` → `rename-project`，产品名统一为 `Rename Project`；内部包目录与打包出参同步改名。此前提交说明中的旧名按历史保留。

| 日期 | 提交 | 说明 |
| --- | --- | --- |
| 2026-12-15 | 未提交 | 4.3.16：数据根迁到 `D:\Apps\renameproject\data`。`code/config.py::DEFAULT_APP_DIR` 与 `v4/api/h_preferences.py::DEFAULT_PREFS_ROOT`、`v4/shell/re_desktop.py::SHARED_ROOT` 同步改（`PT_APP_DIR` / `PT_H_PREFS_ROOT` 覆盖仍生效）；实迁 3 文件 / 2,666 B（`config.json`、`config.local.json`、`re.preferences.local.json`），逐文件 SHA256 全等，旧目录备份后删除；旧位置（`.config/RenameProject`、`%LOCALAPPDATA%/RenameProject`、exe 旁）一次性接管逻辑保持不变；`VERSION` / `web/app-versions.json`(re) / `web/re.html` → 4.3.16，重打包 `rename-project-v4.3.16` |
| 2026-12-15 | 未提交 | 4.3.15：运行数据统一到 `D:/Apps/renameproject/data`，不再读写 Syncthing 共享目录或 exe 旁：界面记忆 `re.preferences.local.json` 与配置 `config.json` / `config.local.json` 均落该目录；`PT_H_PREFS_ROOT` / `PT_APP_DIR` 仍可覆盖；旧 `.config/RenameProject`、`%LOCALAPPDATA%/RenameProject`、exe 旁记忆与旧版 exe 旁 `config.json` / `config.local.json` 首次启动自动接管（只复制不删除）；版本 4.3.15 重打包到 `D:/Ai-Files/Tools/Exe/03-Rename Project（统一命名归位）/rename-project-v4.3.15` |
| 2026-10-28 | `0e0e431` | Prepare standalone Windows release with reproducible packaging |
| 2026-10-28 | `0db881e` | Prepare independent project |
