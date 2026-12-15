/* ════════════════════════════════════════════════════════════
   pt-audio-toolkit v4 · re.js（阶段 D：rename-project 五页签）
   桥存在 → 真功能；无桥（浏览器演示态）→ 视觉可看、动作提示去壳内跑
   壳挂点：__onReLine → __appendLog；__onReEvent ← busy/done/plan/applied/undo/ft_built
   ════════════════════════════════════════════════════════════ */
"use strict";

const HAS_BRIDGE = () => !!(window.pywebview && window.pywebview.api);
const api = () => (HAS_BRIDGE() ? window.pywebview.api : null);
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* ── 全局状态 ── */
const state = {
  logN: 0,
  busy: false,
  cfg: null,          // 页1/2 编辑态（template/fields/templates/targets + 页3 选项）
  items: [],          // 当前计划
  stats: {},
  planMode: "all",    // all | master-only
  planReady: false,
  planPending: false,
  planApplying: false,
  refreshAfterApply: false,
  logSel: null,       // 页4 选中 {kind:'log'|'audit', path}
  manualIdx: -1,
  planPage: 0,        // 计划表分页（大目录只渲染当前页）
  planView: [],       // 当前页切片
  planTotal: 0,
  planMessage: "",
  ignorePlanEvent: false,   // 用户取消后屏蔽旧计划事件
};
const PLAN_PAGE_SIZE = 200;   // 单页行数上限：5000 项也不会一次性建 3 万节点

/* ── 日志（五页共用一个流；超过上限裁掉最早的，避免长任务堆爆 DOM） ── */
const LOG_LIMIT = 800;
function log(msg, cls) {
  const el = $("log");
  if (!el) return;
  const d = document.createElement("div");
  if (cls) d.className = cls;
  d.textContent = new Date().toTimeString().slice(0, 8) + "  " + msg;
  el.appendChild(d);
  while (el.childElementCount > LOG_LIMIT) el.removeChild(el.firstElementChild);
  el.scrollTop = el.scrollHeight;
  const cnt = $("logCnt");
  if (cnt) cnt.textContent = "（" + (++state.logN) + " 条）";
}
window.__appendLog = (cls, msg) => log(msg, cls || "");
window.__onReLine = window.__appendLog;   // 浏览器直开兜底（壳会覆盖，行为等价）

/* ── 桥调用统一兜底：异常一律转成可读日志，不留悬空 Promise ── */
async function callApi(method, ...args) {
  const bridge = api();
  if (!bridge) {
    log("演示态：该操作需在壳内运行", "info");
    return { ok: false, demo: true, message: "演示态不支持该操作" };
  }
  try {
    const fn = bridge[method];
    if (typeof fn !== "function") {
      log("桥接缺少方法：" + method, "err");
      return { ok: false, message: "桥接缺少方法 " + method };
    }
    const r = await fn(...args);
    return r == null ? { ok: false, message: "桥接无返回" } : r;
  } catch (e) {
    const text = (e && e.message) ? e.message : String(e);
    log("调用失败（" + method + "）：" + text, "err");
    return { ok: false, message: text };
  }
}

/* ── 应用内确认框：替代原生 confirm，保持玻璃界面一致；Esc 取消、焦点回到主按钮 ── */
function confirmModal(opts) {
  return new Promise((resolve) => {
    const title = (opts && opts.title) || "确认操作";
    const body = (opts && opts.body) || "";
    const okText = (opts && opts.okText) || "继续";
    const cancelText = (opts && opts.cancelText) || "取消";
    const danger = !!(opts && opts.danger);

    const mask = document.createElement("div");
    mask.className = "re-modal-mask";
    mask.innerHTML =
      "<div class='re-modal' role='dialog' aria-modal='true' aria-labelledby='reModalTitle'>" +
      "<h3 id='reModalTitle'>" + esc(title) + "</h3>" +
      "<div class='re-modal-body'>" + body.split("\n").map((line) => "<p>" + esc(line) + "</p>").join("") + "</div>" +
      "<div class='re-modal-actions'>" +
      "<button type='button' class='btn ghost sm' data-act='cancel'>" + esc(cancelText) + "</button>" +
      "<button type='button' class='btn " + (danger ? "danger" : "primary") + " sm' data-act='ok'>" + esc(okText) + "</button>" +
      "</div></div>";
    document.body.appendChild(mask);

    const prevFocus = document.activeElement;
    const done = (value) => {
      mask.remove();
      document.removeEventListener("keydown", onKey, true);
      if (prevFocus && typeof prevFocus.focus === "function") prevFocus.focus();
      resolve(value);
    };
    const onKey = (event) => {
      if (event.key === "Escape") { event.preventDefault(); done(false); }
      else if (event.key === "Enter" && document.activeElement !== mask.querySelector("[data-act='cancel']")) {
        event.preventDefault(); done(true);
      }
    };
    mask.querySelector("[data-act='ok']").onclick = () => done(true);
    mask.querySelector("[data-act='cancel']").onclick = () => done(false);
    mask.onclick = (event) => { if (event.target === mask) done(false); };
    document.addEventListener("keydown", onKey, true);
    mask.querySelector("[data-act='ok']").focus();
  });
}

/* ── 壳事件 ── */
function onShellEvent(name, value) {
  if (name === "busy") {
    state.busy = !!value;
    if (!state.busy) state.planPending = false;   // 任务收尾：pending 一定不再成立
    $("envBadge").textContent = value ? "⏳ 任务运行中…" : "就绪";
    syncPlanControls();
    if (!state.busy && state.refreshAfterApply) {
      state.refreshAfterApply = false;
      doPlan(state.planMode);
    }
  } else if (name === "plan") {
    if (state.ignorePlanEvent) return;            // 用户已取消，旧结果不再覆盖界面
    renderPlan(filterPlanForMode(value || {}));
  } else if (name === "done") {
    if (!value || !value.ok) state.planPending = false;
    syncPlanControls();
  } else if (name === "applied") {
    onApplied(value || {});
  } else if (name === "undo") {
    log("撤销完成：成功 " + (value && value.done) + " ｜ 失败 " + (value && value.failed),
        value && value.failed ? "err" : "ok");
  } else if (name === "ft_built") {
    log(value.message || ((value.failed ? "工程目录建立失败：新建 " : "工程目录建立完成：新建 ") + value.created + " / 跳过 " + value.skipped + " / 失败 " + value.failed),
        value.failed || value.ok === false ? "err" : "ok");
    if (value.project_root) state.lastFtRoot = value.project_root;
    /* 建成后解锁并进位：下一个工程直接用「最大序号+1 / 今天」，不用再点提取 */
    if (!value.failed && value.ok !== false && value.created > 0) {
      ftAuto.seq = ftAuto.date = true;
      setTimeout(() => ftAutofill({ force: true, silent: true }), 0);
    }
  }
}
window.__onShellEvent = onShellEvent;
window.__onReEvent = onShellEvent;

/* ── 页签路由 ── */
/* 2026-11-20：命名设置 / 分类与去向 / 改名记录 不再占顶部页签，
   改为页面内按钮打开弹窗（js/re-modals.js）。goto("rule") 等旧调用自动落到弹窗。 */
const PAGES = ["run", "folder"];
const MODAL_PAGES = { target: "target", undo: "undo" };
function goto(page) {
  if (MODAL_PAGES[page] && window.reModal) { window.reModal.open(MODAL_PAGES[page]); return true; }
  if (!PAGES.includes(page)) return false;
  const main = document.querySelector("main");
  if (main) main.scrollTop = 0;
  let switched = false;
  PAGES.forEach((p) => {
    const panel = $("page-" + p), tab = $("tab-" + p);
    if (panel) { panel.classList.toggle("on", p === page); if (p === page) switched = true; }
    if (tab) tab.classList.toggle("on", p === page);
  });
  if (switched) state.page = page;
  /* 回到「新建工程目录」时再识别一次：跨天打开也要用今天的立项日期 */
  if (switched && page === "folder") setTimeout(() => { if (typeof ftAutofill === "function") ftAutofill(); }, 0);
  return switched;
}
function bindTabs() {
  /* 事件委托：页签按钮被重建、onclick 被覆盖或绑定链中断时，点击仍然生效。
     捕获阶段监听，避免页面内脚本 stopPropagation 吞掉切换。 */
  const nav = document.querySelector("nav.naming-nav") || document.querySelector("nav.tabs");
  if (!nav || nav.dataset.tabsBound === "1") return;
  nav.dataset.tabsBound = "1";
  nav.addEventListener("click", (event) => {
    const tab = event.target.closest('[id^="tab-"]');
    if (!tab || !nav.contains(tab)) return;
    const page = tab.id.slice(4);
    if (!PAGES.includes(page)) return;
    if (!goto(page)) log("页签切换失败：找不到 page-" + page + "，请重启工具", "err");
  }, true);
  PAGES.forEach((p) => {
    const tab = $("tab-" + p);
    if (tab) tab.onclick = () => goto(p);
  });
}

/* ── 风格 / 主题切换（家族级偏好，与 pt/剪映共用一份配置） ── */

/* ── 浏览 ── */
async function pickDir(inputId, title) {
  if (!api()) { log("演示态：目录选择需在壳内运行", "info"); return; }
  try { const d = await api().pick_directory(title || "选择目录", $(inputId).value.trim(), inputId); if (d) { $(inputId).value = d; window.ToolPrefs.touch(inputId); if(inputId === "ftTplRoot") updateNamingSamples(); } }
  catch (e) { log("选择失败：" + e, "err"); }
}
async function pickFile(title, kinds) {
  if (!api()) { log("演示态：文件选择需在壳内运行", "info"); return null; }
  try { return await api().pick_file(title || "选择文件", kinds || "csv", $("undoRoot").value.trim(), "undoFile:" + (kinds || "csv")); }
  catch (e) { log("选择失败：" + e, "err"); return null; }
}

/* ══════════ 页 1：字段与模板 ══════════ */
/* 2026-12-01：「项目信息（可选）」面板撤掉，字段值仍由配置里的 fields 提供；
   界面节点不存在时一律返回空串，不再抛错。 */
const FIELD_IDS = [["fProject", "片名"], ["fDate", "日期"], ["fVer", "版本"], ["fUser", "用户"]];
function fv(id) { const n = $(id); return n ? n.value.trim() : ""; }
function fieldsFromUi() {
  /* 面板已撤：节点全不在时沿用配置里的 fields，别把用户存过的值覆盖成空 */
  if (!FIELD_IDS.some(([id]) => $(id))) return Object.assign({}, (state.cfg && state.cfg.fields) || {});
  return { "片名": fv("fProject"), "日期": fv("fDate"), "版本": fv("fVer"), "用户": fv("fUser") };
}
function fillRule(cfg) {
  $("tplGlobal").value = (cfg && cfg.template) || "";
  const f = (cfg && cfg.fields) || {};
  FIELD_IDS.forEach(([id, key]) => { const n = $(id); if (n) n.value = f[key] || ""; });
  renderTplTbl();
  updateSample();
}
function renderTplTbl() {
  /* 2026-11-20：模板库（既有分类格式）UI 已撤掉，数据仍留在配置里，
     这里只在不存在的界面上空转，避免旧入口抛错 */
  if (!$("tplTbl")) return;
  const tpls = (state.cfg && state.cfg.templates) || [];
  if (!tpls.length) { $("tplTbl").innerHTML = "<div class='empty'>（模板库为空）</div>"; return; }
  $("tplTbl").innerHTML = "<table><thead><tr><th style='width:110px'>名称</th><th>模板</th><th style='width:50px'></th></tr></thead><tbody>" +
    tpls.map((t, i) =>
      "<tr><td><b>" + esc(t.name) + "</b></td>" +
      "<td><input type='text' data-i='" + i + "' class='tpl-edit' value=\"" + esc(t.tpl) + "\" style='width:100%'></td>" +
      "<td><button class='btn danger sm' data-del='" + i + "'>删</button></td></tr>").join("") +
    "</tbody></table>";
  $("tplTbl").querySelectorAll(".tpl-edit").forEach((inp) => {
    inp.onchange = () => { state.cfg.templates[+inp.dataset.i].tpl = inp.value.trim(); updateSample(); };
  });
  $("tplTbl").querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = () => { state.cfg.templates.splice(+b.dataset.del, 1); renderTplTbl(); updateSample(); };
  });
}
function updateSample() {
  const f = fieldsFromUi();
  let s = $("tplGlobal").value || "";
  Object.entries({ "片名": f["片名"] || "剧名", "集数": "13", "日期": f["日期"] || "0929",
                   "版本": f["版本"] || "V01", "用户": f["用户"] || "7F",
                   "轨道信息": "DX BUS", "原始名": "原文件名" }).forEach(([k, v]) => {
    s = s.split("{" + k + "}").join(v);
  });
  $("tplSample").textContent = s + ".wav";
}
/* 2026-12-01：撤掉「保存为默认」，规则改成改一下就自动存（防抖 600ms，成功不刷日志）。
   quiet=true 时只报错，不报成功——自动保存不该把运行日志塞满。 */
async function saveRule(opts) {
  const quiet = !!(opts && opts.quiet);
  if (!state.cfg) state.cfg = {};
  state.cfg.template = $("tplGlobal").value.trim();
  state.cfg.fields = fieldsFromUi();
  if (!api()) { if (!quiet) log("演示态：保存需在壳内运行", "info"); return; }
  const r = await callApi("save_config_patch", {
    template: state.cfg.template, fields: state.cfg.fields,
    templates: state.cfg.templates || [], rename_subtracks: $("runRenameSubtracks").checked, group_master: $("runGroupMaster").checked, rename_files: $("runRenameFiles").checked,
    rename_ep_dirs: $("runRenameDirs").checked, ep_dir_template: $("runDirFormat").value.trim(),
    foldertree: {...(state.cfg.foldertree || {}), episode_template: $("ftEpFormat").value.trim(), episode_padding: +$("ftEpPadding").value, project_template: $("ftProjectFormat").value.trim()} });
  if (!r.ok) log("✗ " + r.message, "err");
  else if (!quiet) log("✓ " + r.message, "ok");
}
/* 自动保存：这些控件一改就排一次保存，连点时只留最后一次 */
let autoSaveTimer = 0;
function scheduleAutoSave() {
  if (autoSaveTimer) clearTimeout(autoSaveTimer);
  autoSaveTimer = setTimeout(() => { autoSaveTimer = 0; saveRule({ quiet: true }); }, 600);
}
function bindAutoSave() {
  ["tplGlobal", "runDirFormat", "runExts", "runRecursive", "runMtime",
   "runRenameDirs", "runGroupMaster", "runRenameSubtracks", "runRenameFiles"].forEach((id) => {
    const n = $(id);
    if (!n) return;
    n.addEventListener("input", scheduleAutoSave);
    n.addEventListener("change", scheduleAutoSave);
  });
}

/* ══════════ 页 2：目标表 ══════════ */
function renderTgtTbl() {
  const tpls = (state.cfg && state.cfg.templates) || [];
  const tgts = (state.cfg && state.cfg.targets) || [];
  if (!tgts.length) { $("tgtTbl").innerHTML = "<div class='empty'>（目标表为空——点「恢复出厂」或手动添加）</div>"; return; }
  
  $("tgtTbl").innerHTML = "<table><thead><tr>" +
    "<th style='width:44px'>启用</th><th style='width:70px'>目标</th><th style='width:70px'>归位目录</th>" +
    "<th style='width:90px'>集数</th><th>说明</th><th style='width:210px'>命名格式</th><th style='width:44px'></th>" +
    "</tr></thead><tbody>" +
    tgts.map((t, i) =>
      "<tr><td><input type='checkbox' data-en='" + i + "'" + (t.enabled ? " checked" : "") + "></td>" +
      "<td><input type='text' data-name='" + i + "' value=\"" + esc(t.name) + "\" style='width:100%;min-width:60px'></td>" +
      "<td><input type='text' data-dir='" + i + "' value=\"" + esc(t.dir || "") + "\" style='width:60px'></td>" +
      "<td><input type='text' data-eps='" + i + "' value=\"" + esc(t.eps || "") + "\" style='width:80px' placeholder='全集'></td>" +
      "<td><input type='text' data-note='" + i + "' value=\"" + esc(t.note || "") + "\" style='width:100%'></td>" +
      "<td><select data-tpl='" + i + "'><option value=''>跟随文件名格式</option><option value='custom'>单独设置</option></select>" +
      "<input type='text' data-format='" + i + "' value=\"" + esc((t.templates || [])[0] || "") + "\" style='width:100%;margin-top:4px'></td>" +
      "<td><button class='btn danger sm' data-del='" + i + "'>删</button></td></tr>").join("") +
    "</tbody></table>";
  $("tgtTbl").querySelectorAll("[data-name]").forEach((el) => {
    el.onchange = () => {
      const index = +el.dataset.name, target = state.cfg.targets[index];
      const previous = target.name, name = el.value.trim().toUpperCase();
      if (!name || state.cfg.targets.some((t, i) => i !== index && t.name.toUpperCase() === name)) {
        el.value = previous;
        log("目标名称不能为空或重复", "err");
        return;
      }
      target.name = name;
      el.value = name;
      const rules = state.cfg.rules?.length ? state.cfg.rules : state.defaults?.rules || [];
      state.cfg.rules = rules.map(row => row[0].toUpperCase() === previous.toUpperCase() ? [name, ...row.slice(1)] : [...row]);
    };
  });
  $("tgtTbl").querySelectorAll("[data-en]").forEach((el) => {
    el.onchange = () => { state.cfg.targets[+el.dataset.en].enabled = el.checked; };
  });
  $("tgtTbl").querySelectorAll("[data-dir]").forEach((el) => {
    el.onchange = () => { state.cfg.targets[+el.dataset.dir].dir = el.value.trim(); };
  });
  $("tgtTbl").querySelectorAll("[data-eps]").forEach((el) => {
    el.onchange = () => { state.cfg.targets[+el.dataset.eps].eps = el.value.trim(); };
  });
  $("tgtTbl").querySelectorAll("[data-note]").forEach((el) => {
    el.onchange = () => { state.cfg.targets[+el.dataset.note].note = el.value.trim(); };
  });
  $("tgtTbl").querySelectorAll("[data-tpl]").forEach((el) => {
    const t = state.cfg.targets[+el.dataset.tpl];
    const input = $("tgtTbl").querySelector('[data-format="' + el.dataset.tpl + '"]');
    el.value = (t.templates || []).length ? "custom" : "";
    input.disabled = !el.value;
    input.onchange = () => { t.templates = input.value.trim() ? [input.value.trim()] : []; t.tpl_name = ""; };
    el.onchange = () => {
      t.tpl_name = "";
      t.templates = el.value ? [input.value.trim() || $("tplGlobal").value] : [];
      input.value = t.templates[0] || "";
      input.disabled = !el.value;
    };
  });
  $("tgtTbl").querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = () => { state.cfg.targets.splice(+b.dataset.del, 1); renderTgtTbl(); };
  });
}
async function saveTargets() {
  if (!api()) { log("演示态：保存需在壳内运行", "info"); return; }
  const r = await callApi("save_config_patch", { targets: (state.cfg && state.cfg.targets) || [], rules: (state.cfg && state.cfg.rules) || [] });
  log(r.ok ? "✓ " + r.message : "✗ " + r.message, r.ok ? "ok" : "err");
}

/* ══════════ 页 3：计划与执行 ══════════ */
function runParams(mode = "all") {
  const params = {
    root: $("runRoot").value.trim(),
    exts: $("runExts").value.trim(),
    recursive: $("runRecursive").checked,
    date_from_mtime: $("runMtime").checked,
    rename_ep_dirs: $("runRenameDirs").checked,
    rename_subtracks: $("runRenameSubtracks").checked, group_master: $("runGroupMaster").checked, rename_files: $("runRenameFiles").checked, ep_dir_template: $("runDirFormat").value.trim(),
    keep_in_place: mode === "rename-only",
    template: $("tplGlobal").value.trim(),
    fields: fieldsFromUi(),
    targets: (state.cfg && state.cfg.targets) || [],
    rules: (state.cfg && state.cfg.rules) || [],
  };
  if (mode === "master-only") {
    params.rename_ep_dirs = false;
    params.rename_subtracks = false;
    params.group_master = false;
    params.rename_files = true;
  }
  if (mode === "rename-only") {
    /* 只改名、全部留在原目录：不建集目录，不套 BUS/STEM 子目录 */
    params.rename_ep_dirs = false;
    params.group_master = false;
    params.rename_files = true;
  }
  return params;
}
function filterPlanForMode(plan) {
  if (state.planMode !== "master-only") return plan;
  const all = plan.items || [];
  const items = all.filter((item) => String(item.target || "").toUpperCase() === "MIX");
  const stems = all.filter((item) => String(item.target || "").toUpperCase() !== "MIX").length;
  let message = plan.message;
  if (!items.length) {
    message = all.length
      ? "没有 MIX 混音成品；当前 " + stems + " 项是 STEM 分轨。"
        + "（_MX-BUS-Master 名字带 Master，但属于 STEM 分轨，不是混音成品）"
        + " 如果这个目录本来就没有 Master，请把目标目录选到上一层，或切到「完整打包」。"
      : "扫描范围内没有音频文件。";
  }
  return { ...plan, items, total: items.length, stats: recomputeStats(items), message };
}
/* 计划区控件状态：唯一出口。busy / planReady / planApplying 三者在这里统一裁决，
   任何输入控件都不得再直接写 btnApply.disabled（4.3.9 就是三处各写一次导致状态打架）。 */
function planCount() { return state.stats.rename ?? state.stats[""] ?? 0; }
function planBad() { return (state.stats.error || 0) + (state.stats.conflict || 0); }
function syncPlanControls() {
  const masterOnly = state.planMode === "master-only";
  const renameOnly = state.planMode === "rename-only";
  const n = planCount();
  const apply = $("btnApply");
  apply.textContent = masterOnly ? "▶ 执行 Master 改名"
    : renameOnly ? "▶ 执行原地改名" : "▶ 执行重命名";
  apply.disabled = !!state.busy || !state.planReady || state.planApplying || !n;
  apply.title = state.planApplying ? "正在执行，请等待完成"
    : state.busy ? "有其他任务运行中"
    : !state.planReady ? "请先生成计划"
    : !n ? "没有待处理的文件" : "";
  const cancel = $("btnCancelPlan");
  cancel.hidden = !(state.planReady || state.planPending);
  /* 扫描中允许中止：planPending 期间「取消」变「中止扫描」，真正打断后台线程。 */
  cancel.disabled = state.planApplying || (state.busy && !state.planPending);
  cancel.textContent = state.planPending ? "■ 中止扫描" : "取消本次计划";
  ["planModeAll", "planModeMaster"].forEach((id) => { $(id).disabled = state.busy || state.planPending; });
  $("runModeHint").textContent = masterOnly
    ? (state.planPending ? "正在生成 Master 专用计划……可随时中止。"
      : state.planApplying ? "正在执行 Master 改名；不能中途取消，完成后可用改名记录撤销。"
      : state.busy ? "当前有其他任务运行；完成后可继续处理 Master 计划。"
      : state.planReady ? "Master 专用计划：仅改名，文件留在原目录。可执行或取消本次计划。"
      : "Master 专用模式：选择目录后生成计划。")
    : renameOnly
    ? (state.planPending ? "正在生成「只改名」计划……可随时中止。"
      : state.planApplying ? "正在原地改名；不能中途取消，完成后可用改名记录撤销。"
      : state.busy ? "当前有其他任务运行；完成后可继续处理原地改名计划。"
      : state.planReady ? "原地改名计划：全部文件留在原目录，只改文件名。"
      : "只改名模式：不建集目录、不套 BUS/STEM，文件全部留在原目录。")
    : (state.planPending ? "正在生成计划……可随时中止。"
      : state.planApplying ? "正在执行重命名；不能中途取消，完成后可用改名记录撤销。"
      : state.planReady ? "计划已生成；确认预览后执行，或取消本次计划。"
      : "先生成计划，再执行。");
  /* 模式联动：仅命名 Master / 只改名时锁定不参与打包的规则（ui-refine.js 提供，缺失时静默跳过）。 */
  if (window.uiApplyModeLock) window.uiApplyModeLock(masterOnly ? "master-only" : renameOnly ? "rename-only" : "all");
}
async function doPlan(mode = state.planMode) {
  if (!api()) { log("演示态：扫描需在壳内运行（python shell/re_desktop.py）", "info"); return; }
  if (state.busy) { log("已有任务在进行中", "err"); return; }
  state.planMode = mode;
  state.planReady = false;
  state.planPending = true;
  state.planApplying = false;
  state.planParams = null;
  state.ignorePlanEvent = false;
  state.items = [];
  state.stats = {};
  state.planTotal = 0;
  state.planMessage = "正在生成计划……";
  /* 占位渲染传 ready=false：不动 planPending，pending 由本函数独占管理 */
  renderPlan({ items: [], total: 0, stats: {}, message: "正在生成计划……" }, false);
  syncPlanControls();
  const bail = (message, cls) => {
    state.planPending = false;
    state.planParams = null;
    renderPlan({ items: [], total: 0, stats: {}, message: message }, false);
    syncPlanControls();
    if (cls) log(message, cls);
  };
  try {
    await window.ToolPrefs.flush();
    const p = runParams(mode);
    if (mode !== "master-only" && !$("runDirFormat").checkValidity()) {
      $("runGroupDetails").open = true;
      $("runDirFormat").reportValidity();
      bail("命名格式无效，未生成计划", "err");
      return;
    }
    if (!p.root) { bail("请先选择目标目录", "err"); return; }
    state.planParams = JSON.stringify(p);
    const r = await callApi("plan", p);
    if (!r.ok) { bail("✗ " + r.message, "err"); return; }
    log("✓ " + r.message, "ok");
    if (Array.isArray(r.items)) renderPlan(filterPlanForMode(r));
    /* 后台计划结果走 plan 事件；空计划直接清空预览。 */
  } catch (e) { bail("扫描异常：" + e, "err"); }
}
const STATUS_LABEL = { "": "待处理", skip: "跳过", error: "错误", conflict: "冲突", excluded: "排除" };
const PLAN_PRIORITY = { "": 0, error: 1, conflict: 1, excluded: 2, skip: 3 };

/* 行内路径压缩：root 只算一次，不再逐行 replaceAll + toLowerCase */
function makeShortener() {
  const root = ($("runRoot").value.trim() || "").replaceAll("\\", "/").replace(/\/+$/, "").toLowerCase();
  return (raw) => {
    const normalized = String(raw || "").replaceAll("\\", "/");
    if (root && normalized.toLowerCase().startsWith(root + "/")) return normalized.slice(root.length + 1);
    return normalized;
  };
}
function pathBase(p) {
  const s = String(p || "").replaceAll("\\", "/").replace(/\/+$/, "");
  return s.slice(s.lastIndexOf("/") + 1);
}
function pathDir(p) {
  const s = String(p || "").replaceAll("\\", "/").replace(/\/+$/, "");
  const i = s.lastIndexOf("/");
  return i >= 0 ? s.slice(0, i) : "";
}
function pathParent(p) {
  const s = String(p || "").trim().replace(/[\\/]+$/, "");
  const i = Math.max(s.lastIndexOf("\\"), s.lastIndexOf("/"));
  return i > 0 ? s.slice(0, i) : s;
}
function planRowClass(it) {
  return it.status === "error" || it.status === "conflict" ? "err"
    : it.status === "excluded" || it.status === "skip" ? "dim" : "ok";
}
function planRowHtml(it, index, short) {
  const cls = planRowClass(it);
  const srcName = pathBase(it.src);
  const dstName = pathBase(it.dst);
  const srcDir = pathDir(it.src).toLowerCase();
  const dstDir = pathDir(it.dst).toLowerCase();
  const sameDir = srcDir === dstDir;
  const sameName = srcName.toLowerCase() === dstName.toLowerCase();
  const tg = String(it.target || "").toUpperCase();
  const destText = sameDir ? "原地" : "换目录";
  /* 「已是目标命名」在跳过的 15 行里会变成一堵重复墙；组头已给结论，行内不再复述。 */
  const note = (it.status === "skip" && it.note === "已是目标命名") ? "" : (it.note || "");
  return "<tr class='" + cls + "' data-g='" + it.__gid + "'>" +
    "<td><span class='ps-st " + cls + "'>" + esc(STATUS_LABEL[it.status] || it.status) + "</span></td>" +
    "<td><span class='ps-tg " + (tg === "MIX" ? "mix" : "stem") + "'>" + esc(tg || "-") + "</span></td>" +
    "<td title=\"" + esc(it.src) + "\">" + esc(srcName) + "</td>" +
    "<td class='ps-new' title=\"" + esc(it.dst) + "\">" +
      (sameName && sameDir ? "<span class='ps-same'>同名</span>" : esc(dstName)) + "</td>" +
    "<td title=\"" + esc(it.dst) + "\">" + esc(destText) + "</td>" +
    "<td style='font-size:11px;color:var(--dim)'>" + esc(note) + "</td>" +
    "<td>" + (it.status === "error" ? "<button class='btn ghost sm' data-man='" + index + "'>手动</button>" : "") + "</td></tr>";
}
function groupPlanItems(items) {
  const map = new Map();
  items.forEach((it) => {
    const d = pathDir(it.dst);
    const k = d.toLowerCase();
    let g = map.get(k);
    if (!g) {
      g = { dir: d, key: k, items: [], pending: 0, bad: 0, skip: 0, newDir: false,
            targets: new Set() };
      map.set(k, g);
    }
    g.items.push(it);
    if (it.status === "") g.pending += 1;
    if (it.status === "error" || it.status === "conflict") g.bad += 1;
    if (it.status === "skip" || it.status === "excluded") g.skip += 1;
    if (it.new_dir) g.newDir = true;
    if (it.target) g.targets.add(String(it.target).toUpperCase());
  });
  const groups = [...map.values()];
  groups.forEach((g) => g.items.sort((a, b) =>
    (PLAN_PRIORITY[a.status] ?? 2) - (PLAN_PRIORITY[b.status] ?? 2)));
  groups.sort((a, b) => (b.bad - a.bad) || (b.pending - a.pending) ||
    String(a.dir).localeCompare(String(b.dir), "zh"));
  let flat = [];
  groups.forEach((g, gi) => {
    g.gid = gi;
    g.items.forEach((it) => { it.__gid = gi; flat.push(it); });
  });
  return { groups, items: flat };
}
function groupHeadHtml(g, short) {
  const dir = short(g.dir) || "留在原目录";
  const tg = g.targets.size === 1 ? [...g.targets][0] : "混合";
  const meta = g.items.length + " 项"
    + (g.pending ? " · 待改名 " + g.pending : "")
    + (g.bad ? " · 需处理 " + g.bad : "")
    + (g.newDir ? " · 新建目录" : "")
    + (!g.pending && !g.bad ? " · 已合规" : "");
  return "<tr class='group-head" + (g.pending || g.bad ? "" : " dim") + "' data-group='" + g.gid + "'>" +
    "<td colspan='7'><span class='gh-dir'>" + esc(dir) + "</span>" +
    "<span class='ps-tg " + (tg === "MIX" ? "mix" : "stem") + "'>" + esc(tg) + "</span>" +
    "<span class='gh-meta'>" + esc(meta) + "</span></td></tr>";
}
function appendPlanRows(host, from, to, short) {
  const body = host.querySelector("tbody");
  if (!body) return;
  let html = "";
  let lastGid = from > 0 && state.items[from - 1] ? state.items[from - 1].__gid : -1;
  for (let i = from; i < to; i += 1) {
    const it = state.items[i];
    if (it.__gid !== lastGid) {
      const g = state.groups[it.__gid];
      if (g) html += groupHeadHtml(g, short);
      lastGid = it.__gid;
    }
    html += planRowHtml(it, i, short);
  }
  body.insertAdjacentHTML("beforeend", html);
  state.planPage = to;
}
function updatePlanMore(host) {
  const rest = state.items.length - state.planPage;
  let bar = host.querySelector(".plan-more");
  if (rest <= 0) { if (bar) bar.remove(); return; }
  if (!bar) {
    bar = document.createElement("div");
    bar.className = "plan-more";
    bar.style.cssText = "padding:8px 4px;text-align:center";
    host.appendChild(bar);
  }
  bar.innerHTML = "<span style='font-size:11px;color:var(--dim)'>已显示 " + state.planPage +
    " / " + state.items.length + " 项</span> " +
    "<button type='button' class='btn ghost sm' data-more='1'>再显示 " +
    Math.min(PLAN_PAGE_SIZE, rest) + " 项</button>";
  bar.querySelector("[data-more]").onclick = () => {
    appendPlanRows(host, state.planPage, Math.min(state.items.length, state.planPage + PLAN_PAGE_SIZE), makeShortener());
    updatePlanMore(host);
  };
}
function emptyPlanHtml(message) {
  const root = $("runRoot").value.trim();
  const parent = pathParent(root);
  const canUp = !!(parent && parent !== root);
  return "<div class='plan-empty'><div class='pe-title'>" + esc(message || "没有文件") + "</div>" +
    (canUp ? "<div class='pe-line'>目标是 <code>" + esc(root) + "</code>；" +
      "如果文件在上一层，可以 <button type='button' class='btn ghost sm' data-parent='1'>改用上层目录</button></div>" : "") +
    "</div>";
}
function planSummaryHtml(short) {
  const items = state.items;
  const pending = items.filter((i) => i.status === "").length;
  const bad = items.filter((i) => i.status === "error" || i.status === "conflict").length;
  const skipped = items.filter((i) => i.status === "skip" || i.status === "excluded").length;
  const move = items.filter((i) => i.status === "" &&
    pathDir(i.src).toLowerCase() !== pathDir(i.dst).toLowerCase()).length;
  const stay = pending - move;
  const newDirs = state.groups.filter((g) => g.newDir).length;
  const mix = items.filter((i) => String(i.target || "").toUpperCase() === "MIX").length;
  const root = $("runRoot").value.trim();
  const parent = pathParent(root);
  const alerts = [];
  if (!mix) {
    const acts = [];
    if (items.length) {
      acts.push("<button type='button' class='btn ghost sm' data-rename-only='1'>只改名，留在原地</button>");
    }
    if (parent && parent !== root) {
      acts.push("<button type='button' class='btn ghost sm' data-parent='1'>改用上层 " + esc(pathBase(parent)) + "</button>");
    }
    alerts.push("<div class='ps-alert'><b>没有 MIX 混音成品：</b>" +
      "<span>本次 " + items.length + " 项都是 STEM 分轨；<code>_MX-BUS-Master</code> 名字里带 Master，" +
      "但属于 STEM 分轨，不是混音成品。<code>_Master Hole</code> 已按 MIX 识别。</span>" +
      (acts.length ? "<span class='ps-actions'>" + acts.join("") + "</span>" : "") +
      "</div>");
  }
  if (!pending && !bad) {
    alerts.push("<div class='ps-alert ok'><b>没有可执行变更：</b><span>这 " + items.length +
      " 项都已是目标命名；要重新分组或改格式，请先调整左侧参数再生成计划。</span></div>");
  }
  return "<div class='plan-sum'><div class='ps-tiles'>" +
    "<span class='ps-tile" + (pending ? " hot" : "") + "'><b>" + pending + "</b><i>待改名</i></span>" +
    "<span class='ps-tile'><b>" + stay + "</b><i>原地改名</i></span>" +
    "<span class='ps-tile'><b>" + move + "</b><i>换目录</i></span>" +
    "<span class='ps-tile'><b>" + skipped + "</b><i>跳过</i></span>" +
    "<span class='ps-tile'><b>" + newDirs + "</b><i>新建目录</i></span>" +
    (bad ? "<span class='ps-tile bad'><b>" + bad + "</b><i>需处理</i></span>" : "") +
    "</div><div class='ps-line'>共 " + items.length + " 项 · " + state.groups.length +
    " 组 · MIX " + mix + " ｜ STEM " + (items.length - mix) +
    "</div>" + alerts.join("") + "</div>";
}
function renderPlan(p, ready = true) {
  const grouped = groupPlanItems([...(p.items || [])]);
  state.items = grouped.items;
  state.groups = grouped.groups;
  state.stats = p.stats || {};
  state.planReady = ready;
  /* 只有拿到真实计划（ready=true）才算扫描结束；占位渲染不动 pending，
     这样 doPlan 不必在 renderPlan 前后反复写 planPending。 */
  if (ready) state.planPending = false;
  state.planPage = 0;
  state.planTotal = p.total || 0;
  state.planMessage = p.message || "";
  const n = planCount();
  const bad = planBad();
  $("planTag").textContent = "待处理 " + n + (bad ? " ｜ 错/冲突 " + bad : "");
  $("planText").textContent = "计划：" + state.planTotal + " 项 ｜ 待处理 " + n;
  $("planDot").classList.toggle("off", !state.planTotal);
  syncPlanControls();
  const host = $("planTbl");
  if (!state.items.length) {
    host.innerHTML = emptyPlanHtml(p.message);
    host.onclick = (event) => {
      const ro = event.target.closest("[data-rename-only]");
      if (ro) { doPlan("rename-only"); return; }
      const up = event.target.closest("[data-parent]");
      if (up) { $("runRoot").value = pathParent($("runRoot").value.trim()); doPlan("all"); }
    };
    return;
  }
  const short = makeShortener();
  host.innerHTML = planSummaryHtml(short) + "<table><thead><tr>" +
    "<th style='width:58px'>状态</th><th style='width:48px'>目标</th><th>原文件</th>" +
    "<th>新文件</th><th style='width:86px'>落点</th><th style='width:130px'>说明</th><th style='width:52px'></th>" +
    "</tr></thead><tbody></tbody></table>";
  appendPlanRows(host, 0, Math.min(state.items.length, PLAN_PAGE_SIZE), short);
  updatePlanMore(host);
  host.onclick = (event) => {
    const ro = event.target.closest("[data-rename-only]");
    if (ro) { doPlan("rename-only"); return; }
    const up = event.target.closest("[data-parent]");
    if (up) { $("runRoot").value = pathParent($("runRoot").value.trim()); doPlan("all"); return; }
    const btn = event.target.closest("[data-man]");
    if (btn) openManual(+btn.dataset.man);
  };
}
function openManual(i) {
  const it = state.items[i];
  if (!it) return;
  state.manualIdx = i;
  $("manualFile").textContent = it.src.split("\\").slice(-1)[0];
  $("manEp").value = it.ep || "";
  $("manTarget").value = it.target || "MIX";
  $("manTarget").disabled = state.planMode === "master-only";
  $("manInfo").value = it.info || "";
  $("manualBox").style.display = "";
}
async function manualOk() {
  const it = state.items[state.manualIdx];
  if (!it || !api()) return;
  try {
    const params = runParams(state.planMode);
    const r = await callApi("manual_replan", {
      path: it.src, ep: $("manEp").value.trim(),
      target: $("manTarget").value.trim(), info: $("manInfo").value.trim(),
      template: params.template, fields: params.fields,
      targets: (state.cfg && state.cfg.targets) || [],
      root: $("runRoot").value.trim(),
      rename_ep_dirs: params.rename_ep_dirs, rename_subtracks: params.rename_subtracks, group_master: params.group_master, rename_files: params.rename_files, ep_dir_template: params.ep_dir_template });
    if (!r.ok) { log("✗ " + r.message, "err"); return; }
    Object.assign(it, r.item, { note: "手动分类" });
    log("✓ 已重算：" + it.src.split("\\").slice(-1)[0] + " → " + it.dst.split("\\").slice(-1)[0], "ok");
    $("manualBox").style.display = "none";
    renderPlan({ items: state.items, total: state.items.length,
                 stats: recomputeStats(state.items) });
  } catch (e) { log("重算异常：" + e, "err"); }
}
function recomputeStats(items) {
  const s = {};
  items.forEach((i) => { s[i.status] = (s[i.status] || 0) + 1; });
  return s;
}
async function doApply() {
  if (!api()) { log("演示态：执行需在壳内运行", "info"); return; }
  if (state.busy) { log("已有任务在进行中", "err"); return; }
  if (state.planParams !== JSON.stringify(runParams(state.planMode))) {
    log("选项已改变，请重新生成计划", "err");
    syncPlanControls();
    return;
  }
  const todo = state.items.filter((i) => i.status === "" &&
    (state.planMode !== "master-only" || String(i.target || "").toUpperCase() === "MIX"));
  if (!todo.length) { log("没有「待改名」的文件", "err"); return; }
  const bad = planBad();
  const operation = state.planMode === "master-only"
    ? "即将仅重命名 " + todo.length + " 个 Master 文件，不会移动或打包其他文件。"
    : state.planMode === "rename-only"
    ? "即将原地改名 " + todo.length + " 个文件，全部留在原目录，不会新建或移动目录。"
    : "即将重命名/移动 " + todo.length + " 个文件。";
  const confirmed = await confirmModal({
    title: state.planMode === "master-only" ? "确认执行 Master 改名"
      : state.planMode === "rename-only" ? "确认执行原地改名" : "确认执行重命名",
    body: operation + "\n" +
      "· 会生成回溯日志 rename_log_*.csv，可随时撤销\n" +
      "· 如有同名文件将按计划跳过（不会覆盖）" +
      (bad ? "\n注意：另有 " + bad + " 个文件因识别失败或冲突将被跳过" : ""),
    okText: "开始执行",
    cancelText: "再想想",
    danger: !!bad,
  });
  if (!confirmed) { log("已取消执行", "info"); return; }
  try {
    state.planApplying = true;
    syncPlanControls();
    const r = await callApi("apply", todo, $("runRoot").value.trim());
    if (!r.ok) { state.planApplying = false; syncPlanControls(); }
    log(r.ok ? "✓ " + r.message : "✗ " + r.message, r.ok ? "ok" : "err");
  } catch (e) { state.planApplying = false; syncPlanControls(); log("执行异常：" + e, "err"); }
}
function onApplied(v) {
  $("undoRoot").value = $("runRoot").value.trim();
  if (v.log_path) log("回溯日志：" + v.log_path, "info");
  if (v.emptied && v.emptied.length) log("提示：" + v.emptied.length + " 个源集目录已空（只报告不删除）", "info");
  state.refreshAfterApply = true;
}
async function cancelPlan() {
  if (state.planApplying) { log("正在执行重命名，无法中止；完成后可用改名记录撤销", "err"); return; }
  if (state.planPending) {
    /* 扫描中：真打断后台线程，不是只清本地状态 */
    const r = await callApi("cancel_task");
    if (r.ok) log("■ 已请求中止扫描，等待后台在检查点退出", "info");
    else log("中止失败：" + (r.message || "未知原因"), "err");
    return;
  }
  if (state.busy) { log("有其他任务在运行，请等待完成", "err"); return; }
  state.planReady = false;
  state.planParams = null;
  state.items = [];
  state.stats = {};
  state.ignorePlanEvent = true;
  $("manualBox").style.display = "none";
  renderPlan({ items: [], total: 0, stats: {}, message: "本次计划已取消" }, false);
  log("已取消本次计划（未改动任何文件）", "info");
}

/* ══════════ 页 4：回溯与撤销 ══════════ */
async function listLogs(kind) {
  if (!api()) { log("演示态：需在壳内运行", "info"); return; }
  const root = ($("undoRoot").value.trim() || $("runRoot").value.trim());
  if (!root) { log("请先填目标目录", "err"); return; }
  try {
    const r = await (kind === "audit" ? api().list_audits(root) : api().list_logs(root));
    if (!r.ok) { log("✗ " + r.message, "err"); return; }
    log("✓ " + r.message, "ok");
    state.logSel = null;
    ["btnLogPreview", "btnUndoDry", "btnUndoRun"].forEach((id) => { $(id).disabled = true; });
    $("logTbl").innerHTML = r.items.length
      ? "<table><thead><tr><th style='width:34px'></th><th>文件</th><th style='width:110px'>时间</th><th style='width:64px'>KB</th></tr></thead><tbody>" +
        r.items.map((it, i) =>
          "<tr><td><input type='radio' name='logsel' data-i='" + i + "'></td>" +
          "<td title=\"" + esc(it.path) + "\">" + esc(it.file) + "</td>" +
          "<td>" + esc(it.mtime) + "</td><td>" + it.size_kb + "</td></tr>").join("") +
        "</tbody></table>"
      : "<div class='empty'>（没有找到）</div>";
    $("logTbl").querySelectorAll("input[name=logsel]").forEach((el) => {
      el.onchange = () => {
        const it = r.items[+el.dataset.i];
        state.logSel = { kind: kind, path: it.path };
        ["btnLogPreview", "btnUndoDry", "btnUndoRun"].forEach((id) => { $(id).disabled = false; });
      };
    });
  } catch (e) { log("列举异常：" + e, "err"); }
}
async function previewSel() {
  if (!state.logSel || !api()) return;
  try {
    /* CSV 回溯日志与 JSON 审计共用同一个预览入口（原来两分支写法相同，属死代码） */
    const r = await callApi("preview_log", state.logSel.path);
    if (!r.ok) { log("✗ " + r.message, "err"); return; }
    $("logPreview").innerHTML =
      "<table><thead><tr><th style='width:50%'>原文件</th><th>新文件</th></tr></thead><tbody>" +
      r.rows.map((row) => "<tr><td style='font-size:11.5px'>" + esc(row[0]) + "</td>" +
        "<td style='font-size:11.5px'>" + esc(row[1]) + "</td></tr>").join("") +
      "</tbody></table><div class='note'>共 " + r.total + " 行" +
      (r.total > 200 ? "（只显示前 200）" : "") + "</div>";
  } catch (e) { log("预览异常：" + e, "err"); }
}
async function undoSel(dry) {
  if (!state.logSel || !api()) return;
  if (!dry) {
    const confirmed = await confirmModal({
      title: "确认执行撤销",
      body: "将按该文件倒序把「新文件」改回「原文件」。\n撤销会按日志逐条回退，遇冲突的行会跳过并记在日志。",
      okText: "执行撤销", cancelText: "取消", danger: true,
    });
    if (!confirmed) return;
  }
  try {
    const r = await callApi(state.logSel.kind === "audit" ? "undo_audit" : "undo_log", state.logSel.path, !!dry);
    log(r.ok ? "✓ " + r.message : "✗ " + r.message, r.ok ? "ok" : "err");
  } catch (e) { log("撤销异常：" + e, "err"); }
}

/* ══════════ 页 5：工程文件夹 ══════════ */
function ftParams() {
  return {
    template_root: $("ftTplRoot").value.trim(), output_root: $("ftOutRoot").value.trim(),
    name: $("ftName").value.trim(), seq: $("ftSeq").value.trim(),
    level: $("ftLevel").value.trim(), date: $("ftDate").value.trim(),
    user: $("ftUser").value.trim(), eps: $("ftEps").value.trim(),
    episode_template: $("ftEpFormat").value.trim(), episode_padding: +$("ftEpPadding").value,
    project_template: $("ftProjectFormat").value.trim(), ptx_mode: $("ftPtx").value,
    skip_existing: $("ftSkip").checked,
  };
}
function fillFt(form, opts) {
  const f = form || {};
  $("ftTplRoot").value = f.template_root || "";
  $("ftOutRoot").value = f.output_root || "";
  $("ftName").value = f.name || "";
  $("ftSeq").value = f.seq || "";
  $("ftLevel").value = f.level || "";
  $("ftDate").value = f.date || "";
  $("ftUser").value = f.user || "";
  $("ftEps").value = f.eps || "1-10";
  $("ftEpFormat").value = f.episode_template || "{片名} {集数}集";
  $("ftEpPadding").value = String(f.episode_padding || 0);
  $("ftProjectFormat").value = f.project_template || "{片名}{等级}_{日期}_{用户}";
  $("ftPtx").innerHTML = (opts && opts.ptx_modes || []).map((o) =>
    "<option value='" + esc(o.key) + "'>" + esc(o.label) + "</option>").join("");
  $("ftPtx").value = f.ptx_mode || "原样复制";
}
function validFolderFormats() {
  for (const id of ["ftProjectFormat", "ftEpFormat"]) if (!$(id).checkValidity()) { const group=$(id).closest("details");if(group)group.open=true; $(id).reportValidity(); return false; }
  return true;
}
/* ── 序号 / 立项日期自动识别（2026-12-09）────────────────────────────────
   旧流程：每次新建工程都要点「从上次项目提取」，日期还得手改——日期段是六位
   （261209），核心只认 4/8 位，提取不到。现在用现成的 ft_infer 扫输出目录取
   「最大序号+1」，日期在前端按今天算；进入本页 / 换输出目录 / 建立完成后自动
   填入，手动改过的字段本次会话不再覆盖（input 置锁），建立完成后解锁进位。 */
const ftAuto = { seq: true, date: true, filling: false, busy: false, bound: false };
/* 立项日期取今天；位数跟随现有日期（4=MMDD / 6=YYMMDD / 8=YYYYMMDD）。
   不依赖后端新接口，现用发行包只换前端也能生效。 */
function ftTodayStamp(len) {
  const d = new Date(), p = (n) => String(n).padStart(2, "0");
  if (len === 4) return p(d.getMonth() + 1) + p(d.getDate());
  if (len === 8) return String(d.getFullYear()) + p(d.getMonth() + 1) + p(d.getDate());
  return String(d.getFullYear() % 100).padStart(2, "0") + p(d.getMonth() + 1) + p(d.getDate());
}
async function ftAutofill(opts) {
  const o = opts || {};
  const out = $("ftOutRoot") ? $("ftOutRoot").value.trim() : "";
  if (!api() || !out || ftAuto.busy) return;
  ftAuto.busy = true;
  try {
    /* 用现成的 ft_infer（返回 next_seq）；日期在前端按今天算，
       这样旧发行包（PYZ 里的旧 re_api）也能直接生效。 */
    const r = await callApi("ft_infer", out);
    if (!r || !r.ok) return;
    const baseDate = (r.fields && r.fields.date) || $("ftDate").value.trim();
    const today = ftTodayStamp(baseDate.length);
    const changed = [];
    ftAuto.filling = true;
    if ((o.force || ftAuto.seq) && r.next_seq) {
      const v = String(r.next_seq);
      if ($("ftSeq").value !== v) { $("ftSeq").value = v; changed.push("序号 " + v); }
    }
    if ((o.force || ftAuto.date) && today && $("ftDate").value !== today) {
      $("ftDate").value = today; changed.push("日期 " + today);
    }
    ftAuto.filling = false;
    if (!changed.length) return;
    window.ToolPrefs.touch("ftSeq");
    window.ToolPrefs.touch("ftDate");
    updateNamingSamples();
    if (!o.silent) log("✓ 已自动识别：" + changed.join(" · "), "ok");
    await ftPlan(true);
  } catch (e) {
    /* 自动识别失败不打断填写：保留原值，等手动预检 */
  } finally {
    ftAuto.filling = false;
    ftAuto.busy = false;
  }
}
window.ftAutofill = ftAutofill;
async function ftPlan(silent) {
  if (!validFolderFormats()) return;
  await window.ToolPrefs.flush();
  if (!api()) { $("ftPreview").textContent = "（演示态：预览需在壳内运行）"; return; }
  try {
    const r = await callApi("ft_plan", ftParams());
    if (!r.ok) { $("ftPreview").textContent = r.preview || r.message || "规划失败"; $("ftExample").textContent = "未生成建立计划"; if (!silent) log("✗ " + (r.message || "规划失败"), "err"); return; }
    $("ftPreview").textContent = r.preview;
    $("ftExample").textContent = "示例：" + r.example + "（" + r.steps + " 步）";
    if (!silent) log("✓ 已刷新预览：" + r.steps + " 步", "ok");
  } catch (e) { if (!silent) log("规划异常：" + e, "err"); }
}
async function ftPrecheck() {
  if (!validFolderFormats()) return;
  if (!api()) { log("演示态：预检需在壳内运行", "info"); return; }
  try {
    const r = await callApi("ft_precheck", ftParams());
    const probs = r.problems || [];
    log(probs.length ? "⚠ 预检发现 " + probs.length + " 个问题：\n· " + probs.join("\n· ")
                     : "✓ 预检通过，无问题", probs.length ? "err" : "ok");
  } catch (e) { log("预检异常：" + e, "err"); }
}
async function ftBuild() {
  if (!validFolderFormats()) return;
  await window.ToolPrefs.flush();
  if (!api()) { log("演示态：建立需在壳内运行", "info"); return; }
  if (state.busy) { log("已有任务在进行中", "err"); return; }
  const p = ftParams();
  if (!p.output_root) { log("请先选输出根目录", "err"); return; }
  const confirmed = await confirmModal({
    title: "确认新建工程目录",
    body: "将在以下位置建立目录/文件：\n" + p.output_root +
      "\n· 已存在的目录会按「跳过已存在」开关处理，不会覆盖已有工程",
    okText: "开始建立", cancelText: "取消",
  });
  if (!confirmed) { log("已取消建立", "info"); return; }
  try {
    const r = await callApi("ft_build", p);
    log(r.ok ? "✓ " + r.message : "✗ " + r.message, r.ok ? "ok" : "err");
  } catch (e) { log("建立异常：" + e, "err"); }
}
async function ftInfer() {
  await window.ToolPrefs.flush();
  if (!api()) { log("演示态：提取需在壳内运行", "info"); return; }
  const out = $("ftOutRoot").value.trim();
  if (!out) { log("先填输出根目录", "err"); return; }
  try {
    const r = await callApi("ft_infer", out);
    if (!r.ok) { log("✗ " + r.message, "err"); return; }
    const f = r.fields || {};
    if (f.name) $("ftName").value = f.name;
    if (f.level) $("ftLevel").value = f.level;
    if (f.user) $("ftUser").value = f.user;
    if (r.next_seq) $("ftSeq").value = String(r.next_seq);
    /* 日期取「今天」（立项日），不再复制上个项目的日期——旧项目多是前几天建的，
       照抄就会把新工程标成旧日期，这也正是每次都要手改的原因。 */
    const baseDate = (f.date || $("ftDate").value.trim());
    $("ftDate").value = ftTodayStamp(baseDate.length);
    ftAuto.seq = ftAuto.date = true;
    updateNamingSamples();
    log("✓ 已提取：" + (f.name || "（无）") + "，下一序号 " + r.next_seq + "，日期 " + $("ftDate").value, "ok");
    await ftPlan(true);
  } catch (e) { log("提取异常：" + e, "err"); }
}

/* ── 加载配置 ── */
async function loadAll() {
  if (!api()) return;
  try {
    const r = await callApi("get_config");
    if (r.ok) {
      state.cfg = r.cfg;
      state.defaults = r.defaults;
      if (!state.cfg.templates || !state.cfg.templates.length) state.cfg.templates = r.defaults.templates;
      if (!state.cfg.targets || !state.cfg.targets.length) state.cfg.targets = r.defaults.targets;
      fillRule(state.cfg);
      renderTgtTbl();
      $("runRoot").value = r.cfg.last_root || "";
      $("undoRoot").value = r.cfg.last_root || "";
      $("runExts").value = r.cfg.exts || ".wav .aif .aiff .mp3 .flac .w64";
      $("runRecursive").checked = r.cfg.recursive !== false;
      $("runMtime").checked = r.cfg.date_from_mtime !== false;
      $("runRenameDirs").checked = r.cfg.rename_ep_dirs !== false;
      $("runRenameFiles").checked = r.cfg.rename_files === true;
      $("runGroupMaster").checked = r.cfg.group_master !== false;
      $("runRenameSubtracks").checked = r.cfg.rename_subtracks !== false;
      $("runDirFormat").value = r.cfg.ep_dir_template || "{片名} {集数}集 {日期} {版本}";
    }
    const f = await callApi("ft_form");
    if (f.ok) fillFt(f.form, f);
  } catch (e) { log("配置加载失败：" + e, "err"); }
}

/* ── 初始化 ── */
let inited = false;
async function init() {
  if (inited && (!HAS_BRIDGE() || state.bridgeLoaded)) return;
  inited = true;
  bindTabs();
  /* 页1（项目信息面板已撤，节点不存在时跳过） */
  ["tplGlobal", "fProject", "fDate", "fVer", "fUser"].forEach((id) => {
    const n = $(id);
    if (n) n.addEventListener("input", updateSample);
  });
  if ($("btnRuleSave")) $("btnRuleSave").onclick = () => saveRule();
  bindAutoSave();
  if ($("btnTplAdd")) $("btnTplAdd").onclick = () => {
    const name = $("tplNewName").value.trim(), tpl = $("tplNewBody").value.trim();
    if (!name || !tpl) { log("模板名与内容都要填", "err"); return; }
    state.cfg.templates.push({ name: name, tpl: tpl });
    $("tplNewName").value = ""; $("tplNewBody").value = "";
    renderTplTbl(); log("已加模板（记得保存）：" + name, "info");
  };
  if ($("btnTplReset")) $("btnTplReset").onclick = async () => {
    if (!(await confirmModal({ title: "模板库恢复出厂", body: "当前修改会丢弃，恢复为内置模板。", okText: "恢复", danger: true }))) return;
    state.cfg.templates = JSON.parse(JSON.stringify((state.defaults || {}).templates ||
      [{ name: "全格式", tpl: "{片名} {集数}集 {日期} {版本} {用户}_{轨道信息}" }]));
    renderTplTbl();
    log("模板库已恢复出厂（记得保存）", "info");
  };
  /* 页2 */
  $("btnTgtAdd").onclick = () => {
    state.cfg.targets.push({ name: "NEW", dir: "", enabled: false, eps: "",
                             note: "", templates: [], tpl_name: "" });
    renderTgtTbl();
  };
  $("btnTgtAllOn").onclick = () => { state.cfg.targets.forEach((t) => { t.enabled = true; }); renderTgtTbl(); };
  $("btnTgtAllOff").onclick = () => { state.cfg.targets.forEach((t) => { t.enabled = false; }); renderTgtTbl(); };
  $("btnTgtReset").onclick = async () => {
    if (!(await confirmModal({ title: "目标表恢复出厂", body: "当前修改会丢弃，恢复为内置目标表。", okText: "恢复", danger: true }))) return;
    state.cfg.targets = JSON.parse(JSON.stringify((state.defaults || {}).targets ||
      [{ name: "MIX", dir: "", enabled: true }, { name: "BUS", dir: "BUS", enabled: true },
       { name: "STEM", dir: "STEM", enabled: true }, { name: "AIFX", dir: "STEM", enabled: true }]));
    renderTgtTbl();
    log("目标表已恢复出厂（记得保存）", "info");
  };
  $("btnTgtSave").onclick = saveTargets;
  /* 页3 */
  $("runBrowseRoot").onclick = () => pickDir("runRoot", "选择目标目录");
  $("planModeAll").onchange = () => { if ($("planModeAll").checked) doPlan("all"); };
  $("planModeMaster").onchange = () => { if ($("planModeMaster").checked) doPlan("master-only"); };
  [["btnPlan", "planModeAll", "all"], ["btnMasterOnly", "planModeMaster", "master-only"]].forEach(([labelId, radioId, mode]) => {
    const label = $(labelId);
    label.addEventListener("pointerdown", () => { label.dataset.wasSelected = String($(radioId).checked); });
    label.addEventListener("keydown", (event) => { if (event.key === " " && $(radioId).checked) label.dataset.wasSelected = "true"; });
    label.onclick = () => {
      if (label.dataset.wasSelected === "true" && $(radioId).checked) doPlan(mode);
      delete label.dataset.wasSelected;
    };
  });
  $("btnCancelPlan").onclick = cancelPlan;
  $("btnApply").onclick = doApply;
  $("btnManOk").onclick = manualOk;
  $("btnManCancel").onclick = () => { $("manualBox").style.display = "none"; };
  /* 页4 */
  $("undoBrowseRoot").onclick = () => pickDir("undoRoot", "选择目标目录");
  $("btnListLogs").onclick = () => listLogs("log");
  $("btnListAudits").onclick = () => listLogs("audit");
  $("btnLogPreview").onclick = previewSel;
  $("btnUndoDry").onclick = () => undoSel(true);
  $("btnUndoRun").onclick = () => undoSel(false);
  /* 页5 */
  $("ftBrowseTpl").onclick = () => pickDir("ftTplRoot", "选择模板根目录");
  $("ftBrowseOut").onclick = async () => {
    await pickDir("ftOutRoot", "选择输出根目录");
    ftAuto.seq = ftAuto.date = true;      /* 换目录＝换工程上下文，重新自动识别 */
    await ftAutofill();
  };
  $("btnFtInfer").onclick = ftInfer;
  if (!ftAuto.bound) {
    ftAuto.bound = true;
    /* 手动改过的序号/日期在本次会话里不再被自动值覆盖 */
    ["ftSeq", "ftDate"].forEach((id) => {
      const n = $(id);
      if (n) n.addEventListener("input", () => {
        if (ftAuto.filling) return;
        if (id === "ftSeq") ftAuto.seq = false; else ftAuto.date = false;
      });
    });
    /* 输出路径手输/改选后自动重算（change 在失焦或回车时触发） */
    const out = $("ftOutRoot");
    if (out) out.addEventListener("change", () => { ftAuto.seq = ftAuto.date = true; ftAutofill(); });
  }
  $("btnFtPlan").onclick = () => ftPlan(false);
  $("btnFtPrecheck").onclick = ftPrecheck;
  $("btnFtBuild").onclick = ftBuild;
  $("btnClear").onclick = () => { $("log").innerHTML = ""; state.logN = 0; $("logCnt").textContent = "（0 条）"; };

  if (HAS_BRIDGE()) {
    state.bridgeLoaded=true;
    /* 2026-11-20：壳桥接常在 DOMContentLoaded 之后 100~400ms 才注入，
       早先那轮 init 已贴上「演示态不探测」并记了一条演示提示，桥到了却没人擦，
       界面就成了「有真实配置 + 底部却说演示态」的自相矛盾。进桥分支时清干净。 */
    if ($("demoTip")) $("demoTip").style.display = "none";
    $("planText").textContent = "工具已就绪";
    log("✓ 工具已就绪", "ok");

    await loadAll();
  } else {
    /* 演示态提示延后到 1.5s：桥接晚到时不再留一条假日志和假状态 */
    setTimeout(() => {
      if (HAS_BRIDGE()) return;
      $("demoTip").style.display = "";
      $("planText").textContent = "演示态不探测";
      log("提示：浏览器演示态——五页真功能需在壳内运行（python shell/re_desktop.py）", "info");
    }, 1500);
  }
  initNamingFormats();
  syncPlanControls();
  window.dispatchEvent(new Event('toolready'));
}
window.addEventListener("pywebviewready", init);
/* 三重兜底：DOM 已就绪立刻初始化；未就绪等事件；桥接晚注入时定时重试。
   init 自带 inited / bridgeLoaded 幂等守卫，重复调用只补齐缺失的链。 */
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
else init();
setTimeout(init, 50);
setTimeout(init, 400);

window.addEventListener('parametersrestored', () => { updateSample(); updateNamingSamples(); ftAutofill(); });

/* 2026-11-20：命名设置弹窗撤掉后，工程目录格式只在「新建工程目录」页维护，
   不再有副本需要同步；文件名格式则内嵌在「批量分组改名」页的折叠里。 */
function folderExample(template, fields, pad=0, required=false) {
  if (!template.trim()) throw Error("命名格式不能为空");
  if (required && !template.includes("{集数}")) throw Error("集数文件夹格式必须包含{集数}");
  let result=template.replace(/\{([^{}]+)\}/g, (_, key) => {
    if (!Object.prototype.hasOwnProperty.call(fields,key)) throw Error("命名格式含未知字段");
    return key === "集数" ? String(Number(fields[key])).padStart(pad,"0") : fields[key];
  }).replace(/\s+/g," ").trim();
  if (/[{}<>:"/\\|?*\x00-\x1f]/.test(result) || !result || result === "." || result === ".." || result.endsWith(".") || /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$/i.test(result)) throw Error("命名结果不是有效的Windows文件夹名");
  return result;
}
function updateNamingSamples() {
  const rf = $("runFileSummary");
  if (rf) rf.textContent = $("tplGlobal").value || "—";
  const t=window.ToolI18n.translate;
  $("runScanSummary").textContent=t($("runRecursive").checked ? "含子目录" : "仅当前目录") + " · " + $("runExts").value.trim();
  $("runFileModeSummary").textContent=$("runRenameFiles").checked ? ($("tplGlobal").value || "—") : t("保持原名");
  $("runFileModeSummary").title=$("runFileModeSummary").textContent;
  const ft={片名:$("ftName").value || "片名",等级:$("ftLevel").value,日期:$("ftDate").value || "1015",版本:"V01",用户:$("ftUser").value,集数:($("ftEps").value.match(/\d+/)||["24"])[0]};
  /* 实时样例用占位值兜底：项目信息留空时 {片名}{日期} 直接消失，
     只剩一个「24」，看着像格式丢了——占位符至少把形状说清楚 */
  const bf = fieldsFromUi();
  const batch={...bf,片名:bf["片名"]||"片名",日期:bf["日期"]||"1015",版本:bf["版本"]||"V01",集数:"24",等级:""};
  for(const [input, output, fields, padding, required] of [["ftEpFormat","ftNameSample",ft,+$("ftEpPadding").value,true],["runDirFormat","runDirSample",batch,0,true],["ftProjectFormat",null,ft,0,false]]) {
    const el=$(input);let error="";
    try{const text=folderExample(el.value,fields,padding,required);if(output)$(output).textContent=text;}
    catch(e){error=e.message;if(output)$(output).textContent=window.ToolI18n.translate(error);}
    el.setCustomValidity(error);
  }
  $("runGroupSummary").textContent=$("runRenameDirs").checked ? $("runDirFormat").value + " → " + $("runDirSample").textContent : t("已关闭");
  $("runGroupSummary").title=$("runGroupSummary").textContent;
  for (const [output, value] of [["ftTemplateSummary",$("ftTplRoot").value || "—"],["ftProjectSummary",$("ftProjectFormat").value],["ftEpisodeSummary",$("ftEpFormat").value + " → " + $("ftNameSample").textContent]]) {
    $(output).textContent=value;$(output).title=value;
  }
  const selected=$("ftPtx").selectedOptions[0];
  $("ftFileSummary").textContent=selected ? window.ToolI18n.sourceText(selected) : "—";
  $("runDirFormat").disabled=!$("runRenameDirs").checked;
  document.querySelectorAll("#runGroupDetails [data-field]").forEach(button=>{button.disabled=!$("runRenameDirs").checked;});
  /* 执行按钮不在这里判断：统一由 syncPlanControls 依据 busy/planReady 裁决 */
  syncPlanControls();
}
let namingBound=false;
/* 示例预览合并刷新：20+ 个输入框同时绑事件，逐键同步执行会卡输入法。
   60ms 内的连续事件合成一次（同一帧内多次改动只算一次）。 */
let samplesTimer = 0;
function scheduleSamples() {
  if (samplesTimer) return;
  samplesTimer = setTimeout(() => { samplesTimer = 0; updateNamingSamples(); }, 60);
}
function initNamingFormats() {
  if(namingBound){updateNamingSamples();return;} namingBound=true;
  document.querySelectorAll('[data-insert]').forEach(group=>{
    group.innerHTML=group.dataset.fields.split(',').map(field=>'<button type="button" class="btn ghost sm" data-field="'+field+'">'+field+'</button>').join('');
    group.querySelectorAll('button').forEach(btn=>btn.onclick=()=>{const input=$(group.dataset.insert);input.focus();input.setRangeText('{'+btn.dataset.field+'}',input.selectionStart,input.selectionEnd,'end');input.dispatchEvent(new Event('input',{bubbles:true}));});
  });
  document.querySelectorAll('[data-ep-format]').forEach(btn=>btn.onclick=()=>{$('ftEpFormat').value=btn.dataset.epFormat;$('ftEpFormat').dispatchEvent(new Event('input',{bubbles:true}));});
  ["runExts","runRecursive","runMtime","ftTplRoot","ftPtx","ftName","ftLevel","ftDate","ftUser","ftEps","ftEpPadding","ftEpFormat","ftProjectFormat","runDirFormat","runRenameDirs","runRenameFiles","tplGlobal","fProject","fDate","fVer","fUser"].forEach(id=>{const n=$(id);if(n)n.addEventListener('input',scheduleSamples);});
  ['ftEpPadding','ftPtx'].forEach(id=>$(id).addEventListener('change',scheduleSamples));
  /* 文件名格式编辑器已内嵌在本页折叠里：勾上「文件改名」自动展开，别让设置藏在关着的抽屉里 */
  const rrf=$("runRenameFiles"), rfd=$("runFileDetails");
  if(rrf&&rfd){
    const syncFileFold=()=>{ if(rrf.checked) rfd.open=true; };
    rrf.addEventListener("change",syncFileFold);
    syncFileFold();
  }
  ['runRenameDirs','runRenameFiles','runGroupMaster','runRenameSubtracks'].forEach(id=>$(id).addEventListener('change',()=>{state.items=[];state.stats={};renderPlan({items:[],message:'选项已改变，请重新生成计划'});updateNamingSamples();}));
  updateNamingSamples();
}

/* App version comes from the same manifest consumed by the native shell and builder. */
let currentAppVersion = "";
function showAppVersion() {
  if (!currentAppVersion) return;
  const el = document.getElementById('statusVersion');
  if (el) el.textContent = '统一命名归位 | v' + currentAppVersion;
  const hv = document.getElementById('heroVer');
  if (hv) hv.textContent = 'v' + currentAppVersion;
  document.title = window.ToolI18n.translate('Rename Project') + ' v' + currentAppVersion;
}
fetch('app-versions.json', {cache:'no-store'}).then(r => {
  if (!r.ok) throw Error('Version manifest unavailable');
  return r.json();
}).then(versions => {
  if (!/^\d+\.\d+\.\d+$/.test(versions.re)) throw Error('Invalid version');
  currentAppVersion = versions.re;showAppVersion();
}).catch(e => console.error('App version:', e));
window.addEventListener('languagechanged',showAppVersion);

window.addEventListener("languagechanged",()=>{if(namingBound)updateNamingSamples();});

