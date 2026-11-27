(function () {
  "use strict";

  let dashboard = null;

  const centerText = {
    id: "centerText",
    afterDraw(chart, args, options) {
      if (!options || !options.text) return;
      const { ctx, chartArea } = chart;
      if (!chartArea) return;
      const x = (chartArea.left + chartArea.right) / 2;
      const y = (chartArea.top + chartArea.bottom) / 2;
      ctx.save();
      ctx.textAlign = "center";
      ctx.fillStyle = "#0f172a";
      ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily;
      ctx.fillText(options.text, x, y - 2);
      ctx.fillStyle = "#94a3b8";
      ctx.font = "700 9px " + getComputedStyle(document.body).fontFamily;
      ctx.fillText((options.label || "").toUpperCase(), x, y + 15);
      ctx.restore();
    },
  };

  function renderSummary(summary, model) {
    document.getElementById("kpiTotal").textContent = FS.number(summary.total_transactions);
    const growth = Number(summary.growth_7d || 0);
    const growthEl = document.getElementById("kpiGrowth");
    growthEl.textContent = (growth >= 0 ? "+" : "") + growth.toFixed(1) + "%";
    growthEl.className = "trend " + (growth > 0 ? "up" : growth < 0 ? "down" : "neutral");

    document.getElementById("kpiGenuine").textContent = FS.number(summary.genuine_transactions);
    const genuineRate = summary.total_transactions
      ? (summary.genuine_transactions / summary.total_transactions) * 100
      : 0;
    document.getElementById("kpiGenuineRate").textContent = genuineRate.toFixed(1) + "%";

    document.getElementById("kpiFraud").textContent = FS.number(summary.fraud_transactions);
    document.getElementById("kpiFraudRate").textContent = summary.fraud_rate.toFixed(2) + "%";
    document.getElementById("kpiAmount").textContent = FS.money(summary.total_amount, true);
    document.getElementById("kpiFraudAmount").textContent = FS.money(summary.fraud_amount, true) + " fraud";
    document.getElementById("confirmedFrauds").textContent = FS.number(summary.confirmed_frauds);
    document.getElementById("pendingReview").textContent = FS.number(summary.pending_review);
    document.getElementById("avgRisk").textContent = summary.avg_risk_score.toFixed(1) + "%";
    document.getElementById("openAlertCount").textContent = summary.open_alerts;

    if (model) {
      document.getElementById("modelName").textContent = model.name || "—";
      document.getElementById("modelVersion").textContent = model.version || "—";
      document.getElementById("modelThreshold").textContent = ((model.threshold || 0) * 100).toFixed(1) + "%";
      const metrics = model.metrics || {};
      document.getElementById("modelRecall").textContent = ((metrics.recall || 0) * 100).toFixed(1) + "%";
      document.getElementById("modelPrecision").textContent = ((metrics.precision || 0) * 100).toFixed(1) + "%";
      document.getElementById("modelPrauc").textContent = ((metrics.pr_auc || 0) * 100).toFixed(2) + "%";
    }
  }

  function renderTrends(trends) {
    const canvas = document.getElementById("trendChart");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    new Chart(ctx, {
      type: "line",
      data: {
        labels: trends.labels,
        datasets: [
          {
            label: "All transactions",
            data: trends.total,
            borderColor: "#4f46e5",
            backgroundColor: FS.gradient(ctx, "#4f46e5"),
            fill: true,
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 4,
            tension: 0.35,
          },
          {
            label: "Predicted fraud",
            data: trends.fraud,
            borderColor: "#f43f5e",
            backgroundColor: "transparent",
            fill: false,
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 4,
            tension: 0.35,
            borderDash: [5, 4],
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (item) => " " + item.dataset.label + ": " + FS.number(item.parsed.y),
            },
          },
        },
        scales: {
          x: { grid: { display: false }, ticks: { maxTicksLimit: 8, font: { size: 10 } } },
          y: {
            beginAtZero: true,
            border: { display: false },
            grid: { color: "rgba(226,232,240,.65)" },
            ticks: { precision: 0, font: { size: 10 } },
          },
        },
      },
    });
  }

  function renderSplit(summary) {
    const canvas = document.getElementById("splitChart");
    if (!canvas) return;
    const total = summary.total_transactions;
    new Chart(canvas.getContext("2d"), {
      type: "doughnut",
      data: {
        labels: ["Genuine", "Predicted fraud"],
        datasets: [
          {
            data: [summary.genuine_transactions, summary.fraud_transactions],
            backgroundColor: ["#10b981", "#f43f5e"],
            borderWidth: 0,
            hoverOffset: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "74%",
        plugins: {
          legend: { position: "bottom", labels: { padding: 16, font: { size: 10 } } },
          tooltip: {
            callbacks: {
              label: (item) => " " + item.label + ": " + FS.number(item.parsed) + " (" + (total ? ((item.parsed / total) * 100).toFixed(1) : "0.0") + "%)",
            },
          },
          centerText: {
            text: total >= 1000 ? (total / 1000).toFixed(1) + "K" : String(total),
            label: "payments",
          },
        },
      },
      plugins: [centerText],
    });
  }

  function renderRecent(recent) {
    const body = document.getElementById("recentBody");
    if (!body) return;
    if (!recent.length) {
      body.innerHTML = FS.emptyRow(8, "No transactions have been scored yet.");
      return;
    }
    body.innerHTML = recent.map((tx) => FS.txnRow(tx)).join("");
    FS.bindTxnRows(body);
  }

  function renderAlerts(alerts) {
    const holder = document.getElementById("alertList");
    if (!holder) return;
    if (!alerts.length) {
      holder.innerHTML = '<div class="empty-state"><i class="bi bi-shield-check"></i><h5>No open alerts</h5><p>All flagged payments have been reviewed.</p></div>';
      return;
    }
    holder.innerHTML = alerts.map((alert) => (
      '<a class="alert-item" href="/alerts">' +
        '<span class="alert-sev ' + FS.escapeHtml(alert.severity) + '"></span>' +
        '<div class="alert-main"><div class="alert-title">' + FS.escapeHtml(alert.title) + "</div>" +
          '<div class="alert-sub">' + FS.escapeHtml(alert.txn_ref || "") + " · " + FS.timeAgo(alert.created_at) + "</div>" +
          '<div class="alert-meta">' + FS.alertBadge(alert.status) + '<span class="badge badge-' + FS.escapeHtml(alert.severity) + '">' + FS.escapeHtml(alert.severity) + "</span></div></div>" +
        '<div class="alert-amount">' + FS.money(alert.amount) + "</div>" +
      "</a>"
    )).join("");
  }

  function renderTypes(types) {
    const canvas = document.getElementById("typeChart");
    if (!canvas) return;
    const filtered = types.filter((item) => item.total > 0);
    if (!filtered.length) {
      canvas.parentElement.innerHTML = '<div class="empty-state"><i class="bi bi-bar-chart"></i><h5>No channel data</h5></div>';
      return;
    }
    new Chart(canvas.getContext("2d"), {
      type: "bar",
      data: {
        labels: filtered.map((item) => item.type),
        datasets: [
          {
            label: "Predicted fraud",
            data: filtered.map((item) => item.fraud),
            backgroundColor: filtered.map((item) => item.type === "TRANSFER" ? "#f43f5e" : item.type === "CASH_OUT" ? "#fb923c" : "#818cf8"),
            borderRadius: 6,
            barThickness: 22,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { beginAtZero: true, ticks: { precision: 0, font: { size: 10 } }, grid: { color: "rgba(226,232,240,.65)" } },
          y: { grid: { display: false }, ticks: { font: { size: 10, weight: "600" } } },
        },
      },
    });
  }

  function renderRisk(risk) {
    const canvas = document.getElementById("riskChart");
    if (!canvas) return;
    const colors = ["#10b981", "#84cc16", "#f59e0b", "#f97316", "#f43f5e"];
    new Chart(canvas.getContext("2d"), {
      type: "bar",
      data: {
        labels: risk.labels,
        datasets: [
          {
            label: "Transactions",
            data: risk.counts,
            backgroundColor: colors,
            borderRadius: 6,
            barThickness: 30,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { display: false }, ticks: { font: { size: 10 } } },
          y: { beginAtZero: true, ticks: { precision: 0, font: { size: 10 } }, grid: { color: "rgba(226,232,240,.65)" } },
        },
      },
    });
  }

  async function load() {
    try {
      const payload = await FS.api("/api/dashboard");
      dashboard = payload.data;
      renderSummary(dashboard.summary, dashboard.model);
      renderTrends(dashboard.trends);
      renderSplit(dashboard.summary);
      renderRecent(dashboard.recent);
      renderAlerts(dashboard.alerts);
      renderTypes(dashboard.types);
      renderRisk(dashboard.risk);
      if (dashboard.demo && dashboard.demo.enabled) {
        const banner = document.getElementById("demoBanner");
        banner.classList.remove("hidden");
        document.getElementById("demoBannerText").textContent = dashboard.demo.note;
      }
    } catch (error) {
      FS.toast(error.message, "error");
      document.getElementById("recentBody").innerHTML = '<tr><td colspan="8"><div class="empty-state"><i class="bi bi-exclamation-triangle"></i><h5>Could not load dashboard</h5><p>' + FS.escapeHtml(error.message) + "</p></div></td></tr>";
    }
  }

  document.addEventListener("transaction:reviewed", load);
  document.addEventListener("DOMContentLoaded", load);
})();
