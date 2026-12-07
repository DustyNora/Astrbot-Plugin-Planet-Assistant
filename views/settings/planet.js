const normalize = (value) => String(value ?? "").normalize("NFKC").trim().toLowerCase();
const keywords = (value) => normalize(value).match(/[\p{L}\p{N}]+/gu) || [];
const normalizeCompact = (value) => normalize(value).replace(/[\s\p{P}_]+/gu, "");
const compact = normalizeCompact;
const fields = ["category", "summary", "description", "posterSteps", "pitfalls"];
const imageUrl = /^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/]+=*$/;

function readable(value) {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(readable);
  return value ? [value.title, value.detail].filter(Boolean) : [];
}

export function filterGuides(rows, input) {
  const words = keywords(input);
  const query = words.join("");
  if (!query) return normalize(input) ? [] : rows;
  const ranked = [[], [], []];
  for (const row of rows) {
    const names = [row.name, ...(row.aliases || [])];
    const keys = names.map(compact);
    if (names.some((name) => normalize(name) === normalize(input))) ranked[0].push(row);
    else if (keys.some((key) => key.includes(query))) ranked[1].push(row);
    else {
      const values = keys.concat(fields.flatMap((field) => readable(row[field]).map(compact)));
      if (values.some((value) => value.includes(query)) || words.every((word) => values.some((value) => value.includes(word)))) ranked[2].push(row);
    }
  }
  return ranked.flat();
}

const element = (tag, text) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  return node;
};

export function guideLibrary(bridge) {
  const root = document.getElementById("guide-results");
  const search = document.getElementById("guide-search");
  const status = document.getElementById("guide-status");
  const cover = document.getElementById("guide-cover");
  const brand = document.getElementById("brand");
  let rows = [];
  let loaded = false;

  const media = async (key) => {
    if (!/^[a-z0-9-]{1,48}$/.test(key)) throw Error("图片编号无效");
    const data = await bridge.apiGet(`guide-media/${key}`);
    if (typeof data.image_url !== "string" || !imageUrl.test(data.image_url)) throw Error("图片格式无效");
    return data.image_url;
  };

  function card(row) {
    const article = element("article");
    article.className = "guide-card";
    const category = element("span", row.category);
    category.className = "tag";
    const detail = element("details");
    const list = element("ol");
    for (const step of row.posterSteps || []) list.append(element("li", readable(step).join("：")));
    detail.append(element("summary", "查看步骤和来源"), list);
    if (row.description && row.description !== row.summary) detail.append(element("p", row.description));
    if (row.source?.site) {
      const source = element("p", "来源：");
      if (/^https:\/\/petitplanet101\.com\//.test(row.source.url || "")) {
        const link = element("a", row.source.site);
        link.href = row.source.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        source.append(link);
      } else source.append(row.source.site);
      detail.append(source);
    }
    if (row.source?.scope) detail.append(element("p", row.source.scope));
    const actions = element("div");
    actions.className = "guide-actions";
    const show = element("button", "查看图文版");
    show.type = "button";
    const preview = element("div");
    preview.hidden = true;
    const note = element("span");
    note.setAttribute("role", "status");
    let savedUrl;
    show.addEventListener("click", async () => {
      if (savedUrl) {
        preview.hidden = !preview.hidden;
        show.textContent = preview.hidden ? "查看图文版" : "收起图文版";
        return;
      }
      show.disabled = true;
      note.textContent = "正在读取图片…";
      try {
        savedUrl = await media(row.card);
        const img = element("img");
        img.alt = `${row.name}图文卡`;
        img.src = savedUrl;
        const download = element("a", "下载 PNG");
        download.href = savedUrl;
        download.download = `${row.name}.png`;
        preview.replaceChildren(img, download);
        preview.hidden = false;
        show.textContent = "收起图文版";
        note.textContent = "";
      } catch (error) {
        note.textContent = ` 无法读取图片：${error.message || error}`;
      } finally {
        show.disabled = false;
      }
    });
    actions.append(show, note, preview);
    article.append(category, element("h3", row.name), element("p", row.summary), detail, actions);
    return article;
  }

  function render() {
    if (!loaded) return;
    const matches = filterGuides(rows, search.value);
    root.replaceChildren(...matches.map(card));
    status.textContent = matches.length ? `共 ${matches.length} 篇` : "没找到相近主题，试试更短的关键词。";
  }
  search.addEventListener("input", render);
  return {
    load(items) {
      rows = Array.isArray(items) ? items : [];
      loaded = true;
      render();
    },
    failed() {
      if (!loaded) status.textContent = "暂时无法读取攻略，请重新读取。";
    },
    async decorate() {
      await Promise.allSettled([
        media("brand").then((url) => { brand.src = url; brand.hidden = false; }),
        media("cover").then((url) => { cover.style.backgroundImage = `linear-gradient(90deg,#172e24b0,#172e2430),url("${url}")`; }),
      ]);
    },
  };
}
