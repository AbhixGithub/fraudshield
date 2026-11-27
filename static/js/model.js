(function () {
  "use strict";

  const pct = (value, digits = 2) => (value === null || value === undefined ? "—" : (Number(value) * 100).toFixed(digits) + "%");

  function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value === null || value === undefined ? "—" : value;
  }

  function modelLabel(key, name) {
    return name || key;
  }

  function renderHero(info) {
    setText("heroName", info.name || "Model");
    setText("heroSub", "Version " + (info.version || "—") + " · trained " + FS.dateTime(info.trained_at));
    const metrics = info.metrics || {};
    setText("heroRecall", pct(metrics.recall));
    setText("heroPrecision", pct(metrics.precision));
    setText("heroPrauc", pct(metrics.pr_auc));
    setText("thresholdBadge", "Threshold " + pct(info.threshold));

    setText("mAccuracy", pct(metrics.accuracy, 3));
    setText("mPrecision", pct(metrics.precision));
    setText("mRecall", pct(metrics.recall));
    setText("mF1", pct(metrics.f1));
    setText("mF2", pct(metrics.f2));
    setText("mRoc", (metrics.roc_auc !== null && metrics.roc_auc !== undefined ? Number(metrics.roc_auc).toFixed(5) : "—"));
    setText("mPrauc", pct(metrics.pr_auc));
    setText("mBrier", metrics.brier === null || metrics.brier === undefined ? "—" : Number(metrics.brier).toExponential(2));

    const cm = info.confusion_matrix || {};
    setText("cmTn", FS.number(cm.tn));
    setText("cmFp", FS.number(cm.fp));
    setText("cmFn", FS.number(cm.fn));
    setText("cmTp", FS.number(cm.tp));
    setText("cmSupport", FS.number((cm.tn || 0) + (cm.fp || 0) + (cm.fn || 0) + (cm.tp || 0)) + " test payments");

    setText("depVersion", info.version || "—");
    setText("depTrained", FS.dateTime(info.trained_at));
    setText("depThreshold", pct(info.threshold));
    const seconds = Number(info.training_seconds || 0);
    setText("depTime", seconds ? (seconds >= 60 ? (seconds / 60).toFixed(1) + " min" : seconds.toFixed(1) + " s") : "—");
    setText("depFeatures", (info.feature_importance || []).length + " ranked features");
    const split = info.split || {};
    setText("depRows", FS.number(split.test_rows) + " test payments");

    const dataset = info.dataset || {};
    const counts = dataset.split_counts || {};
    const trainCounts = counts.train || {};
    const testCounts = counts.test || {};
    setText("dsRows", FS.number(dataset.source_rows));
    setText("dsFrauds", FS.number(dataset.source_frauds));
    setText("dsRate", dataset.source_fraud_rate !== undefined ? (Number(dataset.source_fraud_rate) * 100).toFixed(3) + "%" : "—");
    setText("dsSample", FS.number(dataset.sample_rows) + " rows");
    setText("dsTrain", FS.number(split.train_rows) + " (" + FS.number(trainCounts.fraud || dataset.train_fraud) + " fraud)");
    setText("dsTest", FS.number(split.test_rows) + " (" + FS.number(testCounts.fraud || dataset.test_fraud) + " fraud)");

    const env = info.environment || {};
    document.getElementById("envInfo").innerHTML = [
      env.python ? "Python " + FS.escapeHtml(env.python) : "",
      env.scikit_learn ? "scikit-learn " + FS.escapeHtml(env.scikit_learn) : "",
      env.xgboost ? "XGBoost " + FS.escapeHtml(env.xgboost) : "",
      env.pandas ? "pandas " + FS.escapeHtml(env.pandas) : "",
    ].filter(Boolean).join(" · ");
  }

  function renderComparison(comparison, bestKey) {
    const body = document.getElementById("comparisonBody");
    if (!comparison || !comparison.length) {
      body.innerHTML = FS.emptyRow(10, "No comparison data found in metadata.");
      return;
    }
    body.innerHTML = comparison.map((item) => {
      const test = item.test || {};
      const cm = test.confusion_matrix || {};
      const isBest = item.key === bestKey;
      return (
        '<tr class="' + (isBest ? "best-row" : "") + '">' +
          "<td><b>" + FS.escapeHtml(item.name) + "</b>" +
            (isBest ? ' <span class="badge badge-review" style="font-size:9px">Deployed</span>' : "") +
            '<div class="cell-sub">' + FS.escapeHtml(item.threshold_strategy || "") + "</div></td>" +
          "<td>" + pct(item.threshold) + "</td>" +
          "<td>" + pct(test.precision) + "</td>" +
          "<td>" + pct(test.recall) + "</td>" +
          "<td>" + pct(test.f1) + "</td>" +
          "<td>" + pct(test.f2) + "</td>" +
          "<td>" + (test.roc_auc !== undefined && test.roc_auc !== null ? Number(test.roc_auc).toFixed(4) : "—") + "</td>" +
          "<td>" + (test.pr_auc !== undefined && test.pr_auc !== null ? Number(test.pr_auc).toFixed(4) : "—") + "</td>" +
          "<td>" + (test.brier !== undefined && test.brier !== null ? Number(test.brier).toExponential(1) : "—") + "</td>" +
          '<td class="text-muted">' + FS.number(cm.fp) + " / " + FS.number(cm.fn) + "</td>" +
        "</tr>"
      );
    }).join("");
  }

  function renderImportance(importance) {
    const holder = document.getElementById("importanceList");
    if (!importance || !importance.length) {
      holder.innerHTML = '<div class="text-muted small">No feature importance was exported.</div>';
      return;
    }
    const max = Math.max(...importance.map((item) => Number(item.importance) || 0)) || 1;
    holder.innerHTML = importance.slice(0, 12).map((item) => {
      const label = item.label || item.feature;
      const width = Math.max(2, (Number(item.importance) / max) * 100);
      return (
        '<div><div class="d-flex justify-content-between align-items-center gap-8">' +
          '<span class="small fw-700">' + FS.escapeHtml(label) + "</span>" +
          '<span class="tiny text-muted">' + (Number(item.importance) * 100).toFixed(1) + "%</span></div>" +
          '<div class="reason-bar" style="height:6px;margin-top:5px"><span style="width:' + width + "%;background:linear-gradient(90deg,#818cf8,#4f46e5)\"></span></div></div>"
      );
    }).join("");
  }

  function renderLimitations(info) {
    const list = document.getElementById("limitationList");
    const limitations = info.limitations || [];
    const extra = [
      "Fraud enrichment in the training sample inflates apparent precision versus real-world prevalence.",
      "Not a substitute for compliance review, chargeback data or customer confirmation.",
    ];
    const all = limitations.concat(extra);
    list.innerHTML = all.map((text) => "<li>" + FS.escapeHtml(text) + "</li>").join("");
  }

  function image(plotId, url) {
    const img = document.getElementById(plotId);
    if (!img) return;
    if (url) {
      img.src = url;
      img.style.display = "";
    } else {
      img.style.display = "none";
      const holder = img.parentElement;
      if (holder) holder.innerHTML = '<div class="empty-state" style="padding:28px"><i class="bi bi-image"></i><p>Plot not available. Re-run training to generate it.</p></div>';
    }
  }

  function renderPlots(plots) {
    image("plotRoc", plots.roc_pr_curves);
    image("plotComparison", plots.model_comparison);
    image("plotConfusion", plots.confusion_matrices);
    image("plotThreshold", plots.threshold_analysis);
    image("plotImportance", plots.feature_importance);
    image("plotCalibration", plots.calibration);
  }

  function renderHistory(history) {
    const body = document.getElementById("historyBody");
    const records = (history && history.evaluations) || [];
    if (!records.length) {
      body.innerHTML = FS.emptyRow(9, "Run `flask seed-demo` to load evaluation records.");
      return;
    }
    body.innerHTML = records.map((record) => {
      const metrics = record.metrics || {};
      return (
        "<tr>" +
          "<td><b>" + FS.escapeHtml(record.model_name) + "</b></td>" +
          '<td class="text-mono">' + FS.escapeHtml(record.version) + "</td>" +
          "<td>" + (record.is_active ? '<span class="badge badge-genuine">Active</span>' : '<span class="badge badge-neutral">Archived</span>') + "</td>" +
          "<td>" + FS.dateTime(record.trained_at) + "</td>" +
          "<td>" + FS.number(record.dataset_rows) + "</td>" +
          "<td>" + FS.number(record.fraud_rows) + "</td>" +
          "<td>" + pct(metrics.pr_auc) + "</td>" +
          "<td>" + pct(metrics.recall) + "</td>" +
          "<td>" + pct(metrics.precision) + "</td>" +
        "</tr>"
      );
    }).join("");
  }

  async function load() {
    try {
      const payload = await FS.api("/api/model/performance");
      const data = payload.data;
      renderHero(data.model);
      renderComparison(data.model.comparison, data.model.model_key);
      renderImportance(data.model.feature_importance);
      renderLimitations(data.model);
      renderPlots(data.plots);
      renderHistory(data.history);
    } catch (error) {
      FS.toast(error.message, "error");
      document.getElementById("comparisonBody").innerHTML =
        '<tr><td colspan="10"><div class="empty-state"><i class="bi bi-exclamation-triangle"></i><h5>Could not load model data</h5><p>' +
        FS.escapeHtml(error.message) + "</p></div></td></tr>";
    }
  }

  document.addEventListener("DOMContentLoaded", load);
})();
