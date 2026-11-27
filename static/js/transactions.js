(function () {
  "use strict";

  const form = document.getElementById("filterForm");
  const body = document.getElementById("txnBody");
  const pageInfo = document.getElementById("pageInfo");
  const pagination = document.getElementById("pagination");
  const summary = document.getElementById("resultSummary");
  let currentPage = 1;
  let currentParams = new URLSearchParams(window.location.search);

  function readForm() {
    const data = new FormData(form);
    const params = new URLSearchParams();
    for (const [key, value] of data.entries()) {
      const text = String(value || "").trim();
      if (text) params.set(key, text);
    }
    return params;
  }

  function applyParamsToForm() {
    for (const [key, value] of currentParams.entries()) {
      const field = form.elements[key];
      if (field) field.value = value;
    }
    currentPage = Number(currentParams.get("page") || 1);
  }

  function renderPagination(meta) {
    const pages = meta.pages || 1;
    const page = meta.page || 1;
    const total = meta.total || 0;
    const start = total ? (page - 1) * meta.per_page + 1 : 0;
    const end = Math.min(page * meta.per_page, total);
    pageInfo.textContent = total ? "Showing " + start + "–" + end + " of " + FS.number(total) + " transactions" : "No transactions match these filters";
    summary.textContent = total ? FS.number(total) + " payments · page " + page + " of " + pages : "No matching transactions";

    const buttons = [];
    buttons.push('<button class="page-btn" data-page="' + (page - 1) + '" ' + (page <= 1 ? "disabled" : "") + ' aria-label="Previous"><i class="bi bi-chevron-left"></i></button>');
    let startPage = Math.max(1, page - 2);
    let endPage = Math.min(pages, startPage + 4);
    startPage = Math.max(1, endPage - 4);
    for (let i = startPage; i <= endPage; i += 1) {
      buttons.push('<button class="page-btn ' + (i === page ? "active" : "") + '" data-page="' + i + '">' + i + "</button>");
    }
    buttons.push('<button class="page-btn" data-page="' + (page + 1) + '" ' + (page >= pages ? "disabled" : "") + ' aria-label="Next"><i class="bi bi-chevron-right"></i></button>');
    pagination.innerHTML = buttons.join("");
    pagination.querySelectorAll("button[data-page]").forEach((button) => {
      button.addEventListener("click", () => {
        const next = Number(button.dataset.page);
        if (next < 1 || next > pages) return;
        currentParams.set("page", String(next));
        load();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });
  }

  async function load() {
    body.innerHTML = '<tr><td colspan="9"><div class="spinner-wrap"><span class="spinner-border spinner-border-sm"></span> Loading transactions…</div></td></tr>';
    const params = new URLSearchParams(currentParams);
    params.set("per_page", "15");
    if (!params.get("page")) params.set("page", "1");
    try {
      const payload = await FS.api("/api/transactions?" + params.toString());
      const rows = payload.data;
      const meta = payload.meta;
      currentPage = meta.page;
      if (!rows.length) {
        body.innerHTML = FS.emptyRow(9, "Try widening the date range or clearing filters.");
      } else {
        body.innerHTML = rows.map((tx) => FS.txnRow(tx)).join("");
        FS.bindTxnRows(body);
      }
      renderPagination(meta);
      const urlParams = new URLSearchParams(currentParams);
      if (currentPage === 1) urlParams.delete("page");
      else urlParams.set("page", String(currentPage));
      const query = urlParams.toString();
      window.history.replaceState({}, "", window.location.pathname + (query ? "?" + query : ""));
    } catch (error) {
      body.innerHTML = '<tr><td colspan="9"><div class="empty-state"><i class="bi bi-exclamation-triangle"></i><h5>Could not load transactions</h5><p>' + FS.escapeHtml(error.message) + "</p></div></td></tr>";
      FS.toast(error.message, "error");
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    currentParams = readForm();
    currentParams.set("page", "1");
    load();
  });

  document.getElementById("resetFilters").addEventListener("click", () => {
    form.reset();
    currentParams = new URLSearchParams();
    load();
  });

  document.getElementById("exportBtn").addEventListener("click", () => {
    const params = readForm();
    window.location.href = "/api/transactions/export?" + params.toString();
    FS.toast("Preparing CSV export (up to 5,000 rows)…", "info");
  });

  document.addEventListener("transaction:reviewed", load);
  document.addEventListener("DOMContentLoaded", () => {
    applyParamsToForm();
    load();
  });
})();
