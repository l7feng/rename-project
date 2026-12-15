# v4 · 桌面工具壳

两个 EXE 入口：JY Tools（`/jy.html`）与 Rename Project（`/re.html`），共用同一套 httpd 与 pywebview 壳。

## 结构

```
src/v4/
├─ shell/
│  ├─ httpd.py          # 127.0.0.1 静态服务（端口占用自动 +1）
│  ├─ jy_desktop.py     # JY 壳：JyApi + jy.html，默认 26790
│  ├─ re_desktop.py     # Rename 壳：ReApi + re.html，默认 26791
│  └─ window_memory.py
├─ api/
│  ├─ jy_api.py         # 剪映桥（同进程直调）
│  ├─ re_api.py         # 改名桥
│  ├─ ofx_manager.py
│  └─ h_preferences.py  # 本机界面记忆
└─ web/                 # 实际页面在仓库根 web/
```

## 跑法

```bash
python shell/jy_desktop.py
python shell/jy_desktop.py --shell edge   # WebView2 异常时回退
python shell/re_desktop.py
```
