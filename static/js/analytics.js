(function () {
  "use strict";

  let days = 30;
  const charts = {};

  function destroy(key) {
    if (charts[key]) {
      charts[key].destroy();
      delete charts[key];
    }
  }

  function renderVolume(daily) {
    destroy("volume");
    const ctx = document.getElementById("anVolume").getContext("2d");
    charts.volume = new Chart(ctx, {
      type: "bar",
      data: {
        labels: daily.labels,
        datasets: [
          {
            label: "Genuine",
            data: daily.genuine,
            backgroundColor: "#a7f3d0",
            borderRadius: 4,
            stack: "volume",
            barPercentage: 0.75,
          },
          {
            label: "Predicted fraud",
            data: daily.fraud,
            backgroundColor: "#f43f5e",
            borderRadius: 4,
            stack: "volume",
            barPercentage: 0.75,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom" },
          tooltip: { callbacks: { label: (item) => " " + item.dataset.label + ": " + FS.number(item.parsed.y) } },
        },
        scales: {
          x: { stacked: true, grid: { display: false }, ticks: { maxTicksLimit: 10, font: { size: 10 } } },
          y: { stacked: true, beginAtZero: true, ticks: { precision: 0, font: { size: 10 } }, grid: { color: "rgba(226,232,240,.65)" } },
        },
      },
    });
  }

  function renderAmounts(daily) {
    destroy("amounts");
    const ctx = document.getElementById("anAmounts").getContext("2d");
    charts.amounts = new Chart(ctx, {
      type: "line",
      data: {
        labels: daily.labels,
        datasets: [
          {
            label: "Total value",
            data: daily.amount,
            borderColor: "#4f46e5",
            backgroundColor: FS.gradient(ctx, "#4f46e5"),
            fill: true,
            borderWidth: 2,
            pointRadius: 0,
            tension: 0.3,
          },
          {
            label: "Fraud value",
            data: daily.fraud_amount,
            borderColor: "#f43f5e",
            backgroundColor: "transparent",
            fill: false,
            borderWidth: 2,
            borderDash: [5, 4],
            pointRadius: 0,
            tension: 0.3,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom" },
          tooltip: { callbacks: { label: (item) => " " + item.dataset.label + ": " + FS.money(item.parsed.y, true) } },
        },
        scales: {
          x: { grid: { display: false }, ticks: { maxTicksLimit: 8, font: { size: 10 } } },
          y: { beginAtZero: true, ticks: { callback: (value) => FS.money(value, true), font: { size: 10 } }, grid: { color: "rgba(226,232,240,.65)" } },
        },
      },
    });
  }

  function renderTypes(types) {
    destroy("types");
    const filtered = types.filter((item) => item.fraud > 0);
    const colors = ["#f43f5e", "#fb923c", "#818cf8", "#22d3ee", "#a3e635"];
    if (!filtered.length) {
      document.getElementById("typeLegend").innerHTML = '<div class="text-muted tiny">No predicted frauds in this period.</div>';
      return;
    }
    charts.types = new Chart(document.getElementById("anTypes").getContext("2d"), {
      type: "doughnut",
      data: {
        labels: filtered.map((item) => item.type),
        datasets: [{ data: filtered.map((item) => item.fraud), backgroundColor: colors, borderWidth: 0, hoverOffset: 3 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "68%",
        plugins: { legend: { display: false } },
      },
    });
    const total = filtered.reduce((sum, item) => sum + item.fraud, 0);
    document.getElementById("typeLegend").innerHTML = filtered.map((item, index) => (
      '<div class="d-flex justify-content-between mb-1"><span class="d-flex align-center gap-6"><span style="width:7px;height:7px;border-radius:50%;background:' + colors[index] + '"></span>' +
      FS.escapeHtml(item.type) + '</span><b>' + item.fraud + " · " + (total ? ((item.fraud / total) * 100).toFixed(0) : 0) + "%</b></div>"
    )).join("");
  }

  function renderRisk(risk) {
    destroy("risk");
    charts.risk = new Chart(document.getElementById("anRisk").getContext("2d"), {
      type: "bar",
      data: {
        labels: risk.labels,
        datasets: [{
          data: risk.counts,
          backgroundColor: ["#10b981", "#84cc16", "#f59e0b", "#f97316", "#f43f5e"],
          borderRadius: 6,
          barThickness: 34,
        }],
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

  function renderMonthly(monthly) {
    destroy("monthly");
    charts.monthly = new Chart(document.getElementById("anMonthly").getContext("2d"), {
      type: "line",
      data: {
        labels: monthly.labels,
        datasets: [
          { label: "Transactions", data: monthly.total, borderColor: "#4f46e5", backgroundColor: "transparent", borderWidth: 2, pointRadius: 2, tension: 0.3 },
          { label: "Predicted fraud", data: monthly.fraud, borderColor: "#f43f5e", backgroundColor: "transparent", borderWidth: 2, pointRadius: 2, tension: 0.3 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "bottom" } },
        scales: {
          x: { grid: { display: false }, ticks: { font: { size: 10 } } },
          y: { beginAtZero: true, ticks: { precision: 0, font: { size: 10 } }, grid: { color: "rgba(226,232,240,.65)" } },
        },
      },
    });
  }

  function renderTypeTable(types) {
    const body = document.getElementById("typeTable");
    if (!types.length) {
      body.innerHTML = FS.emptyRow(4, "No transactions yet.");
      return;
    }
    body.innerHTML = types.map((item) => (
      '<tr><td><span class="type-badge ' + FS.escapeHtml(item.type) + '">' + FS.escapeHtml(item.type) + "</span></td>" +
      "<td>" + FS.number(item.total) + "</td>" +
      '<td class="' + (item.fraud ? "text-danger fw-700" : "") + '">' + FS.number(item.fraud) + "</td>" +
      "<td>" + item.fraud_rate.toFixed(2) + "%</td></tr>"
    )).join("");
  }

  async function load() {
    try {
      const payload = await FS.api("/api/analytics?days=" + days);
      const data = payload.data;
      const summary = data.summary;
      document.getElementById("anTotal").textContent = FS.number(summary.total_transactions);
      document.getElementById("anAmount").textContent = FS.money(summary.total_amount, true);
      document.getElementById("anFraud").textContent = FS.number(summary.fraud_transactions);
      document.getElementById("anRate").textContent = summary.fraud_rate.toFixed(2) + "%";
      document.getElementById("anFraudAmount").textContent = FS.money(summary.fraud_amount, true);
      document.getElementById("anConfirmed").textContent = FS.number(summary.confirmed_frauds);
      document.getElementById("anPending").textContent = FS.number(summary.pending_review);
      document.getElementById("analyticsUpdated").textContent = "Updated " + FS.timeAgo(data.generated_at);
      renderVolume(data.daily);
      renderAmounts(data.daily);
      renderTypes(data.types);
      renderRisk(data.risk);
      renderMonthly(data.monthly);
      renderTypeTable(data.types);
    } catch (error) {
      FS.toast(error.message, "error");
    }
  }

  document.querySelectorAll("#periodTabs button").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelectorAll("#periodTabs button").forEach((item) => item.classList.remove("active"));
      button.classList.add("active");
      days = Number(button.dataset.days);
      load();
    });
  });
  document.getElementById("refreshAnalytics").addEventListener("click", load);
  document.addEventListener("DOMContentLoaded", load);
})();
