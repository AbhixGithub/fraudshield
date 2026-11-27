(function () {
  "use strict";

  const holder = document.getElementById("alertCards");
  const tabs = document.getElementById("statusTabs");
  const severity = document.getElementById("severityFilter");
  const pageInfo = document.getElementById("alertPageInfo");
  const pagination = document.getElementById("alertPagination");
  let status = "all";
  let page = 1;

  const severityIcon = {
    critical: "bi-exclamation-octagon-fill",
    high: "bi-exclamation-triangle-fill",
    medium: "bi-exclamation-circle-fill",
  };

  async function loadCounts() {
    try {
      const [open, ack, resolved, dashboard] = await Promise.all([
        FS.api("/api/alerts?status=open&per_page=1"),
        FS.api("/api/alerts?status=acknowledged&per_page=1"),
        FS.api("/api/alerts?status=resolved&per_page=1"),
        FS.api("/api/dashboard"),
      ]);
      document.getElementById("countOpen").textContent = FS.number(open.meta.total);
      document.getElementById("countAck").textContent = FS.number(ack.meta.total);
      document.getElementById("countResolved").textContent = FS.number(resolved.meta.total);
      document.getElementById("countCritical").textContent = FS.number(dashboard.data.summary.critical_alerts);
    } catch (error) {
      // Counts are non-critical; the queue still renders.
    }
  }

  function renderPagination(meta) {
    const pages = meta.pages || 1;
    const total = meta.total || 0;
    pageInfo.textContent = total ? "Showing page " + meta.page + " of " + pages + " · " + FS.number(total) + " alerts" : "No alerts match these filters";
    const buttons = [];
    buttons.push('<button class="page-btn" data-page="' + (meta.page - 1) + '" ' + (meta.page <= 1 ? "disabled" : "") + '><i class="bi bi-chevron-left"></i></button>');
    for (let i = Math.max(1, meta.page - 2); i <= Math.min(pages, Math.max(1, meta.page - 2) + 4); i += 1) {
      buttons.push('<button class="page-btn ' + (i === meta.page ? "active" : "") + '" data-page="' + i + '">' + i + "</button>");
    }
    buttons.push('<button class="page-btn" data-page="' + (meta.page + 1) + '" ' + (meta.page >= pages ? "disabled" : "") + '><i class="bi bi-chevron-right"></i></button>');
    pagination.innerHTML = buttons.join("");
    pagination.querySelectorAll("button[data-page]").forEach((button) => {
      button.addEventListener("click", () => {
        const next = Number(button.dataset.page);
        if (next < 1 || next > pages) return;
        page = next;
        load();
      });
    });
  }

  function card(alert) {
    const actions = [];
    if (alert.status !== "resolved") {
      actions.push('<button class="btn btn-sm btn-outline view-case" data-tx="' + alert.transaction_id + '"><i class="bi bi-receipt"></i> View case</button>');
      if (alert.status === "open") {
        actions.push('<button class="btn btn-sm btn-soft ack-alert" data-alert="' + alert.id + '"><i class="bi bi-eye"></i> Acknowledge</button>');
      }
      actions.push('<button class="btn btn-sm btn-success-soft review-case" data-tx="' + alert.transaction_id + '"><i class="bi bi-shield-check"></i> Review</button>');
      actions.push('<button class="btn btn-sm btn-ghost resolve-alert" data-alert="' + alert.id + '">Resolve</button>');
    } else {
      actions.push('<button class="btn btn-sm btn-outline view-case" data-tx="' + alert.transaction_id + '"><i class="bi bi-receipt"></i> View case</button>');
    }
    return (
      '<div class="alert-card">' +
        '<div class="alert-card-head">' +
          '<div class="alert-card-icon ' + FS.escapeHtml(alert.severity) + '"><i class="bi ' + (severityIcon[alert.severity] || severityIcon.medium) + '"></i></div>' +
          '<div class="alert-card-body">' +
            '<div class="d-flex justify-content-between gap-10 flex-wrap align-start">' +
              '<div><div class="alert-card-title">' + FS.escapeHtml(alert.title) + "</div>" +
                '<div class="alert-card-message">' + FS.escapeHtml(alert.message) + "</div></div>" +
              '<div class="text-end"><div class="fw-700">' + FS.money(alert.amount) + "</div>" +
                '<div class="tiny text-muted">' + FS.timeAgo(alert.created_at) + "</div></div>" +
            "</div>" +
            '<div class="alert-card-meta">' +
              '<span><i class="bi bi-hash"></i> ' + FS.escapeHtml(alert.txn_ref || "—") + "</span>" +
              '<span><i class="bi bi-tag"></i> ' + FS.escapeHtml(alert.type || "—") + "</span>" +
              '<span><i class="bi bi-graph-up"></i> ' + (alert.fraud_probability !== null ? (alert.fraud_probability * 100).toFixed(1) + "% probability" : "—") + "</span>" +
              "<span>" + FS.alertBadge(alert.status) + "</span>" +
              '<span class="badge badge-' + FS.escapeHtml(alert.severity) + '">' + FS.escapeHtml(alert.severity) + "</span>" +
            "</div>" +
            '<div class="alert-card-actions">' + actions.join("") + "</div>" +
          "</div>" +
        "</div>" +
      "</div>"
    );
  }

  async function load() {
    holder.innerHTML = '<div class="spinner-wrap"><span class="spinner-border spinner-border-sm"></span> Loading alerts…</div>';
    const params = new URLSearchParams({ page: String(page), per_page: "10" });
    if (status !== "all") params.set("status", status);
    if (severity.value) params.set("severity", severity.value);
    try {
      const payload = await FS.api("/api/alerts?" + params.toString());
      if (!payload.data.length) {
        holder.innerHTML = '<div class="empty-state"><i class="bi bi-shield-check"></i><h5>No alerts in this view</h5><p>Alerts are created automatically when the model predicts fraud.</p></div>';
      } else {
        holder.innerHTML = payload.data.map(card).join("");
        holder.querySelectorAll(".view-case, .review-case").forEach((button) => {
          button.addEventListener("click", () => FS.showTransaction(Number(button.dataset.tx)));
        });
        holder.querySelectorAll(".ack-alert").forEach((button) => {
          button.addEventListener("click", () => act(button.dataset.alert, "acknowledge"));
        });
        holder.querySelectorAll(".resolve-alert").forEach((button) => {
          button.addEventListener("click", () => act(button.dataset.alert, "resolve"));
        });
      }
      renderPagination(payload.meta);
    } catch (error) {
      holder.innerHTML = '<div class="empty-state"><i class="bi bi-exclamation-triangle"></i><h5>Could not load alerts</h5><p>' + FS.escapeHtml(error.message) + "</p></div>";
      FS.toast(error.message, "error");
    }
  }

  async function act(alertId, action) {
    if (action === "resolve") {
      const ok = await FS.confirmDialog("Resolve alert", "Resolve this alert without changing the transaction review status?", "Resolve", false);
      if (!ok) return;
    }
    try {
      await FS.api("/api/alerts/" + alertId + "/" + action, { method: "POST" });
      FS.toast("Alert " + (action === "acknowledge" ? "acknowledged" : "resolved") + ".", "success");
      loadCounts();
      load();
      FS.refreshAlertBadge();
    } catch (error) {
      FS.toast(error.message, "error");
    }
  }

  tabs.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      tabs.querySelectorAll("button").forEach((item) => item.classList.remove("active"));
      button.classList.add("active");
      status = button.dataset.status;
      page = 1;
      load();
    });
  });
  severity.addEventListener("change", () => {
    page = 1;
    load();
  });
  document.addEventListener("transaction:reviewed", () => {
    loadCounts();
    load();
  });
  document.addEventListener("DOMContentLoaded", () => {
    loadCounts();
    load();
  });
})();
