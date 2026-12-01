# -*- coding: utf-8 -*-
"""rename-project 核心规则引擎 v1.2.0（与 GUI 完全解耦，可独立测试）

v1.2.0 设计改变（2026-09-23）
-----------------------------
v1.1.0 的模型是「一条规则 → 一个类型串（BUS-DX / STEM-MX-02）」，导致：
  * 类型串与归位目录、命名模板三者硬绑，无法「模板和目标拆开」
  * `_` 之后的**自由轨道信息**（`MX Verb ST` / `DX UI` / `Ai FX 1` / `FX 1 MON`）
    一条都识别不了（实测 20/28 失败，含已交付的 17 集成品）

v1.2.0 改为「**目标（Target）+ 轨道信息（info）**」两段式：

    识别（宽松正则） ──► (目标, 集数, 轨道信息, 已捕获字段)
                          │      │      │            │
                          │      │      │            └─ 源名里已带的 日期/版本/用户，优先于全局字段
                          │      │      └─ 原样保留，填进模板的 {轨道信息}
                          │      └─ 补零后填 {集数}
                          └─ 目标表 → 归位目录 + 命名模板（可多选）

目标表（可编辑）：
    MIX  → 归位「集根」   BUS → 归位「BUS/」
    STEM → 归位「STEM/」  AIFX → 归位「STEM/」（AI 音效与 STEM 同目录）

关键安全设计
------------
1. **源名里已有的 日期/版本/用户 优先于全局字段** —— 已合规的文件不会被
   全局字段「顺手改掉」（如 `剧甲 12集 0922 V01 7F_Master` 不会被改成 0923）。
2. **轨道信息原样保留** —— 不重排、不翻译，源文件风格（`DX BUS` vs `BUS-DX`）保持。
3. 计划（plan）与执行（apply）分离；执行前先生成回溯日志。全程零第三方依赖。
"""

import csv
import json
import os
import re
import datetime
import tempfile
from collections import Counter

# ---------------------------------------------------------------------------
# 术语别名（v1.2.0：{档位} → {用户}，旧写法永久兼容）
# ---------------------------------------------------------------------------
# 用户 2026-09-23 指出：`7F` 是混音师/用户代号，不是「档位」。占位符改名为
# `{用户}`；旧配置与旧规则里的 `{档位}` 在展开前统一归一化为 `{用户}`，
# 因此**不会**出现「两个命名组同名」的 re.error。
PLACEHOLDER_ALIAS = {"{档位}": "{用户}", "{Slate}": "{用户}", "{slate}": "{用户}"}

# 模板里可用的占位符（UI 提示用）
TEMPLATE_FIELDS = ("片名", "集数", "日期", "版本", "用户", "轨道信息")

DEFAULT_TEMPLATE = "{片名} {集数}集 {日期} {版本} {用户}_{轨道信息}"

# 「保持原名」：只归类、不改名（配合归位使用）
KEEP_NAME = "保持原名"

# 内置模板（模板库出厂两件套；目标表的出厂分派也引用这里，单一来源）
_TPL_FULL = DEFAULT_TEMPLATE
_TPL_SHORT = "{片名} {集数}_{轨道信息}"

# 内置模板库（GUI 页1 可增删改；页2 每个目标从这里**选一套**）
# B 语义（2026-09-23 用户定案）：每类目标各用各自模板，**不产生多份副本**。
# （A 语义「勾多套＝各生成一份」已否决，理由是重命名场景下音频体积会翻倍。）
DEFAULT_TEMPLATES = [
    {"name": "全格式", "tpl": _TPL_FULL},
    {"name": "短格式", "tpl": _TPL_SHORT},
]


# ---------------------------------------------------------------------------
# 默认目标表（GUI 里可改，改完存 config.json）
# ---------------------------------------------------------------------------
# templates 存**模板内容**（不是名字），core 直接拿去渲染；
# tpl_name 只用于 GUI 回显「这个目标选的是库里哪一套」。
#
# 出厂分派（2026-09-23 用户定案）：**MIX 全格式，其余短格式** ——
# 与用户 FinalMix 手工成品（02/03/04/18/19/20 集）的形态完全同构：
#   集根  剧甲 02集 0923 V01 7F_Master.wav   ← MIX 全格式
#   BUS/  剧甲 02_DX BUS.wav                 ← 短格式
# 注意：17 集（更早交付的全格式 BUS/STEM）在此默认下会被改名，属预期行为
# （用户 2026-09-23 明确拍板「17 集也统一成新风格」）。
DEFAULT_TARGETS = [
    # 2026-11-25 用户报障（祝福 11~23 集）：MIX 出厂绑死「全格式」后，
    # 文件名格式里不含 {用户} 时渲染出 `祝福 11集 1125 V01 _Master`
    # —— 多一个空格，且与界面「命名格式默认跟随文件名格式」相反。
    # 改为跟随全局文件名格式；确实需要 `_Master` 时在目标表选「单独设置」。
    {"name": "MIX", "dir": "", "enabled": True, "eps": "",
     "note": "混音成品/终稿 → 集根目录", "templates": [], "tpl_name": "跟随文件名格式"},
    # 2026-12-01 用户定案（交付文件夹 D:\共享文件夹\交付 为参照）：打包文件夹
    # 与 Master 同名，BUS/STEM/AIFX 不再各建一层子目录、也不再往文件夹名上
    # 拼分类后缀。归位目录（dir）留空 = 平铺进 Master 同名集文件夹；
    # 真要分层时仍可在「分类与去向」里填 BUS / STEM 覆盖。
    {"name": "BUS", "dir": "", "enabled": True, "eps": "",
     "note": "总线分轨 → 集文件夹（与 Master 同名）", "templates": [_TPL_SHORT], "tpl_name": "短格式"},
    {"name": "STEM", "dir": "", "enabled": True, "eps": "",
     "note": "分段素材 → 集文件夹（与 Master 同名）", "templates": [_TPL_SHORT], "tpl_name": "短格式"},
    {"name": "AIFX", "dir": "", "enabled": True, "eps": "",
     "note": "AI 音效（与 STEM 同层）", "templates": [_TPL_SHORT], "tpl_name": "短格式"},
]

# 归位目录名（识别「集目录」时要向上剥掉的层）
CATEGORY_DIR_NAMES = ("MIX", "MIX-MASTER", "BUS", "STEM", "Stem", "AIFX")

# 分类关键词（小写）。`{用户}` 只认 [A-Za-z0-9]{1,8}，`罪恶诱导 36集 Master`
# 这种把 Master 当用户名捕获，必须纠正（2026-12-01 报障的连带问题）。
_CATEGORY_WORDS = frozenset(x.lower() for x in CATEGORY_DIR_NAMES)

# 工程根下的固定容器目录（2026-11-27 用户报障：目标目录选工程根时，
# FinalMix 被当成「集目录」改名，Master 被搬出 FinalMix）。
# 这些名字只表示「装东西的盒子」，绝不能被集前缀渲染结果替换。
CONTAINER_DIR_NAMES = ("FinalMix", "Project", "Audio", "Video", "Revision",
                       "Stem", "BUS", "MIX", "AIFX", "归档")


# ---------------------------------------------------------------------------
# 识别规则族：每行 [目标, 正则, 轨道信息模板]
# ---------------------------------------------------------------------------
# 正则里可用的**宽松占位符**（见 _LOOSE）：
#     {片名}  {集数}（数字+集）  {裸集数}（纯数字）  {日期}  {版本}  {用户}  {轨道信息}
# 之外可写任意普通正则（如显式的 (?P<info>.+) 捕获组）。
# 轨道信息模板用 \g<名字> 引用捕获组；写死字符串则原样使用。
#
# ⚠️ 顺序即优先级（自上而下**首个命中生效**）：越具体的越靠前，
#    「裸集数 + 自由轨道信息」这条兜底规则必须放最后。

# ---- Demo / 无集数形态（v1.3.1 新增，2026-09-23 用户报障）----
# 真实样本（D:\DAW-Project\0-Demo\FinalMix\）：**Demo 工程 = 不分集**，
# 「Demo」占着集数位但不是数字（旧规则 {集数}/{裸集数} 只认纯数字 → 12/12 全失败）。
# 用户手工标准答案（ground truth，2026-09-23）：
#     示例Demo 0923 V02 7F\                                  ← 目录：无集数段、日期 4 位
#         示例Demo 0923 V02 7F_Master.wav                    ← MIX：目录同名 + _Master
#         BUS\示例Demo DX BUS.wav                            ← 短格式：**空格分隔、无下划线**
#         STEM\示例Demo Ai FX 1.wav
# 由此定案三件事：
#   ① Demo 并入片名捕获（show=`示例Demo`），ep 置空 → render() 折叠集数段；
#   ② **日期归一化**：源名 8 位 `20260923` → 渲染 4 位 `0923`（见 normalize_date）；
#   ③ 短格式（已归位态）没有日期可锚，靠「片名含 Demo」识别 → 否则二次扫描全 error。
_DEMO_CORE = r"(?P<show>.+?Demo)\s+(?P<date>\d{4,8})\s+(?P<ver>V\d+)\s+(?P<user>[A-Za-z0-9]{1,8})"
_DEMO_SHORT = r"(?P<show>.+?Demo)"
_DEFAULT_RULES_DEMO = [
    # 全格式（PT 导出原态）：示例Demo 20260923 V02 7F_Ai FX 1
    ["AIFX", _DEMO_CORE + r"_(?P<info>Ai\s*FX(?:\s+\d+)?)$", "\\g<info>"],
    ["BUS", _DEMO_CORE + r"_(?P<info>(?:DX|FX|MX)\s+BUS)$", "\\g<info>"],
    ["MIX", _DEMO_CORE + r"_Master(?:\s+BUS)?$", "Master"],
    ["MIX", _DEMO_CORE + r"_(?P<info>MIX|MIX-MASTER)$", "\\g<info>"],
    ["STEM", _DEMO_CORE + r"_(?P<info>.+)$", "\\g<info>"],
    # 短格式（已归位态）：示例Demo DX BUS / 示例Demo Ai FX 1 —— 必须放 STEM
    # 短版兜底之前；MIX 短版兜住 `示例Demo_Master` 这类极简名
    ["AIFX", _DEMO_SHORT + r"\s+(?P<info>Ai\s*FX(?:\s+\d+)?)$", "\\g<info>"],
    ["BUS", _DEMO_SHORT + r"\s+(?P<info>(?:DX|FX|MX)\s+BUS)$", "\\g<info>"],
    ["MIX", _DEMO_SHORT + r"_Master(?:\s+BUS)?$", "Master"],
    ["STEM", _DEMO_SHORT + r"\s+(?P<info>.+)$", "\\g<info>"],
]

DEFAULT_RULES = _DEFAULT_RULES_DEMO + [
    # ==================== AIFX：AI 音效 ====================
    ["AIFX", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}_(?P<info>Ai\s*FX(?:\s+\d+)?)$", "\\g<info>"],
    ["AIFX", r"^{片名}\s*{裸集数}_(?P<info>Ai\s*FX(?:\s+\d+)?)$", "\\g<info>"],

    # ==================== BUS：总线分轨 ====================
    # 全格式：剧甲 17集 0922 V01 7F_DX BUS  /  ..._BUS-DX
    ["BUS", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}_(?P<info>(?:DX|FX|MX)\s+BUS)$", "\\g<info>"],
    ["BUS", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}_BUS-(?P<info>DX|FX|MX)$", "BUS-\\g<info>"],
    # 裸集数：剧甲20_DX BUS  /  剧丁2_BUS DX Folder  /  剧丁1_DX Folder
    ["BUS", r"^{片名}\s*{裸集数}_(?P<info>(?:DX|FX|MX)\s+BUS)$", "\\g<info>"],
    ["BUS", r"^{片名}\s*{裸集数}_BUS\s+(?P<info>DX|FX|MX)\s+Folder$", "BUS-\\g<info>"],
    ["BUS", r"^{片名}\s*{裸集数}_(?P<info>DX|FX|MX)\s+Folder$", "BUS-\\g<info>"],

    # ==================== MIX：混音成品（放集根） ====================
    # 全格式：剧甲 17集 0922 V01 7F_Master  /  ..._Master BUS  /  ..._MIX-MASTER
    ["MIX", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}_Master(?:\s+BUS)?$", "Master"],
    ["MIX", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}_(?P<info>MIX|MIX-MASTER)$", "\\g<info>"],
    ["MIX", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}$", "Master"],
    # Master Hole 是混音终稿的一种（用户 2026-11-27 报障：之前被 STEM 兜底吃掉）。
    # 关键词兜底：轨道信息里出现 Master / Mix（不区分大小写）→ MIX。
    # 先排除 MX-BUS-Master / DX-BUS-Master 这类总线分轨，否则 STEM 会被误收成 MIX。
    ["MIX", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}_(?P<info>(?i:(?!(?:DX|FX|MX)[- ]BUS).*(?:Master|Mix).*))$", "\\g<info>"],
    # 裸集数：剧甲20_Master BUS  /  剧甲20_Master
    ["MIX", r"^{片名}\s*{裸集数}_Master\s+BUS$", "Master"],
    ["MIX", r"^{片名}\s*{裸集数}_Master$", "Master"],
    # 裸集数关键词兜底：剧甲20_Master Hole / 剧甲20_Mix 1 / 剧甲20_masterhole
    ["MIX", r"^{片名}\s*{裸集数}_(?P<info>(?i:(?!(?:DX|FX|MX)[- ]BUS).*(?:Master|Mix).*))$", "\\g<info>"],
    # 2026-12-01 报障：`罪恶诱导 36集 恢复 Master` —— 集数后面跟的是中文状态词
    # （恢复 / 备份 / 终稿 / Bounce…）再接 Master，段与段之间是**空格**不是下划线。
    # 旧表整条落空：所有带 `_` 的关键词规则要不到分隔符，而唯一能命中的
    # `{片名} {集数} {日期} {版本} {用户}` 又把 `Master` 当成「用户」吞掉
    # （{用户} 只认字母数字），一遇中文干扰词就报「无规则命中」。
    # 修法：允许空格分隔、允许 Master/Mix 前带任意状态词；info 段内**不许出现
    # 下划线**，避免抢走 `…7F_DX Master Verb` 这类本该归 STEM 的分轨名，
    # BUS 总线分轨（DX/FX/MX BUS）也照样排除。轨道信息仍原样保留。
    ["MIX", r"^{片名}\s+{集数}\s*(?:{日期}\s+)?(?:{版本}\s+)?(?:{用户}\s+)?(?P<info>(?i:(?!(?:DX|FX|MX)[- ]BUS)[^_]*?(?:Master|Mix)[^_]*))$", "\\g<info>"],

    # ==================== STEM：分段素材 ====================
    # 全格式 + 自由轨道信息：..._DX 1 / ..._Ai FX 1 / ..._MX Verb ST / ..._DX UI
    ["STEM", r"^{片名}\s+{集数}\s+{日期}\s+{版本}\s+{用户}_(?P<info>.+)$", "\\g<info>"],
    # 兜底：裸集数 + 自由轨道信息（剧甲20_DX 1 / 剧甲13_FX 1 MON / 剧甲12_MX Verb ST）
    ["STEM", r"^{片名}\s*{裸集数}_(?P<info>.+)$", "\\g<info>"],
]

# 默认字段值（模板渲染用，GUI 里可改）
DEFAULT_FIELDS = {
    "片名": "剧丁",
    "日期": "0920",
    "版本": "V01",
    "用户": "7F",
}


# ---------------------------------------------------------------------------
# 宽占位符展开
# ---------------------------------------------------------------------------
# ⚠️ 设计约束（踩过的坑，别重犯）：
#   1. 每个占位符的替换串**必须自带完整括号**，_loose_regex 只管直接替换。
#   2. 捕获组一律用**命名组**；用 \1 \2 位置引用时，任一规则多加一个组就全错位。
#   3. {片名} 用非贪婪 `.+?`，否则会把集数一起吞掉。
_LOOSE = {
    "{片名}": r"(?P<show>.+?)",
    "{集数}": r"(?P<ep>\d+)\s*集",
    "{裸集数}": r"(?P<ep>\d+)(?:\s*集)?",
    "{日期}": r"(?P<date>\d{4,8})",
    "{版本}": r"(?P<ver>[Vv]\s*\d+)",
    "{用户}": r"(?P<user>[A-Za-z0-9]{1,8})",
    "{轨道信息}": r"(?P<info>.+)",
}

# 替换顺序：长的在前，避免 {集数} 抢掉 {裸集数} 的前缀
_PLACEHOLDERS = ("{片名}", "{裸集数}", "{集数}", "{日期}", "{版本}", "{用户}", "{轨道信息}")


def normalize_placeholder(text):
    """把旧占位符别名统一成新写法（{档位} → {用户}）。"""
    out = str(text or "")
    for old, new in PLACEHOLDER_ALIAS.items():
        if old in out:
            out = out.replace(old, new)
    return out


def _loose_regex(pattern):
    r"""把带 {占位符} 的规则展开为可匹配历史命名的正则（不含扩展名）。

    会先把 {档位} 之类旧别名归一化为 {用户}，避免出现同名捕获组。
    """
    out = normalize_placeholder(pattern)
    out = out.replace(r"(?P<ver>V\d+)", r"(?P<ver>[Vv]\s*\d+)")
    # PT metadata may omit date/version/user; explicit episode anchors prevent version digits becoming episodes.
    out = out.replace(r"{集数}\s+{日期}\s+{版本}\s+{用户}",
                      r"{集数}(?:\s+{日期})?(?:\s+{版本})?(?:\s+{用户})?")
    out = out.replace(r"{裸集数}\s+{日期}\s+{版本}\s+{用户}",
                      r"{裸集数}(?:\s+{日期})?(?:\s+{版本})?(?:\s+{用户})?")
    for ph in _PLACEHOLDERS:
        if ph in out:
            out = out.replace(ph, _LOOSE[ph])
    return out


# ---------------------------------------------------------------------------
# 集数解析
# ---------------------------------------------------------------------------

def normalize_ep(raw):
    """集数规范化：'9' -> '09'，'10' -> '10'，非数字原样返回。"""
    s = str(raw).strip()
    if s.isdigit():
        return "%02d" % int(s)
    return s


def ep_int(raw):
    """取集数整数值，用于排序；非数字返回 10**9（排最后）。"""
    s = str(raw).strip()
    return int(s) if s.isdigit() else 10 ** 9


def parse_eps(raw):
    """把「1,3-5」这类集数表达式解析成集合。

    支持：逗号/空格/顿号分隔的单项，以及 a-b 区间。
    返回 set[int]；空输入返回空 set（= 不限集数）。非法片段忽略。
    """
    out = set()
    s = str(raw or "").replace("，", ",").replace("、", ",").replace(";", ",")
    for chunk in s.replace(",", " ").split():
        c = chunk.strip()
        if not c:
            continue
        if "-" in c:
            a, _, b = c.partition("-")
            if a.strip().isdigit() and b.strip().isdigit():
                lo, hi = int(a), int(b)
                if lo > hi:
                    lo, hi = hi, lo
                out.update(range(lo, hi + 1))
        elif c.isdigit():
            out.add(int(c))
    return out


# ---------------------------------------------------------------------------
# 目标表
# ---------------------------------------------------------------------------

class Hit(object):
    """一次识别的结果。"""

    __slots__ = ("target", "ep", "info", "captured", "rule_index")

    def __init__(self, target, ep, info, captured=None, rule_index=-1):
        self.target = target          # 目标名（MIX / BUS / STEM / AIFX ...）
        self.ep = str(ep or "")       # 原始集数（未补零）
        self.info = str(info or "")   # 轨道信息（原样保留的自由文本）
        self.captured = dict(captured or {})   # 源名里已带的字段
        self.rule_index = rule_index


def normalize_targets(raw):
    """清洗目标表：补默认键、丢掉无名项、去重。"""
    if not isinstance(raw, list) or not raw:
        return [dict(t) for t in DEFAULT_TARGETS]
    out, seen = [], set()
    for e in raw:
        if not isinstance(e, dict):
            continue
        name = str(e.get("name", "")).strip().upper()
        if not name or name in seen:
            continue
        seen.add(name)
        tpls = e.get("templates")
        if isinstance(tpls, str):
            tpls = [tpls]
        tpls = [str(t).strip() for t in (tpls or []) if str(t).strip()]
        out.append({
            "name": name,
            "dir": str(e.get("dir", "") or "").strip(),
            "enabled": bool(e.get("enabled", True)),
            "eps": str(e.get("eps", "") or "").strip(),
            "note": str(e.get("note", "") or ""),
            "templates": tpls,
            "tpl_name": str(e.get("tpl_name", "") or "").strip(),
        })
    return out or [dict(t) for t in DEFAULT_TARGETS]


def resolve_targets(targets):
    """目标表统一入口：None / 空列表 → 内置默认表。

    为什么不把「空」解释成「不分层」：目标表是 v1.2.0 的核心模型，没有它
    就不知道 BUS / STEM 该放进集目录下的哪一层。裸调用（脚本、单元测试）
    也应当拿到合理默认，而不是静默把所有文件都堆回集根。
    """
    return targets if targets else DEFAULT_TARGETS


def target_map(targets):
    """目标名 → 目标定义（大小写不敏感）。"""
    return {str(t.get("name", "")).strip().upper(): t for t in (targets or [])}


def target_state(targets, target, ep_raw):
    """判断某个 (目标, 集数) 是否允许处理。返回 (allowed, reason)。"""
    tmap = target_map(targets)
    if not tmap:
        return True, ""
    t = tmap.get(str(target or "").strip().upper())
    if t is None:
        return False, "目标表未列出该目标"
    if not t.get("enabled", True):
        return False, "目标已取消勾选"
    eps = parse_eps(t.get("eps"))
    if eps and ep_int(ep_raw) not in eps:
        return False, "目标限定集数不含 %s 集" % normalize_ep(ep_raw)
    return True, ""


def templates_for(target, targets, global_template):
    """取某个目标要用的模板列表。

    目标没配模板 → 回落到全局模板；空列表同样回落（保证永远有模板可用）。
    """
    t = target_map(targets).get(str(target or "").strip().upper())
    tpls = list((t or {}).get("templates") or [])
    if not tpls:
        tpls = [str(global_template or DEFAULT_TEMPLATE).strip() or DEFAULT_TEMPLATE]
    return tpls


# ---------------------------------------------------------------------------
# 单文件：识别 + 生成新名
# ---------------------------------------------------------------------------

class PlanCanceled(Exception):
    """计划生成被界面中止（用户点「中止扫描」）。"""
    pass


class RuleError(Exception):
    pass


def normalize_date(raw):
    """日期归一化（v1.3.1）：8 位 YYYYMMDD → 4 位 MMDD（20260923 → 0923）。

    为什么：剧甲D 交付与 Demo 工程（用户 2026-09-23 手工标准答案
    `示例Demo 0923 V02 7F`）的日期段都是 **4 位**，而 PT 导出源名可能带
    8 位日期 —— 原样回填会让「源名 20260923」渲染进 4 位体系，出现
    「同一目录 20260923 与 0923 并存」。其余长度（5/6/7 位）非标准形态，
    原样保留不猜。
    """
    s = str(raw or "").strip()
    if len(s) == 8 and s.isdigit():
        return s[4:]
    return s


def normalize_version(raw):
    """V1 / v01 / V 01 become V01; missing or invalid versions default to V01."""
    m = re.fullmatch(r"[Vv]\s*(\d+)", str(raw or "").strip())
    return "V" + m.group(1).zfill(2) if m else "V01"

def cohort_key(path, hit):
    return (os.path.normcase(ep_dir_of(path)), hit.captured.get("片名", "").casefold(), normalize_ep(hit.ep))

def collect_cohort_metadata(paths, rules):
    """Isolate flat episodes and prefer a unique Master value over track counts."""
    groups = {}
    for path in paths:
        hit = identify(os.path.splitext(os.path.basename(path))[0], rules)
        if hit:
            groups.setdefault(cohort_key(path, hit), []).append(hit)
    defaults, versions = {}, {}
    for key, hits in groups.items():
        values = {}
        for field in ("片名", "日期", "用户", "版本"):
            master = {normalize_version(h.captured.get(field)) if field == "版本" else h.captured[field] for h in hits if h.target.upper() == "MIX" and (field == "版本" or h.captured.get(field))}
            all_values = Counter(h.captured[field] for h in hits if h.captured.get(field))
            if len(master) == 1:
                values[field] = next(iter(master))
            elif all_values:
                values[field] = all_values.most_common(1)[0][0]
            if field == "版本":
                versions[key] = next(iter(master)) if len(master) == 1 else False if len(master) > 1 else None
        defaults[key] = values
    return defaults, versions


def _identify_once(filename, rules, targets=None):
    """识别一个文件名（不含扩展名）。识别不了返回 None。

    返回 Hit(target, ep, info, captured)：
      target    目标名，如 BUS / STEM / AIFX / MIX
      ep        原始集数字符串（未补零）
      info      轨道信息（源名 `_` 之后的原文，原样保留）
      captured  源名里已成功捕获的字段（日期/版本/用户/片名），渲染时**优先于全局字段**

    集数取值：只认命名组 ``ep``（{集数} / {裸集数} 展开而来）。
    ⚠️ 不要改成「第一个像数字的捕获组」—— 日期 0920、序号 01 都是数字，
    会误判（曾经的 bug）。
    """
    # Full-format bare episode variants must precede short-name fallbacks.
    rules = rules or DEFAULT_RULES
    expanded = []
    for original_idx, row in enumerate(rules):
        if row and len(row) >= 3:
            expanded.append((original_idx, row))
            if "{集数}" in str(row[1]) and "{日期}" in str(row[1]):
                expanded.append((original_idx, [row[0], str(row[1]).replace(r"\s+{集数}", r"\s*{集数}").replace("{集数}", "{裸集数}"), row[2]]))
    for idx, row in expanded:
        if not row or len(row) < 3:
            continue
        tgt, pattern, out = str(row[0]).strip(), str(row[1]), str(row[2])
        if not tgt:
            continue
        try:
            rx = re.compile(_loose_regex(pattern) + r"$")
        except re.error:
            continue
        m = rx.match(filename)
        if not m:
            continue
        # 裸集数兜底不得越过明确的“数字+集”，吞入日期或 V01 当成集数。
        if "{裸集数}" in pattern:
            if "_" in filename and m.start("ep") > filename.rfind("_"):
                continue  # A track index after the separator cannot be an episode.
            explicit = re.search(r"(?<!\d)\d+\s*集(?=\s|_)", filename)
            if explicit and m.start("ep") != explicit.start():
                continue

        # 展开轨道信息模板里的 \g<info> / \g<lane> ...
        try:
            info = m.expand(out) if "\\" in out else out
        except (re.error, IndexError):
            continue

        gd = m.groupdict() or {}
        ep = gd.get("ep") or ""
        captured = {}
        for src, dst in (("date", "日期"), ("ver", "版本"), ("user", "用户"),
                         ("show", "片名")):
            v = gd.get(src)
            if v:
                v = v.strip()
                captured[dst] = normalize_date(v) if dst == "日期" else normalize_version(v) if dst == "版本" else v
        # 2026-12-01：`{用户}` 会把 Master / Mix / STEM 这类目标关键词当用户名吞掉，
        # 渲染时又多拼一个尾巴。关键词不是用户 —— 退回轨道信息，不写进 captured。
        u = str(captured.get("用户") or "").strip()
        if u and u.lower() in _CATEGORY_WORDS:
            captured.pop("用户", None)
            info = (info or "").strip() or u
        return Hit(tgt, ep, info, captured, idx)
    return None


def identify(filename, rules, targets=None):
    """识别一个文件名（不含扩展名）。识别不了返回 None。

    2026-11-25 修：旧版在「用户」字段为空时渲染出 `V01 _Master`（版本与下划线
    之间多一个空格），这种名字是本工具自己产出的，必须能认回来，否则执行后的
    自动重扫会 13/13 全报「无规则命中」。直接匹配失败时把「空白 + _」折叠后再试。
    """
    hit = _identify_once(filename, rules, targets)
    if hit is None:
        relaxed = re.sub(r"\s+_", "_", str(filename or ""))
        if relaxed != filename:
            hit = _identify_once(relaxed, rules, targets)
    return hit


def render(template, ep_raw, info, fields, captured=None):
    """按模板渲染新文件名主体（**不含扩展名**）。

    - 轨道信息**原样保留、绝不改写**（见 normalize_info 的说明）。
    - 源名已捕获的字段（日期/版本/用户/片名）优先于全局字段。
    - 容错：模板里误写了 .wav 会被剥掉，避免双扩展名。
    """
    tpl = normalize_placeholder(str(template or "").strip())
    # 剥掉模板末尾可能误写的扩展名
    m = re.search(r"\.(wav|aif|aiff|mp3|flac|w64)$", tpl, re.I)
    if m:
        tpl = tpl[:m.start()]

    vals = {k: str(v) for k, v in (fields or {}).items()}
    # 旧配置可能只有「档位」键 → 迁移成「用户」
    for old, new in PLACEHOLDER_ALIAS.items():
        key, nkey = old.strip("{}"), new.strip("{}")
        if key in vals and nkey not in vals:
            vals[nkey] = vals.pop(key)
    for k, v in (captured or {}).items():
        if v:
            vals[k] = str(v)          # 源名已带的字段优先
    vals["集数"] = normalize_ep(ep_raw)
    if not vals["集数"]:
        # 无集数工程（Demo 等，v1.3.1）：模板里的集数段整段折叠——
        #   `{片名} {集数}集 {日期} …` → `{片名} {日期} …`（全格式）
        #   `{片名} {集数}_{轨道信息}` → `{片名} {轨道信息}`（短格式，
        #     连下划线一起折叠 —— 用户手工标准答案是空格分隔、无下划线：
        #     `示例Demo DX BUS`，不是 `示例Demo_DX BUS`）
        tpl = re.sub(r"\s*\{集数\}_", " ", tpl)
        tpl = re.sub(r"\s*\{集数\}\s*集\s*", " ", tpl)
        tpl = re.sub(r"\s*\{集数\}", "", tpl)
        tpl = re.sub(r"\s{2,}", " ", tpl).strip()
    vals["轨道信息"] = normalize_info(info)
    vals["类型"] = vals["轨道信息"]   # 兼容旧模板里的 {类型}
    vals.setdefault("用户", "")
    try:
        out = tpl.format(**vals)
    except KeyError as e:
        raise RuleError("模板里有未知占位符: %s（可用: %s）"
                        % (e, "/".join(TEMPLATE_FIELDS)))
    except (IndexError, ValueError) as e:
        raise RuleError("模板格式错误: %s" % e)
    # 2026-11-25 修：`{用户}` 为空时，模板里的空格会原样留下，
    # 渲染出 `祝福 11集 1125 V01 _Master` —— 版本与下划线之间多一个空格，
    # 而识别规则要求 `{版本} {用户}_Master`，等于「自己生成的名字自己认不回来」。
    # 只折叠「空白 + 下划线」，不动其他分隔。
    return re.sub(r"\s+_", "_", out)


def normalize_info(info):
    """轨道信息规范化 —— **只去首尾空白，其余一律原样保留**。

    ⚠️ 这里曾经给「尾段是纯数字」的序号补零（`DX 1` → `DX 01`），2026-09-23
    用真实数据回归时发现它会**把用户已交付的成品改掉**：
        `剧甲 17集 0922 V01 7F_Ai FX 1.wav` → 被改成 `..._Ai FX 01.wav`
    而 17 集是用户手工做好的标准答案，序号本来就是 1 位。补零属于「顺手改写
    别人的既定命名」，违反本工具「已合规就不动」的核心承诺 —— 故永久取消。

    结论：**轨道信息是识别出来的原文，不是重新生成的**。风格差异
    （`DX BUS` / `BUS-DX` / `DX 1` / `DX 01`）由源文件决定，工具不统一。
    """
    return str(info or "").strip()


#: 「分组文件夹格式」里表示「跟随文件名格式」的写法（留空等价）
FOLLOW_FILE_TEMPLATE = ("", "跟随文件名格式", "MASTER", "{文件名}")


def prefix_template_from_file_template(template):
    """由「文件名格式」推出「分组文件夹格式」：去掉 {轨道信息} 段及其分隔符。

    用户 2026-12-01 定案：打包文件夹要和 Master 同名 —— 文件名格式里没有的
    轨道信息，绝不能再出现在文件夹名上。例如
        `{片名} {集数}集 {日期} {版本}_{轨道信息}` → `{片名} {集数}集 {日期} {版本}`
        `{片名} {集数}_{轨道信息}`               → `{片名} {集数}`
    只去尾部那一段；万一模板里没有 {轨道信息}，原样返回。
    """
    tpl = normalize_placeholder(str(template or "").strip())
    out = re.sub(r"[ _\-]*\{轨道信息\}\s*$", "", tpl).strip()
    return out or tpl


def build_item(path, template, rules, fields, root=None, targets=None,
               rename_ep_dirs=True, date_from_mtime=True, rename_files=True, ep_dir_template=None, group_master=True, rename_subtracks=True, master_version=None, keep_in_place=False):
    """对单个文件算出 (目标绝对路径, Hit, 是否需新建集目录)。识别不了返回 None。

    落点规则（root＝用户在「目标目录」里选的根）：
      * 先找到该文件的**集目录** —— 从父目录向上剥掉 BUS/STEM/MIX 这类分类目录名；
      * root 之内：集目录名统一按「集前缀」模板渲染（剧甲 13/ → 剧甲 13集 0922 V01 7F/），
        与 Master 文件名同构；rename_ep_dirs=False 时维持旧「就地沿用现名」行为；
      * 平铺布局（文件直接堆在 root 且 root 不像集目录）→ 新建渲染名集目录。
    目标表里的 dir（BUS / STEM / 空）决定集目录下的哪一层；出厂表已留空＝平铺。
    2026-12-01 起：文件夹名与 Master 同名，分类名不再拼进文件夹名。
    """
    targets = resolve_targets(targets)
    folder, filename = os.path.split(os.path.abspath(path))
    stem, ext = os.path.splitext(filename)
    hit = identify(stem, rules, targets)
    if hit is None:
        return None
    hit.captured["版本"] = master_version if master_version and hit.target.upper() != "MIX" else normalize_version(hit.captured.get("版本"))

    if keep_in_place:
        # 2026-11-27：用户要「只改名，全部留在原目录」。
        # 此时不计算集目录、不套 BUS/STEM 子目录，只在原文件夹里渲染新文件名。
        dst_dir, need_new_ep = folder, False
    elif not group_master and hit.target.upper() == "MIX":
        dst_dir, need_new_ep = folder, False
    else:
        ep_dir, need_new_ep = _resolve_ep_dir(folder, root, hit, fields, targets,
                                              rename_ep_dirs=rename_ep_dirs,
                                              ep_dir_template=ep_dir_template,
                                              file_template=template)
        t = target_map(targets).get(hit.target.upper())
        sub = str((t or {}).get("dir") or "").strip()
        if sub and _name_has_category_suffix(os.path.basename(ep_dir), sub):
            sub = ""   # 目录名已带 `… STEM` → 不再套一层 STEM\
        # 2026-12-01 用户定案（参照 D:\共享文件夹\交付）：打包文件夹与 Master 同名，
        # **不再**把分类名拼到文件夹后面（旧行为生成过 `太阳神 11集 STEM`，用户报障
        # 「文件夹多了轨道信息后缀」）。归类到哪一层只由目标表的「归位目录」决定；
        # 出厂目标表的归位目录已留空 → 所有文件平铺进 Master 同名集文件夹。
        dst_dir = os.path.join(ep_dir, sub) if sub else ep_dir

    new_stem = _render_for_target(hit, template, dict(fields or {}, 原始名=stem), targets) if rename_files and (rename_subtracks or hit.target.upper() == "MIX") else None
    if new_stem is None:                    # 「保持原名」→ 沿用源名
        new_stem = stem
    elif ext and new_stem.lower().endswith(ext.lower()):
        new_stem = new_stem[: -len(ext)]
    return os.path.join(dst_dir, new_stem + ext), hit, need_new_ep


def _render_for_target(hit, template, fields, targets):
    """按**该目标自己绑定的模板**渲染新名主体。

    这就是「模板和目标拆开」的落点：MIX 走全格式、BUS/STEM 走短格式，
    各改各的、互不干扰。目标没配模板 → 回落全局模板（保证永远有名字可用）。

    「保持原名」（KEEP_NAME）是特殊值：返回 None，由调用方沿用源文件名，
    只做归位、不改名 —— 对应「只改 Master、BUS/STEM 保持原名」那种状态。
    """
    tpls = templates_for(hit.target, targets, template)
    tpl = str(tpls[0]).strip() if tpls else str(template or "").strip()
    if not tpl or tpl == KEEP_NAME:
        return None
    return render(tpl, hit.ep, hit.info, fields, hit.captured)


def _looks_like_ep_dir(name):
    """目录名是否「像集目录」：纯数字、或含「集」字。"""
    n = str(name or "").strip()
    return bool(re.fullmatch(r"\d{1,4}", n)) or ("集" in n)


def _is_category_dir(name):
    n = str(name or "").strip()
    return any(n.casefold() == c.casefold() for c in CATEGORY_DIR_NAMES)


def _is_container_dir(name):
    """是否是工程根下的固定容器（FinalMix / Project / Stem …）。"""
    n = str(name or "").strip()
    return any(n.casefold() == c.casefold() for c in CONTAINER_DIR_NAMES)


def _category_subdirs(targets):
    """目标表里所有非空的「归位目录」名（BUS / STEM / …），保持顺序去重。"""
    out = []
    for t in (targets or []):
        s = str((t or {}).get("dir") or "").strip()
        if s and s.casefold() not in [x.casefold() for x in out]:
            out.append(s)
    return out


def _name_has_category_suffix(name, sub):
    """目录名是否已把某个分类名并在尾部（`太阳神 01集 STEM` / `…_BUS`）。"""
    n = str(name or "").strip()
    s = str(sub or "").strip()
    if not n or not s:
        return False
    nf, sf = n.casefold(), s.casefold()
    if nf == sf:
        return True
    for sep in (" ", "_", "-"):
        tail = sep + sf
        if len(nf) > len(tail) and nf.endswith(tail):
            return True
    return False


def _split_category_suffix(name, cats):
    """把「…集 STEM」拆成 (去掉分类后的前缀, 原样后缀)；没带分类后缀时后缀为 ''。

    2026-11-27 用户理想模板：`FinalMix\\太阳神 01集 STEM\\太阳神 01_D&F.wav`
    —— 集目录已经把分类写进名字里，不能再套一层 `STEM\\`。
    """
    n = str(name or "").strip()
    nf = n.casefold()
    for cat in (cats or []):
        c = str(cat or "").strip()
        if not c:
            continue
        cf = c.casefold()
        if nf == cf:
            return "", n
        for sep in (" ", "_", "-"):
            tail = sep + cf
            if len(nf) > len(tail) and nf.endswith(tail):
                head = n[: len(n) - len(tail)].rstrip(" _-")
                if head:
                    return head, n[len(n) - len(tail):]
    return n, ""


def _container_base(d, root_abs):
    """从文件所在目录向上找最近的固定容器目录；找不到就回落 root。

    目的：目标目录选成工程根时，Master 仍应归到 `FinalMix\\<集目录>`，
    而不是把 FinalMix 改名成 `<集目录>` 搬到工程根。
    """
    probe = d
    while True:
        if _is_container_dir(os.path.basename(probe)):
            return probe
        if os.path.normcase(probe) == os.path.normcase(root_abs):
            break
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return root_abs


def _resolve_ep_dir(folder, root, hit, fields, targets=None, rename_ep_dirs=True, ep_dir_template=None,
                    file_template=None):
    """返回 (集目录绝对路径, 是否需要新建该目录)。

    v1.3.0 起集目录名统一按「集前缀」模板渲染（2026-09-23 用户需求：
    `FinalMix\\13\\` 这类旧目录也要变成 `剧甲 13集 0922 V01 7F`）：
      * 渲染名 == 现名 → 就地（已合规，正是 02/03/04/17~20 集现状）；
      * 渲染名 != 现名 且是「容器目录」（FinalMix/Project/…）的直接子目录
        → 落到渲染名目录（改名语义）；更深层结构（FinalMix/old/13/）不动；
      * 平铺布局（文件直接堆在容器目录/root 且该层不像集目录）→ 新建渲染名集目录。
    rename_ep_dirs=False 时回落旧行为（平铺才建目录，其余就地）。

    2026-11-27 三处修正（用户以 35-太阳神 的 FinalMix 为理想模板报障）：
      ① 集前缀与 Master 文件名同构 → 集数按两位补零（`01` 不是 `1`）；
      ② `FinalMix`/`Project`/`Stem` 这类容器目录永不被当作集目录改名；
      ③ `太阳神 01集 STEM` 这种「分类已并进目录名」的旧目录保持原样，
         不再改名成 `…集` 后另套一层 `STEM\\`。

    2026-12-01 用户改口（参照 D:\\共享文件夹\\交付）：打包文件夹要和 Master 同名，
    所以 ③ 作废 —— `…集 STEM` 改名时去掉分类后缀，落到 Master 同名文件夹；
    同时在 build_item 里取消「分类并进目录名」，不再生成新的 `… STEM` 平行文件夹。
    """
    root_abs = os.path.abspath(root) if root else None
    d = os.path.abspath(folder)
    # 2026-11-27：用户直接把 `…\Stem` 选成目标目录时，Stem 自己就是分类目录，
    # 不能像 `集目录\STEM\` 那样再往上剥一层 —— 一剥就跳出 root，整页变成“已是目标命名”。
    # 剥分类目录的前提是：剥完还在 root 之内，且没剥到 root 本身。
    while _is_category_dir(os.path.basename(d)) and os.path.dirname(d) != d:
        if root_abs and os.path.normcase(d) == os.path.normcase(root_abs):
            break
        parent = os.path.dirname(d)
        if root_abs:
            pn = os.path.normcase(parent)
            rn0 = os.path.normcase(root_abs)
            if not (pn == rn0 or pn.startswith(rn0 + os.sep)):
                break
            if pn == rn0:
                break   # 分类目录是 root 的直接子级 → 它自己是这一层的“盒子”，不再上剥
        d = parent

    if not root_abs:
        return d, False
    dn, rn = os.path.normcase(d), os.path.normcase(root_abs)
    if not (dn == rn or dn.startswith(rn + os.sep)):
        return d, False                      # 不在 root 之内 → 一律不动

    base = _container_base(d, root_abs)
    cur_name = os.path.basename(d)
    at_base = os.path.normcase(d) == os.path.normcase(base)
    looks_ep = _looks_like_ep_dir(cur_name)

    if ep_dir_template is not None and not rename_ep_dirs:
        return d, False
    prefix = ""
    if rename_ep_dirs or (at_base and not looks_ep):
        # 集前缀 = 文件名格式去掉 {轨道信息} 段 → 与 Master 文件名同构。
        # 2026-12-01 用户定案：分组文件夹格式留空（或写「跟随文件名格式」）时，
        # 直接跟随文件名格式自动推导，保证文件夹和 Master 永远同一个格式。
        ep_tpl = str(ep_dir_template or "").strip()
        if ep_tpl in FOLLOW_FILE_TEMPLATE:
            ep_tpl = prefix_template_from_file_template(file_template)
        try:
            if ep_tpl:
                if hit.ep:
                    from naming_formats import render_folder
                    # padding=2 与 normalize_ep 的 "%02d" 一致：`1集` → `01集`
                    prefix = render_folder(ep_tpl,
                                           dict(fields or {}, **hit.captured, 集数=hit.ep),
                                           padding=2, require_episode=True)
            else:
                prefix_tpl = "{片名} {集数}集 {日期} {版本} {用户}"
                prefix = render(prefix_tpl, hit.ep, hit.info, fields, hit.captured)
            # Unnumbered demo projects retain their existing directory.
        except (RuleError, ValueError):
            prefix = ""

    if at_base and not looks_ep:
        # 平铺布局：文件直接堆在容器目录 / root
        if prefix:
            return os.path.join(base, prefix), True
        return d, False

    if rename_ep_dirs and prefix and prefix != cur_name \
            and os.path.dirname(d) == base \
            and not _is_container_dir(cur_name):
        # 2026-12-01 用户定案：文件夹与 Master 同名 —— `太阳神 01集 STEM` 这类旧目录
        # 里的分类后缀不再保留（也不再生出新后缀），统一落到 Master 同名文件夹里，
        # 文件随后按「平铺」规则直接放进该文件夹。旧目录执行后会空出来（只提示不删）。
        return os.path.join(base, prefix), True
    return d, False


# ---------------------------------------------------------------------------
# 目录扫描 + 计划
# ---------------------------------------------------------------------------

def scan_dir(root, recursive=True, exts=(".wav", ".aif", ".aiff", ".mp3", ".flac", ".w64")):
    """列出待处理文件（绝对路径）。隐藏文件跳过。"""
    out = []
    if not os.path.isdir(root):
        return out
    if recursive:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if fn.startswith("."):
                    continue
                if exts and os.path.splitext(fn)[1].lower() not in exts:
                    continue
                out.append(os.path.abspath(os.path.join(dirpath, fn)))
    else:
        for fn in os.listdir(root):
            p = os.path.abspath(os.path.join(root, fn))
            if os.path.isfile(p) and not fn.startswith("."):
                if exts and os.path.splitext(p)[1].lower() not in exts:
                    continue
                out.append(p)
    return sorted(out)


class PlanItem(object):
    __slots__ = ("src", "dst", "target", "info", "ep", "status", "note", "new_dir")

    def __init__(self, src, dst, target="", info="", ep="", status="", note="", new_dir=False):
        self.src = src
        self.dst = dst
        self.target = target      # 目标名（MIX / BUS / STEM / AIFX）
        self.info = info          # 轨道信息
        self.ep = ep
        self.status = status      # ''(待处理) / skip / error / conflict / excluded
        self.note = note
        self.new_dir = new_dir    # 需要新建集目录

    # 兼容 v1.1.0 的属性名
    @property
    def type_str(self):
        return "%s %s" % (self.target, self.info) if self.info else self.target

    @property
    def changed(self):
        return os.path.normcase(self.src) != os.path.normcase(self.dst)


# 疑似衍生文件的轨道信息特征（只提示、不改归属）：
#   `.dup1`（PT 里复制出来的副本）、` MON`（单声道试听版）
_SUSPECT_RE = re.compile(r"(\.dup\w*|\sMON)\s*$", re.I)


def ep_dir_of(path):
    """取文件所属的**集目录**（向上剥掉 BUS/STEM/MIX 这类分类目录名）。

    与 build_item 的落点判定用同一套剥离规则，因此可用作「目录级字段推断」的 key。
    """
    d = os.path.dirname(os.path.abspath(path))
    while _is_category_dir(os.path.basename(d)) and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    return d


def collect_mtime_dates(paths):
    """文件修改时间 → MMDD 日期候选。返回 {绝对路径: '0923'}。

    为什么用 mtime：源文件名（`剧甲2_DX BUS`）和平铺目录里往往**没有任何日期**，
    旧逻辑只能落到全局字段那**一个写死的值** —— 今天导 0923 的活、全局还停在
    0922，就全批错日期（2026-09-23 用户实测踩中，也是「日期规则命中不对」的根因）。
    而 PT/剪映导出的音频 mtime ＝ 导出时刻，与用户手工标注的日期 100% 吻合
    （FinalMix 全量核验：12/13/17 集 mtime 9/22 → 0922；18~20/02~04 集 → 0923）。

    优先级链：源名捕获 > 集目录多数票 > **文件 mtime** > 全局字段。
    """
    out = {}
    for p in paths:
        try:
            out[os.path.abspath(p)] = datetime.datetime.fromtimestamp(
                os.path.getmtime(p)).strftime("%m%d")
        except (OSError, ValueError):
            continue
    return out


def collect_dir_defaults(paths, rules):
    """按「集目录」统计源文件里已带的字段（多数票），作为**目录级默认值**。

    为什么需要：同一集里 Master 已经写成 `剧甲 12集 0922 V01 7F_Master`，
    而该集的 BUS/STEM 还是源名（没有日期）。若直接用全局字段 0923 补，
    就会出现「同一个集目录里 0922 和 0923 并存」的不一致。
    目录级推断让 `0922` 自动继承给同集其它文件。

    字段优先级：**源文件自身捕获 > 集目录多数票 > 全局字段**。
    返回 {集目录绝对路径: {字段: 值}}。
    """
    buckets = {}
    for p in paths:
        stem = os.path.splitext(os.path.basename(p))[0]
        h = identify(stem, rules)
        if h is None or not h.captured:
            continue
        d = ep_dir_of(p)
        for k, v in h.captured.items():
            buckets.setdefault(d, {}).setdefault(k, Counter())[v] += 1
    out = {}
    for d, ks in buckets.items():
        out[d] = {k: c.most_common(1)[0][0] for k, c in ks.items()}
    return out


def mark_conflicts(items):
    """就地标注「冲突 / 已合规」。只处理 status == '' 的项，已标注的不动。

    抽成独立函数的理由：GUI 的「手动分类」替换了某些项的目标路径后，
    必须**只重算这些项**，不能整表重来（否则用户手填的集数会丢）。
    """
    dst_counter = Counter(os.path.normcase(i.dst) for i in items if i.status == "")
    src_set = {os.path.normcase(i.src) for i in items}

    exist = set()
    for i in items:
        folder = os.path.dirname(i.dst)
        if os.path.isdir(folder):
            try:
                for fn in os.listdir(folder):
                    exist.add(os.path.normcase(os.path.join(folder, fn)))
            except OSError:
                pass

    for i in items:
        if i.status:
            continue
        key = os.path.normcase(i.dst)
        if dst_counter[key] > 1:
            i.status = "conflict"
            i.note = "目标名重复（本批内多条命中同名）"
        elif key in exist and key not in src_set:
            i.status = "conflict"
            i.note = "目标名已被现存文件占用"
        elif not i.changed:
            i.status = "skip"
            i.note = "已是目标命名"
    return items


def count_stats(items):
    """汇总统计（GUI 状态栏 / 预览报告共用，避免两处口径不一致）。"""
    stats = {
        "total": len(items),
        "rename": sum(1 for i in items if i.status == ""),
        "skip": sum(1 for i in items if i.status == "skip"),
        "error": sum(1 for i in items if i.status == "error"),
        "conflict": sum(1 for i in items if i.status == "conflict"),
        "excluded": sum(1 for i in items if i.status == "excluded"),
    }
    stats["move"] = sum(1 for i in items if i.status == "" and
                       os.path.normcase(os.path.dirname(i.src)) !=
                       os.path.normcase(os.path.dirname(i.dst)))
    # 目标目录尚不存在 → 执行时会新建（含 BUS/ STEM/ 这类子目录）
    stats["new_dirs"] = len({os.path.normcase(os.path.dirname(i.dst)) for i in items
                             if i.status == "" and not os.path.isdir(os.path.dirname(i.dst))})
    return stats


def make_plan(paths, global_template, rules, fields, targets=None, root=None,
              date_from_mtime=True, rename_ep_dirs=True, rename_files=True, ep_dir_template=None, group_master=True, rename_subtracks=True, should_stop=None, keep_in_place=False):
    """生成计划：返回 (items, stats)。

    安全闸：
      - 识别失败 → error（GUI 里可「手动分类」指定集数与目标）
      - 目标未勾选 / 集数不匹配 → excluded（跳过，不动盘）
      - 目标名重复 → conflict
      - 目标名已被别的现存文件占用 → conflict
      - 新旧名完全相同 → skip

    字段合成顺序（后者覆盖前者）：全局字段 ← 文件 mtime（仅日期，可关）
    ← 集目录多数票；源名已捕获的字段在 render 里再覆盖一次（最高）。

    should_stop：可选回调，每处理 200 个文件调用一次；返回 True 时抛 PlanCanceled，
    让界面能在长扫描中真正中止（4.3.9 期间取消按钮在 pending 时被禁用，无中止入口）。
    """
    targets = resolve_targets(targets)
    items = []
    if not rename_files and not rename_ep_dirs:
        items = [PlanItem(p, p, status="skip", note="文件和文件夹改名均已关闭") for p in paths]
        return items, count_stats(items)
    dir_defaults, master_versions = collect_cohort_metadata(paths, rules)
    mtime_dates = collect_mtime_dates(paths) if date_from_mtime else {}
    for index, p in enumerate(paths):
        if should_stop is not None and index % 200 == 0 and should_stop():
            raise PlanCanceled("计划生成已中止（已处理 %d / %d 个文件）" % (index, len(paths)))
        # 集目录级字段（源文件自身捕获的字段在 render 里再覆盖一次，优先级更高）
        eff_fields = dict(fields or {})
        if date_from_mtime:
            mt = mtime_dates.get(os.path.abspath(p))
            if mt:
                eff_fields["日期"] = mt     # 只兜底「日期」，其余字段不碰
        hit = identify(os.path.splitext(os.path.basename(p))[0], rules)
        key = cohort_key(p, hit) if hit else None
        eff_fields.update(dir_defaults.get(key, {}))
        version = master_versions.get(key)
        if version is False and hit and hit.target.upper() != "MIX" and rename_files and rename_subtracks:
            items.append(PlanItem(p, p, status="error", note="同集 Master 版本不一致，请确认后再改名"))
            continue
        try:
            r = build_item(p, global_template, rules, eff_fields, root=root,
                           targets=targets, rename_ep_dirs=rename_ep_dirs,
                           date_from_mtime=date_from_mtime, rename_files=rename_files, ep_dir_template=ep_dir_template, group_master=group_master, rename_subtracks=rename_subtracks, master_version=version, keep_in_place=keep_in_place)
        except (RuleError, ValueError) as e:
            items.append(PlanItem(p, p, status="error", note=str(e)))
            continue
        if r is None:
            items.append(PlanItem(p, p, status="error", note="无规则命中"))
            continue
        dst, hit, need_new = r
        item = PlanItem(p, dst, hit.target, hit.info, hit.ep, new_dir=need_new)
        ok, why = target_state(targets, hit.target, hit.ep)
        if not ok:
            item.status = "excluded"
            item.note = why
        elif _SUSPECT_RE.search(hit.info):
            # 不是错误、不改归属，只是提醒人类看一眼再执行
            item.note = "疑似衍生文件 %s · 请确认是否要一并交付" % \
                        _SUSPECT_RE.search(hit.info).group(1).strip()
        items.append(item)

    mark_conflicts(items)
    return items, count_stats(items)


def list_emptied_dirs(items):
    """执行（apply_plan）后调用：计划涉及的源集目录里已没有任何文件 → 可回收清单。

    集目录改名（13/ → 剧甲 13集 …）后旧目录会空出来 —— **只报告、不自动删**
    （红线：批量删除走回收站，且删目录必须人类确认）。目录树内只要还有一个
    文件（含子目录里的）就不算空。
    """
    seen = []
    for i in items:
        if i.status != "":
            continue
        d = ep_dir_of(i.src)
        if d not in seen:
            seen.append(d)
    out = []
    for d in seen:
        if not os.path.isdir(d):
            continue
        has_file = any(os.path.isfile(os.path.join(dp, fn))
                       for dp, _dns, fns in os.walk(d) for fn in fns)
        if not has_file:
            out.append(d)
    return sorted(out)


# ---------------------------------------------------------------------------
# 手动分类（识别失败的人工兜底，GUI 页3 用）
# ---------------------------------------------------------------------------

def guess_info_from_name(filename):
    """识别失败时猜「轨道信息」候选：取源名最后一个 `_` 之后的原文。

    用户的真实命名里 `_` 之后就是轨道信息（`剧甲20_DX BUS` → `DX BUS`）。
    猜不准没关系 —— 只用于给「手动分类」对话框预填，用户可以改。
    """
    stem = os.path.splitext(os.path.basename(str(filename)))[0]
    if "_" in stem:
        return stem.rsplit("_", 1)[1].strip()
    return stem.strip()


def manual_plan_item(path, ep, target, info, template, fields, root=None,
                     targets=None, rename_ep_dirs=True, rename_files=True, ep_dir_template=None, group_master=True, rename_subtracks=True, keep_in_place=False):
    """人工分类：对识别失败的文件指定「集数 + 目标 + 轨道信息」后重算落点。

    识别失败的项没有 Hit（正是因为识别不出来才需要人工），所以这里现造一个，
    再走与自动流程**完全相同**的落点/渲染逻辑 —— 保证人工指定的结果和自动
    识别出来的格式一模一样，不会出现两套命名风格。
    """
    targets = resolve_targets(targets)
    if not rename_files and not rename_ep_dirs:
        return PlanItem(path, path, status="skip", note="文件和文件夹改名均已关闭")
    hit = Hit(target, ep, info, {"版本": normalize_version((fields or {}).get("版本"))}, -1)
    folder = os.path.dirname(os.path.abspath(path))
    if keep_in_place:
        dst_dir, need_new = folder, False
    elif not group_master and hit.target.upper() == "MIX":
        dst_dir, need_new = folder, False
    else:
        ep_dir, need_new = _resolve_ep_dir(folder, root, hit, fields, targets,
                                           rename_ep_dirs=rename_ep_dirs,
                                           ep_dir_template=ep_dir_template,
                                           file_template=template)
        t = target_map(targets).get(str(target or "").strip().upper())
        sub = str((t or {}).get("dir") or "").strip()
        if sub and _name_has_category_suffix(os.path.basename(ep_dir), sub):
            sub = ""
        # 与自动流程一致：文件夹与 Master 同名，不再拼分类后缀（2026-12-01）
        dst_dir = os.path.join(ep_dir, sub) if sub else ep_dir

    stem, ext = os.path.splitext(os.path.basename(path))
    new_stem = _render_for_target(hit, template, dict(fields or {}, 原始名=stem), targets) if rename_files and (rename_subtracks or hit.target.upper() == "MIX") else None
    if new_stem is None:
        new_stem = stem
    elif ext and new_stem.lower().endswith(ext.lower()):
        new_stem = new_stem[: -len(ext)]
    return PlanItem(path, os.path.join(dst_dir, new_stem + ext),
                    str(target or "").strip().upper(), str(info or ""), str(ep or ""),
                    new_dir=need_new)


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------

def apply_plan(items, write_log=True, log_path=None, progress=None):
    """Finish target filenames for the whole batch, then move into final groups.

    Per-file staging permits equal basenames in different destination groups.
    Failure rolls the batch back; interrupted staging retains recovery records.
    The CSV always records original paths and actual resulting paths.
    """
    todo = [i for i in items if i.status == ""]
    if not todo:
        return [], [], None
    norm = lambda p: os.path.normcase(os.path.abspath(p))
    done, failed, recovery, entries = [], [], [], []
    sources = {norm(i.src) for i in todo}
    destinations = [norm(i.dst) for i in todo]
    problem = None
    if len(sources) != len(todo) or len(set(destinations)) != len(todo):
        problem = "源或最终目标重复"
    for i in todo:
        if not os.path.isfile(i.src):
            problem = "源文件不存在：%s" % i.src
        if os.path.lexists(i.dst) and norm(i.dst) not in sources:
            problem = "最终目标已存在：%s" % i.dst
    if problem:
        return [], [(i.src, i.dst, "预检失败，未执行：" + problem) for i in todo], None

    def rename_without_overwrite(src, dst):
        if os.path.lexists(dst):
            raise OSError("目标已存在，未覆盖：%s" % dst)
        os.rename(src, dst)

    try:
        if progress:
            progress("阶段1/2：先处理文件重命名")
        for i in todo:
            directory = tempfile.mkdtemp(prefix=".ru_stage_", dir=os.path.dirname(os.path.abspath(i.src)))
            staged = os.path.join(directory, os.path.basename(i.dst))
            entry = {"item": i, "directory": directory, "staged": staged,
                     "current": os.path.abspath(i.src), "grouped": False,
                     "journal": os.path.join(directory, "recovery.json")}
            entries.append(entry)
            with open(entry["journal"], "w", encoding="utf-8") as fh:
                json.dump({"source": os.path.abspath(i.src), "renamed": staged,
                           "destination": os.path.abspath(i.dst)}, fh, ensure_ascii=False)
                fh.flush(); os.fsync(fh.fileno())
            rename_without_overwrite(entry["current"], staged)
            entry["current"] = staged
        if progress:
            progress("阶段2/2：文件名处理已完成，开始打包分组")
        for entry in entries:
            i = entry["item"]
            os.makedirs(os.path.dirname(os.path.abspath(i.dst)), exist_ok=True)
            rename_without_overwrite(entry["current"], os.path.abspath(i.dst))
            entry["current"], entry["grouped"] = os.path.abspath(i.dst), True
        done = [(os.path.abspath(i.src), os.path.abspath(i.dst)) for i in todo]
    except OSError as exc:
        rollback_errors = {}
        # Free all original paths before restoring them (also supports A/B swaps).
        for entry in reversed(entries):
            if entry["grouped"]:
                try:
                    rename_without_overwrite(entry["current"], entry["staged"])
                    entry["current"] = entry["staged"]
                except OSError as error:
                    rollback_errors[entry["item"].src] = str(error)
        for entry in reversed(entries):
            i = entry["item"]
            if norm(entry["current"]) != norm(i.src):
                try:
                    rename_without_overwrite(entry["current"], os.path.abspath(i.src))
                    entry["current"] = os.path.abspath(i.src)
                except OSError as error:
                    rollback_errors[i.src] = str(error)
            if norm(entry["current"]) != norm(i.src):
                recovery.append((os.path.abspath(i.src), entry["current"]))
        for i in todo:
            why = "执行失败，已回退本批：%s" % exc
            if i.src in rollback_errors:
                entry = next(x for x in entries if x["item"] is i)
                why = "执行及回退失败：%s；当前文件：%s；恢复记录：%s" % (rollback_errors[i.src], entry["current"], entry["journal"])
            failed.append((i.src, i.dst, why))

    log_path_out = None
    rows = done + recovery
    if write_log and rows:
        log_path = log_path or os.path.join(os.path.dirname(os.path.abspath(todo[0].src)),
                    "rename_log_%s.csv" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            with open(log_path, "w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.writer(fh); writer.writerow(["原文件", "新文件"]); writer.writerows(rows)
            log_path_out = log_path
        except OSError:
            pass
    # Remove only our own empty staging directories; never delete audio here.
    if not recovery and not (write_log and rows and not log_path_out):
        for entry in entries:
            try:
                if os.path.isfile(entry["journal"]):
                    os.remove(entry["journal"])
                os.rmdir(entry["directory"])
            except OSError:
                pass
    return done, failed, log_path_out


# ---------------------------------------------------------------------------
# 审计快照（R1 · v1.5.0）：执行前把「改名计划（原→新）」落 json 到目标目录旁
# ---------------------------------------------------------------------------

AUDIT_HEADER_KEYS = ("app", "audit_version", "created", "meta", "items")


def write_audit(audit_path, rows, meta=None):
    """把改名计划写成审计 json（执行前调用 —— 中途崩溃也有完整原→新清单）。

    rows = [[原文件, 新文件], …]；meta 任意 dict（GUI 传数量/根目录等）。
    目录不存在会现建；失败抛 OSError（调用方决定是否阻断执行）。
    """
    folder = os.path.dirname(os.path.abspath(audit_path))
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    payload = {
        "app": "rename-project",
        "audit_version": 1,
        "created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "meta": dict(meta or {}),
        "items": [[os.path.abspath(r[0]), os.path.abspath(r[1])] for r in rows],
    }
    with open(audit_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)
    return audit_path


def load_audit(audit_path):
    """读审计 json，返回 (items_rows, meta)；格式不符抛 ValueError。"""
    try:
        with open(audit_path, "r", encoding="utf-8") as fp:
            payload = json.load(fp)
    except (OSError, ValueError) as e:
        raise ValueError("审计文件读取失败: %s" % e)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("审计文件格式不符（缺 items 数组）: %s" % audit_path)
    rows = []
    for r in payload["items"]:
        if isinstance(r, (list, tuple)) and len(r) >= 2 and r[0] and r[1]:
            rows.append([str(r[0]), str(r[1])])
    return rows, payload.get("meta") or {}


# ---------------------------------------------------------------------------
# 撤销（读日志反向改名）
# ---------------------------------------------------------------------------

LOG_HEADER = ["原文件", "新文件"]


def undo_from_log(log_path, dry_run=False):
    """读回溯日志，把「新文件」改回「原文件」。

    日志列顺序是 原文件, 新文件（apply_plan 写出），所以：
        行 = [原文件, 新文件]
        需要检查存在的是 row[1]（新文件），改回 row[0]（原文件）。
    ⚠️ 这两个索引曾写反，导致撤销 100% 失败 —— 改动前先看这段注释。

    倒序执行，防同名交叉。dry_run=True 时只算不改。
    返回 (done, failed)，failed 项为 (新路径, 原路径, 原因)。
    """
    try:
        with open(log_path, "r", encoding="utf-8-sig", newline="") as fp:
            rows = list(csv.reader(fp))
    except OSError as e:
        return [], [(log_path, "", "读取失败: %s" % e)]
    if not rows:
        return [], []
    body = rows[1:] if rows[0][:2] == LOG_HEADER else rows
    return undo_from_rows(body, dry_run=dry_run)


def undo_from_rows(rows, dry_run=False):
    """核心回滚循环（v1.5.0 从 undo_from_log 抽出，审计 json 共用同一实现）。

    rows = [[原文件, 新文件], …]；倒序执行，防同名交叉；
    原名被占用跳过、新文件不存在跳过（8.3 短名先转长路径再试）。
    返回 (done, failed)。
    """
    done, failed = [], []
    for row in reversed(rows):
        if len(row) < 2:
            continue
        old_p, new_p = row[0], row[1]
        if not old_p or not new_p:
            continue
        if not os.path.exists(new_p):
            alt = _try_short_to_long(new_p)
            if alt and os.path.exists(alt):
                new_p = alt
        if not os.path.exists(new_p):
            failed.append((new_p, old_p, "新文件不存在（可能已被移动或删除）"))
            continue
        if os.path.exists(old_p) and os.path.normcase(old_p) != os.path.normcase(new_p):
            failed.append((new_p, old_p, "原文件名已被占用，跳过以免覆盖"))
            continue
        if dry_run:
            done.append((new_p, old_p))
            continue
        try:
            # ⚠️ 改名时新建的目标父目录（集目录\BUS 等）可能已被清理，
            # 反向移动前必须先补回来，否则整批撤销失败。
            parent = os.path.dirname(old_p)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            os.rename(new_p, old_p)
            done.append((new_p, old_p))
        except OSError as e:
            failed.append((new_p, old_p, str(e)))
    return done, failed


def _try_short_to_long(path):
    """把可能含 8.3 短名的路径转成真实长路径；失败返回 None。"""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetLongPathNameW(
            ctypes.c_wchar_p(path), buf, 1024)
        return buf.value if n else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 兼容层：v1.1.0 的「类型串」清单（enabled_types）→ 目标表
# ---------------------------------------------------------------------------

def migrate_enabled_types(enabled_types):
    """把 v1.1.0 的 `enabled_types`（BUS-DX / STEM-MX-* …）折成目标表。

    `BUS-*` → BUS；`STEM-*` → STEM；含 `AI FX` → AIFX；`MIX*` → MIX。
    没被任何条目覆盖的目标置 enabled=False。无有效条目时返回 []（= 用默认表）。
    """
    if not isinstance(enabled_types, list) or not enabled_types:
        return []
    want = {}
    for e in enabled_types:
        if not isinstance(e, dict):
            continue
        t = str(e.get("type", "")).strip().upper()
        if not t:
            continue
        if "AI FX" in t or t.startswith("AIFX"):
            name = "AIFX"
        elif t.startswith("BUS"):
            name = "BUS"
        elif t.startswith("STEM"):
            name = "STEM"
        elif t.startswith("MIX"):
            name = "MIX"
        else:
            continue
        cur = want.setdefault(name, {"enabled": False, "eps": ""})
        if e.get("enabled", True):
            cur["enabled"] = True
        if not cur["eps"]:
            cur["eps"] = str(e.get("eps", "") or "").strip()
    if not want:
        return []
    out = []
    for t in DEFAULT_TARGETS:
        name = t["name"]
        d = dict(t)
        if name in want:
            d["enabled"] = want[name]["enabled"]
            d["eps"] = want[name]["eps"]
        else:
            d["enabled"] = False
        out.append(d)
    return out
