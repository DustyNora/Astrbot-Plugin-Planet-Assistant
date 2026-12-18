const bridge = window.AstrBotPluginView;
const byId = (id) => document.getElementById(id);
const scenes = Object.entries({
  "图鉴与资料": "catalog.webp",
  "作物与菜市": "market-shop.webp",
  "星屿与探索": "island.webp",
  "生物与图鉴": "creatures.webp",
  "攻略": "guide.webp",
});
const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
const modes = Array.from(document.querySelectorAll('input[name="reply-mode"]'));
const sceneSelect = byId("scene-select");
const saveButton = byId("save");
const reloadButton = byId("reload");
const dialog = byId("reload-dialog");
const status = byId("status");
const liveForm = byId("live-form");
const liveModes = Array.from(document.querySelectorAll('input[name="live-mode"]'));
const liveMinutes = byId("live-minutes");
const liveButton = byId("live-refresh");
const liveState = byId("live-state");
const liveSources = byId("live-sources");
let refreshing = false;
let liveRevision = 0;
const imageDataUrl = /^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/;
let baseline = null;
let busy = false;
const replyGroups = byId("reply-groups");
const overrideForm = byId("reply-overrides");
const aiModel = byId("ai-model");
const imageReferenceMode = byId("image-reference-mode");
const aiForm = byId("ai-form");
const formatLabels = {text: "文字", image: "图片", markdown: "Markdown", hybrid: "混合（单条消息）"};
let replyOptions = [];

function selectedDefault() {
  return modes.find((mode) => mode.checked)?.value || "text";
}

function showInheritedModes() {
  for (const section of replyGroups.children) {
    const group = section.querySelector("[data-group]");
    const fallback = selectedDefault();
    group.options[0].textContent = `继承全局（${formatLabels[fallback]}）`;
    for (const command of section.querySelectorAll("[data-command]")) {
      command.options[0].textContent = `继承分类（${formatLabels[group.value || fallback]}）`;
    }
  }
}

function renderReplyGroups(data) {
  replyOptions = data.reply_options || [];
  function modeRow(title, kind, key, saved) {
    const row = document.createElement("label");
    row.className = "override-row";
    const caption = document.createElement("span");
    caption.textContent = title;
    const select = document.createElement("select");
    select.dataset[kind] = key;
    select.add(new Option("继承", ""));
    for (const [value, label] of Object.entries(formatLabels)) select.add(new Option(label, value));
    select.value = Object.hasOwn(formatLabels, saved) ? saved : "";
    select.addEventListener("change", changed);
    row.append(caption, select);
    return row;
  }
  const open = new Set(
    [...replyGroups.querySelectorAll("details[open]")].map((node) => node.dataset.id),
  );
  replyGroups.replaceChildren(...(data.reply_options || []).map(({id, label, commands}) => {
    const section = document.createElement("div");
    section.className = "override-card";
    section.append(modeRow(label, "group", id, data.reply_group_modes?.[id]));
    const details = document.createElement("details");
    details.dataset.id = id;
    details.open = open.has(id);
    const summary = document.createElement("summary");
    summary.textContent = `按指令设置（${commands.length}）`;
    details.append(
      summary,
      ...commands.map((name) =>
        modeRow(`/${name}`, "command", name, data.reply_command_modes?.[name]),
      ),
    );
    section.append(details);
    return section;
  }));
  overrideForm.hidden = !replyGroups.children.length;
  showInheritedModes();
}

function readOverrides(kind) {
  if (!replyOptions.length) return {};
  return Object.fromEntries(
    [...replyGroups.querySelectorAll(`[data-${kind}]`)]
      .filter((select) => select.value)
      .map((select) => [select.dataset[kind], select.value]),
  );
}

function activateTab(tab) {
  for (const entry of tabs) {
    const selected = entry === tab;
    entry.tabIndex = selected ? 0 : -1;
    entry.setAttribute("aria-selected", String(selected));
    byId(entry.getAttribute("aria-controls")).hidden = !selected;
  }
  if (tab.id === "tab-backgrounds" && baseline) showScene();
  window.scrollTo({ top: 0, behavior: "auto" });
}

for (const tab of tabs) {
  tab.addEventListener("click", () => activateTab(tab));
  tab.addEventListener("keydown", (event) => {
    const current = tabs.indexOf(tab);
    const next = {
      ArrowLeft: (current + tabs.length - 1) % tabs.length,
      ArrowRight: (current + 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    tabs[next].focus();
    activateTab(tabs[next]);
  });
}

function backgroundField([scene, file], index) {
  const defaultPath = `resources/backgrounds/${file}`;
  const fieldset = document.createElement("fieldset");
  fieldset.className = "background-card";
  fieldset.hidden = true;
  const legend = document.createElement("legend");
  legend.textContent = scene;
  const choices = document.createElement("div");
  choices.className = "background-options";
  const custom = document.createElement("div");
  custom.className = "custom-path";
  const path = document.createElement("input");
  path.type = "text";
  path.placeholder = "https://example.com/background.jpg";
  path.setAttribute("aria-label", `${scene}的图片网址或相对路径`);
  path.inputMode = "url";
  path.maxLength = 512;
  path.autocomplete = "off";

  const hint = document.createElement("p");
  hint.className = "background-note";
  hint.textContent = "填写 https 图片网址，或插件目录内的图片相对路径（如 resources/backgrounds/my-image.png）。";
  custom.append(path, hint);

  const preview = document.createElement("div");
  preview.className = "preview-wrap";
  const caption = document.createElement("span");
  caption.className = "preview-caption";
  caption.textContent = `背景预览 · ${scene}`;
  preview.append(caption);
  const note = document.createElement("p");
  note.className = "background-note";
  note.setAttribute("role", "status");

  const radios = {};
  for (const [value, text] of [["default", "推荐背景"], ["solid", "深绿纯色"], ["custom", "自定义"]]) {
    const label = document.createElement("label");
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = `background-${index}`;
    radio.value = value;
    label.append(radio, document.createTextNode(text));
    choices.append(label);
    radio.addEventListener("change", () => {
      updatePreview();
      changed();
    });
    radios[value] = radio;
  }

  const mode = () => radios.custom.checked ? "custom" : radios.solid.checked ? "solid" : "default";
  const value = () => mode() === "default" ? defaultPath : path.value.trim();
  const getPath = () => mode() === "solid" ? "" : value();
  const incomplete = () => mode() === "custom" && !value();
  let revision = 0;
  let timer;
  let cached = null;

  function updatePreview(delay = 0) {
    const current = ++revision;
    clearTimeout(timer);
    custom.hidden = mode() !== "custom";
    preview.style.backgroundImage = "";
    note.dataset.error = "false";
    note.textContent = "";
    const imagePath = getPath();
    if (!imagePath) {
      note.textContent = incomplete() ? "请输入图片网址或插件目录内的图片相对路径。" : "不使用背景图片。";
      return;
    }
    if (cached?.path === imagePath) {
      preview.style.backgroundImage = `url("${cached.url}")`;
      return;
    }
    note.textContent = "正在读取背景…";
    timer = setTimeout(async () => {
      try {
        const { image_url: url } = await bridge.apiGet(`backgrounds/${index}`, { path: imagePath });
        if (current !== revision) return;
        if (typeof url !== "string" || !imageDataUrl.test(url)) throw Error("图片格式无效");
        const image = new Image();
        image.src = url;
        await image.decode();
        if (current !== revision) return;
        cached = { path: imagePath, url };
        preview.style.backgroundImage = `url("${url}")`;
        note.textContent = "";
      } catch {
        if (current !== revision) return;
        note.dataset.error = "true";
        note.textContent = "无法预览这张图片，请检查网址、文件路径和格式。";
      }
    }, delay);
  }

  path.addEventListener("input", () => {
    updatePreview(250);
    changed();
  });
  fieldset.append(legend, choices, custom, preview, note);
  byId("backgrounds").append(fieldset);
  sceneSelect.add(new Option(scene, String(index)));
  return {
    scene, fieldset, getPath, incomplete, updatePreview,
    setPath(value = defaultPath) {
      const resolved = value ?? defaultPath;
      const selected = !resolved ? "solid" : resolved === defaultPath ? "default" : "custom";
      radios[selected].checked = true;
      path.value = selected === "custom" ? resolved : "";
      cached = null;
      revision++;
      clearTimeout(timer);
    },
  };
}

const fields = scenes.map(backgroundField);
function showScene() {
  const selected = fields[Number(sceneSelect.value)];
  for (const field of fields) field.fieldset.hidden = field !== selected;
  selected?.updatePreview();
}
sceneSelect.addEventListener("change", showScene);

function liveMode() {
  return liveModes.find((mode) => mode.checked)?.value || "auto";
}

function validMinutes() {
  return /^[0-9]{1,5}$/.test(liveMinutes.value) && Number(liveMinutes.value) >= 1 && Number(liveMinutes.value) <= 10080;
}

function readForm() {
  return {
    reply_mode: selectedDefault(),
    image_reference_mode: byId("image-reference-mode").value || "url",
    ai_provider_id: aiModel.value || "",
    reply_group_modes: readOverrides("group"),
    reply_command_modes: readOverrides("command"),
    live_reference_mode: liveMode(),
    live_reference_refresh_minutes: validMinutes() ? Number(liveMinutes.value) : null,
    scene_backgrounds: Object.fromEntries(fields.map((field) => [field.scene, field.getPath()])),
  };
}

function dirty() {
  if (baseline === null) return false;
  const current = readForm();
  const original = JSON.parse(baseline);
  for (const key of ["reply_group_modes", "reply_command_modes"]) {
    if (!replyOptions.length && !Object.keys(current[key]).length) {
      current[key] = original[key] || {};
    }
  }
  return fields.some((field) => field.incomplete()) || JSON.stringify(current) !== baseline;
}

function syncControls() {
  const locked = busy || baseline === null;
  byId("reply-form").disabled = locked;
  overrideForm.disabled = locked;
  aiForm.disabled = locked;
  byId("image-reference-form").disabled = locked;
  liveForm.disabled = locked;
  liveMinutes.disabled = locked || liveMode() === "manual";
  liveButton.disabled = locked || refreshing;
  sceneSelect.disabled = locked;
  for (const field of fields) field.fieldset.disabled = locked;
  saveButton.disabled = locked || !dirty() || !validMinutes() || fields.some((field) => field.incomplete());
  reloadButton.disabled = busy;
}

function report(message, error = false) {
  status.textContent = message;
  status.dataset.error = String(error);
}

function changed() {
  showInheritedModes();
  syncControls();
  const incomplete = fields.find((field) => field.incomplete());
  if (incomplete) report(`请填写「${incomplete.scene}」的图片路径。`);
  else if (!validMinutes()) report("请输入 1 至 10080 的整数分钟。", true);
  else report(dirty() ? "有尚未保存的更改" : "没有待保存的更改");
}

function displayTime(value) {
  return new Intl.DateTimeFormat("zh-CN", {dateStyle: "short", timeStyle: "short"}).format(new Date(value));
}

function renderLive(data = {}) {
  const sources = data.sources || [];
  const errors = sources.filter((source) => source.error).length;
  liveState.dataset.error = String(!refreshing && !data.refreshing && errors > 0);
  if (refreshing || data.refreshing) liveState.textContent = "正在刷新在线资料…";
  else {
    const last = data.checked_at ? `最近成功：${displayTime(data.checked_at)}` : "尚未成功刷新";
    const outcome = errors === 0 ? "" : errors === sources.length ? " · 刷新失败" : ` · ${errors} 个来源更新失败`;
    liveState.textContent = `${last}${outcome}`;
  }
  liveSources.replaceChildren(...sources.map((source) => {
    const row = document.createElement("li");
    const last = source.checked_at ? displayTime(source.checked_at) : "无成功记录";
    const label = source.official ? "官方来源" : "社区来源";
    row.textContent = `${label} · ${source.name}：${source.error ? `${source.error}（上次成功：${last}）` : last}`;
    return row;
  }));
  byId("live-details").hidden = !sources.length;
}

async function pollLive() {
  if (busy || refreshing || baseline === null || document.hidden || byId("settings").hidden) return;
  const revision = liveRevision;
  try {
    const data = await bridge.apiGet("live-reference");
    if (revision === liveRevision && !busy && !refreshing) renderLive(data);
  } catch {
    // A temporary status read failure should not erase the last displayed result.
  }
}

async function refreshLive() {
  if (liveButton.disabled) return;
  liveRevision++;
  refreshing = true;
  syncControls();
  liveState.dataset.error = "false";
  liveState.textContent = "正在刷新在线资料…";
  try {
    const data = await bridge.apiPost("live-reference/refresh", {});
    if (data?.error) throw Error(data.error);
    refreshing = false;
    renderLive(data);
  } catch (error) {
    liveState.dataset.error = "true";
    liveState.textContent = `无法读取刷新结果：${error.message || error}`;
  } finally {
    refreshing = false;
    syncControls();
  }
}

async function load() {
  const revision = ++liveRevision;
  busy = true;
  syncControls();
  report("正在读取设置…");
  try {
    if (!bridge) throw Error("请从插件管理打开此设置页");
    await bridge.ready();
    const data = await bridge.apiGet("settings");
    const groupIds = data.enabled_group_ids || [];
    byId("groups").textContent = groupIds.length ? `已开放给 ${groupIds.length} 个群聊` : "所有群聊均可使用";
    for (const mode of modes) mode.checked = mode.value === (data.reply_mode || "text");
    imageReferenceMode.value = data.image_reference_mode || "url";
    renderReplyGroups(data);
    aiModel.replaceChildren();
    aiModel.add(new Option("跟随当前会话", ""));
    const models = data.ai_models || {};
    for (const [id, label] of Object.entries(models)) {
      aiModel.add(new Option(id === label ? id : `${label}（${id}）`, id));
    }
    const configuredModel = data.ai_provider_id || "";
    if (configuredModel && !Object.hasOwn(models, configuredModel)) {
      aiModel.add(new Option(`${configuredModel}（已不可用）`, configuredModel));
    }
    aiModel.value = configuredModel;
    for (const mode of liveModes) mode.checked = mode.value === (data.live_reference_mode || "auto");
    liveMinutes.value = data.live_reference_refresh_minutes ?? 60;
    if (revision === liveRevision && !refreshing) renderLive(data.live_reference);
    for (const field of fields) field.setPath(data.scene_backgrounds?.[field.scene]);
    baseline = JSON.stringify(readForm());
    if (!byId("background-section").hidden) showScene();
    report("没有待保存的更改");
  } catch (error) {
    if (baseline === null) byId("groups").textContent = "暂时无法读取群聊范围";
    report(`读取失败：${error.message || error}`, true);
  } finally {
    busy = false;
    syncControls();
  }
}

async function save() {
  if (saveButton.disabled) return;
  const payload = readForm();
  busy = true;
  syncControls();
  report("正在保存…");
  try {
    const result = await bridge.apiPost("settings", payload);
    if (result?.error) throw Error(result.error);
    baseline = JSON.stringify(payload);
    report("设置已保存");
  } catch (error) {
    report(`保存失败：${error.message || error}`, true);
  } finally {
    busy = false;
    syncControls();
  }
}

for (const mode of modes) mode.addEventListener("change", changed);
for (const mode of liveModes) mode.addEventListener("change", () => {
  if (liveMode() === "manual" && !validMinutes()) {
    liveMinutes.value = JSON.parse(baseline).live_reference_refresh_minutes;
  }
  changed();
});
aiModel.addEventListener("change", changed);
imageReferenceMode.addEventListener("change", changed);
liveMinutes.addEventListener("input", changed);
liveButton.addEventListener("click", refreshLive);
byId("tab-settings").addEventListener("click", pollLive);
setInterval(pollLive, 5000);
saveButton.addEventListener("click", save);
reloadButton.addEventListener("click", () => {
  if (!dirty()) void load();
  else {
    dialog.returnValue = "cancel";
    dialog.showModal();
  }
});
dialog.addEventListener("close", () => {
  if (dialog.returnValue === "reload") void load();
});
void load();