(function () {
  "use strict";

  // 操作结果提示只展示 3 秒；同时清掉地址栏 msg，避免刷新重复出现，
  // 也让列表滚动位置的存储 key 不被一次性提示参数污染。
  try {
    var cleanUrl = new URL(window.location.href);
    if (cleanUrl.searchParams.has("msg")) {
      cleanUrl.searchParams.delete("msg");
      var cleanSearch = cleanUrl.searchParams.toString();
      window.history.replaceState(
        window.history.state,
        "",
        cleanUrl.pathname + (cleanSearch ? "?" + cleanSearch : "") + cleanUrl.hash
      );
    }
  } catch (err) { /* ignore */ }

  // 导航在窄屏会换行，固定 CSS 高度变量可能与实际高度不一致；
  // 用 ResizeObserver 实时同步吸顶页头/右侧锚点使用的偏移量。
  var topbar = document.querySelector(".topbar");
  function syncTopbarHeight() {
    if (topbar) {
      document.documentElement.style.setProperty("--topbar-height", topbar.offsetHeight + "px");
    }
  }
  syncTopbarHeight();
  if (topbar && typeof window.ResizeObserver === "function") {
    new window.ResizeObserver(syncTopbarHeight).observe(topbar);
  }
  window.addEventListener("resize", syncTopbarHeight);

  function dismissFlash(flash) {
    if (!flash || flash.classList.contains("is-leaving")) { return; }
    flash.classList.add("is-leaving");
    window.setTimeout(function () { flash.remove(); }, 240);
  }

  document.querySelectorAll(".flash.ok").forEach(function (flash) {
    window.setTimeout(function () { dismissFlash(flash); }, 3000);
  });

  // 统一的删除二次确认弹窗：任何带 data-confirm 的表单都会先弹窗。
  var confirmModal = document.getElementById("kb-confirm-modal");
  var confirmTitle = document.getElementById("kb-confirm-title");
  var confirmMessage = document.getElementById("kb-confirm-message");
  var confirmOk = document.getElementById("kb-confirm-ok");
  var pendingConfirmForm = null;
  var lastFocusedElement = null;

  function closeConfirmModal() {
    if (!confirmModal) { return; }
    confirmModal.hidden = true;
    pendingConfirmForm = null;
    if (lastFocusedElement && typeof lastFocusedElement.focus === "function") {
      lastFocusedElement.focus();
    }
  }

  function openConfirmModal(form) {
    if (!confirmModal || !confirmTitle || !confirmMessage || !confirmOk) {
      // 弹窗节点缺失时退回浏览器原生确认，保证删除流程不被阻断。
      return window.confirm(form.dataset.confirmMessage || "确认执行该操作？");
    }
    lastFocusedElement = document.activeElement;
    confirmTitle.textContent = form.dataset.confirmTitle || "确认删除？";
    confirmMessage.textContent = form.dataset.confirmMessage || "删除后不可恢复。";
    confirmOk.textContent = form.dataset.confirmOk || "确认删除";
    confirmModal.hidden = false;
    confirmOk.focus();
    return true;
  }

  if (confirmModal) {
    confirmModal.querySelectorAll("[data-confirm-cancel]").forEach(function (node) {
      node.addEventListener("click", closeConfirmModal);
    });
    confirmOk.addEventListener("click", function () {
      var form = pendingConfirmForm;
      if (!form) { closeConfirmModal(); return; }
      form.dataset.confirmed = "1";
      closeConfirmModal();
      if (typeof form.requestSubmit === "function") {
        form.requestSubmit();
      } else {
        form.submit();
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !confirmModal.hidden) { closeConfirmModal(); }
    });
  }

  document.addEventListener("submit", function (event) {
    var form = event.target.closest ? event.target.closest("form[data-confirm]") : null;
    if (!form || form.dataset.confirmed === "1") { return; }
    event.preventDefault();
    if (openConfirmModal(form) !== true) {
      if (window.confirm(form.dataset.confirmMessage || "确认执行该操作？")) {
        form.dataset.confirmed = "1";
        form.submit();
      }
    } else {
      pendingConfirmForm = form;
    }
  });

  function toast(message) {
    var node = document.getElementById("toast");
    if (!node) { return; }
    node.textContent = message;
    node.classList.add("show");
    window.clearTimeout(toast.timer);
    toast.timer = window.setTimeout(function () { node.classList.remove("show"); }, 2600);
  }
  window.kbToast = toast;

  document.querySelectorAll(".flash-close").forEach(function (button) {
    button.addEventListener("click", function () {
      var flash = button.closest(".flash");
      if (flash) { flash.remove(); }
    });
  });

  // Keep wide tables usable on narrow screens without changing their markup.
  document.querySelectorAll("table.table").forEach(function (table) {
    if (table.parentElement && table.parentElement.classList.contains("table-wrap")) { return; }
    var wrap = document.createElement("div");
    wrap.className = "table-wrap";
    table.parentNode.insertBefore(wrap, table);
    wrap.appendChild(table);
  });

  // 固定操作列的投影只在表格横向溢出、确有内容被遮挡时显示。
  function syncTableOverflow(wrap) {
    if (!wrap || !wrap.classList.contains("table-wrap")) { return; }
    var overflowX = wrap.scrollWidth > wrap.clientWidth + 1;
    wrap.classList.toggle("is-x-overflow", overflowX);
  }

  function observeTableOverflow(wrap) {
    if (!wrap || wrap.dataset.overflowObserved === "1") { return; }
    wrap.dataset.overflowObserved = "1";
    syncTableOverflow(wrap);
    if (typeof window.ResizeObserver === "function") {
      var observer = new window.ResizeObserver(function () { syncTableOverflow(wrap); });
      observer.observe(wrap);
      var table = wrap.querySelector("table");
      if (table) { observer.observe(table); }
    }
  }

  document.querySelectorAll(".table-wrap").forEach(observeTableOverflow);
  window.addEventListener("resize", function () {
    document.querySelectorAll(".table-wrap").forEach(syncTableOverflow);
  });
  window.addEventListener("load", function () {
    document.querySelectorAll(".table-wrap").forEach(syncTableOverflow);
  });

  document.querySelectorAll("[data-auto-submit]").forEach(function (input) {
    input.addEventListener("change", function () {
      var form = input.closest("form");
      if (form) { form.requestSubmit(); }
    });
  });

  document.querySelectorAll("[data-password-toggle]").forEach(function (button) {
    button.addEventListener("click", function () {
      var input = document.getElementById(button.getAttribute("aria-controls"));
      if (!input) { return; }
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      button.setAttribute("aria-label", show ? "隐藏密码" : "显示密码");
      button.innerHTML = '<svg class="icon" width="17" height="17"><use href="#icon-' +
        (show ? "eye-off" : "eye") + '"></use></svg>';
    });
  });

  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.addEventListener("click", async function () {
      var target = document.querySelector(button.getAttribute("data-copy"));
      var text = target ? (target.value || target.textContent) : button.getAttribute("data-copy");
      if (!text) { return; }
      try {
        await navigator.clipboard.writeText(text.trim());
        toast("已复制");
      } catch (err) {
        toast("复制失败，请手动选择文本");
      }
    });
  });

  document.querySelectorAll("[data-example]").forEach(function (button) {
    button.addEventListener("click", function () {
      var form = button.closest("form");
      var input = form ? form.querySelector('input[name="q"]') : null;
      if (!form || !input) { return; }
      input.value = button.getAttribute("data-example") || "";
      form.requestSubmit();
    });
  });

  var dirtyForms = [];
  document.querySelectorAll("form[data-unsaved]").forEach(function (form) {
    var initial = new FormData(form);
    var dirty = false;
    dirtyForms.push({
      form: form,
      isDirty: function () {
        var current = new FormData(form);
        var keys = new Set();
        initial.forEach(function (_value, key) { keys.add(key); });
        current.forEach(function (_value, key) { keys.add(key); });
        for (var key of keys) {
          if (String(initial.getAll(key)) !== String(current.getAll(key))) { return true; }
        }
        return false;
      }
    });
    form.addEventListener("submit", function () {
      form.dataset.submitting = "1";
    });
  });
  window.addEventListener("beforeunload", function (event) {
    var unsaved = dirtyForms.some(function (entry) {
      return entry.form.dataset.submitting !== "1" && entry.isDirty();
    });
    if (!unsaved) { return; }
    event.preventDefault();
    event.returnValue = "";
  });

  document.addEventListener("keydown", function (event) {
    var target = event.target;
    var typing = target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName);
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
      var saveForm = document.querySelector("form[data-shortcut-save]");
      if (saveForm) {
        event.preventDefault();
        saveForm.requestSubmit();
      }
      return;
    }
    if (event.key === "/" && !typing && !event.metaKey && !event.ctrlKey && !event.altKey) {
      var global = document.querySelector(".global-search input");
      if (global) {
        event.preventDefault();
        global.focus();
      }
    }
  });
})();

/* ============================================================
   列表/详情框架交互
   - 列表：筛选区随滚动方向收起/展开，记忆表体滚动位置
   - 详情：返回优先 history.back，右侧锚点滚动高亮
   ============================================================ */
(function () {
  "use strict";

  var root = document.documentElement;
  var head = document.querySelector(".page-head");

  function measureHead() {
    if (head) {
      root.style.setProperty("--kb-head-h", head.offsetHeight + "px");
    }
  }
  measureHead();
  window.addEventListener("resize", measureHead);
  if (window.ResizeObserver && head) {
    new ResizeObserver(measureHead).observe(head);
  }

  // 详情页吸顶页头加阴影
  if (document.body.classList.contains("kb-detail")) {
    var onDetailScroll = function () {
      document.body.classList.toggle("is-head-stuck", window.scrollY > 8);
    };
    window.addEventListener("scroll", onDetailScroll, { passive: true });
    onDetailScroll();
  }

  // 返回链接：优先回到来源列表（保留筛选/分页与滚动位置）
  document.querySelectorAll("[data-smart-back]").forEach(function (link) {
    link.addEventListener("click", function (event) {
      var referrer = document.referrer;
      var sameOrigin = false;
      try {
        sameOrigin = referrer && new URL(referrer, window.location.href).origin === window.location.origin;
      } catch (err) { sameOrigin = false; }
      if (window.history.length > 1 && sameOrigin) {
        event.preventDefault();
        window.history.back();
      }
    });
  });

  // 列表页：表体内部滚动
  var wrap = document.querySelector("body.kb-list .table-wrap");
  if (wrap) {
    var filterbar = document.querySelector(".filterbar");
    var collapseBox = null;
    if (filterbar && !filterbar.parentElement.classList.contains("filter-collapse")) {
      collapseBox = document.createElement("div");
      collapseBox.className = "filter-collapse";
      filterbar.parentNode.insertBefore(collapseBox, filterbar);
      collapseBox.appendChild(filterbar);
    } else if (filterbar) {
      collapseBox = filterbar.parentElement;
    }

    function setFilterCollapsed(collapsed) {
      if (!collapseBox || !filterbar) { return; }
      collapseBox.classList.toggle("is-collapsed", collapsed);
      if (collapsed) {
        collapseBox.style.maxHeight = "0px";
      } else {
        collapseBox.style.maxHeight = filterbar.offsetHeight + 14 + "px";
      }
    }
    if (collapseBox && filterbar) {
      setFilterCollapsed(false);
      window.addEventListener("resize", function () {
        if (!collapseBox.classList.contains("is-collapsed")) { setFilterCollapsed(false); }
      });
    }

    var storageKey = "kb:list-scroll:" + window.location.pathname + window.location.search;
    var saveTimer = null;
    function saveScroll() {
      try { window.sessionStorage.setItem(storageKey, String(wrap.scrollTop)); } catch (err) {}
    }

    wrap.addEventListener("scroll", function () {
      window.clearTimeout(saveTimer);
      saveTimer = window.setTimeout(saveScroll, 120);

      if (!collapseBox || !filterbar) { return; }
      // 正在操作筛选控件时不要自动收起
      if (filterbar.contains(document.activeElement)) { return; }

      var y = wrap.scrollTop;
      var lastY = Number(wrap.dataset.lastY || "0");
      var delta = y - lastY;
      if (y < 24) {
        setFilterCollapsed(false);
      } else if (delta > 8) {
        setFilterCollapsed(true);
      } else if (delta < -4) {
        setFilterCollapsed(false);
      }
      wrap.dataset.lastY = String(y);
    }, { passive: true });

    if (filterbar) {
      filterbar.addEventListener("focusin", function () {
        setFilterCollapsed(false);
      });
    }

    // 点击行内链接、翻页或离开页面之前落盘滚动位置
    wrap.addEventListener("click", function (event) {
      if (event.target.closest("a[href]")) { saveScroll(); }
    }, true);
    window.addEventListener("pagehide", saveScroll);

    window.requestAnimationFrame(function () {
      var saved = 0;
      try { saved = parseFloat(window.sessionStorage.getItem(storageKey) || "0"); } catch (err) {}
      if (saved > 0) { wrap.scrollTop = saved; }
    });
  }

  // 详情页右侧锚点导航滚动高亮
  var rail = document.querySelector(".detail-rail");
  if (rail && "IntersectionObserver" in window) {
    var links = Array.prototype.slice.call(rail.querySelectorAll('a[href^="#"]'));
    var sectionToLink = new Map();
    links.forEach(function (link) {
      var target = document.querySelector(link.getAttribute("href"));
      if (target) { sectionToLink.set(target, link); }
    });
    if (sectionToLink.size) {
      var topOffset = (head ? head.offsetHeight : 78) + 92;
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) { return; }
          links.forEach(function (link) { link.classList.remove("active"); });
          var active = sectionToLink.get(entry.target);
          if (active) { active.classList.add("active"); }
        });
      }, { rootMargin: "-" + topOffset + "px 0px -62% 0px", threshold: 0 });
      sectionToLink.forEach(function (_link, section) { observer.observe(section); });
    }
  }
})();
