(function () {
  "use strict";

  const form = document.getElementById("detectForm");
  const resultEmpty = document.getElementById("resultEmpty");
  const resultBody = document.getElementById("resultBody");

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function toLocalInput(date) {
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) +
      "T" + pad(date.getHours()) + ":" + pad(date.getMinutes());
  }

  function setDefaultTime() {
    document.getElementById("occurred_at").value = toLocalInput(new Date());
  }

  function setValues(values) {
    Object.entries(values).forEach(([key, value]) => {
      const field = form.elements[key];
      if (!field) return;
      if (field.type === "checkbox") field.checked = Boolean(value);
      else field.value = value;
    });
  }

  const examples = {
    genuine: {
      txn_ref: "DEMO-" + Date.now().toString().slice(-6),
      type: "PAYMENT",
      amount: "125.40",
      sender_name: "Jordan Ellis",
      sender_account: "ACC-1001",
      sender_balance_before: "5420.00",
      sender_balance_after: "5294.60",
      receiver_name: "Bluebird Market",
      receiver_account: "ACC-9001",
      receiver_balance_before: "1200.00",
      receiver_balance_after: "1325.40",
      receiver_is_merchant: true,
      device: "iPhone 15 · Safari",
      location: "Austin, US",
    },
    mismatch: {
      txn_ref: "DEMO-" + Date.now().toString().slice(-6),
      type: "TRANSFER",
      amount: "85000.00",
      sender_name: "Nadia Rahman",
      sender_account: "ACC-4417",
      sender_balance_before: "85000.00",
      sender_balance_after: "0.00",
      receiver_name: "Orion Holdings",
      receiver_account: "ACC-7781",
      receiver_balance_before: "0.00",
      receiver_balance_after: "12000.00",
      receiver_is_merchant: false,
      device: "Unknown Android device",
      location: "Lagos, NG",
    },
    drained: {
      txn_ref: "DEMO-" + Date.now().toString().slice(-6),
      type: "CASH_OUT",
      amount: "49500.00",
      sender_name: "Marcus Chen",
      sender_account: "ACC-3320",
      sender_balance_before: "49500.00",
      sender_balance_after: "0.00",
      receiver_name: "Rapid Payout Agent",
      receiver_account: "ACC-6650",
      receiver_balance_before: "0.00",
      receiver_balance_after: "49500.00",
      receiver_is_merchant: false,
      device: "Chrome · Windows",
      location: "Manila, PH",
    },
    highvalue: {
      txn_ref: "DEMO-" + Date.now().toString().slice(-6),
      type: "TRANSFER",
      amount: "250000.00",
      sender_name: "Harbor Logistics LLC",
      sender_account: "ACC-8802",
      sender_balance_before: "310000.00",
      sender_balance_after: "60000.00",
      receiver_name: "Nova Trade Ltd",
      receiver_account: "ACC-1290",
      receiver_balance_before: "5000.00",
      receiver_balance_after: "255000.00",
      receiver_is_merchant: false,
      device: "Corporate portal",
      location: "Singapore, SG",
    },
  };

  document.querySelectorAll("[data-example]").forEach((button) => {
    button.addEventListener("click", () => {
      const name = button.dataset.example;
      const values = Object.assign({}, examples[name]);
      if (name === "mismatch" || name === "drained") {
        const date = new Date();
        date.setHours(2, 15, 0, 0);
        values.occurred_at = toLocalInput(date);
      } else {
        values.occurred_at = toLocalInput(new Date());
      }
      setValues(values);
      FS.clearFieldErrors(form);
      FS.toast("Example loaded. Submit to score it with the live model.", "info");
      resultBody.classList.add("hidden");
      resultEmpty.classList.remove("hidden");
    });
  });

  document.getElementById("resetForm").addEventListener("click", () => {
    form.reset();
    FS.clearFieldErrors(form);
    setDefaultTime();
    resultBody.classList.add("hidden");
    resultEmpty.classList.remove("hidden");
    document.getElementById("txn_ref").value = "";
  });

  function renderResult(payload) {
    const tx = payload.transaction;
    const prediction = tx.prediction;
    const probability = Number(prediction.fraud_probability);
    const risk = Number(prediction.risk_score);
    const isFraud = prediction.label === "fraud";
    const ringColor = isFraud ? "#f43f5e" : "#10b981";
    const reasons = prediction.reasons || [];
    const rules = prediction.rule_flags || [];
    const verdictTitle = isFraud ? "Suspicious — possible fraud" : "Genuine — low risk";
    const verdictSub = isFraud
      ? "Probability is above the " + (prediction.threshold * 100).toFixed(1) + "% decision threshold."
      : "Probability is below the " + (prediction.threshold * 100).toFixed(1) + "% decision threshold.";
    const reasonsHtml = reasons.length
      ? reasons.map((reason) => {
          const protective = reason.direction === "reduces_risk";
          const width = Math.min(100, Math.abs(Number(reason.impact || 0)) * 180);
          return (
            '<div class="reason-item ' + (protective ? "protective" : "") + '">' +
              '<div class="reason-top"><span class="reason-name">' + FS.escapeHtml(reason.label) + "</span>" +
                '<span class="reason-impact ' + (protective ? "protective" : "") + '">' +
                  (protective ? "−" : "+") + (Math.abs(Number(reason.impact || 0)) * 100).toFixed(1) + " pts</span></div>" +
              '<div class="reason-text">' + FS.escapeHtml(reason.explanation) + "</div>" +
              '<div class="reason-bar"><span style="width:' + width + '%"></span></div>' +
            "</div>"
          );
        }).join("")
      : '<div class="text-muted small">No material feature contributions were recorded.</div>';
    const rulesHtml = rules.length
      ? rules.map((rule) => '<span class="rule-chip"><i class="bi bi-flag"></i> ' + FS.escapeHtml(rule.label) + "</span>").join("")
      : '<span class="tiny text-muted">No business rules triggered.</span>';

    resultEmpty.classList.add("hidden");
    resultBody.classList.remove("hidden");
    resultBody.innerHTML =
      '<div class="result-body">' +
        '<div class="result-head"><span class="badge badge-review"><i class="bi bi-cpu"></i> Model output</span>' +
          '<span class="tiny text-muted">' + Number(prediction.latency_ms || 0).toFixed(1) + " ms inference</span></div>" +
        '<div class="result-verdict ' + (isFraud ? "fraud" : "genuine") + '">' +
          '<div class="verdict-icon"><i class="bi ' + (isFraud ? "bi-shield-exclamation" : "bi-shield-check") + '"></i></div>' +
          '<div><div class="verdict-title">' + verdictTitle + "</div><div class=\"verdict-sub\">" + verdictSub + "</div></div>" +
        "</div>" +
        '<div class="prob-ring" style="--p:' + (probability * 100).toFixed(1) + ";--ring-color:" + ringColor + '">' +
          '<div class="prob-ring-inner"><div class="prob-value">' + (probability * 100).toFixed(1) + "%</div><div class=\"prob-label\">fraud probability</div></div>" +
        "</div>" +
        '<div class="result-meta">' +
          '<div class="meta-box"><div class="meta-label">Risk score</div><div class="meta-value">' + (risk * 100).toFixed(1) + "%</div></div>" +
          '<div class="meta-box"><div class="meta-label">Decision</div><div class="meta-value">' + (isFraud ? "Suspicious" : "Genuine") + "</div></div>" +
          '<div class="meta-box"><div class="meta-label">Threshold</div><div class="meta-value">' + (prediction.threshold * 100).toFixed(1) + "%</div></div>" +
          '<div class="meta-box"><div class="meta-label">Alert</div><div class="meta-value">' + (tx.alert ? tx.alert.severity : "None") + "</div></div>" +
        "</div>" +
        '<div class="section-head"><h3>Why this score</h3><span class="tiny text-muted">Top contributions</span></div>' +
        '<div class="reason-list">' + reasonsHtml + "</div>" +
        '<div class="section-head mt-3"><h3>Rule signals</h3></div><div class="rule-chips">' + rulesHtml + "</div>" +
        '<div class="disclaimer mt-3"><i class="bi bi-info-circle-fill"></i><div>' + FS.escapeHtml(payload.disclaimer) + "</div></div>" +
        '<div class="d-flex gap-8 mt-3 flex-wrap">' +
          '<button class="btn btn-primary btn-sm" id="viewSavedBtn"><i class="bi bi-receipt"></i> View saved record</button>' +
          '<button class="btn btn-outline btn-sm" id="scoreAnotherBtn"><i class="bi bi-arrow-repeat"></i> Score another</button>' +
        "</div>" +
        '<div class="tiny text-muted mt-2">Transaction ID: <span class="text-mono">' + FS.escapeHtml(tx.txn_ref) + "</span> · " + FS.dateTime(tx.occurred_at) + "</div>" +
      "</div>";

    document.getElementById("viewSavedBtn").addEventListener("click", () => FS.showTransaction(tx.id));
    document.getElementById("scoreAnotherBtn").addEventListener("click", () => {
      resultBody.classList.add("hidden");
      resultEmpty.classList.remove("hidden");
      form.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    resultBody.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    FS.clearFieldErrors(form);
    const button = document.getElementById("scoreBtn");
    const data = new FormData(form);
    const payload = {
      txn_ref: (data.get("txn_ref") || "").trim(),
      type: data.get("type"),
      amount: data.get("amount"),
      sender_name: (data.get("sender_name") || "").trim(),
      sender_account: (data.get("sender_account") || "").trim(),
      sender_balance_before: data.get("sender_balance_before"),
      sender_balance_after: data.get("sender_balance_after"),
      receiver_name: (data.get("receiver_name") || "").trim(),
      receiver_account: (data.get("receiver_account") || "").trim(),
      receiver_balance_before: data.get("receiver_balance_before"),
      receiver_balance_after: data.get("receiver_balance_after"),
      receiver_is_merchant: document.getElementById("receiver_is_merchant").checked,
      device: (data.get("device") || "").trim(),
      location: (data.get("location") || "").trim(),
    };
    const occurred = data.get("occurred_at");
    if (occurred) {
      const parsed = new Date(occurred);
      if (!Number.isNaN(parsed.getTime())) payload.occurred_at = parsed.toISOString();
    }
    if (!payload.txn_ref) delete payload.txn_ref;
    if (!payload.device) delete payload.device;
    if (!payload.location) delete payload.location;

    FS.setBusy(button, true, "Scoring…");
    try {
      const response = await FS.api("/api/transactions", { method: "POST", body: payload });
      renderResult(response.data);
      FS.toast(
        response.data.transaction.prediction.label === "fraud"
          ? "Payment flagged as suspicious and saved."
          : "Payment scored as genuine and saved.",
        response.data.transaction.prediction.label === "fraud" ? "info" : "success"
      );
      FS.refreshAlertBadge();
      document.getElementById("txn_ref").value = "";
    } catch (error) {
      if (error.fields) FS.showFieldErrors(form, error.fields);
      FS.toast(error.message, "error", 6000);
    } finally {
      FS.setBusy(button, false);
    }
  });

  setDefaultTime();
})();
