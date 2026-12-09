const normalize = (value) => String(value ?? "").normalize("NFKC").trim().toLowerCase();
const keywords = (value) => normalize(value).match(/[\p{L}\p{N}]+/gu) || [];
const normalizeCompact = (value) => normalize(value).replace(/[\s\p{P}_]+/gu, "");
const compact = normalizeCompact;
const fields = ["category", "summary", "description", "posterSteps", "pitfalls"];
const imageUrl = /^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/]+=*$/;
const ALL_CATEGORIES = "全部";

function readable(value) {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(readable);
  return value ? [value.title, value.detail].filter(Boolean) : [];
}

function sourceLinkUrl(value) {
  if (!value) return "";
  try {
    const url = new URL(value);
    const domains = [
      "planet.hoyoverse.com", "github.com", "petitplanet.life", "game8.co",
      "petitplanet101.com", "miyoushe.com", "www.taptap.cn", "biligame.com",
    ];
    return url.protocol === "https:" && !url.username && !url.password
      && domains.some((domain) => url.hostname === domain || url.hostname.endsWith(`.${domain}`))
      ? url.href
      : "";
  } catch {
    return "";
  }
}

export function filterGuides(rows, input) {
  const words = keywords(input);
  const query = words.join("");
  if (!query) return normalize(input) ? [] : rows;
  const ranked = [[], [], []];
  for (const row of rows) {
    const names = [row.name, ...(row.aliases || [])];
    const keys = names.map(compact);
    if (names.some((name) => normalize(name) === normalize(input))) {
      ranked[0].push(row);
    } else if (keys.some((key) => key.includes(query))) {
      ranked[1].push(row);
    } else {
      const values = keys.concat(fields.flatMap((field) => readable(row[field]).map(compact)));
      if (values.some((value) => value.includes(query))
        || words.every((word) => values.some((value) => value.includes(word)))) ranked[2].push(row);
    }
  }
  return ranked.flat();
}

const element = (tag, text) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  return node;
};

export function guideLibrary(bridge, codex) {
  const root = document.getElementById("guide-results");
  const search = document.getElementById("guide-search");
  const status = document.getElementById("guide-status");
  const count = document.getElementById("guide-count");
  const empty = document.getElementById("guide-empty");
  const categories = document.getElementById("guide-categories");
  const clear = document.getElementById("guide-clear");
  const brand = document.getElementById("brand");
  const heroArt = document.getElementById("hero-art");
  let decoration;
  const mediaCache = new Map();
  const notesButton = document.getElementById("library-notes");
  const sourcesButton = document.getElementById("library-sources");
  const codexButton = document.getElementById("library-codex");
  const guideContent = document.getElementById("guide-content");
  const codexSection = document.getElementById("codex-section");
  const views = {notes: notesButton, codex: codexButton, sources: sourcesButton};
  const libraryNote = document.getElementById("library-note");
  let notes = [];
  let sources = [];
  let rows = [];
  let view = "notes";
  let loaded = false;
  let activeCategory = ALL_CATEGORIES;

  const media = async (key) => {
    if (!/^[a-z0-9-]{1,48}$/.test(key)) throw Error("图片编号无效");
    if (!mediaCache.has(key)) {
      mediaCache.set(key, bridge.apiGet(`guide-media/${key}`).then((data) => {
        if (typeof data.image_url !== "string" || !imageUrl.test(data.image_url)) throw Error("图片格式无效");
        return data.image_url;
      }).catch((error) => {
        mediaCache.delete(key);
        throw error;
      }));
    }
    return mediaCache.get(key);
  };

  const filtered = () => filterGuides(rows, search.value)
    .filter((row) => activeCategory === ALL_CATEGORIES || row.category === activeCategory);

  function renderCategories() {
    const values = [ALL_CATEGORIES, ...new Set(rows.map((row) => row.category).filter(Boolean))];
    if (!values.includes(activeCategory)) activeCategory = ALL_CATEGORIES;
    categories.replaceChildren(...values.map((category) => {
      const button = element("button", category);
      button.type = "button";
      button.className = "category-chip";
      button.setAttribute("aria-pressed", String(activeCategory === category));
      button.addEventListener("click", () => {
        if (activeCategory === category) return;
        activeCategory = category;
        for (const chip of categories.children) chip.setAttribute("aria-pressed", String(chip.textContent === category));
        render();
      });
      return button;
    }));
  }

  function card(row) {
    const article = element("article");
    article.className = "guide-card";
    article.dataset.kind = row.entryType || (row.official ? "official" : "guide");
    const category = element("span", row.category);
    category.className = "tag";
    const badge = element("span", row.entryType === "note" ? "社区摘记" : row.entryType === "portrait" ? "友邻参考帖" : row.entryType === "link" ? "仅来源入口" : row.entryType === "wiki" ? "社区 Wiki" : row.official ? "官网资料" : "攻略");
    badge.className = "tag source-tag";
    const labels = element("div");
    labels.className = "card-labels";
    labels.append(category, badge);
    const detail = element("details");
    const list = element("ol");
    for (const step of row.posterSteps || []) {
      list.append(element("li", readable(step).join("：")));
    }
    if ((row.posterSteps || []).length) detail.append(element("summary", "查看步骤和资料来源"), list);
    else detail.append(element("summary", "查看资料来源"));
    if (row.description && row.description !== row.summary) detail.append(element("p", row.description));
    if (row.source?.site) {
      const source = element("p", "来源：");
      const url = sourceLinkUrl(row.source.url);
      if (url) {
        const link = element("a", row.source.site);
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        source.append(link);
      } else {
        source.append(row.source.site);
      }
      detail.append(source);
    }
    if (row.source?.scope) detail.append(element("p", row.source.scope));
    if (row.publishedOn) detail.append(element("p", `原帖发布：${row.publishedOn}`));

    article.append(labels, element("h3", row.name), element("p", row.summary), detail);
    if (row.card) {
      const actions = element("div");
      actions.className = "guide-actions";
      const preview = element("div");
      actions.append(preview);
      void media(row.card).then((url) => {
        const img = element("img");
        img.alt = `${row.name}配图`;
        img.loading = "lazy";
        img.src = url;
        const download = element("a", "下载配图（PNG）");
        download.href = url;
        download.download = `${row.name}.png`;
        preview.replaceChildren(img, download);
      }).catch(() => {
        // Missing optional artwork never blocks the entry.
        actions.hidden = true;
      });
      article.append(actions);
    }
    return article;
  }

  function render() {
    if (!loaded || view === "codex") return;
    const matches = filtered();
    root.replaceChildren(...matches.map(card));
    const hasQuery = Boolean(search.value.trim());
    const unit = view === "sources" ? "条来源" : "篇小抄";
    const label = activeCategory === ALL_CATEGORIES ? unit : `${unit} · ${activeCategory}`;
    status.textContent = matches.length
      ? `${hasQuery ? "找到" : "共"} ${matches.length} ${label}`
      : "没有找到相近的条目";
    count.textContent = `${matches.length} ${unit}`;
    empty.hidden = matches.length !== 0;
    root.hidden = matches.length === 0;
    clear.hidden = !search.value;
  }

  function showLibrary(nextView, reset = true) {
    view = nextView;
    const showingCodex = view === "codex";
    for (const [name, button] of Object.entries(views)) {
      button.setAttribute("aria-pressed", String(view === name));
    }
    codexSection.hidden = !showingCodex;
    guideContent.hidden = showingCodex;
    if (reset) codex.toggle(showingCodex);
    if (showingCodex) return;
    const sourcesOnly = view === "sources";
    rows = sourcesOnly ? sources : notes;
    if (reset) {
      activeCategory = ALL_CATEGORIES;
      search.value = "";
    }
    libraryNote.textContent = sourcesOnly
      ? "TapTap 与星布谷地 BWIKI 社区来源。测试期资料和未核实内容均以游戏内当前版本为准。"
      : "按主题找玩法、开荒手记和限时公告。";
    search.placeholder = sourcesOnly ? "搜索每日必做、云果、玉米、钓鱼…" : "搜索鱼线变红、莫白、星锚…";
    renderCategories();
    render();
  }
  for (const [name, button] of Object.entries(views)) {
    button.addEventListener("click", () => { if (view !== name) showLibrary(name); });
  }
  search.addEventListener("input", render);
  clear.addEventListener("click", () => {
    search.value = "";
    activeCategory = ALL_CATEGORIES;
    renderCategories();
    render();
    search.focus();
  });

  return {
    load(items, entries) {
      notes = Array.isArray(items) ? items : [];
      sources = Array.isArray(entries) ? entries : [];
      loaded = true;
      showLibrary(view, false);
      codex.loaded();
    },
    failed() {
      if (!loaded) status.textContent = "暂时无法读取攻略，请重新读取。";
      codex.failed();
    },
    decorate() {
      return decoration ??= Promise.allSettled([
        media("brand").then((url) => {
          brand.src = url;
          brand.hidden = false;
        }),
        media("cover").then((url) => {
          heroArt.src = url;
          heroArt.hidden = false;
        }),
      ]);
    },
  };
}
