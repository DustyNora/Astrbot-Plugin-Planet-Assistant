import { guideLibrary } from "./planet.js";

const bridge = window.AstrBotPluginView;
const library = guideLibrary(bridge);
const scenes = Object.entries({
  "图鉴与资料": "catalog.jpg",
  "作物与菜市": "market-shop.jpg",
  "星屿与探索": "island.jpg",
  "生物与图鉴": "creatures.jpg",
  "攻略": "guide.jpg",
});
const root = document.getElementById("backgrounds");
const groups = document.getElementById("groups");
const mode = document.getElementById("mode");
const status = document.getElementById("status");
const saveButton = document.getElementById("save");
const reloadButton = document.getElementById("reload");
const solidBackground = "linear-gradient(135deg,#d8c9a7,#829c7a)";
const imageDataUrl = /^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/;
const ready = bridge ? bridge.ready() : Promise.reject(Error("请从插件管理打开此设置页"));

function backgroundField([scene, file], index) {
  const defaultPath = `resources/backgrounds/${file}`;
  const section = document.createElement("section");
  const label = document.createElement("label");
  const select = document.createElement("select");
  select.id = `bg-${index}`;
  label.htmlFor = select.id;
  label.textContent = scene;
  for (const [value, title] of [
    ["default", "推荐背景"], ["solid", "纯色背景"], ["custom", "自定义背景"],
  ]) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = title;
    select.append(option);
  }
  const custom = document.createElement("input");
  custom.placeholder = "填写图片相对路径";
  custom.setAttribute("aria-label", `${scene}：自定义背景路径`);
  custom.maxLength = 240;
  custom.hidden = true;
  const preview = document.createElement("div");
  preview.className = "preview";
  preview.style.backgroundImage = solidBackground;
  const note = document.createElement("p");
  note.className = "muted";
  note.setAttribute("role", "status");

  const getPath = () => select.value === "default" ? defaultPath
    : select.value === "custom" ? custom.value.trim() : "";
  let revision = 0;
  let timer;
  function updatePreview(delay = 0) {
    const current = ++revision;
    clearTimeout(timer);
    custom.hidden = select.value !== "custom";
    const path = getPath();
    preview.style.backgroundImage = solidBackground;
    note.textContent = "";
    if (!path) return;

    const fetchPreview = async () => {
      try {
        await ready;
        if (current !== revision) return;
        // Always preview the selected path, even if it differs from the saved one.
        const { image_url: url } = await bridge.apiGet(`backgrounds/${index}`, { path });
        if (current !== revision) return;
        if (typeof url !== "string" || !imageDataUrl.test(url)) throw Error("图片格式无效");
        preview.style.backgroundImage = `linear-gradient(#0002,#0004),url("${url}")`;
      } catch (error) {
        if (current === revision) note.textContent = `无法预览：${error.message || error}`;
      }
    };
    if (delay) timer = setTimeout(fetchPreview, delay);
    else void fetchPreview();
  }

  select.addEventListener("change", () => updatePreview());
  custom.addEventListener("input", () => updatePreview(250));
  section.append(label, select, custom, preview, note);
  root.append(section);
  return {
    scene,
    getPath,
    setPath(path = defaultPath) {
      select.value = !path ? "solid" : path === defaultPath ? "default" : "custom";
      custom.value = select.value === "custom" ? path : "";
      updatePreview();
    },
  };
}

const fields = scenes.map(backgroundField);

async function load() {
  reloadButton.disabled = true;
  saveButton.disabled = true;
  groups.replaceChildren();
  const note = document.createElement("span");
  note.className = "muted";
  note.textContent = "群号列表见插件配置。正在读取其他设置…";
  groups.append(note);
  status.textContent = "正在读取…";
  try {
    await ready;
    const data = await bridge.apiGet("settings");
    library.load(data.game_reference?.items);
    groups.replaceChildren();
    const groupIds = data.enabled_group_ids || data.group_ids || [];
    if (groupIds.length) {
      for (const groupId of groupIds) {
        const chip = document.createElement("span");
        chip.className = "group-chip";
        chip.textContent = String(groupId);
        groups.append(chip);
      }
    } else {
      groups.textContent = "未设置群号：所有群聊可用";
    }
    mode.value = data.reply_mode || "text";
    for (const field of fields) field.setPath(data.scene_backgrounds?.[field.scene]);
    status.textContent = "设置已读取。";
    saveButton.disabled = false;
  } catch (error) {
    library.failed();
    status.textContent = `读取失败：${error.message || error}`;
  } finally {
    reloadButton.disabled = false;
  }
}

async function save() {
  if (saveButton.disabled) return;
  saveButton.disabled = true;
  reloadButton.disabled = true;
  status.textContent = "正在保存…";
  try {
    const backgrounds = Object.fromEntries(fields.map(field => [field.scene, field.getPath()]));
    await bridge.apiPost("settings", {
      reply_mode: mode.value,
      scene_backgrounds: backgrounds,
    });
    status.textContent = "已保存，设置立即生效。";
  } catch (error) {
    status.textContent = `保存失败：${error.message || error}`;
  } finally {
    saveButton.disabled = false;
    reloadButton.disabled = false;
  }
}

saveButton.addEventListener("click", save);
reloadButton.addEventListener("click", load);
void load();

void ready.then(() => library.decorate()).catch(() => {});
