(function () {
  "use strict";

  const feed = document.getElementById("feed");
  let latestId = 0;
  let paused = false;
  let filter = "all";
  let timer = null;
  const known = new Set();

  function feedItem(tx, isNew) {
    const prediction = tx.prediction || {};
    const label = prediction.label || "genuine";
    const risk = Number(prediction.risk_score || 0);
    const level = FS.riskLevel(risk);
    return (
      '<div class="feed-item ' + (isNew ? "new-row" : "") + '" data-id="' + tx.id + '" data-label="' + label + '">' +
        '<div class="feed-icon ' + label + '"><i class="bi ' + (label === "fraud" ? "bi-shield-exclamation" : "bi-check-lg") + '"></i></div>' +
        '<div class="feed-main"><div class="feed-title">' + FS.escapeHtml(tx.type) + " · " + FS.escapeHtml(tx.sender_name) +
          (tx.is_demo ? ' <span class="badge badge-neutral" style="font-size:9px">demo</span>' : "") + "</div>" +
          '<div class="feed-sub">' + FS.escapeHtml(tx.txn_ref) + " → " + FS.escapeHtml(tx.receiver_name) + " · " + FS.escapeHtml(tx.receiver_account) + "</div></div>" +
        '<div><div class="feed-amount">' + FS.money(tx.amount) + "</div>" +
          '<div class="feed-time"><span class="risk-dot ' + level + '"></span> ' + (risk * 100).toFixed(1) + "% · " + FS.timeAgo(tx.occurred_at) + "</div></div>" +
        '<span style="margin-left:6px">' + FS.predictionBadge(label) + "</span>" +
      "</div>"
    );
  }

  function appendTransactions(items) {
    if (!items.length) return;
    const fresh = items.filter((tx) => !known.has(tx.id));
    if (!fresh.length) return;
    fresh.forEach((tx) => known.add(tx.id));
    latestId = Math.max(latestId, ...fresh.map((tx) => tx.id));
    const html = fresh.map((tx) => feedItem(tx, true)).join("");
    const empty = feed.querySelector(".empty-state");
    if (empty) empty.remove();
    feed.insertAdjacentHTML("afterbegin", html);
    while (feed.children.length > 40) feed.lastElementChild.remove();
    applyFilter();
    setTimeout(() => {
      feed.querySelectorAll(".new-row").forEach((el) => el.classList.remove("new-row"));
    }, 1200);
  }

  function applyFilter() {
    feed.querySelectorAll(".feed-item").forEach((item) => {
      item.style.display = filter === "fraud" && item.dataset.label !== "fraud" ? "none" : "";
    });
  }

  async function loadFeed() {
    if (paused) return;
    try {
      const url = latestId ? "/api/monitoring/live?since_id=" + latestId : "/api/monitoring/live";
      const payload = await FS.api(url);
      document.getElementById("lastSync").textContent = FS.timeAgo(payload.meta.server_time);
      if (!latestId) {
        latestId = payload.meta.latest_id || 0;
        if (!payload.data.length) {
          feed.innerHTML = '<div class="empty-state"><i class="bi bi-broadcast"></i><h5>Waiting for payments</h5><p>Score a payment or replay a PaySim row to start the stream.</p></div>';
        } else {
          feed.innerHTML = payload.data.slice().reverse().map((tx) => {
            known.add(tx.id);
            return feedItem(tx, false);
          }).join("");
        }
      } else {
        appendTransactions(payload.data);
      }
      applyFilter();
      feed.querySelectorAll(".feed-item").forEach((item) => {
        item.style.cursor = "pointer";
        if (!item.dataset.bound) {
          item.dataset.bound = "1";
          item.addEventListener("click", () => FS.showTransaction(Number(item.dataset.id)));
        }
      });
    } catch (error) {
      document.getElementById("lastSync").textContent = "sync failed";
    }
  }

  async function loadStats() {
    try {
      const payload = await FS.api("/api/dashboard");
      const summary = payload.data.summary;
      document.getElementById("live24h").textContent = FS.number(summary.last_24h);
      document.getElementById("live24hFraud").textContent = FS.number(summary.last_24h_fraud);
      document.getElementById("liveAlerts").textContent = FS.number(summary.open_alerts);
      document.getElementById("liveCritical").textContent = FS.number(summary.critical_alerts);
      document.getElementById("liveRisk").textContent = summary.avg_risk_score.toFixed(1) + "%";
      const alerts = payload.data.alerts || [];
      const holder = document.getElementById("monitorAlerts");
      if (!alerts.length) {
        holder.innerHTML = '<div class="empty-state" style="padding:28px 18px"><i class="bi bi-shield-check"></i><h5>No open alerts</h5></div>';
      } else {
        holder.innerHTML = alerts.map((alert) => (
          '<a class="alert-item" href="/alerts">' +
            '<span class="alert-sev ' + FS.escapeHtml(alert.severity) + '"></span>' +
            '<div class="alert-main"><div class="alert-title">' + FS.escapeHtml(alert.title) + "</div>" +
              '<div class="alert-sub">' + FS.escapeHtml(alert.txn_ref || "") + " · " + FS.timeAgo(alert.created_at) + "</div></div>" +
            '<div class="alert-amount">' + FS.money(alert.amount) + "</div>" +
          "</a>"
        )).join("");
      }
    } catch (error) {
      // Stats refresh silently.
    }
  }

  document.getElementById("pauseBtn").addEventListener("click", (event) => {
    paused = !paused;
    const button = event.currentTarget;
    button.innerHTML = paused ? '<i class="bi bi-play-fill"></i> Resume' : '<i class="bi bi-pause-fill"></i> Pause';
    document.getElementById("streamStatus").innerHTML = paused
      ? '<span class="live-pill" style="color:#92400e;background:#fffbeb;border-color:#fde68a"><span class="live-dot" style="background:#f59e0b;animation:none"></span> Paused</span>'
      : '<span class="live-pill"><span class="live-dot"></span> Live</span>';
    FS.toast(paused ? "Live stream paused." : "Live stream resumed.", "info");
    if (!paused) loadFeed();
  });

  document.getElementById("replayBtn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    FS.setBusy(button, true, "Replaying…");
    try {
      const payload = await FS.api("/api/demo/replay", { method: "POST", body: { count: 1 } });
      const tx = payload.data[0];
      FS.toast(
        tx.prediction.label === "fraud"
          ? "Replay scored as suspicious — alert created."
          : "Replay scored as genuine.",
        tx.prediction.label === "fraud" ? "info" : "success"
      );
      await loadFeed();
      loadStats();
      FS.refreshAlertBadge();
    } catch (error) {
      FS.toast(error.message, "error");
    } finally {
      FS.setBusy(button, false);
    }
  });

  document.querySelectorAll("#feedFilter button").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelectorAll("#feedFilter button").forEach((item) => item.classList.remove("active"));
      button.classList.add("active");
      filter = button.dataset.filter;
      applyFilter();
    });
  });

  document.addEventListener("transaction:reviewed", () => {
    loadStats();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && !paused) loadFeed();
  });
  document.addEventListener("DOMContentLoaded", () => {
    loadFeed();
    loadStats();
    timer = setInterval(() => {
      if (!document.hidden && !paused) {
        loadFeed();
        loadStats();
      }
    }, 5000);
  });
})();
