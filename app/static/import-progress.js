/* Excel 导入实时进度：拦截确认表单，读取 NDJSON 进度流并渲染进度条。
   任何网络/流异常都会降级为普通表单提交，保证无 JS 流式接口时仍可导入。 */
(function () {
  "use strict";

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function buildPanel() {
    var wrap = document.createElement("div");
    wrap.className = "import-progress";
    wrap.hidden = true;
    wrap.innerHTML =
      '<div class="progress-label">' +
      '<span class="progress-text">准备导入…</span>' +
      '<span class="progress-percent">0%</span></div>' +
      '<div class="progress-track"><div class="progress-bar" style="width:0%"></div></div>' +
      '<div class="progress-detail muted"></div>';
    return wrap;
  }

  function resultHtml(ev, opts) {
    var counts = ev.counts || {};
    var metrics = opts.metrics || [];
    var failures = ev.failures || [];
    var cells = metrics.map(function (m) {
      return '<div class="preview-item"><div class="stat-value">' +
        escapeHtml(counts[m.key] || 0) + '</div><div class="stat-label">' +
        escapeHtml(m.label) + '</div></div>';
    }).join("");

    var cols = opts.failColumns || [];
    var head = cols.map(function (c) { return "<th>" + escapeHtml(c.label) + "</th>"; }).join("");
    var body = failures.map(function (f) {
      return "<tr>" + cols.map(function (c) {
        var val = c.key === "reason"
          ? '<span class="field-error">' + escapeHtml(f[c.key]) + "</span>"
          : escapeHtml(f[c.key]);
        return "<td" + (c.key === "reason" ? "" : ' class="nowrap muted"') + ">" + val + "</td>";
      }).join("") + "</tr>";
    }).join("");

    var csvLink = ev.errorCsvToken
      ? '<a class="btn small" href="' + opts.errorCsvUrl.replace("__TOKEN__", encodeURIComponent(ev.errorCsvToken)) +
        '">下载失败明细 CSV</a>'
      : "";

    var failBlock = failures.length
      ? '<h3>失败记录（' + failures.length + '）</h3><div class="table-wrap"><table class="table compact">' +
        "<thead><tr>" + head + "</tr></thead><tbody>" + body + "</tbody></table></div>"
      : '<p class="muted">全部记录处理成功。</p>';

    return '<section class="card import-done-card"><div class="card-head"><h2>导入完成</h2>' +
      '<a class="btn small primary" href="' + escapeHtml(opts.listUrl) + '">' +
      escapeHtml(opts.listLabel || "查看列表") + "</a></div>" +
      '<div class="preview-grid">' + cells + "</div>" + failBlock +
      '<div class="form-actions">' + csvLink +
      '<a class="btn" href="' + escapeHtml(opts.againUrl || window.location.pathname) + '">继续导入</a>' +
      '<a class="btn primary" href="' + escapeHtml(opts.listUrl) + '">' +
      escapeHtml(opts.listLabel || "查看列表") + "</a></div></section>";
  }

  function mount(form, opts) {
    if (!form || form.dataset.kbProgressMounted === "1") return;
    form.dataset.kbProgressMounted = "1";
    var panel = form.querySelector(".import-progress") || buildPanel();
    if (!panel.parentNode) {
      form.parentNode.insertBefore(panel, form);
    }
    var bar = panel.querySelector(".progress-bar");
    var pct = panel.querySelector(".progress-percent");
    var text = panel.querySelector(".progress-text");
    var detail = panel.querySelector(".progress-detail");
    var submitBtn = form.querySelector('button[type="submit"]');

    form.addEventListener("submit", function (event) {
      // 降级提交完成后不再拦截
      if (form.dataset.kbStreamDone === "1") return;
      event.preventDefault();

      panel.hidden = false;
      bar.classList.remove("done", "failed");
      bar.style.width = "0%";
      pct.textContent = "0%";
      text.textContent = "正在解析并写入…";
      detail.textContent = "";
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.dataset.originalHtml = submitBtn.innerHTML;
        submitBtn.innerHTML = "导入中…";
      }

      fetch(opts.streamUrl, {
        method: "POST",
        body: new FormData(form),
        headers: { Accept: "application/x-ndjson" },
      }).then(function (resp) {
        if (!resp.ok || !resp.body) throw new Error("stream unavailable");
        var reader = resp.body.getReader();
        var decoder = new TextDecoder();
        var buffer = "";
        var doneEvent = null;

        function handleLine(line) {
          var ev;
          try { ev = JSON.parse(line); } catch (e) { return; }
          if (ev.type === "start") {
            text.textContent = "准备导入 " + ev.total + " 条…";
          } else if (ev.type === "progress") {
            var percent = ev.total ? Math.round((ev.done / ev.total) * 100) : 100;
            bar.style.width = percent + "%";
            pct.textContent = percent + "%";
            text.textContent = "正在导入 " + ev.done + " / " + ev.total;
            detail.textContent = ev.project || ev.sheet || "";
          } else if (ev.type === "error_csv") {
            if (doneEvent) doneEvent.errorCsvToken = ev.token;
          } else if (ev.type === "done") {
            doneEvent = ev;
          }
        }

        function pump() {
          return reader.read().then(function (chunk) {
            if (chunk.done) return;
            buffer += decoder.decode(chunk.value, { stream: true });
            var lines = buffer.split("\n");
            buffer = lines.pop();
            lines.forEach(function (l) { if (l.trim()) handleLine(l); });
            return pump();
          });
        }

        return pump().then(function () {
          if (!doneEvent) throw new Error("missing done event");
          bar.classList.add("done");
          bar.style.width = "100%";
          pct.textContent = "100%";
          text.textContent = "导入完成";
          if (submitBtn) { submitBtn.disabled = false; submitBtn.innerHTML = submitBtn.dataset.originalHtml || submitBtn.innerHTML; }

          var card = form.closest("section.card");
          var host = document.createElement("div");
          host.innerHTML = resultHtml(doneEvent, opts);
          var resultNode = host.firstElementChild;
          if (card && card.parentNode) {
            card.parentNode.insertBefore(resultNode, card);
            card.hidden = true;
          } else {
            form.parentNode.insertBefore(resultNode, form);
          }
          resultNode.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }).catch(function () {
        // 流式不可用：恢复按钮并走普通同步表单
        panel.hidden = true;
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.innerHTML = submitBtn.dataset.originalHtml || submitBtn.innerHTML;
        }
        form.dataset.kbStreamDone = "1";
        form.submit();
      });
    });
  }

  window.KBImportProgress = { mount: mount };
})();
