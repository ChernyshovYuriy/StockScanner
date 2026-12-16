function makeSortable(table) {
  const tbody = table.querySelector("tbody");
  // Only the LAST <thead> row lines up 1:1 with each body row's <td>s --
  // a table with an extra grouping header row above it (e.g. the Scanner
  // Board's colspan'd "Trend (Ch.22)" / "MACD (Ch.23)" / ... row) would
  // otherwise get folded into this same flat list, shifting every real
  // column's index and pointing the sort at the wrong <td> (or past the
  // end of the row, which silently sorts nothing). For every other table
  // here, thead has exactly one row, so this is unchanged.
  const headerRows = table.querySelectorAll("thead tr");
  const headers = headerRows.length
    ? Array.from(headerRows[headerRows.length - 1].querySelectorAll("th"))
    : [];
  if (!tbody) return;

  // A cell can override what it sorts on via data-sort-value, instead of
  // its own displayed text -- e.g. news_watchlist.html's Inbox "Flagged"
  // column displays a coarse "Xd" (days since flagged, 0 for most
  // same-day items) but sorts on the full created_at timestamp instead,
  // so same-day ties don't collapse into an unordered clump.
  const cellValue = (row, colIndex) => {
    const cell = row.children[colIndex];
    if (!cell) return { text: "", num: NaN, raw: false };
    const sortValue = cell.dataset.sortValue;
    if (sortValue !== undefined) return { text: sortValue, num: NaN, raw: true };
    const text = cell.textContent.trim();
    // An ISO date (2026-12-08, optionally with a time) or an HH:MM time
    // would parseFloat to just its year/hour, tying every row; both sort
    // correctly as text.
    if (/^\d{4}-\d{2}-\d{2}/.test(text) || /^\d{2}:\d{2}/.test(text)) return { text, num: NaN, raw: true };
    const num = parseFloat(text.replace(/[$%,+]/g, ""));
    return { text, num, raw: false };
  };

  // A table with data-sort-key (opt-in, e.g. minervini.html) remembers its
  // last sort in this browser's localStorage under that key and re-applies
  // it on the next load, including after the live section is swapped in.
  const storeKey = table.dataset.sortKey ? `sort:${table.dataset.sortKey}` : null;

  const sortBy = (th, colIndex, ascending) => {
      const rows = Array.from(tbody.querySelectorAll("tr"));

      rows.sort((rowA, rowB) => {
        const a = cellValue(rowA, colIndex);
        const b = cellValue(rowB, colIndex);
        const bothNumeric = !a.raw && !b.raw && a.text !== "—" && b.text !== "—" && !isNaN(a.num) && !isNaN(b.num);
        const cmp = bothNumeric ? a.num - b.num : a.text.localeCompare(b.text);
        return ascending ? cmp : -cmp;
      });

      headers.forEach((h) => { h.dataset.sortDir = ""; h.classList.remove("sort-asc", "sort-desc"); });
      th.dataset.sortDir = ascending ? "asc" : "desc";
      th.classList.add(ascending ? "sort-asc" : "sort-desc");

      rows.forEach((row) => tbody.appendChild(row));
  };

  headers.forEach((th, colIndex) => {
    th.classList.add("sortable-col");
    th.addEventListener("click", () => {
      const ascending = th.dataset.sortDir !== "asc";
      sortBy(th, colIndex, ascending);
      if (storeKey) {
        try { localStorage.setItem(storeKey, JSON.stringify({ col: colIndex, asc: ascending })); } catch (e) { /* storage off: sort still works */ }
      }
    });
  });

  if (storeKey) {
    try {
      const saved = JSON.parse(localStorage.getItem(storeKey) || "null");
      if (saved && headers[saved.col]) sortBy(headers[saved.col], saved.col, !!saved.asc);
    } catch (e) { /* unreadable saved sort: keep the server's order */ }
  }
}

document.querySelectorAll("table.sortable").forEach(makeSortable);

// Instant loading feedback for tab navigation / full-page refreshes (see
// #nav-progress-bar / .active in dashboard.css) -- covers every page via
// base.html, since a plain <a href> or location.reload() otherwise leaves
// the browser showing the OLD page with no visual cue until the next one
// finishes loading.
function showNavProgress() {
  const bar = document.getElementById("nav-progress-bar");
  if (bar) bar.classList.add("active");
}

document.querySelectorAll("nav.topnav a[href]").forEach((link) => {
  link.addEventListener("click", (event) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    showNavProgress();
  });
});

document.querySelectorAll("button.refresh-btn[onclick]").forEach((btn) => {
  btn.addEventListener("click", showNavProgress);
});

// A button's data-sell-url picks the sleeve's sell endpoint (e.g. the
// momentum/kangaroo/macro tabs' /api/<sleeve>/positions/); none means the core sleeve.
function postSell(ticker, price, baseUrl = "/api/positions/") {
  const body = price === undefined ? {} : { price };
  return fetch(`${baseUrl}${encodeURIComponent(ticker)}/sell`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then(async (res) => ({ res, data: await res.json() }));
}

document.addEventListener("click", (event) => {
  const btn = event.target.closest(".sell-btn");
  if (!btn) return;

  const ticker = btn.dataset.ticker;
  if (!confirm(`Sell ${ticker} now at market price?`)) return;

  btn.disabled = true;
  btn.textContent = "Selling…";

  const baseUrl = btn.dataset.sellUrl || "/api/positions/";

  postSell(ticker, undefined, baseUrl)
    .then(({ res, data }) => {
      if (res.ok && data.ok) {
        location.reload();
        return;
      }

      // No live quote for this ticker (e.g. a stale/delisted symbol) —
      // offer a manual price instead of leaving the position stuck.
      if (data.error === "no_price") {
        const manual = prompt(
          `No live price available for ${ticker}. Enter a price to sell at manually, or Cancel:`
        );
        if (manual === null) {
          btn.disabled = false;
          btn.textContent = "Sell";
          return;
        }
        const price = parseFloat(manual);
        if (isNaN(price) || price <= 0) {
          alert("Enter a valid positive number.");
          btn.disabled = false;
          btn.textContent = "Sell";
          return;
        }
        postSell(ticker, price, baseUrl).then(({ res: res2, data: data2 }) => {
          if (res2.ok && data2.ok) {
            location.reload();
            return;
          }
          alert(data2.message || "Sell failed.");
          btn.disabled = false;
          btn.textContent = "Sell";
        });
        return;
      }

      alert(data.message || "Sell failed.");
      btn.disabled = false;
      btn.textContent = "Sell";
    })
    .catch((err) => {
      alert("Request failed: " + err);
      btn.disabled = false;
      btn.textContent = "Sell";
    });
});

// Click a row of a table.selectable to highlight it, click it again to clear
// (same behaviour as the Minervini/Breakouts tabs). Delegated, so it also
// covers the table swapped in with the live prices below.
document.addEventListener("click", (event) => {
  const tr = event.target.closest("table.selectable tbody tr");
  if (!tr || event.target.closest("button")) return; // the Sell button only sells
  const select = event.target.closest("a") || !tr.classList.contains("row-selected"); // the Yahoo link opens its tab and selects the row
  tr.closest("table").querySelectorAll("tr.row-selected").forEach((other) => other.classList.remove("row-selected"));
  if (select) tr.classList.add("row-selected");
});

// Position tabs (Monitor, Momentum, Macro, Kangaroo) render first without
// live prices (#live-section holds a "Loading live prices…" placeholder), so
// the page opens at once instead of waiting on Yahoo. Fetch the full render
// (?partial=1) and swap its #live-section in. The Sell buttons work as-is
// (one delegated click handler above); sortable tables need re-binding.
document.querySelectorAll("[data-live-src]").forEach((section) => {
  showNavProgress();
  const bar = document.getElementById("nav-progress-bar");
  fetch(section.dataset.liveSrc)
    .then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.text();
    })
    .then((html) => {
      const fresh = new DOMParser().parseFromString(html, "text/html").getElementById(section.id);
      if (!fresh) throw new Error("live section missing from response");
      fresh.removeAttribute("data-live-src");
      section.replaceWith(fresh);
      fresh.querySelectorAll("table.sortable").forEach(makeSortable);
    })
    .catch((err) => {
      section.innerHTML = "";
      const p = document.createElement("p");
      p.className = "banner banner-error";
      p.textContent = `Could not load live prices (${err.message}). Press Refresh to retry.`;
      section.appendChild(p);
    })
    .finally(() => { if (bar) bar.classList.remove("active"); });
});
