(function () {
  "use strict";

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
