const byId = (id) => document.getElementById(id);
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
};

function fieldList(fields) {
  const list = element("dl", "", "codex-fields");
  for (const [label, value] of fields) {
    list.append(element("dt", label), element("dd", value));
  }
  return list;
}

function codexCard(row) {
  const article = element("article", "", "guide-card codex-card");
  const labels = element("div", "", "card-labels");
  labels.append(element("span", row.category, "tag"));
  if (row.subtitle && row.subtitle !== row.category) {
    labels.append(element("span", row.subtitle, "tag source-tag"));
  }
  const title = element("div", "", "codex-title");
  if (typeof row.icon === "string" && /^data:image\/webp;base64,[A-Za-z0-9+/]+=*$/.test(row.icon)) {
    const icon = element("img");
    icon.alt = "";
    icon.width = icon.height = 44;
    icon.loading = "lazy";
    icon.src = row.icon;
    title.append(icon);
  }
  title.append(element("h3", row.name));
  article.append(labels, title);
  if (row.quick.length) article.append(fieldList(row.quick));
  if (row.details.length || (row.quick.length && row.summary)) {
    const details = element("details");
    details.append(element("summary", "展开更多资料"));
    if (row.summary) details.append(element("p", row.summary));
    if (row.details.length) details.append(fieldList(row.details));
    article.append(details);
  } else if (row.summary) {
    article.append(element("p", row.summary));
  }
  return article;
}

export function codexView(bridge) {
  const search = byId("codex-search");
  const clear = byId("codex-clear");
  const categories = byId("codex-categories");
  const status = byId("codex-status");
  const count = byId("guide-count");
  const results = byId("codex-results");
  const empty = byId("codex-empty");
  const retry = byId("codex-retry");
  const pages = byId("codex-pages");
  const pageText = byId("codex-page");
  const previous = byId("codex-prev");
  const next = byId("codex-next");
  let active = false;
  let ready = false;
  let category = "all";
  let page = 1;
  let requestId = 0;
  let timer;
  let response;
  const chips = new Map();

  function selectCategories(values) {
    if (!chips.size) {
      for (const {id, name, hint} of values) {
        const button = element("button", "", "codex-category");
        button.type = "button";
        button.append(element("strong", name), element("small", hint));
        button.addEventListener("click", () => {
          if (category !== id) {
            category = id;
            page = 1;
            update();
          }
        });
        chips.set(id, button);
        categories.append(button);
      }
      categories.hidden = !chips.size;
    }
    for (const [id, button] of chips) button.setAttribute("aria-pressed", String(id === category));
  }

  function show(data) {
    response = data;
    page = data.page;
    selectCategories(data.categories);
    results.replaceChildren(...data.items.map(codexCard));
    results.hidden = data.items.length === 0;
    empty.hidden = data.total !== 0;
    status.textContent = data.total ? `${search.value.trim() ? "找到" : "共"} ${data.total} 条词条` : "没有匹配的词条";
    count.textContent = `${data.total} 条词条`;
    pages.hidden = data.pages < 2;
    pageText.textContent = `第 ${page} / ${data.pages} 页`;
    previous.disabled = page <= 1;
    next.disabled = page >= data.pages;
  }

  function update(delay = 0) {
    const id = ++requestId;
    clearTimeout(timer);
    if (!active) return;
    clear.hidden = !search.value;
    response = null;
    results.hidden = empty.hidden = retry.hidden = pages.hidden = true;
    count.textContent = "";
    results.setAttribute("aria-busy", "true");
    status.textContent = "正在读取图鉴…";
    for (const [key, button] of chips) button.setAttribute("aria-pressed", String(key === category));
    if (!ready) return;
    const params = {category, q: search.value.trim(), page: String(page)};
    timer = setTimeout(async () => {
      try {
        const data = await bridge.apiGet("codex", params);
        if (id !== requestId) return;
        if (!Array.isArray(data?.items) || !Array.isArray(data.categories)) throw Error("图鉴数据无效");
        show(data);
      } catch {
        if (id !== requestId) return;
        status.textContent = "暂时无法读取图鉴。";
        retry.hidden = false;
      } finally {
        if (id === requestId) results.setAttribute("aria-busy", "false");
      }
    }, delay);
  }

  const searchChanged = () => { page = 1; update(220); };
  search.addEventListener("input", (event) => { if (!event.isComposing) searchChanged(); });
  search.addEventListener("compositionend", searchChanged);
  clear.addEventListener("click", () => {
    search.value = "";
    page = 1;
    update();
    search.focus();
  });
  retry.addEventListener("click", () => { status.focus(); update(); });
  function go(delta) {
    if (!response || page + delta < 1 || page + delta > response.pages) return;
    page += delta;
    status.focus();
    update();
  }
  previous.addEventListener("click", () => go(-1));
  next.addEventListener("click", () => go(1));

  return {
    toggle(visible) {
      active = visible;
      update();
    },
    loaded() {
      ready = true;
      if (active) update();
    },
    failed() {
      if (active && !ready) {
        results.setAttribute("aria-busy", "false");
        status.textContent = "暂时无法读取图鉴，请使用页面下方的重新读取设置。";
      }
    },
  };
}
