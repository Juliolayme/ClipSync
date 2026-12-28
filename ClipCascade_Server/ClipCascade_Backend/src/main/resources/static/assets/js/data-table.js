/*
 * A table whose sorting, search and paging are done by the server
 * (see PagingUtility: page is 0-based, size <= 0 means every row).
 */
(function () {
  "use strict";
  const { t, apply } = window.ClipCascadeI18n;
  const { el, icon, showNotice, hideNotice } = window.ClipCascadeUI;

  function formatEpoch(seconds) {
    if (!seconds) return "";
    return new Intl.DateTimeFormat(window.ClipCascadeI18n.locale, { dateStyle: "medium", timeStyle: "short" })
      .format(new Date(seconds * 1000));
  }

  function cellContent(value, column) {
    if (column.type === "date") return formatEpoch(value);
    if (column.type === "yesno" || column.type === "badge") {
      if (value !== true && value !== false) return "";
      const text = t(value ? "users.yes" : "users.no");
      return column.type === "yesno" ? text : el("span", { class: value ? "badge badge-ok" : "badge" }, text);
    }
    return value === null || value === undefined ? "" : String(value);
  }

  /** Lets a wide table's columns be resized by dragging the right edge of the header. */
  function addResizer(th) {
    const handle = el("div", { class: "resizer", "aria-hidden": "true" });
    handle.addEventListener("mousedown", (event) => {
      event.preventDefault();
      const startX = event.clientX;
      const startWidth = th.offsetWidth;
      const move = (e) => { th.style.width = `${Math.max(60, startWidth + e.clientX - startX)}px`; };
      const up = () => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
      };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
    });
    th.append(handle);
  }

  /**
   * mount       element that receives the toolbar, table and pager
   * id          prefix; the page must have a heading with the id `${id}-title`
   * columns     [{ key, label (string key), type, width (px, makes the table wide and resizable) }]
   * load        (params) => Promise<PageResponse>
   * searchKey   string key of the search box's name
   * rowActions  optional (row) => [buttons]
   */
  function createDataTable({ mount, id, columns, load, sort, direction = "asc", searchKey, rowActions, emptyKey = "table.empty" }) {
    const state = { rows: null, total: 0, pages: 1, page: 0, size: 10, sort, direction, search: "" };
    const wide = columns.some((column) => column.width);
    let requestNumber = 0;

    const error = el("div", { class: "notice", role: "alert", hidden: true });
    const search = el("input", {
      type: "search", id: `${id}-search`, class: "input", autocapitalize: "none", autocorrect: "off", spellcheck: "false",
      "data-i18n-attr": `placeholder:common.search;aria-label:${searchKey}`,
    });
    const refresh = el("button", { type: "button", class: "btn", onclick: () => reload() }, icon("refresh"), el("span", { "data-i18n": "common.refresh" }));
    const headerRow = el("tr");
    const body = el("tbody", { id: `${id}-body` });
    const table = el("table", { class: `table ${wide ? "table-fixed" : "table-cards"}`, "aria-labelledby": `${id}-title` },
      el("thead", {}, headerRow), body);
    const empty = el("p", { class: "empty", hidden: true });
    const previous = el("button", { type: "button", class: "btn btn-sm", onclick: () => go(-1) });
    const next = el("button", { type: "button", class: "btn btn-sm", onclick: () => go(1) });
    const pageLabel = el("span");
    const range = el("span", { class: "push" });
    const size = el("select", { class: "input", onchange: () => { state.size = Number(size.value); state.page = 0; reload(); } });
    const pager = el("div", { class: "pager" }, previous, pageLabel, next, size, range);

    for (const column of columns) {
      const button = el("button", { type: "button", class: "sort", onclick: () => sortBy(column.key) },
        el("span", { "data-i18n": column.label }), icon("chevron"));
      const th = el("th", { scope: "col" }, button);
      th.dataset.key = column.key;
      if (wide) {
        th.style.width = `${column.width}px`;
        addResizer(th);
      }
      headerRow.append(th);
    }
    if (rowActions) headerRow.append(el("th", { scope: "col" }, el("span", { "data-i18n": "users.actions" })));
    if (wide) table.style.minWidth = `${columns.reduce((sum, column) => sum + column.width, 0)}px`;

    const scroll = el("div", { class: wide ? "table-scroll" : "table-frame", tabindex: wide ? "0" : null, role: wide ? "region" : null,
      "aria-labelledby": wide ? `${id}-title` : null }, table, empty);
    mount.append(
      el("div", { class: "toolbar" }, el("div", { class: "search" }, icon("search"), search), refresh),
      error, scroll, pager,
    );

    let timer = null;
    search.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => { state.search = search.value; state.page = 0; reload(); }, 250);
    });

    function sortBy(key) {
      state.direction = state.sort === key && state.direction === "asc" ? "desc" : "asc";
      state.sort = key;
      state.page = 0;
      reload();
    }
    function go(step) {
      state.page = Math.min(state.pages - 1, Math.max(0, state.page + step));
      reload();
    }

    async function reload() {
      const number = ++requestNumber;
      try {
        const data = await load({ page: state.page, size: state.size, sort: state.sort, direction: state.direction, search: state.search });
        if (number !== requestNumber) return; // A newer search or page is on its way.
        state.rows = Array.isArray(data.content) ? data.content : [];
        state.total = Number.isFinite(data.totalElements) ? data.totalElements : state.rows.length;
        state.pages = data.totalPages > 0 ? data.totalPages : 1;
        if (Number.isInteger(data.page)) state.page = data.page;
        hideNotice(error);
        render();
      } catch (failure) {
        if (number !== requestNumber) return;
        console.warn(`Could not load ${id}:`, failure);
        showNotice(error, t("table.error"), "danger", reload);
      }
    }

    /** Building the rows again drops the focused button, so note where it was. */
    function focusedRow() {
      const row = body.contains(document.activeElement) ? document.activeElement.closest("tr") : null;
      if (!row) return null;
      return {
        name: row.cells[0].textContent, position: [...body.rows].indexOf(row),
        button: [...row.querySelectorAll("button")].indexOf(document.activeElement),
      };
    }
    /** Back to the same button, or after a deletion to the row that took its place, or to the search box. */
    function focusRow({ name, position, button }) {
      const same = [...body.rows].find((row) => row.cells[0].textContent === name);
      const row = same || body.rows[Math.min(position, body.rows.length - 1)];
      (row?.querySelectorAll("button")[same ? button : 0] || search).focus();
    }

    function render() {
      apply(mount);
      for (const th of headerRow.children) {
        if (th.dataset.key === state.sort) th.setAttribute("aria-sort", state.direction === "asc" ? "ascending" : "descending");
        else th.removeAttribute("aria-sort");
      }
      const focused = focusedRow();
      body.replaceChildren(...(state.rows || []).map((row) => el("tr", {},
        ...columns.map((column, index) => el("td", {},
          index > 0 && !wide ? el("span", { class: "cell-label" }, `${t(column.label)}: `) : null,
          cellContent(row[column.key], column))),
        rowActions ? el("td", {}, el("div", { class: "actions" }, ...rowActions(row))) : null)));
      if (focused) focusRow(focused);
      empty.hidden = state.rows === null || state.rows.length > 0;
      empty.textContent = t(state.search ? "table.empty" : emptyKey);

      previous.textContent = t("table.prev");
      next.textContent = t("table.next");
      previous.disabled = state.size <= 0 || state.page <= 0;
      next.disabled = state.size <= 0 || state.page >= state.pages - 1;
      pageLabel.textContent = t("table.page", { page: state.page + 1, pages: state.pages });
      const from = state.total === 0 ? 0 : state.size <= 0 ? 1 : state.page * state.size + 1;
      const to = state.size <= 0 ? state.total : Math.min((state.page + 1) * state.size, state.total);
      range.textContent = t("table.range", { from, to, total: state.total });
      size.setAttribute("aria-label", t("table.perPage"));
      size.replaceChildren(...[10, 25, 50, 100, -1].map((value) =>
        el("option", { value, selected: value === state.size }, value < 0 ? t("table.all") : String(value))));
      pager.hidden = state.rows === null;
    }

    document.addEventListener("clipcascade:language", render);
    render();
    return { reload };
  }

  window.ClipCascadeTable = { createDataTable, formatEpoch };
})();
