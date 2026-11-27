/* global bootstrap, Chart */
(function () {
  "use strict";

  const metaToken = document.querySelector('meta[name="csrf-token"]');
  const state = {
    csrf: metaToken ? metaToken.content : "",
    page: document.body.dataset.page || "",
    userRole: document.body.dataset.userRole || "",
  };

  class ApiError extends Error {
    constructor(error, status) {
      super((error && error.message) || "Request failed");
      this.name = "ApiError";
      this.status = status;
      this.code = error && error.code;
      this.fields = (error && error.fields) || {};
    }
  }

  async function api(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = Object.assign({ Accept: "application/json" }, options.headers || {});
    let body = options.body;
    if (body && !(body instanceof FormData) && typeof body !== "string") {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    if (method !== "GET" && method !== "HEAD") {
      headers["X-CSRF-Token"] = state.csrf;
    }
    let response;
    try {
      response = await fetch(path, {
        method,
        headers,
        body,
        credentials: "same-origin",
        cache: "no-store",
      });
    } catch (networkError) {
      throw new ApiError({ message: "Network error. Check your connection." }, 0);
    }
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (response.status === 401 && state.page !== "auth") {
      window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname);
      throw new ApiError({ message: "Session expired." }, 401);
    }
    if (!response.ok || (payload && payload.ok === false)) {
      throw new ApiError((payload && payload.error) || { message: "Request failed." }, response.status);
    }
    return payload;
  }

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  const moneyFormatter = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  function money(value, compact = false) {
    const number = Number(value || 0);
    if (compact) {
      const abs = Math.abs(number);
      if (abs >= 1e7) return "₹" + (number / 1e7).toFixed(1) + "Cr";
      if (abs >= 1e5) return "₹" + (number / 1e5).toFixed(1) + "L";
      if (abs >= 1e3) return "₹" + (number / 1e3).toFixed(1) + "K";
      return "₹" + number.toFixed(0);
    }
    return moneyFormatter.format(number);
  }

  function number(value) {
    return new Intl.NumberFormat("en-US").format(Number(value || 0));
  }

  function parseDate(value) {
    if (!value) return null;
    let text = String(value);
    if (!/(Z|[+-]\d{2}:?\d{2})$/.test(text)) text += "Z";
    const date = new Date(text);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function dateTime(value, opts = {}) {
    const date = parseDate(value);
    if (!date) return "—";
    return date.toLocaleString(undefined, Object.assign({
      month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit",
    }, opts));
  }

  function dateOnly(value) {
    const date = parseDate(value);
    if (!date) return "—";
    return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  function timeAgo(value) {
    const date = parseDate(value);
    if (!date) return "—";
    const seconds = Math.round((Date.now() - date.getTime()) / 1000);
    if (seconds < 45) return "just now";
    if (seconds < 3600) return Math.floor(seconds / 60) + "m ago";
    if (seconds < 86400) return Math.floor(seconds / 3600) + "h ago";
    if (seconds < 604800) return Math.floor(seconds / 86400) + "d ago";
    return dateOnly(value);
  }

  function riskLevel(score) {
    const value = Number(score || 0);
    if (value >= 0.9) return "critical";
    if (value >= 0.7) return "high";
    if (value >= 0.4) return "medium";
    return "low";
  }

  function predictionBadge(label) {
    if (label === "fraud") return '<span class="badge badge-fraud"><i class="bi bi-exclamation-triangle-fill"></i> Predicted fraud</span>';
    return '<span class="badge badge-genuine"><i class="bi bi-check-circle-fill"></i> Genuine</span>';
  }

  function reviewBadge(status) {
    const map = {
      confirmed_fraud: ["badge-fraud", "Confirmed fraud"],
      cleared: ["badge-cleared", "Cleared"],
      unreviewed: ["badge-review", "Awaiting review"],
    };
    const item = map[status] || map.unreviewed;
    return '<span class="badge ' + item[0] + '">' + item[1] + "</span>";
  }

  function alertBadge(status) {
    const map = {
      open: ["badge-open", "Open"],
      acknowledged: ["badge-acknowledged", "Acknowledged"],
      resolved: ["badge-resolved", "Resolved"],
    };
    const item = map[status] || ["badge-neutral", status || "—"];
    return '<span class="badge ' + item[0] + '">' + escapeHtml(item[1]) + "</span>";
  }

  function toast(message, type = "info", timeout = 4200) {
    const stack = document.getElementById("toastStack");
    if (!stack) return;
    const icons = { success: "bi-check-circle-fill", error: "bi-exclamation-octagon-fill", info: "bi-info-circle-fill" };
    const el = document.createElement("div");
    el.className = "fs-toast " + type;
    el.innerHTML =
      '<i class="bi ' + (icons[type] || icons.info) + '"></i>' +
      "<div>" + escapeHtml(message) + "</div>" +
      '<button class="close-toast" aria-label="Dismiss"><i class="bi bi-x-lg"></i></button>';
    stack.appendChild(el);
    const remove = () => {
      el.style.opacity = "0";
      el.style.transform = "translateY(6px)";
      setTimeout(() => el.remove(), 180);
    };
    el.querySelector(".close-toast").addEventListener("click", remove);
    setTimeout(remove, timeout);
  }

  function confirmDialog(title, message, actionLabel = "Confirm", danger = true) {
    const modalEl = document.getElementById("confirmModal");
    if (!modalEl) return Promise.resolve(window.confirm(message));
    document.getElementById("confirmTitle").textContent = title;
    document.getElementById("confirmBody").textContent = message;
    const action = document.getElementById("confirmAction");
    action.textContent = actionLabel;
    action.className = "btn " + (danger ? "btn-danger" : "btn-primary");
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    return new Promise((resolve) => {
      let settled = false;
      const onAction = () => {
        settled = true;
        modal.hide();
        resolve(true);
      };
      action.addEventListener("click", onAction, { once: true });
      modalEl.addEventListener("hidden.bs.modal", () => {
        action.removeEventListener("click", onAction);
        if (!settled) resolve(false);
      }, { once: true });
      modal.show();
    });
  }

  function setBusy(button, busy, busyText) {
    if (!button) return;
    if (busy) {
      button.dataset.originalHtml = button.innerHTML;
      button.disabled = true;
      button.innerHTML = '<span class="spinner-border spinner-border-sm"></span> ' + (busyText || "Working…");
    } else {
      button.disabled = false;
      if (button.dataset.originalHtml) button.innerHTML = button.dataset.originalHtml;
    }
  }

  function clearFieldErrors(form) {
    if (!form) return;
    form.querySelectorAll(".is-invalid").forEach((el) => el.classList.remove("is-invalid"));
    form.querySelectorAll(".field-error").forEach((el) => (el.textContent = ""));
  }

  function showFieldErrors(form, fields) {
    if (!form || !fields) return;
    Object.entries(fields).forEach(([field, message]) => {
      if (!message) return;
      const input = form.querySelector('[name="' + field + '"]');
      if (input) input.classList.add("is-invalid");
      const holder = form.querySelector('[data-error-for="' + field + '"]');
      if (holder) holder.textContent = message;
    });
  }

  function queryParams(extra = {}) {
    const params = new URLSearchParams(window.location.search);
    Object.entries(extra).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") params.set(key, value);
    });
    return params;
  }

  function debounce(fn, wait = 300) {
    let timer;
    return function (...args) {
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(this, args), wait);
    };
  }

  function refreshAlertBadge() {
    api("/api/alerts?status=open&per_page=5")
      .then((payload) => {
        const total = (payload.meta && payload.meta.total) || 0;
        const badge = document.getElementById("navAlertBadge");
        const dot = document.getElementById("topAlertDot");
        if (badge) {
          badge.textContent = total > 99 ? "99+" : total || "";
          badge.style.display = total ? "" : "none";
        }
        if (dot) dot.classList.toggle("hidden", total === 0);
      })
      .catch(() => {});
  }

  function initSidebar() {
    const sidebar = document.getElementById("sidebar");
    const overlay = document.getElementById("sidebarOverlay");
    const toggle = document.getElementById("menuToggle");
    if (!sidebar) return;
    const close = () => {
      sidebar.classList.remove("open");
      if (overlay) overlay.classList.remove("show");
    };
    if (toggle) toggle.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      if (overlay) overlay.classList.toggle("show");
    });
    if (overlay) overlay.addEventListener("click", close);
    sidebar.querySelectorAll(".nav-link").forEach((link) => link.addEventListener("click", close));
  }

  function initLogout() {
    const button = document.getElementById("logoutBtn");
    if (!button) return;
    button.addEventListener("click", async () => {
      try {
        await api("/api/auth/logout", { method: "POST" });
      } catch (error) {
        // Session may already be gone; still navigate away.
      }
      window.location.href = "/login";
    });
  }

  function setToken(token) {
    if (!token) return;
    state.csrf = token;
    if (metaToken) metaToken.content = token;
  }

  function txnRow(tx, options = {}) {
    const prediction = tx.prediction || {};
    const risk = Number(prediction.risk_score || 0);
    const level = riskLevel(risk);
    const label = prediction.label || "genuine";
    return (
      '<tr class="' + (label === "fraud" ? "row-fraud" : "") + '" data-id="' + tx.id + '">' +
        '<td><div class="txn-ref">' + escapeHtml(tx.txn_ref) + "</div>" +
          '<div class="cell-sub">' + timeAgo(tx.occurred_at) + (tx.is_demo ? ' · <span class="text-muted">demo</span>' : "") + "</div></td>" +
        "<td>" + escapeHtml(tx.sender_name) + '<div class="cell-sub">' + escapeHtml(tx.sender_account) + "</div></td>" +
        "<td>" + escapeHtml(tx.receiver_name) + '<div class="cell-sub">' + escapeHtml(tx.receiver_account) + "</div></td>" +
        '<td><span class="type-badge ' + escapeHtml(tx.type) + '">' + escapeHtml(tx.type) + "</span></td>" +
        '<td class="amount">' + money(tx.amount) + "</td>" +
        "<td>" + predictionBadge(label) + "</td>" +
        "<td>" + reviewBadge(tx.review_status) + "</td>" +
        '<td><div class="risk-pill"><span class="risk-dot ' + level + '"></span>' + (risk * 100).toFixed(1) + "%</div>" +
          '<div class="cell-sub">p=' + (Number(prediction.fraud_probability || 0) * 100).toFixed(1) + "%</div></td>" +
        (options.hideAction ? "" : '<td class="actions"><button class="btn btn-sm btn-outline view-tx" data-id="' + tx.id + '">View</button></td>') +
      "</tr>"
    );
  }

  function bindTxnRows(container) {
    if (!container) return;
    container.querySelectorAll(".view-tx").forEach((button) => {
      button.addEventListener("click", () => showTransaction(Number(button.dataset.id)));
    });
  }

  function ensureDetailModal() {
    let el = document.getElementById("txnDetailModal");
    if (el) return el;
    el = document.createElement("div");
    el.className = "modal fade";
    el.id = "txnDetailModal";
    el.tabIndex = -1;
    el.setAttribute("aria-hidden", "true");
    el.innerHTML =
      '<div class="modal-dialog modal-dialog-centered modal-lg modal-dialog-scrollable">' +
        '<div class="modal-content"><div class="modal-header">' +
          '<h5 class="modal-title">Transaction detail</h5>' +
          '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>' +
        '</div><div class="modal-body" id="txnDetailBody">' +
          '<div class="spinner-wrap"><span class="spinner-border spinner-border-sm"></span> Loading…</div>' +
        '</div></div></div>';
    document.body.appendChild(el);
    return el;
  }

  async function showTransaction(id) {
    const modalEl = ensureDetailModal();
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    const body = document.getElementById("txnDetailBody");
    body.innerHTML = '<div class="spinner-wrap"><span class="spinner-border spinner-border-sm"></span> Loading transaction…</div>';
    modal.show();
    let tx;
    try {
      const payload = await api("/api/transactions/" + id);
      tx = payload.data;
    } catch (error) {
      body.innerHTML = '<div class="alert alert-danger mb-0">' + escapeHtml(error.message) + "</div>";
      return;
    }
    const prediction = tx.prediction || {};
    const probability = Number(prediction.fraud_probability || 0);
    const risk = Number(prediction.risk_score || 0);
    const level = riskLevel(risk);
    const reasons = prediction.reasons || [];
    const rules = prediction.rule_flags || [];
    const reasonHtml = reasons.length
      ? reasons.map((reason) => {
          const protective = reason.direction === "reduces_risk";
          const width = Math.min(100, Math.abs(Number(reason.impact || 0)) * 180);
          return (
            '<div class="reason-item ' + (protective ? "protective" : "") + '">' +
              '<div class="reason-top"><span class="reason-name">' + escapeHtml(reason.label) + "</span>" +
                '<span class="reason-impact ' + (protective ? "protective" : "") + '">' +
                  (protective ? "−" : "+") + (Math.abs(Number(reason.impact || 0)) * 100).toFixed(1) + " pts</span></div>" +
              '<div class="reason-text">' + escapeHtml(reason.explanation) + "</div>" +
              '<div class="reason-bar"><span style="width:' + width + '%"></span></div>' +
            "</div>"
          );
        }).join("")
      : '<div class="text-muted small">No material feature contributions recorded.</div>';
    const ruleHtml = rules.length
      ? rules.map((rule) => '<span class="rule-chip"><i class="bi bi-flag"></i> ' + escapeHtml(rule.label) + "</span>").join("")
      : '<span class="text-muted small">No business rules triggered.</span>';
    const groundTruth = tx.dataset_ground_truth
      ? '<span class="badge ' + (tx.dataset_ground_truth === "fraud" ? "badge-fraud" : "badge-genuine") + '">PaySim label: ' + tx.dataset_ground_truth + "</span>"
      : "";
    const reviewed = tx.review_status !== "unreviewed"
      ? '<div class="security-note mt-2"><i class="bi bi-person-check"></i><div><b>Reviewed by ' + escapeHtml(tx.reviewed_by || "analyst") + "</b> " + dateTime(tx.reviewed_at) + (tx.review_note ? "<br>" + escapeHtml(tx.review_note) : "") + "</div></div>"
      : "";
    body.innerHTML =
      '<div class="d-flex justify-content-between align-items-start gap-12 flex-wrap mb-3">' +
        "<div><div class=\"text-mono\">" + escapeHtml(tx.txn_ref) + "</div>" +
          '<div class="d-flex gap-6 flex-wrap mt-2">' + predictionBadge(prediction.label) + reviewBadge(tx.review_status) + groundTruth + "</div></div>" +
        '<div class="text-end"><div style="font-size:26px;font-weight:800;letter-spacing:-.03em">' + money(tx.amount) + "</div>" +
          '<div class="tiny text-muted">' + dateTime(tx.occurred_at) + "</div></div>" +
      "</div>" +
      '<div class="result-meta">' +
        '<div class="meta-box"><div class="meta-label">Fraud probability</div><div class="meta-value">' + (probability * 100).toFixed(2) + "%</div></div>" +
        '<div class="meta-box"><div class="meta-label">Risk score</div><div class="meta-value"><span class="risk-dot ' + level + '"></span> ' + (risk * 100).toFixed(1) + "%</div></div>" +
        '<div class="meta-box"><div class="meta-label">Type</div><div class="meta-value">' + escapeHtml(tx.type) + "</div></div>" +
        '<div class="meta-box"><div class="meta-label">Model</div><div class="meta-value" style="font-size:11px">' + escapeHtml(prediction.model_name || "—") + "</div></div>" +
      "</div>" +
      '<div class="grid grid-2 gap-12 mb-3">' +
        '<div class="meta-box"><div class="meta-label">Sender</div><div class="meta-value">' + escapeHtml(tx.sender_name) + '</div><div class="tiny text-muted">' + escapeHtml(tx.sender_account) + "</div></div>" +
        '<div class="meta-box"><div class="meta-label">Receiver</div><div class="meta-value">' + escapeHtml(tx.receiver_name) + '</div><div class="tiny text-muted">' + escapeHtml(tx.receiver_account) + "</div></div>" +
      "</div>" +
      '<div class="grid grid-2 gap-12 mb-3">' +
        '<div class="meta-box"><div class="meta-label">Sender balance</div><div class="meta-value">' + money(tx.sender_balance_before) + ' → ' + money(tx.sender_balance_after) + "</div></div>" +
        '<div class="meta-box"><div class="meta-label">Receiver balance</div><div class="meta-value">' + money(tx.receiver_balance_before) + ' → ' + money(tx.receiver_balance_after) + "</div></div>" +
      "</div>" +
      (tx.device || tx.location ? '<div class="tiny text-muted mb-3">' + (tx.device ? "Device: " + escapeHtml(tx.device) : "") + (tx.location ? " · Location: " + escapeHtml(tx.location) : "") + "</div>" : "") +
      '<div class="section-head mt-3"><h3>Why this score</h3><span class="tiny text-muted">Local feature contributions</span></div>' +
      '<div class="reason-list mb-3">' + reasonHtml + "</div>" +
      '<div class="section-head"><h3>Rule signals</h3></div><div class="rule-chips mb-3">' + ruleHtml + "</div>" +
      reviewed +
      '<div class="disclaimer mt-3"><i class="bi bi-info-circle-fill"></i><div>This is a model prediction, not a confirmed fraud. Confirm or clear the case after investigation. Review actions are audited.</div></div>' +
      '<div class="mt-3"><label class="form-label" for="reviewNote">Review note (optional)</label>' +
        '<textarea class="form-control" id="reviewNote" rows="2" maxlength="2000" placeholder="Evidence checked, customer contact, outcome…"></textarea></div>' +
      '<div class="d-flex gap-8 mt-3 flex-wrap">' +
        '<button class="btn btn-danger-soft" id="confirmFraudBtn"><i class="bi bi-shield-x"></i> Confirm fraud</button>' +
        '<button class="btn btn-success-soft" id="clearTxBtn"><i class="bi bi-shield-check"></i> Clear transaction</button>' +
      "</div>";

    const review = async (status, label) => {
      const note = (document.getElementById("reviewNote") || {}).value || "";
      const ok = await confirmDialog(
        label,
        label + " will be recorded in the audit trail for " + tx.txn_ref + ".",
        label,
        status === "confirmed_fraud"
      );
      if (!ok) return;
      try {
        const response = await api("/api/transactions/" + tx.id + "/review", {
          method: "POST",
          body: { review_status: status, note },
        });
        toast("Transaction marked as " + (status === "confirmed_fraud" ? "confirmed fraud" : "cleared") + ".", "success");
        modal.hide();
        document.dispatchEvent(new CustomEvent("transaction:reviewed", { detail: response.data.transaction }));
        refreshAlertBadge();
      } catch (error) {
        toast(error.message, "error");
      }
    };
    const confirmBtn = document.getElementById("confirmFraudBtn");
    const clearBtn = document.getElementById("clearTxBtn");
    if (tx.review_status !== "unreviewed") {
      confirmBtn.disabled = true;
      clearBtn.disabled = true;
    }
    confirmBtn.addEventListener("click", () => review("confirmed_fraud", "Confirm fraud"));
    clearBtn.addEventListener("click", () => review("cleared", "Clear transaction"));
  }

  function initChartDefaults() {
    if (typeof Chart === "undefined") return;
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.font.size = 11;
    Chart.defaults.color = "#64748b";
    Chart.defaults.borderColor = "rgba(226, 232, 240, .8)";
    Chart.defaults.plugins.legend.labels.usePointStyle = true;
    Chart.defaults.plugins.legend.labels.boxWidth = 7;
    Chart.defaults.plugins.legend.labels.boxHeight = 7;
    Chart.defaults.plugins.legend.labels.padding = 14;
    Chart.defaults.plugins.tooltip.backgroundColor = "#0f172a";
    Chart.defaults.plugins.tooltip.titleFont = { size: 11, weight: "600" };
    Chart.defaults.plugins.tooltip.bodyFont = { size: 11 };
    Chart.defaults.plugins.tooltip.padding = 10;
    Chart.defaults.plugins.tooltip.cornerRadius = 8;
    Chart.defaults.plugins.tooltip.displayColors = true;
    Chart.defaults.plugins.tooltip.boxPadding = 4;
  }

  function gradient(ctx, color) {
    const gradientFill = ctx.createLinearGradient(0, 0, 0, 260);
    gradientFill.addColorStop(0, color + "55");
    gradientFill.addColorStop(1, color + "00");
    return gradientFill;
  }

  function emptyRow(colspan, message = "No records found") {
    return '<tr><td colspan="' + colspan + '"><div class="empty-state"><i class="bi bi-inbox"></i><h5>Nothing here yet</h5><p>' + escapeHtml(message) + "</p></div></td></tr>";
  }

  document.addEventListener("DOMContentLoaded", () => {
    initSidebar();
    initLogout();
    initChartDefaults();
    if (state.page !== "auth") refreshAlertBadge();
    setInterval(() => {
      if (state.page !== "auth" && !document.hidden) refreshAlertBadge();
    }, 60000);
  });

  window.FS = {
    api, state, escapeHtml, money, number, dateTime, dateOnly, timeAgo,
    riskLevel, predictionBadge, reviewBadge, alertBadge, toast, confirmDialog,
    setBusy, clearFieldErrors, showFieldErrors, queryParams, debounce,
    refreshAlertBadge, setToken, txnRow, bindTxnRows, showTransaction,
    gradient, emptyRow, parseDate,
  };
})();
