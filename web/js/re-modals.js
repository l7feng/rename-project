/* 2026-11-20 · 设置面板开关：分类与去向 / 改名记录
   这两块原来是顶部辅助页签，现在改由「批量分组改名」页内的按钮打开独立弹窗。
   面板本体（#page-target / #page-undo）保持原位，
   这里只负责显隐、焦点与关闭方式（✕ / Esc / 点空白）。 */
(function () {
  "use strict";

  const SHEETS = { target: "modal-target", undo: "modal-undo" };
  let lastFocus = null;

  function maskOf(name) {
    const id = SHEETS[name];
    return id ? document.getElementById(id) : null;
  }
  function sheetOf(mask) { return mask ? mask.querySelector(".rm-sheet") : null; }

  function openMasks() { return Array.from(document.querySelectorAll(".rm-mask:not([hidden])")); }

  function focusables(sheet) {
    if (!sheet) return [];
    return Array.from(sheet.querySelectorAll(
      'button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),a[href],[tabindex]:not([tabindex="-1"])'
    )).filter(function (n) {
      const r = n.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && !n.closest("[hidden]");
    });
  }

  function open(name) {
    const mask = maskOf(name);
    if (!mask) return false;
    if (!mask.hidden) return true;
    /* 同时只留一个面板：另一个开着就先收掉 */
    openMasks().forEach(function (m) { m.hidden = true; });
    lastFocus = document.activeElement;
    mask.hidden = false;
    document.body.classList.add("rm-open");
    const sheet = sheetOf(mask);
    if (sheet) sheet.setAttribute("tabindex", "-1");
    setTimeout(function () {
      /* 先落到第一个输入框；没有输入框时把焦点给面板本身，
         避免一打开就把焦点环套在右上角 ✕ 上（看起来像选中了关闭按钮） */
      const field = sheet && sheet.querySelector('input:not([disabled]):not([type="hidden"]),select,textarea');
      const target = field || sheet;
      try { target.focus({ preventScroll: true }); } catch (e) { try { target.focus(); } catch (e2) {} }
    }, 80);
    return true;
  }

  function close(name) {
    const mask = typeof name === "string" ? maskOf(name) : name;
    if (!mask || mask.hidden) return;
    mask.hidden = true;
    if (!openMasks().length) document.body.classList.remove("rm-open");
    if (lastFocus && typeof lastFocus.focus === "function") {
      try { lastFocus.focus({ preventScroll: true }); } catch (e) {}
    }
    lastFocus = null;
  }

  function closeAll() { openMasks().forEach(function (m) { close(m); }); }

  function topMask() { const list = openMasks(); return list.length ? list[list.length - 1] : null; }

  document.addEventListener("click", function (e) {
    const opener = e.target.closest("[data-rm]");
    if (opener) { e.preventDefault(); open(opener.dataset.rm); return; }
    const closer = e.target.closest("[data-rm-close]");
    if (closer) {
      const mask = closer.closest(".rm-mask");
      if (mask) { e.preventDefault(); close(mask); }
      return;
    }
    /* 点遮罩空白处关闭；点面板内部不关 */
    if (e.target.classList && e.target.classList.contains("rm-mask")) close(e.target);
  }, true);

  document.addEventListener("keydown", function (e) {
    const mask = topMask();
    if (!mask) return;
    if (e.key === "Escape") { e.preventDefault(); close(mask); return; }
    if (e.key !== "Tab") return;
    /* 焦点留在面板内：首尾循环，避免 Tab 跑到被遮住的主页面 */
    const sheet = sheetOf(mask);
    const items = focusables(sheet);
    if (!items.length) { e.preventDefault(); return; }
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }, true);

  window.reModal = { open: open, close: close, closeAll: closeAll, isOpen: function (n) { const m = maskOf(n); return !!(m && !m.hidden); } };

  /* 深链：#rm=target|undo —— 预览截图与排障时可直接打开指定面板 */
  function fromHash() {
    const m = /^#rm=(target|undo)$/.exec(window.location.hash || "");
    if (m) setTimeout(function () { open(m[1]); }, 150);
  }
  window.addEventListener("DOMContentLoaded", fromHash);
  if (document.readyState !== "loading") fromHash();
  window.addEventListener("hashchange", fromHash);
})();
