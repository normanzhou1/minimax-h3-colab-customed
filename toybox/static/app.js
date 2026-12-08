"use strict";

const $ = (s, el = document) => el.querySelector(s);
const KIND_LABEL = { image: "图片", video: "视频", audio: "音频" };
const KIND_ICON = { image: "🖼", video: "🎬", audio: "🎵" };
const MENTION_RE = /@(圖片|图片|Image|影片|视频|Video|音訊|音频|Audio)\s?(\d+)/gi;
const MENTION_KIND = { "圖片": "image", "图片": "image", image: "image", "影片": "video", "视频": "video", video: "video", "音訊": "audio", "音频": "audio", audio: "audio" };
const PLACEHOLDER = {
  ref: "描述你想要的视频，输入 @ 选择参考素材。\n例：@图片1 的少女在月夜花田举起大镰刀，转身轻声说：「今晚的月色，很适合收割。」\n要接续一支视频：把它加进参考、切成「延伸」，再写接下来发生什么。",
  frames: "描述从首帧走到尾帧之间发生什么（只放一张也可以）。\n例：她放下手上的書，起身走到窗边拉开窗簾，陽光洒进整个房间。",
  text: "用文字描述整支视频：画面、动作、对白、声音。\n例：深夜的便利商店，店員一边打哈欠一边补貨，门鈴突然响起，一只淋湿的橘猫走了进来。",
  agent: "一句话说你想要的短片，参考图会自动分配到每一段。\n例：@图片1 的少女在月下花田遇见一只迷路的小狐狸，最后抱着牠一起回家。\n做好之后，可以在下面用一句话修改（例：第二段改成下雨），只会重做受影响的段落。",
  projects: "写一句想法、贴上一份大纲，按「🎬 开一部新作品」；或点下面的方块继续做已有的作品。\n例：外送员小雨在暴雨夜送餐到顶楼豪宅，开门的是三年前不告而别的前男友阿凯……",
  long: "描述一段 >15 秒的长镜头或完整剧情；支持单镜头自动延伸（含 Anti-Burn 防烧毁）或多短镜头硬切拼接。",
  image: "描述你想要的画面；有参考图就用 @ 标记它们。\n例：@图片1 的女孩穿着 @图片2 的外套，站在雨夜的霓虹街口，回头看镜头。\n画好之后按「🎬 变成视频」，这张图就会直接当首帧动起来。",
};
const TASK_NAME = { Ref2VA: "参考", T2VA: "纯文字", I2VA: "首帧", FL2VA: "首尾帧", L2VA: "尾帧", T2I: "文生图", Edit: "参考生图" };
const REF_HINT = {
  ref: "在素材库按「＋参考」加入，再用 <b>@</b> 标记；视频可以切成「延伸」",
  long: "可加入 Ref2VA 参考图（所有片段共享参考图锁人物与画风）",
  image: "最多 9 张参考图，用 <b>@</b> 标记；不标记就照顺序全部使用",
  agent: "角色、场景的参考图（照顺序叫 图片1、图片2…），规划模型会决定每一段用哪几张",
};
// tray-using modes that only take pictures
const PICTURE_TRAY = new Set(["image", "agent", "long"]);

const UI_PREFS_KEY = "h3toybox_ui_prefs";
function loadUiPrefs() {
  try { return JSON.parse(localStorage.getItem(UI_PREFS_KEY) || "{}"); } catch (e) { return {}; }
}
function saveUiPrefs(patch) {
  const cur = Object.assign(loadUiPrefs(), patch);
  try { localStorage.setItem(UI_PREFS_KEY, JSON.stringify(cur)); } catch (e) {}
}

const state = {
  library: [], folders: [], folder: null, tray: [], libKind: "all", mode: "ref", first: null, last: null,
  aspect: "auto", resolution: "720P", intensity: "off", imageSize: "1.3K", top: "video", videoMode: "ref",
  subTabs: { main: "basic", anima: "basic" }, libCollapsed: false,
  galSelected: new Set(), galCols: 2, activeAnimaBatch: null, agentCustomConfirmed: false,
  rewriteConfirmed: false,
  config: null, rewriteSig: null, busy: false, jobs: [], seenStatus: {}, videoTab: {},
};

// ------------------------------------------------------------ api
async function api(path, body, raw) {
  const opt = body === undefined ? {} : raw ? { method: "POST", body, headers: raw } :
    { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } };
  const r = await fetch(path, opt);
  const data = await r.json();
  if (!r.ok || data.error) throw new Error(data.error || r.statusText);
  return data;
}

function toast(msg, isError) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), isError ? 7000 : 2800);
}

const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const assetById = id => state.library.find(a => a.id === id);
const thumbStyle = a => a.thumb ? `style="background-image:url('library/${a.thumb}')"` : "";

function fmtEta(sec) {
  if (sec == null) return "";
  if (sec < 6) return "快好了！";
  const m = Math.floor(sec / 60), s = Math.round(sec % 60);
  return "还要约 " + (m ? `${m} 分 ` : "") + `${s} 秒`;
}

// ------------------------------------------------------------ library
async function loadLibrary() {
  [state.library, state.folders] = await Promise.all([api("api/library"), api("api/folders")]);
  if (state.folder && !state.folders.some(f => f.id === state.folder)) state.folder = null;
  state.tray = state.tray.filter(t => assetById(t.id));
  if (state.first && !assetById(state.first)) state.first = null;
  if (state.last && !assetById(state.last)) state.last = null;
  renderLibrary();
  renderTray();
  renderSlots();
}

function cardActions(a) {
  const inTray = state.tray.some(t => t.id === a.id);
  const btns = [];
  if (state.mode === "ref" || (PICTURE_TRAY.has(state.mode) && a.kind === "image"))
    btns.push(`<button class="pill small yellow" data-act="add">${inTray ? "已加入 ✓" : "＋参考"}</button>`);
  if (state.mode === "frames" && a.kind === "image") {
    btns.push(`<button class="pill small mint" data-act="first">设为首帧</button>`);
    btns.push(`<button class="pill small mint" data-act="last">设为尾帧</button>`);
  }
  btns.push(`<button class="pill small" data-act="del">删除</button>`);
  return btns.join("");
}

// Folders only exist at the top level. Assets without a folder (or whose folder was deleted) live at the top.
const folderOf = a => (a.folder && state.folders.some(f => f.id === a.folder) ? a.folder : null);

function renderCrumbs() {
  const cur = state.folders.find(f => f.id === state.folder);
  $("#crumbs").innerHTML = `<span class="crumb ${cur ? "" : "cur"}" data-crumb="root" title="把素材拖到这里可以移出文件夹">🧸 全部素材</span>` +
    (cur ? ` › <span class="crumb cur">📁 ${esc(cur.name)}</span>` : "");
}

function renderLibrary() {
  renderCrumbs();
  const items = state.library.filter(a => folderOf(a) === state.folder && (state.libKind === "all" || a.kind === state.libKind));
  const folders = state.folder ? [] : state.folders.map(f => {
    const inside = state.library.filter(a => folderOf(a) === f.id);
    const thumbs = inside.filter(a => a.thumb).slice(0, 4);
    return `<div class="folder" data-folder="${f.id}" title="点开文件夹；把素材拖到这里就会放进去">
      <span class="fcount">${inside.length}</span>
      <div class="ficon ${thumbs.length ? "" : "empty"}">${thumbs.length ? thumbs.map(a => `<i style="background-image:url('library/${a.thumb}')"></i>`).join("") : "📁"}</div>
      <div class="fname">📁 ${esc(f.name)}</div>
      <div class="card-actions"><button class="pill small yellow" data-fact="open">打开</button>
        <button class="pill small" data-fact="rename">改名</button><button class="pill small" data-fact="delete">删除</button></div></div>`;
  });
  const cards = items.map(a => {
    const inTray = (state.mode === "ref" || PICTURE_TRAY.has(state.mode)) && state.tray.some(t => t.id === a.id);
    const slot = state.mode === "frames" ? (a.id === state.first ? "首帧" : a.id === state.last ? "尾帧" : "") : "";
    const extra = a.kind === "video" ? ` · ${a.duration}s${a.has_audio ? " · 有声" : ""}` : "";
    return `<div class="card ${inTray || slot ? "in-tray" : ""}" data-id="${a.id}" draggable="true">
      <span class="kind ${a.kind}">${KIND_LABEL[a.kind]}</span>${slot ? `<span class="badge-on">${slot}</span>` : ""}
      <div class="thumb" ${thumbStyle(a)}>${a.thumb ? "" : KIND_ICON[a.kind]}</div>
      <div class="meta" title="${esc(a.name)}">${esc(a.name)}${extra}</div>
      <div class="card-actions">${cardActions(a)}</div></div>`;
  });
  $("#libGrid").innerHTML = folders.concat(cards).join("") ||
    `<div class="hint">${state.folder ? "文件夹是空的：把素材拖到上面的「🧸 全部素材」以外的文件夹，或在这里直接上传" : "素材库是空的，先上传一些素材吧"}</div>`;
}

async function moveAssets(ids, folder) {
  state.library = await api("api/library/move", { ids, folder });
  renderLibrary();
  const f = state.folders.find(x => x.id === folder);
  toast(f ? `放进「${f.name}」了 📁` : "移到全部素材了");
}

async function folderAction(body) {
  state.folders = await api("api/folders", body);
  if (body.action === "delete") state.library = await api("api/library");
  renderLibrary();
}

async function uploadFiles(files) {
  for (const f of files) {
    try {
      toast(`上传中：${f.name}`);
      const item = await api("api/upload", f, { "X-Filename": encodeURIComponent(f.name), "X-Folder": state.folder || "",
        "Content-Type": "application/octet-stream" });
      state.library.unshift(item);
    } catch (e) { toast(`${f.name} 上传失败：${e.message}`, true); }
  }
  renderLibrary();
  toast("上传完成 ✨");
}

// ------------------------------------------------------------ tray + labels (ref mode)
function trayLabels() {
  const counters = { image: 0, video: 0, audio: 0 };
  return state.tray.map(t => {
    const a = assetById(t.id);
    if (t.extend) return { ...t, asset: a, label: null };
    counters[a.kind] += 1;
    return { ...t, asset: a, label: KIND_LABEL[a.kind] + counters[a.kind] };
  });
}

function renderTray() {
  const items = trayLabels();
  $("#tray").innerHTML = items.length ? items.map((t, i) => {
    const a = t.asset;
    const opts = [];
    if (a.kind === "video") {
      if (!t.extend && a.has_audio) opts.push(`<label><input type="checkbox" data-act="vaudio" ${t.use_audio !== false ? "checked" : ""}>用视频声音</label>`);
      opts.push(`<label><input type="checkbox" data-act="extend" ${t.extend ? "checked" : ""}>🧵 延伸这支视频</label>`);
    }
    return `<div class="chip ${a.kind} ${t.extend ? "extend" : ""}" data-i="${i}">
      <div class="cthumb" ${thumbStyle(a)}>${a.thumb ? "" : KIND_ICON[a.kind]}</div>
      <div><div class="clabel">${t.extend ? "🧵 延伸来源" : "@" + t.label}</div>
        <div class="cname" title="${esc(a.name)}">${esc(a.name)}</div>
        ${opts.length ? `<div class="opts">${opts.join("")}</div>` : ""}</div>
      ${t.extend ? "" : `<button class="x" data-act="insert" title="插入标记">@</button>`}
      <button class="x" data-act="remove" title="移除">✕</button>
    </div>`;
  }).join("") : `<div class="tray-empty">还没有参考素材～从左边的素材库按「＋参考」</div>`;
  $("#extendNote").hidden = !state.tray.some(t => t.extend);
  renderHighlight();
  markStale();
}

function addToTray(id) {
  if (state.tray.some(t => t.id === id)) return;
  const kind = assetById(id).kind;
  if (PICTURE_TRAY.has(state.mode) && kind !== "image") return toast("这里只能用图片当参考", true);
  const limits = { image: 9, video: 3, audio: 3 };
  if (state.tray.filter(t => assetById(t.id).kind === kind && !t.extend).length >= limits[kind])
    return toast(`${KIND_LABEL[kind]}最多 ${limits[kind]} 个`, true);
  state.tray.push({ id, use_audio: true, extend: false });
  renderTray();
  renderLibrary();
}

// Changing which tray items are numbered (remove / mark as extension) renumbers @mentions
// so the remaining references keep pointing at the same assets.
function relabel(mutate, removedName) {
  const before = trayLabels();
  mutate();
  const after = Object.fromEntries(trayLabels().filter(t => t.label).map(t => [t.id, t.label]));
  const map = Object.fromEntries(before.filter(t => t.label).map(t => [t.label, after[t.id] || null]));
  const ta = $("#prompt");
  ta.value = ta.value.replace(MENTION_RE, (m, k, n) => {
    const kind = MENTION_KIND[k.toLowerCase()] || MENTION_KIND[k];
    const key = KIND_LABEL[kind] + n;
    if (!(key in map)) return m;
    return map[key] ? "@" + map[key] : `「${removedName(key)}」`;
  });
  renderTray();
  renderLibrary();
}

function removeFromTray(index) {
  const removed = trayLabels()[index];
  relabel(() => state.tray.splice(index, 1), () => removed.asset.name);
}

function setExtend(index, on) {
  const target = state.tray[index];
  const name = assetById(target.id).name;
  relabel(() => {
    for (const t of state.tray) t.extend = false;
    target.extend = on;
  }, () => name + "（延伸来源）");
}

// ------------------------------------------------------------ frame slots
function renderSlots() {
  for (const slot of ["first", "last"]) {
    const el = $(`.slot[data-slot=${slot}]`);
    const a = state[slot] && assetById(state[slot]);
    el.classList.toggle("filled", !!a);
    $(".slot-body", el).innerHTML = a
      ? `<img src="library/${a.thumb}" alt=""><button class="pill small x" data-clear="${slot}">✕</button>`
      : `在素材库的图片上按「设为${slot === "first" ? "首帧" : "尾帧"}」`;
  }
  renderLibrary();
  markStale();
}

// ------------------------------------------------------------ modes & sub-tabs
function setSubTab(scope, tab) {
  state.subTabs[scope] = tab;
  saveUiPrefs({ subTabs: state.subTabs });
  if (scope === "main") {
    for (const b of $("#mainSubTabs").children) b.classList.toggle("active", b.dataset.sub === tab);
    $("#mainBasicPane").hidden = tab !== "basic";
    $("#mainAdvPane").hidden = tab !== "adv";
  } else if (scope === "anima") {
    for (const b of $("#animaSubTabs").children) b.classList.toggle("active", b.dataset.animaSub === tab);
    $("#animaBasicPane").hidden = tab !== "basic";
    $("#animaAdvPane").hidden = tab !== "adv";
  }
}

function setTop(top) {
  if (state.config?.t4_compat && (top === "video" || top === "agent")) {
    return toast("T4 兼容模式下仅支持 Anima 生图", true);
  }
  state.top = top;
  saveUiPrefs({ top });
  for (const b of $("#topTabs").children) b.classList.toggle("active", b.dataset.top === top);
  setMode(top === "video" ? state.videoMode : top);
  if (top === "agent") loadRuns();
  if (top === "projects") loadProjectGrid();
  if (top === "anima") loadLoras();
  if (top === "settings") openSettings();
}

// ---------------------------------------------------------------- 📁 项目 (CreativeBox: DramaBox lives at ../project/)
const IN_CREATIVEBOX = location.pathname.startsWith("/create/");
const projectUrl = hash => "../project/" + (hash ? "#" + hash : "");

async function loadProjectGrid() {
  let works = [];
  try { works = await (await fetch("../project/api/home")).json(); } catch (e) { return toast("读不到项目列表：" + e.message, true); }
  const R = { script: "剧本", video: "视频剧", radio: "广播剧", avg: "AVG" };
  const media = (id, rel) => `../project/media/${encodeURIComponent(id)}/${rel.split("/").map(encodeURIComponent).join("/")}`;
  $("#projGrid").innerHTML = works.map(w => `<div class="proj-card" data-proj="${esc(w.id)}">
      <div class="pc-cover">${w.cover ? `<img src="${media(w.id, w.cover)}" alt="">` : "🎬"}</div>
      <div class="pc-body"><b>${esc(w.title)}</b><span class="hint">${w.episodes || "?"} 集 · ${new Date(w.updated * 1000).toLocaleDateString()}</span>
        <div class="pc-tags">${w.routes.map(r => `<span>${R[r] || r}</span>`).join("")}</div></div></div>`).join("")
    + `<div class="proj-card new" data-proj-new="1">＋ 开一部新作品</div>`;
}

function newProjectFromIdea() {
  // the idea (and the @ references in the tray) travel to the project home, where the interpretation layer runs
  const idea = $("#prompt").value.trim();
  const ids = state.tray.filter(t => assetById(t.id)?.kind !== undefined).map(t => t.id);
  location.href = projectUrl("new=" + encodeURIComponent(idea) + (ids.length ? "&ids=" + ids.join(",") : ""));
}

function setMode(mode) {
  state.mode = mode;
  const isProjects = mode === "projects";
  const isAnima = mode === "anima";
  const isSettings = mode === "settings";
  if (!isProjects && !isAnima && !isSettings && mode !== "agent") state.videoMode = mode;
  const isImage = mode === "image", isAgent = mode === "agent", isLong = mode === "long";
  const group = isImage ? "image" : isAgent ? "agent" : isLong ? "long" : isProjects ? "projects" : isAnima ? "anima" : isSettings ? "settings" : "video";
  const showMain = group === "video" || group === "image" || group === "agent" || group === "long";
  $("#animaPane").hidden = !isAnima;
  $("#settingsPane").hidden = !isSettings;
  $("#projPane").hidden = !isProjects;
  $("#projRow").hidden = !isProjects;
  $("#mainSubTabs").hidden = !showMain;
  $("#mainBasicPane").hidden = !(showMain || isProjects) || (showMain && state.subTabs.main !== "basic");
  $("#mainAdvPane").hidden = !showMain || state.subTabs.main !== "adv";
  $("#refArea").hidden = !(mode === "ref" || PICTURE_TRAY.has(mode));
  $("#framesArea").hidden = mode !== "frames";
  $(".editor-wrap").hidden = isAnima || isProjects || isSettings;
  $("#basicOpts").hidden = isProjects || isAnima || isSettings;
  for (const b of $("#modeTabs").children) b.classList.toggle("active", b.dataset.mode === mode);
  $("#modeTabs").hidden = !(group === "video" || group === "image" || group === "long");
  for (const el of document.querySelectorAll(".opt[data-only]")) {
    const allowed = el.dataset.only.split(" ");
    el.hidden = !(allowed.includes(group) || (group === "long" && allowed.includes("video") && !el.querySelector("#seconds")));
  }
  $("#refHint").innerHTML = REF_HINT[PICTURE_TRAY.has(mode) ? mode : "ref"];
  $("#rewriteRow").hidden = isAgent || isLong || isProjects || isAnima || isSettings;
  $("#longRow").hidden = !isLong;
  $("#longPanel").hidden = !isLong;
  $("#agentRow").hidden = !isAgent;
  $("#agentPanel").hidden = !isAgent;
  $("#rewriteBox").hidden = isAgent || isLong || isAnima || isProjects || isSettings || !$("#rewriteText").value;
  if (isLong) loadLongRuns();
  const recBadge = $("#gemma4RecBadge");
  if (recBadge) {
    const g4Ok = !!state.config?.rewriter_status?.gemma4_12b_pe_abliterated?.available;
    recBadge.hidden = !(g4Ok && (mode === "text" || mode === "frames"));
  }
  if (!state.busy) $("#btnGenerate").textContent = isImage ? "🖼 生成图片" : "🎬 生成视频";
  if (state.config && !isAnima && !isSettings) checkRewriter();
  $("#prompt").placeholder = PLACEHOLDER[mode] || "";
  $("#extendNote").hidden = !(mode === "ref" && state.tray.some(t => t.extend));
  renderLibrary();
  renderHighlight();
  markStale();
}

// ------------------------------------------------------------ editor: highlight + @ menu
function renderHighlight() {
  const ta = $("#prompt");
  const valid = new Set(trayLabels().filter(t => t.label).map(t => t.label));
  let html = "";
  let last = 0;
  if (state.mode === "ref" || PICTURE_TRAY.has(state.mode)) {
    for (const m of ta.value.matchAll(MENTION_RE)) {
      const kind = MENTION_KIND[m[1].toLowerCase()] || MENTION_KIND[m[1]];
      const ok = valid.has(KIND_LABEL[kind] + m[2]);
      html += esc(ta.value.slice(last, m.index)) + `<mark class="${ok ? "m-" + kind : "m-bad"}">${esc(m[0])}</mark>`;
      last = m.index + m[0].length;
    }
  }
  $("#editorBackdrop").innerHTML = html + esc(ta.value.slice(last)) + "\n";
  $("#editorBackdrop").scrollTop = ta.scrollTop;
}

function caretCoords(ta) {
  const mirror = document.createElement("div");
  const cs = getComputedStyle(ta);
  for (const p of ["fontFamily", "fontSize", "lineHeight", "padding", "border", "width", "whiteSpace", "wordWrap", "letterSpacing", "boxSizing"])
    mirror.style[p] = cs[p];
  Object.assign(mirror.style, { position: "absolute", visibility: "hidden", top: 0, left: 0 });
  mirror.textContent = ta.value.slice(0, ta.selectionStart);
  const marker = document.createElement("span");
  marker.textContent = "​";
  mirror.appendChild(marker);
  ta.parentElement.appendChild(mirror);
  const pos = { top: marker.offsetTop - ta.scrollTop + parseFloat(cs.lineHeight), left: marker.offsetLeft };
  mirror.remove();
  return pos;
}

const menu = { open: false, items: [], index: 0, start: 0 };

function updateMentionMenu() {
  if (state.mode !== "ref" && !PICTURE_TRAY.has(state.mode)) return closeMenu();
  const ta = $("#prompt");
  const upto = ta.value.slice(0, ta.selectionStart);
  const m = upto.match(/@([^\s@]{0,12})$/);
  if (!m) return closeMenu();
  const q = m[1].toLowerCase();
  menu.items = trayLabels().filter(t => t.label && (!q || t.label.toLowerCase().includes(q) || t.asset.name.toLowerCase().includes(q)));
  menu.start = ta.selectionStart - m[0].length;
  menu.index = Math.min(menu.index, Math.max(0, menu.items.length - 1));
  const el = $("#mentionMenu");
  el.innerHTML = menu.items.length ? menu.items.map((t, i) => `
    <div class="mi ${i === menu.index ? "active" : ""}" data-i="${i}">
      <div class="cthumb" ${thumbStyle(t.asset)}>${t.asset.thumb ? "" : KIND_ICON[t.asset.kind]}</div>
      <div><b>@${t.label}</b><div class="hint">${esc(t.asset.name)}</div></div></div>`).join("")
    : `<div class="empty">${state.tray.length ? "没有符合的素材" : "请先从素材库「＋参考」加入素材"}</div>`;
  const pos = caretCoords(ta);
  Object.assign(el.style, { top: pos.top + "px", left: Math.min(pos.left, ta.clientWidth - 240) + "px" });
  el.hidden = false;
  menu.open = true;
}

function closeMenu() { $("#mentionMenu").hidden = true; menu.open = false; menu.index = 0; }

function insertMention(label, replaceFrom) {
  const ta = $("#prompt");
  const from = replaceFrom ?? ta.selectionStart;
  const text = `@${label} `;
  ta.value = ta.value.slice(0, from) + text + ta.value.slice(ta.selectionStart);
  ta.selectionStart = ta.selectionEnd = from + text.length;
  ta.focus();
  closeMenu();
  renderHighlight();
  markStale();
}

// ------------------------------------------------------------ rewrite + generate
function requestBody() {
  return {
    mode: state.mode, prompt: $("#prompt").value, tray: state.mode === "ref" || state.mode === "image" ? state.tray : [],
    image_size: state.imageSize,
    first_id: state.mode === "frames" ? state.first : null, last_id: state.mode === "frames" ? state.last : null,
    seconds: +$("#seconds").value, aspect: state.aspect, resolution: state.resolution, intensity: state.intensity,
    anime_style: !!$("#animeStyleToggle")?.checked,
    anime_strength: +($("#animeStyleStrength")?.value ?? 1.0),
    rewriter_key: $("#videoRewriterSelect")?.value || "",
    skill: $("#skill").value, seed: $("#seed").value === "" ? null : +$("#seed").value, fast: $("#fastMode").checked,
  };
}
const signature = () => { const b = requestBody(); return JSON.stringify([b.mode, b.prompt, b.tray, b.first_id, b.last_id, b.mode === "image" ? 0 : b.seconds, b.skill]); };

function markStale() {
  if ($("#rewriteBox").hidden) return;
  const same = state.rewriteSig === signature();
  $("#rewriteStale").hidden = same;
  if (!same) state.rewriteConfirmed = false;
}

function setBusy(busy, label) {
  state.busy = busy;
  $("#btnGenerate").disabled = busy;
  $("#btnRewrite").disabled = busy || $("#useRewrite").disabled;
  $("#btnGenerate").textContent = busy ? label : state.mode === "image" ? "🖼 生成图片" : "🎬 生成视频";
}

function validate() {
  const body = requestBody();
  if (!body.prompt.trim()) throw new Error("请先写一段描述哦");
  if (body.mode === "frames" && !body.first_id && !body.last_id) throw new Error("首尾帧模式至少要放一张首帧或尾帧");
  if (body.mode === "ref" || body.mode === "image") {
    const valid = new Set(trayLabels().filter(t => t.label).map(t => t.label));
    for (const m of body.prompt.matchAll(MENTION_RE)) {
      const kind = MENTION_KIND[m[1].toLowerCase()] || MENTION_KIND[m[1]];
      if (!valid.has(KIND_LABEL[kind] + m[2])) throw new Error(`${m[0]} 没有对应的参考素材`);
    }
  }
  return body;
}

function rewriteTimer(on) {
  const box = $("#rewriteProgress");
  clearInterval(rewriteTimer.t);
  if (!on) { box.hidden = true; return; }
  const expect = Math.max(8, state.config?.rewrite_seconds || 25);
  const t0 = Date.now();
  box.hidden = false;
  const tick = () => {
    const el = (Date.now() - t0) / 1000;
    const pct = Math.min(95, 100 * (1 - Math.exp(-el / expect * 1.6)));
    $(".bar i", box).style.width = pct + "%";
    $("span", box).textContent = `✨ 改写中… ${fmtEta(Math.max(0, expect - el))}`;
  };
  tick();
  rewriteTimer.t = setInterval(tick, 500);
}

async function doRewrite() {
  const body = validate();
  const sig = signature();
  setBusy(true, "改写中…");
  $("#btnRewrite").textContent = "改写中…";
  rewriteTimer(true);
  try {
    const r = await api("api/rewrite", body);
    $("#rewriteText").value = r.prompt;
    $("#rewriteMeta").textContent = `· ${TASK_NAME[r.task] || r.task} · ${r.seconds_used} 秒`;
    $("#rewriteBox").hidden = false;
    $("#rewriteBox").open = true;
    state.rewriteSig = sig;
    state.rewriteConfirmed = false;
    if (state.config) state.config.rewrite_seconds = r.seconds_used;
    markStale();
    toast("✨ 改写完成！请检查或编辑下方提示词，确认后点击「✅ 确认改写并开始生成」");
    return r.prompt;
  } finally {
    rewriteTimer(false);
    setBusy(false);
    $("#btnRewrite").textContent = "改写预览";
  }
}

async function doGenerate() {
  try {
    const body = validate();
    if ($("#useRewrite").checked) {
      const hasFresh = state.rewriteSig === signature() && $("#rewriteText").value.trim();
      if (!hasFresh) {
        await doRewrite();
        return;
      }
      if (!state.rewriteConfirmed) {
        $("#rewriteBox").hidden = false;
        $("#rewriteBox").open = true;
        $("#rewriteBox").scrollIntoView({ behavior: "smooth", block: "nearest" });
        toast("请先检查下方改写后的提示词，点击「✅ 确认改写并开始生成」");
        return;
      }
      body.final_prompt = $("#rewriteText").value;
    }
    setBusy(true, "送出中…");
    await api("api/generate", body);
    state.rewriteConfirmed = false;
    toast("丢进玩具箱了！🎁");
    await loadJobs();
  } catch (e) {
    toast(e.message, true);
  } finally {
    setBusy(false);
  }
}

// ------------------------------------------------------------ jobs
const STATUS = { queued: "排队中", running: "生成中", joining: "接回原片", done: "完成", error: "失败", cancelled: "已中断" };
const STAGE = {
  queued: "排队等 ComfyUI 有空…", prepare: "准备素材、加载模型", draw: "一笔一笔画出来", low: "先画出低分辨率的动作与构图",
  high: "长出高分辨率的細节", decode: "解码画面与声音、存档", join: "把新片段接回原片",
};
const INTENSITY = { off: "文戏", low: "动作·低", mid: "动作·中", high: "动作·高" };

function viewUrl(v) { return `api/view?filename=${encodeURIComponent(v.filename)}&subfolder=${encodeURIComponent(v.subfolder || "")}&type=${v.type || "output"}`; }

function downloadUrl(url) { return url ? url + (url.includes("?") ? "&" : "?") + "download=1" : ""; }

function jobDownloadUrl(j) {
  if (j.status !== "done") return "";
  if (j.mock_output) return downloadUrl(`outputs/${j.mock_output}`);
  if (j.mode === "image" && j.image) return downloadUrl(viewUrl(j.image));
  if (j.video || j.full_video) {
    const tabs = [];
    if (j.full_video) tabs.push(["full", `outputs/${j.full_video}`]);
    if (j.video) tabs.push(["part", viewUrl(j.video)]);
    const pick = state.videoTab[j.id] || tabs[0][0];
    const cur = tabs.find(t => t[0] === pick) || tabs[0];
    return downloadUrl(cur[1]);
  }
  return "";
}

function jobMedia(j) {
  if (j.mode === "image" && j.status === "done" && (j.image || j.mock_output)) {
    const src = j.mock_output ? `outputs/${j.mock_output}` : viewUrl(j.image);
    const cheer = state.cheer?.has(j.id) ? `<img class="cheer" src="static/img/cheer.png" alt="">` : "";
    return `<div class="media">${cheer}<a href="${src}" target="_blank"><img class="result" src="${src}" alt=""></a></div>`;
  }
  if (j.status === "done" && (j.video || j.full_video)) {
    const tabs = [];
    if (j.full_video) tabs.push(["full", "完整版", `outputs/${j.full_video}`]);
    if (j.video) tabs.push(["part", j.full_video ? "只看新片段" : "视频", viewUrl(j.video)]);
    const pick = state.videoTab[j.id] || tabs[0][0];
    const cur = tabs.find(t => t[0] === pick) || tabs[0];
    const cheer = state.cheer?.has(j.id) ? `<img class="cheer" src="static/img/cheer.png" alt="">` : "";
    return `<div class="media">${cheer}<video controls preload="metadata" src="${cur[2]}"></video></div>` +
      (tabs.length > 1 ? `<div class="vtabs">${tabs.map(t => `<button data-tab="${t[0]}" class="${t[0] === cur[0] ? "active" : ""}">${t[1]}</button>`).join("")}</div>` : "");
  }
  if (j.status === "error") {
    return `<div class="stage err"><img src="static/img/oops.png" alt=""><div class="slabel">哎呀，这次没做出来</div></div>`;
  }
  if (j.status === "cancelled") {
    return `<div class="stage err"><img src="static/img/oops.png" alt=""><div class="slabel">任务已手动中断</div></div>`;
  }
  const p = j.progress || { stage: "queued", percent: 0 };
  const color = p.stage === "high" ? "blue" : p.stage === "decode" || p.stage === "join" ? "green" : "";
  return `<div class="stage run"><img src="static/img/mascot.png" alt="">
    <div class="slabel">${STAGE[p.stage] || "生成中"}</div>
    <div class="bar ${color}"><i style="width:${p.percent}%"></i></div>
    <div class="eta">${p.percent}% · ${fmtEta(p.eta)}${p.live === false ? "（进度监看未连接，时间是估的）" : ""}</div></div>`;
}

async function loadJobs() {
  let jobs = [];
  try { jobs = await api("api/jobs"); } catch (e) { return schedulePoll(true); }
  state.cheer = state.cheer || new Set();
  for (const j of jobs) {
    const prev = state.seenStatus[j.id];
    if (prev && prev !== "done" && j.status === "done") {
      state.cheer.add(j.id);
      setTimeout(() => { state.cheer.delete(j.id); renderJobs(); }, 4000);
    }
    state.seenStatus[j.id] = j.status;
  }
  state.jobs = jobs;
  if (lastAnimaJob) {
    const cur = jobs.find(j => j.id === lastAnimaJob.id);
    if (cur && cur.status === "done" && (cur.image || cur.mock_output)) {
      const src = cur.mock_output ? `outputs/${cur.mock_output}` : viewUrl(cur.image);
      $("#animaPreviewImg").src = src;
      $("#btnAnimaDownload").href = downloadUrl(src);
      $("#animaResult").hidden = false;
      lastAnimaJob = cur;
      loadVram();
    } else if (cur && cur.status === "error") {
      toast(cur.error || "Anima 生图失败", true);
      lastAnimaJob = null;
      loadVram();
    }
  }
  renderJobs();
  renderAnimaGallery();
  const activeJobs = jobs.filter(j => ["queued", "running", "joining"].includes(j.status));
  const qb = $("#queueBadge");
  if (qb) qb.textContent = `队列 ${activeJobs.length}`;
  const ib = $("#btnInterrupt");
  if (ib) ib.hidden = !(activeJobs.length > 0 || state.activeAnimaBatch?.status === "running");
  schedulePoll(activeJobs.length > 0 || state.activeAnimaBatch?.status === "running");
}

function renderJobs() {
  const list = $("#jobList");
  // keep playing videos untouched: only re-render cards whose content changed
  const html = state.jobs.map(j => {
    const skill = j.skill ? (state.config?.skills.find(s => s.id === j.skill)?.title || j.skill) : "";
    return `<div class="job" data-id="${j.id}">${jobMedia(j)}<div class="jbody">
      <div class="jmeta"><span class="st ${j.status}">${STATUS[j.status]}</span>
        <span class="task">${TASK_NAME[j.task] || "参考"}${j.extend ? "＋延伸" : ""}</span>
        <span>${j.width ? `${j.width}×${j.height}` : `${j.aspect} ${j.resolution}`}</span>
        ${j.mode === "image" ? `<span>${(j.refs || []).length} 张参考</span>` :
          `<span>${j.seconds}s</span><span>${INTENSITY[j.intensity] || j.intensity}</span>${skill ? `<span>${esc(skill)}</span>` : ""}`}
        <span>seed ${j.seed}</span><span>${new Date(j.created * 1000).toLocaleString()}</span></div>
      <div class="jprompt" title="${esc(j.prompt)}">${esc(j.prompt)}</div>
      ${j.error ? `<div class="error">${esc(j.error)}</div>` : ""}${j.join_error ? `<div class="error">${esc(j.join_error)}</div>` : ""}
      <div class="jactions">
        <button class="pill small" data-act="reuse">加载设置</button>
        <button class="pill small" data-act="copy">复制提示词</button>
        ${j.status === "done" && jobDownloadUrl(j) ? `<a class="pill small" href="${jobDownloadUrl(j)}" download>⬇ 下载</a>` : ""}
        ${j.status === "done" && j.mode === "image" && !state.config?.t4_compat ? `<button class="pill small blue" data-act="tovideo" title="把这张图当首帧，直接生成视频">🎬 变成视频</button>` : ""}
        ${j.status === "done" ? `<button class="pill small mint" data-act="tolib">＋加入素材库</button>` : ""}
        ${["queued", "running", "joining"].includes(j.status) ? `<button class="pill small danger" data-act="cancel">⏹ 中断</button>` : ""}
        <button class="pill small" data-act="del">移除</button>
      </div></div></div>`;
  });
  const cards = [...list.children].filter(c => c.classList.contains("job"));
  const same = cards.length === html.length && cards.every((c, i) => c.dataset.id === state.jobs[i].id);
  if (!same) {
    list.innerHTML = html.join("") || `<div class="hint">还没有作品，写一段描述按下「生成视频」吧！</div>`;
    [...list.children].forEach((c, i) => { if (html[i]) c.dataset.html = html[i]; });
    return;
  }
  html.forEach((h, i) => {
    if (cards[i].dataset.html !== h) {
      const tmp = document.createElement("div");
      tmp.innerHTML = h;
      tmp.firstElementChild.dataset.html = h;
      cards[i].replaceWith(tmp.firstElementChild);
    }
  });
}

function schedulePoll(active) {
  clearTimeout(schedulePoll.timer);
  schedulePoll.timer = setTimeout(loadJobs, active ? 2000 : 20000);
}

function reuseJob(job) {
  if (job.mode === "image") { state.imageSize = job.image_size || state.imageSize; state.videoMode = "image"; setTop("video"); }
  else { state.videoMode = job.mode || "ref"; setTop("video"); }
  $("#prompt").value = job.prompt;
  state.tray = (job.tray || []).filter(t => assetById(t.id));
  state.first = job.first_id && assetById(job.first_id) ? job.first_id : null;
  state.last = job.last_id && assetById(job.last_id) ? job.last_id : null;
  state.aspect = job.aspect; state.resolution = job.resolution; state.intensity = job.intensity;
  $("#seconds").value = job.seconds; $("#secondsVal").textContent = job.seconds;
  $("#skill").value = job.skill || "";
  $("#seed").value = job.seed;
  syncSegs();
  renderTray(); renderSlots(); renderLibrary();
  $("#rewriteText").value = job.final_prompt;
  $("#rewriteBox").hidden = false;
  state.rewriteSig = signature();
  markStale();
  toast("已加载这次的设置（含最終提示词）");
}

// 🖼 → 🎬: the picture becomes the first frame of an I2VA clip. The rewriter sees the picture, so the
// picture's own description is enough to start from; the current video settings (seconds, intensity) apply.
async function imageToVideo(job) {
  toast("把这张图放进素材库，当首帧…");
  const item = await api("api/library/from_job", { id: job.id, folder: state.folder });
  if (!assetById(item.id)) state.library.unshift(item);
  state.videoMode = "frames";
  setTop("video");
  state.first = item.id; state.last = null; state.aspect = "auto";
  syncSegs(); renderSlots();
  $("#prompt").value = "让这张图自然地动起来，延续画面里的情境：" + job.prompt.replace(MENTION_RE, "").trim();
  renderHighlight();
  // the rewrite switch is off in the picture tab (local provider); wait until it is restored for video,
  // otherwise this clip goes out with the raw Chinese description and H3 reads it aloud / burns subtitles
  await checkRewriter();
  await doGenerate();
}

async function startLongVideo() {
  const long_mode = $("#longModeSelect").value;
  const tray = state.tray.filter(t => assetById(t.id)?.kind === "image");
  const body = {
    long_mode,
    prompt: $("#prompt").value.trim(),
    total_seconds: +$("#longTotalSec").value || 20,
    step_seconds: +$("#longStepSec").value || 5,
    anti_burn_strength: +($("#antiBurnStrength")?.value ?? 0.5),
    aspect: state.aspect === "auto" ? "16:9" : state.aspect,
    resolution: state.resolution,
    intensity: state.intensity,
    anime_style: !!$("#animeStyleToggle")?.checked,
    anime_strength: +($("#animeStyleStrength")?.value ?? 1.0),
    skill: $("#skill").value,
    fast: $("#fastMode").checked,
    tray,
  };
  if (long_mode === "multi_shot") {
    const lines = ($("#longShotsInput").value || "").split("\n").map(s => s.trim()).filter(Boolean);
    body.shots = lines.map(ln => {
      const m = ln.match(/^(\d+(?:\.\d+)?)\s*[|｜:]\s*(.+)$/);
      return m ? { seconds: +m[1], prompt: m[2].trim() } : { seconds: 5, prompt: ln };
    });
  }
  await api("api/long_video/start", body);
  toast("长视频任务已启动 🎞");
  loadLongRuns();
}

async function loadLongRuns() {
  clearTimeout(loadLongRuns.t);
  if (state.mode !== "long") return;
  let runs = [];
  try { runs = await api("api/long_video/runs"); } catch (e) { return; }
  const panel = $("#longPanel");
  panel.innerHTML = runs.slice(0, 5).map(r => {
    const segLinks = (r.segment_files || []).map((f, i) => `<a class="pill small" href="${downloadUrl("outputs/" + f)}" download>⬇ 片段 ${i + 1}</a>`).join(" ");
    const fin = r.final_video ? `<video controls preload="metadata" src="outputs/${r.final_video}"></video>
      <div class="actions"><a class="pill small blue" href="${downloadUrl("outputs/" + r.final_video)}" download>⬇ 下载拼接成片</a></div>` : "";
    return `<div class="run" data-lv="${r.id}">
      <h3>${r.long_mode === "auto_extend" ? "单镜头自动延伸" : "多短镜头拼接"} · ${r.completed_segments}/${r.total_segments} 段</h3>
      <div class="rmeta"><span>${r.status}</span>${r.current_segment && r.status === "running" ? `<span>正在生成第 ${r.current_segment} / ${r.total_segments} 段</span>` : ""}</div>
      ${r.error ? `<div class="error">${esc(r.error)}</div>` : ""}
      ${fin}
      ${segLinks ? `<div class="actions" style="margin-top:6px">${segLinks}</div>` : ""}
      ${r.status === "running" ? `<div class="actions" style="margin-top:8px"><button type="button" class="pill small danger" data-lvstop="${r.id}">⏹ 取消剩余分段</button></div>` : ""}
    </div>`;
  }).join("") || `<div class="hint">还没有长视频任务。</div>`;
  if (runs.some(r => r.status === "running")) loadLongRuns.t = setTimeout(loadLongRuns, 2000);
}

// ------------------------------------------------------------ 🤖 短片 Agent
const RUN_STATUS = { queued: "排队中", planning: "规划中", awaiting_confirm: "待确认规划", generating: "生成中", done: "完成", error: "失败", cancelled: "已中断" };
const SEG_STATUS = { waiting: "等待", rewriting: "改写提示词", generating: "生成中", done: "完成" };

async function startAgent() {
  const prompt = $("#prompt").value.trim();
  if (!prompt) throw new Error("请写一句你想要的短片");
  const images = state.tray.filter(t => assetById(t.id)?.kind === "image").map(t => t.id);
  // the planner sees 图片1..N in tray order, so "@图片2" in the instruction already means the right picture
  const customOn = !!($("#agentCustomSysToggle")?.checked && state.agentCustomConfirmed);
  await api("api/agent/start", {
    instruction: prompt, images, total: +$("#agentSeconds").value, aspect: state.aspect,
    resolution: state.resolution, intensity: state.intensity,
    planner: $("#agentPlanner").value,
    director_backend: $("#agentPlanner").value,
    segment_rewriter: $("#agentSegRewriter")?.value || "qwen3_5_9b",
    anime_style: !!$("#animeStyleToggle")?.checked,
    anime_strength: +($("#animeStyleStrength")?.value ?? 1.0),
    custom_system_confirmed: customOn,
    custom_system_prompt: customOn ? ($("#agentCustomSysPrompt")?.value || "").slice(0, 2000) : "",
  });
  toast("开始规划短片 🤖");
  loadRuns();
}

function runCard(r) {
  const plan = r.plan || {};
  const meta = r.plan_meta;
  const segs = (plan.segments || []).map((s, i) => {
    const st = (r.segments || [])[i]?.status || "waiting";
    const lines = (s.dialogue || []).filter(d => d.line).map(d => `<div class="line">${esc(d.who)}：「${esc(d.line)}」</div>`).join("");
    return `<div class="aseg"><div><div class="sno">第 ${i + 1} 段</div><div>${s.seconds}s</div><span class="sst ${st}">${SEG_STATUS[st] || st}</span></div>
      <div>${esc(s.action)}${lines}<div class="hint">结尾：${esc(s.end_state)}</div></div></div>`;
  }).join("");
  const fin = r.final?.full_video ? `outputs/${r.final.full_video}` : r.final?.video ? viewUrl(r.final.video) : "";
  return `<div class="run" data-id="${r.id}">
    <h3>${esc(plan.title || r.instruction.slice(0, 30))}</h3>
    ${plan.logline ? `<div class="logline">${esc(plan.logline)}</div>` : ""}
    <div class="rmeta"><span>${RUN_STATUS[r.status] || r.status}</span><span>${r.total} 秒</span><span>${r.aspect} ${r.resolution}</span>
      <span>${r.planner === "gemini" ? "💎 Gemini" : "🧠 本地 MoE"}</span>
      ${meta ? `<span>规划 ${meta.seconds} 秒・${meta.rounds} 輪</span>` : ""}</div>
    ${r.error ? `<div class="error">${esc(r.error)}</div>` : ""}
    ${fin ? `<video controls preload="metadata" src="${fin}"></video><div class="actions" style="margin:6px 0"><a class="pill small" href="${downloadUrl(fin)}" download>⬇ 下载成片</a></div>` : ""}
    ${segs}
    ${r.status === "awaiting_confirm" ? `<div class="actions" style="margin:8px 0">
      <button class="pill blue" data-ract="confirm">✅ 确认规划并开始生成</button>
      <button class="pill small danger" data-ract="stop">⏹ 取消</button>
    </div>` : ""}
    ${r.status === "planning" || r.status === "generating" ? `<div class="revise"><button class="pill small danger" data-ract="stop">⏹ 停止任务</button></div>` :
      r.plan ? `<div class="revise"><input placeholder="想改什么？例：第二段改成下雨，她撑着伞" maxlength="200"><button class="pill small blue" data-ract="revise">✏️ 修改</button></div>` : ""}
    <div class="rlog">${(r.log || []).slice(-4).map(l => esc(l[1])).join("<br>")}</div></div>`;
}

async function loadRuns() {
  clearTimeout(loadRuns.t);
  if (state.top !== "agent") return;
  let runs = [];
  try { runs = await api("api/agent/runs"); } catch (e) { return; }
  const panel = $("#agentPanel");
  const html = runs.slice(0, 5).map(runCard).join("") || `<div class="hint">还没有短片。放几张参考图、写一句话，按「🤖 开始做短片」。</div>`;
  // keep a typed revision and a playing video intact: only redraw when something changed
  const el = document.activeElement;
  const typing = panel.contains(el) && el.tagName === "INPUT" && el.value;
  const playing = [...panel.querySelectorAll("video")].some(v => !v.paused);
  if (panel.dataset.html !== html && !typing && !playing) { panel.innerHTML = html; panel.dataset.html = html; }
  const active = runs.some(r => ["queued", "planning", "generating"].includes(r.status));
  loadRuns.t = setTimeout(loadRuns, active ? 3000 : 15000);
}

// ------------------------------------------------------------ settings
async function loadConfig() {
  state.config = await api("api/config");
  $("#skill").innerHTML = `<option value="">不使用</option>` +
    state.config.skills.map(s => `<option value="${s.id}">${esc(s.title)}</option>`).join("");
  $("#aspectSeg").innerHTML = `<button data-v="auto" title="首尾帧跟着首帧、延伸跟着原片；生图跟着第一张参考图">自动</button>` +
    state.config.aspects.map(a => `<button data-v="${a}">${a}</button>`).join("");
  $("#imgSizeSeg").innerHTML = (state.config.image_sizes || []).map(v => `<button data-v="${v}">${v}</button>`).join("");
  syncSegs();
  populateRewriterSelectors();
  checkRewriter();
  applyT4Compat();
}

function updateAgentDirectorHint() {
  const v = $("#agentPlanner")?.value;
  const hint = $("#agentLocalDirectorHint");
  if (hint) hint.hidden = !(v === "local_qwen3_5_9b" || v === "local_gemma4_12b_pe");
  const sw = $("#agentUseLocalGemma");
  if (sw && !sw.disabled) sw.checked = (v === "local_gemma4_12b_pe");
}

function populateRewriterSelectors() {
  const stMap = state.config?.rewriter_status || {};
  const prefs = loadUiPrefs();
  const vidSel = $("#videoRewriterSelect");
  const defSel = $("#cfgDefaultRewriter");
  const statusCard = $("#rewriterStatusCard");
  const entries = Object.values(stMap);

  if (vidSel && entries.length) {
    const activeDefault = state.config?.config?.rewriters?.active || "qwen3_5_9b";
    vidSel.innerHTML = entries.map(r =>
      `<option value="${esc(r.key)}" ${r.available ? "" : "disabled"}>${esc(r.label)}${r.available ? "" : "（未在启动时下载）"}</option>`
    ).join("");
    const want = prefs.videoRewriter && stMap[prefs.videoRewriter]?.available ? prefs.videoRewriter : activeDefault;
    if (stMap[want]?.available) vidSel.value = want;
  }
  if (defSel && entries.length) {
    const activeDefault = state.config?.config?.rewriters?.active || "qwen3_5_9b";
    defSel.innerHTML = entries.map(r =>
      `<option value="${esc(r.key)}" ${r.available ? "" : "disabled"}>${esc(r.label)}${r.available ? "" : "（未在启动时下载）"}</option>`
    ).join("");
    defSel.value = activeDefault;
  }
  if (statusCard && entries.length) {
    statusCard.innerHTML = entries.map(r =>
      `<div>${r.available ? "✅" : "⚪"} <b>${esc(r.label)}</b> · 精度: <code>${esc(r.precision || "-")}</code>${r.model ? ` · <code>${esc(r.model)}</code>` : ""}</div>`
    ).join("");
  }

  const agPlan = $("#agentPlanner");
  if (agPlan) {
    const qOk = !!stMap.qwen3_5_9b?.available;
    const gOk = !!stMap.gemma4_12b_pe_abliterated?.available;
    for (const opt of agPlan.options) {
      if (opt.value === "local_qwen3_5_9b") opt.disabled = !qOk;
      if (opt.value === "local_gemma4_12b_pe") opt.disabled = !gOk;
    }
    if (prefs.agentPlanner && !agPlan.querySelector(`option[value="${prefs.agentPlanner}"]`)?.disabled) {
      agPlan.value = prefs.agentPlanner;
    }
    const gSw = $("#agentUseLocalGemma");
    if (gSw) {
      gSw.disabled = !gOk;
      if (!gOk && agPlan.value === "local_gemma4_12b_pe") agPlan.value = "openai";
      gSw.closest("label").title = gOk ? "使用本地 Gemma4 12B H3-PE 去审查版直接作为短片导演" : "Gemma4 12B H3-PE 未在启动时下载";
    }
    const lSw = $("#longUseLocalGemma");
    if (lSw) {
      lSw.disabled = !gOk;
      if (gOk && typeof prefs.longUseLocalGemma === "boolean") lSw.checked = prefs.longUseLocalGemma;
      lSw.closest("label").title = gOk ? "使用本地 Gemma4 12B H3-PE 去审查版拆分并细化每个分镜" : "Gemma4 12B H3-PE 未在启动时下载";
    }
    updateAgentDirectorHint();
  }
  const agSeg = $("#agentSegRewriter");
  if (agSeg) {
    for (const opt of agSeg.options) {
      if (opt.value === "qwen3_5_9b") opt.disabled = !stMap.qwen3_5_9b?.available;
      if (opt.value === "gemma4_12b_pe_abliterated") opt.disabled = !stMap.gemma4_12b_pe_abliterated?.available;
    }
    if (prefs.agentSegRewriter && !agSeg.querySelector(`option[value="${prefs.agentSegRewriter}"]`)?.disabled) {
      agSeg.value = prefs.agentSegRewriter;
    }
  }
}

function applyT4Compat() {
  const t4 = !!state.config?.t4_compat;
  $("#t4Badge").hidden = !t4;
  const tierEl = $("#gpuTierBadge");
  if (tierEl) {
    const tier = (state.config?.gpu_tier || (t4 ? "t4" : "l4")).toUpperCase();
    const prec = state.config?.precision ? ` · ${state.config.precision}` : "";
    tierEl.textContent = tier + prec;
  }
  if (!state._tierApplied && (state.config?.gpu_tier === "a100_40g" || state.config?.gpu_tier === "a100_80g")) {
    state._tierApplied = true;
    state.resolution = "1344x768";
    $("#fastMode").checked = false;
    $("#fastHint").textContent = "12 步";
    syncSegs();
  }
  for (const name of ["video", "agent"]) {
    const btn = document.querySelector(`#topTabs [data-top="${name}"]`);
    if (btn) {
      btn.disabled = t4;
      btn.title = t4 ? "T4 兼容模式下已禁用，仅支持 Anima 生图" : "";
    }
  }
  const toH3 = $("#btnAnimaToH3");
  if (toH3) toH3.hidden = t4;
  const galH3 = $("#galToH3");
  if (galH3) galH3.hidden = t4;
  const bsSel = $("#animaBatchSize");
  const bsHint = $("#animaBsHint");
  if (bsSel) {
    if (t4) { bsSel.value = "1"; bsSel.disabled = true; }
    else bsSel.disabled = false;
  }
  if (bsHint) bsHint.textContent = t4 ? "（T4 模式固定为 1）" : "";
  if (t4 && (state.top === "video" || state.top === "agent")) setTop("anima");
}

// The rewriter is optional (Colab can skip its 7 GB download): without it, the switch turns off.
async function checkRewriter() {
  const rw = state.config.config.rewriter;
  // pictures are rewritten with Qwen's own spec, which only remote providers run (the local 9B is H3-only)
  const imageLocal = state.mode === "image" && (rw.provider || "local") === "local";
  let ok = !imageLocal && rw.provider && rw.provider !== "local";
  if (!ok && !imageLocal) {
    const stMap = state.config?.rewriter_status || {};
    if (stMap.qwen3_5_9b?.available || stMap.gemma4_12b_pe_abliterated?.available) {
      ok = true;
    } else {
      let models = [];
      try { models = await api("api/models"); } catch (e) { return; }
      ok = models.includes(rw.model);
    }
  }
  const sw = $("#useRewrite");
  if (!ok) sw.checked = false;
  else if (sw.disabled) sw.checked = true;
  sw.disabled = !ok;
  $("#btnRewrite").disabled = !ok;
  sw.closest("label").title = ok ? "" : imageLocal ? "图片的改写要用 Gemini 或 OpenAI 端点（本地 9B 是视频专用）；Qwen 直接看得懂你的描述"
    : "没有安装本地改写模型：可以在设置改用 Gemini 或 OpenAI 端点，或直接用你写的描述生成";
  const name = { local: "本地小模型", gemini: "Gemini", openai: "OpenAI 端点" }[rw.provider || "local"];
  sw.closest("label").lastChild.textContent = ` ✨ 提示词改写（${name}）`;
}

function syncSegs() {
  for (const [id, key] of [["#aspectSeg", "aspect"], ["#resSeg", "resolution"], ["#intensitySeg", "intensity"], ["#imgSizeSeg", "imageSize"]])
    for (const b of $(id).children) b.classList.toggle("active", b.dataset.v === state[key]);
}

const GEMINI_DEFAULTS = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemma-4-26b-a4b-it"];

function setDatalist(id, names) {
  $(id).innerHTML = [...new Set(names)].map(n => `<option value="${esc(n)}">`).join("");
}

function showProvider(p) {
  for (const r of document.querySelectorAll("[name=provider]")) r.checked = r.value === p;
  for (const el of document.querySelectorAll(".prov-panel")) el.classList.toggle("on", el.dataset.panel === p);
}

function keyPlaceholder(el, has) {
  el.value = "";
  el.dataset.clear = "";
  el.placeholder = has ? "已保存（留空＝继续使用）" : "贴上 API 密钥";
}

async function openSettings() {
  const { config: c, lora_nodes } = state.config;
  const rw = c.rewriter;
  let models = [];
  try { models = await api("api/models"); } catch (e) { toast(e.message, true); }
  if (!models.includes(rw.model)) models.unshift(rw.model);
  $("#cfgModel").innerHTML = models.map(m => `<option ${m === rw.model ? "selected" : ""}>${esc(m)}</option>`).join("");
  $("#cfgThinking").checked = rw.thinking;
  $("#cfgMtp").value = rw.mtp;
  $("#cfgMaxLen").value = rw.max_length;
  $("#cfgTemp").value = rw.temperature;
  $("#cfgTopP").value = rw.top_p;
  $("#cfgSide").value = rw.image_side;
  keyPlaceholder($("#cfgGemKey"), rw.gemini.has_key);
  $("#cfgGemModel").value = rw.gemini.model || GEMINI_DEFAULTS[0];
  setDatalist("#gemModels", GEMINI_DEFAULTS);
  $("#cfgOaUrl").value = rw.openai.base_url || "";
  keyPlaceholder($("#cfgOaKey"), rw.openai.has_key);
  $("#cfgOaModel").value = rw.openai.model || "";
  for (const id of ["#gemResult", "#oaResult", "#agentVerifyResult"]) { $(id).textContent = ""; $(id).className = "vres"; }
  showProvider(rw.provider || "local");
  const ag = c.agent || {};
  $("#cfgAgentUrl").value = ag.base_url || "";
  keyPlaceholder($("#cfgAgentKey"), ag.has_key);
  $("#cfgAgentModel").value = ag.model || "";
  $("#cfgAgentReuseOa").checked = !!ag.use_rewriter_openai;
  $("#cfgAgentVision").checked = !!ag.supports_vision;
  $("#cfgUrl").value = c.comfy_url;
  const specialLoras = new Set([...(c.loras.style_anime || []), ...(c.loras.anti_burn || [])]);
  $("#cfgLoras").innerHTML = lora_nodes.filter(l => !specialLoras.has(l.id)).map(l => `
    <div class="lora-row"><span class="lname" title="${esc(l.name)}">${esc(l.name)} <span class="hint">×${(+l.strength).toFixed(2)}</span></span>
      <select data-lora="${l.id}"><option value="drama">文戏（常驻）</option><option value="action" ${c.loras.action.includes(l.id) ? "selected" : ""}>动作</option></select></div>`).join("");
}

function keyValue(el) { return el.dataset.clear ? "__CLEAR__" : el.value.trim(); }

function providerForm(p) {
  if (p === "gemini") return { api_key: $("#cfgGemKey").value.trim(), model: $("#cfgGemModel").value.trim() };
  return { base_url: $("#cfgOaUrl").value.trim(), api_key: $("#cfgOaKey").value.trim(), model: $("#cfgOaModel").value.trim() };
}

async function verifyProvider(p) {
  const out = $(p === "gemini" ? "#gemResult" : "#oaResult");
  out.className = "vres"; out.textContent = "连接中…";
  try {
    const r = await api("api/rewriter/test", { provider: p, conf: providerForm(p) });
    out.className = "vres ok";
    out.textContent = `✅ 端点活着（${(r.ms / 1000).toFixed(1)} 秒，回复「${r.reply}」）` + (r.models.length ? `，列表抓到 ${r.models.length} 个模型` : "");
    if (r.models.length) setDatalist(p === "gemini" ? "#gemModels" : "#oaModels", (p === "gemini" ? GEMINI_DEFAULTS : []).concat(r.models));
  } catch (e) {
    out.className = "vres bad"; out.textContent = "❌ " + e.message;
  }
}

async function verifyAgent() {
  const out = $("#agentVerifyResult");
  out.className = "vres"; out.textContent = "连接中…";
  try {
    const conf = {
      base_url: $("#cfgAgentUrl").value.trim(),
      api_key: $("#cfgAgentKey").value.trim(),
      model: $("#cfgAgentModel").value.trim(),
      use_rewriter_openai: $("#cfgAgentReuseOa").checked,
      supports_vision: $("#cfgAgentVision").checked,
    };
    const r = await api("api/agent/test", { conf });
    out.className = "vres ok";
    out.textContent = `✅ 连接成功（${(r.ms / 1000).toFixed(1)} 秒，回复「${r.reply}」）`;
  } catch (e) {
    out.className = "vres bad"; out.textContent = "❌ " + e.message;
  }
}

async function saveSettings() {
  const c = structuredClone(state.config.config);
  const provider = document.querySelector("[name=provider]:checked")?.value || "local";
  Object.assign(c.rewriter, {
    provider, model: $("#cfgModel").value, thinking: $("#cfgThinking").checked, mtp: $("#cfgMtp").value,
    max_length: +$("#cfgMaxLen").value, temperature: +$("#cfgTemp").value, top_p: +$("#cfgTopP").value,
    image_side: +$("#cfgSide").value,
    gemini: { api_key: keyValue($("#cfgGemKey")), model: $("#cfgGemModel").value.trim() || GEMINI_DEFAULTS[0] },
    openai: { base_url: $("#cfgOaUrl").value.trim(), api_key: keyValue($("#cfgOaKey")), model: $("#cfgOaModel").value.trim() },
  });
  c.agent = Object.assign(c.agent || {}, {
    provider: "openai",
    base_url: $("#cfgAgentUrl").value.trim(),
    api_key: keyValue($("#cfgAgentKey")),
    model: $("#cfgAgentModel").value.trim(),
    use_rewriter_openai: $("#cfgAgentReuseOa").checked,
    supports_vision: $("#cfgAgentVision").checked,
  });
  c.comfy_url = $("#cfgUrl").value.trim();
  if ($("#cfgDefaultRewriter")?.value) {
    c.rewriters = Object.assign(c.rewriters || {}, { active: $("#cfgDefaultRewriter").value });
  }
  const sel = [...document.querySelectorAll("[data-lora]")];
  c.loras = Object.assign(c.loras || {}, {
    drama: sel.filter(s => s.value === "drama").map(s => s.dataset.lora),
    action: sel.filter(s => s.value === "action").map(s => s.dataset.lora),
  });
  await api("api/config", c);
  await loadConfig();
  toast("设置已保存");
}

async function checkComfy() {
  const el = $("#comfyStatus");
  try {
    await api("api/models");
    el.textContent = "ComfyUI 已连接"; el.className = "pill status ok";
  } catch (e) {
    el.textContent = "ComfyUI 未连接"; el.className = "pill status bad";
  }
}

async function loadVram() {
  try {
    const v = await api("api/vram");
    $("#vramGpu").textContent = v.mock ? (v.t4_compat ? "T4 (Mock)" : "L4 (Mock)") : (v.gpu || "GPU").replace(/NVIDIA\s*/i, "").slice(0, 14);
    const pct = Math.max(0, Math.min(100, Number(v.percent) || 0));
    const bar = $("#vramBar");
    bar.style.width = pct + "%";
    bar.className = pct >= 88 ? "crit" : pct >= 70 ? "warn" : "";
    const tag = v.active_model ? ` · ${v.active_model}` : "";
    $("#vramText").textContent = `${v.used_gb}/${v.total_gb} GB${tag}`;
    const qb = $("#queueBadge");
    if (qb && v.queue_count != null) qb.textContent = `队列 ${v.queue_count}`;
    const ib = $("#btnInterrupt");
    if (ib) ib.hidden = !(v.busy || (v.queue_count || 0) > 0);
    const tierEl = $("#gpuTierBadge");
    if (tierEl && v.gpu_tier) tierEl.textContent = String(v.gpu_tier).toUpperCase() + (v.precision ? ` · ${v.precision}` : "");
  } catch (e) {
    $("#vramText").textContent = "-- / -- GB";
  }
}

async function clearVram(force = false) {
  const btn = force ? $("#btnForceClearVram") : $("#btnClearVram");
  if (force && !confirm("确认强制清理？将立即中断当前所有运行中的任务并卸载显存中的模型。")) return;
  btn.disabled = true;
  try {
    await api("api/vram/clear", { force });
    if (force) {
      await Promise.all([loadJobs(), loadVram(), pollAnimaBatch(), loadLongRuns(), loadRuns()]);
      toast("已强制关停运行中模型并释放全部显存 💥");
    } else {
      await loadVram();
      toast("显存已释放");
    }
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

async function loadLoras() {
  try {
    const list = await api("api/loras");
    const sel = $("#animaLora");
    const prev = sel.value;
    sel.innerHTML = list.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
    if (list.includes(prev)) sel.value = prev;
  } catch (e) {
    toast("读取 LoRA 列表失败：" + e.message, true);
  }
}

let lastAnimaJob = null;
let animaSavedParams = null;

function applyAnimaTurbo(on) {
  const notice = $("#animaTurboNotice");
  const stepsEl = $("#animaSteps");
  const cfgEl = $("#animaCfg");
  const sampEl = $("#animaSampler");
  if (on) {
    if (!animaSavedParams) {
      animaSavedParams = { steps: stepsEl.value, cfg: cfgEl.value, sampler: sampEl.value };
    }
    stepsEl.min = "8";
    stepsEl.max = "12";
    const curSteps = +stepsEl.value || 10;
    stepsEl.value = String(Math.max(8, Math.min(12, curSteps === 30 ? 10 : curSteps)));
    cfgEl.value = "1";
    sampEl.value = "euler";
    if (notice) notice.hidden = false;
  } else {
    stepsEl.min = "1";
    stepsEl.max = "100";
    if (animaSavedParams) {
      stepsEl.value = animaSavedParams.steps;
      cfgEl.value = animaSavedParams.cfg;
      sampEl.value = animaSavedParams.sampler;
      animaSavedParams = null;
    } else {
      stepsEl.value = "30";
      cfgEl.value = "4.5";
      sampEl.value = "er_sde";
    }
    if (notice) notice.hidden = true;
  }
}

function animaJobSrc(j) {
  return j.mock_output ? `outputs/${j.mock_output}` : viewUrl(j.image);
}

function renderAnimaGallery() {
  const gal = $("#animaGallery");
  const toolbar = $("#galleryToolbar");
  if (!gal || !toolbar) return;
  const animaJobs = state.jobs.filter(j => j.engine === "anima" && j.status === "done" && (j.image || j.mock_output));
  const showGal = animaJobs.length > 0;
  gal.hidden = !showGal;
  toolbar.hidden = !showGal;
  if (!showGal) return;

  gal.className = `anima-gallery cols-${state.galCols || 2}`;
  gal.innerHTML = animaJobs.map(j => {
    const src = animaJobSrc(j);
    const sel = state.galSelected.has(j.id);
    return `<div class="gal-card ${sel ? "selected" : ""}" data-jid="${j.id}">
      <div class="gal-top">
        <input type="checkbox" data-gact="select" ${sel ? "checked" : ""}>
        <button type="button" class="gal-star ${j.starred ? "on" : ""}" data-gact="star" title="收藏星标">★</button>
      </div>
      <img src="${src}" alt="" data-gact="detail">
      <div class="gal-foot">
        <span>seed ${j.seed}</span>
        <span>${j.steps}步</span>
      </div>
    </div>`;
  }).join("");
}

async function pollAnimaBatch() {
  clearTimeout(pollAnimaBatch.t);
  try {
    const batches = await api("api/anima/batch");
    const cur = batches[0] || null;
    state.activeAnimaBatch = cur;
    const bar = $("#animaBatchBar");
    const st = $("#animaBatchStatus");
    if (cur && cur.status === "running") {
      bar.hidden = false;
      st.textContent = `批量抽卡中：已完成 ${cur.completed} / ${cur.total}`;
      pollAnimaBatch.t = setTimeout(() => { loadJobs(); pollAnimaBatch(); }, 1000);
    } else if (cur && (cur.status === "done" || cur.status === "cancelled") && (Date.now() / 1000 - (cur.finished || cur.created)) < 25) {
      bar.hidden = false;
      st.textContent = cur.status === "cancelled"
        ? `已中止剩余任务（保留已完成 ${cur.completed} / ${cur.total}）`
        : `批量抽卡完成：${cur.completed} / ${cur.total}`;
      $("#btnAnimaBatchStop").hidden = cur.status !== "running";
    } else {
      bar.hidden = true;
    }
    if (cur && cur.status === "running") $("#btnAnimaBatchStop").hidden = false;
  } catch (e) {}
}

function openAnimaDetail(job) {
  const modal = $("#animaDetailModal");
  if (!modal) return;
  $("#detailImg").src = animaJobSrc(job);
  $("#detailMeta").textContent =
    `提示词: ${job.prompt}\nSeed: ${job.seed} | 尺寸: ${job.width}×${job.height} | 步数: ${job.steps} | CFG: ${job.cfg}\n` +
    `Turbo: ${job.turbo ? "开启" : "关闭"} | LoRA: ${job.lora_name || "None"} (${job.lora_strength ?? 0.8})`;
  const t4 = !!state.config?.t4_compat;
  $("#detailActions").innerHTML = `
    <button type="button" class="pill small" data-dact="reuse">♻ 复用参数</button>
    <a class="pill small" href="${downloadUrl(animaJobSrc(job))}" download>⬇ 下载</a>
    ${!t4 ? `<button type="button" class="pill small blue" data-dact="toh3">🎬 发送到 H3</button>` : ""}
    <button type="button" class="pill small danger" data-dact="del">删除</button>
  `;
  modal.dataset.jid = job.id;
  modal.showModal();
}

async function sendAnimaJobsToH3(jobIds) {
  if (state.config?.t4_compat) return toast("T4 兼容模式下禁用 H3 视频生成", true);
  if (!jobIds.length) return toast("请先选择至少一张图片", true);
  toast(`正在导入 ${jobIds.length} 张图片到 H3…`);
  const items = [];
  for (const id of jobIds) {
    const item = await api("api/library/from_job", { id, folder: state.folder });
    if (!assetById(item.id)) state.library.unshift(item);
    items.push(item);
  }
  if (items.length === 1) {
    state.videoMode = "frames";
    setTop("video");
    state.first = items[0].id;
    state.last = null;
    state.aspect = "auto";
    syncSegs();
    renderSlots();
  } else {
    state.videoMode = "ref";
    setTop("video");
    for (const it of items.slice(0, 9)) {
      if (!state.tray.some(t => t.id === it.id)) state.tray.push({ id: it.id, use_audio: true, extend: false });
    }
    renderTray();
    renderLibrary();
  }
  toast("已载入 H3 视频生成槽位 🎬");
}

async function generateAnima() {
  const bmode = $("#animaBatchMode")?.value || "single";
  const prompt = $("#animaPrompt").value.trim();
  const batchPrompts = $("#animaBatchPrompts")?.value.trim() || "";
  if (bmode !== "prompts" && !prompt) return toast("请先输入 Anima 生图提示词", true);
  if (bmode === "prompts" && !batchPrompts) return toast("请至少输入一行批量提示词", true);

  const btn = $("#btnAnimaGen");
  btn.disabled = true;
  const oldText = btn.textContent;
  btn.textContent = "⏳ 提交中…";
  try {
    const turbo = !!$("#animaTurbo")?.checked;
    const baseBody = {
      prompt,
      negative_prompt: $("#animaNeg").value.trim(),
      width: +$("#animaWidth").value || 1024,
      height: +$("#animaHeight").value || 1024,
      steps: +$("#animaSteps").value || (turbo ? 10 : 30),
      cfg: +$("#animaCfg").value || (turbo ? 1.0 : 4.5),
      sampler: $("#animaSampler")?.value || (turbo ? "euler" : "er_sde"),
      turbo,
      seed: $("#animaSeed").value ? +$("#animaSeed").value : null,
      seed_mode: $("#animaSeedMode")?.value || "random",
      batch_size: +($("#animaBatchSize")?.value || 1),
      lora_name: $("#animaLora").value || "None",
      lora_strength: +$("#animaLoraStrength").value,
    };
    if (bmode === "single") {
      const r = await api("api/anima", baseBody);
      lastAnimaJob = r.job;
      await loadJobs();
      await loadVram();
      toast(r.job?.status === "done" ? "Anima 生图完成 🎨" : "Anima 任务已提交，右侧可查看实时进度 🎨");
    } else {
      const batchBody = Object.assign(baseBody, {
        batch_mode: bmode,
        batch_count: +$("#animaBatchCount").value || 4,
        prompts: batchPrompts,
      });
      await api("api/anima/batch", batchBody);
      toast("批量抽卡任务已启动 🎨");
      await pollAnimaBatch();
      await loadJobs();
    }
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
}

// ------------------------------------------------------------ wiring
function bind() {
  $("#fileInput").addEventListener("change", e => { uploadFiles([...e.target.files]); e.target.value = ""; });
  const dz = $("#dropZone");
  const isFiles = e => [...(e.dataTransfer?.types || [])].includes("Files");
  for (const ev of ["dragenter", "dragover"]) document.addEventListener(ev, e => { e.preventDefault(); if (isFiles(e)) dz.classList.add("over"); });
  for (const ev of ["dragleave", "drop"]) document.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove("over"); });
  document.addEventListener("drop", e => isFiles(e) && e.dataTransfer.files.length && uploadFiles([...e.dataTransfer.files]));

  // library folders: drag a card onto a folder (or onto 🧸 全部素材 to take it out)
  const lib = $(".library");
  lib.addEventListener("dragstart", e => {
    const card = e.target.closest?.(".card");
    if (!card) return;
    e.dataTransfer.setData("application/x-h3t-asset", card.dataset.id);
    e.dataTransfer.effectAllowed = "move";
    card.classList.add("dragging");
  });
  lib.addEventListener("dragend", e => e.target.closest?.(".card")?.classList.remove("dragging"));
  const dropTarget = e => e.target.closest?.(".folder, [data-crumb=root]");
  lib.addEventListener("dragover", e => {
    const t = dropTarget(e);
    if (t && [...e.dataTransfer.types].includes("application/x-h3t-asset")) { e.preventDefault(); t.classList.add("drop"); }
  });
  lib.addEventListener("dragleave", e => dropTarget(e)?.classList.remove("drop"));
  lib.addEventListener("drop", e => {
    const t = dropTarget(e);
    const id = e.dataTransfer.getData("application/x-h3t-asset");
    if (!t || !id) return;
    e.preventDefault();
    t.classList.remove("drop");
    moveAssets([id], t.dataset.folder || null).catch(err => toast(err.message, true));
  });
  $("#crumbs").addEventListener("click", e => { if (e.target.dataset.crumb === "root") { state.folder = null; renderLibrary(); } });
  $("#btnNewFolder").addEventListener("click", () => {
    const name = prompt("文件夹名称（例：第三晚短剧、角色定装）", "新文件夹");
    if (name !== null) folderAction({ action: "create", name }).catch(err => toast(err.message, true));
  });

  // settings: provider tabs, verify, clear stored keys, fast-mode hint
  $("#cfgProvider").addEventListener("change", e => showProvider(e.target.value));
  $("#settingsPane").addEventListener("click", e => {
    if (e.target.dataset.verify) verifyProvider(e.target.dataset.verify);
    const k = e.target.dataset.clearKey;
    if (k) {
      const el = $(k === "gemini" ? "#cfgGemKey" : k === "agent_openai" ? "#cfgAgentKey" : "#cfgOaKey");
      el.value = ""; el.dataset.clear = "1"; el.placeholder = "保存后会删除已存的密钥";
    }
  });
  $("#mainSubTabs").addEventListener("click", e => { const b = e.target.closest("[data-sub]"); if (b) setSubTab("main", b.dataset.sub); });
  $("#animaSubTabs").addEventListener("click", e => { const b = e.target.closest("[data-anima-sub]"); if (b) setSubTab("anima", b.dataset.animaSub); });
  $("#btnToggleLib").addEventListener("click", () => {
    state.libCollapsed = !state.libCollapsed;
    $("#mainLayout").classList.toggle("lib-collapsed", state.libCollapsed);
    saveUiPrefs({ libCollapsed: state.libCollapsed });
  });
  for (const id of ["#cfgGemKey", "#cfgOaKey", "#cfgAgentKey"]) $(id).addEventListener("input", e => (e.target.dataset.clear = ""));
  $("#btnVerifyAgent").addEventListener("click", verifyAgent);
  $("#btnClearVram").addEventListener("click", () => clearVram(false));
  $("#btnForceClearVram")?.addEventListener("click", () => clearVram(true));
  $("#btnRefreshLoras").addEventListener("click", loadLoras);
  $("#btnInterrupt")?.addEventListener("click", async () => {
    const btn = $("#btnInterrupt");
    btn.disabled = true;
    try {
      await api("api/interrupt", {});
      toast("已中断当前任务 ⏹");
      await Promise.all([loadJobs(), loadVram(), pollAnimaBatch(), loadLongRuns(), loadRuns()]);
    } catch (e) { toast(e.message, true); }
    finally { btn.disabled = false; }
  });
  $("#animaLoraStrength").addEventListener("input", e => ($("#animaLoraVal").textContent = (+e.target.value).toFixed(2)));
  $("#animaPresets").addEventListener("click", e => {
    const b = e.target.closest("[data-w]");
    if (!b) return;
    $("#animaWidth").value = b.dataset.w;
    $("#animaHeight").value = b.dataset.h;
  });
  $("#btnAnimaGen").addEventListener("click", generateAnima);
  $("#animaTurbo")?.addEventListener("change", e => applyAnimaTurbo(e.target.checked));
  $("#animaBatchMode")?.addEventListener("change", e => {
    const v = e.target.value;
    $("#animaBatchCountWrap").hidden = v !== "random";
    $("#animaBatchPromptsWrap").hidden = v !== "prompts";
  });
  $("#btnAnimaBatchStop")?.addEventListener("click", async () => {
    if (!state.activeAnimaBatch?.id) return;
    await api("api/anima/batch/cancel", { id: state.activeAnimaBatch.id });
    toast("已发送停止指令，当前张完成后将停止");
    pollAnimaBatch();
  });
  $("#galleryColsSeg")?.addEventListener("click", e => {
    const b = e.target.closest("[data-cols]");
    if (!b) return;
    state.galCols = +b.dataset.cols;
    for (const btn of $("#galleryColsSeg").children) btn.classList.toggle("active", btn === b);
    renderAnimaGallery();
  });
  $("#galSelAll")?.addEventListener("click", () => {
    state.jobs.filter(j => j.engine === "anima" && j.status === "done").forEach(j => state.galSelected.add(j.id));
    renderAnimaGallery();
  });
  $("#galSelStar")?.addEventListener("click", () => {
    state.galSelected.clear();
    state.jobs.filter(j => j.engine === "anima" && j.status === "done" && j.starred).forEach(j => state.galSelected.add(j.id));
    renderAnimaGallery();
  });
  $("#galSelInv")?.addEventListener("click", () => {
    state.jobs.filter(j => j.engine === "anima" && j.status === "done").forEach(j => {
      if (state.galSelected.has(j.id)) state.galSelected.delete(j.id);
      else state.galSelected.add(j.id);
    });
    renderAnimaGallery();
  });
  $("#galSelNone")?.addEventListener("click", () => { state.galSelected.clear(); renderAnimaGallery(); });
  $("#galZip")?.addEventListener("click", async () => {
    const ids = [...state.galSelected];
    if (!ids.length) return toast("请先勾选至少一张图片", true);
    try {
      const r = await fetch("api/anima/zip", { method: "POST", body: JSON.stringify({ job_ids: ids }), headers: { "Content-Type": "application/json" } });
      if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.error || r.statusText); }
      const blob = await r.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "anima_batch.zip";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } catch (e) { toast(e.message, true); }
  });
  $("#galToH3")?.addEventListener("click", () => sendAnimaJobsToH3([...state.galSelected]).catch(e => toast(e.message, true)));
  $("#animaGallery")?.addEventListener("click", async e => {
    const card = e.target.closest(".gal-card");
    if (!card) return;
    const jid = card.dataset.jid;
    const job = state.jobs.find(j => j.id === jid);
    if (!job) return;
    const act = e.target.dataset.gact;
    if (act === "select") {
      if (e.target.checked) state.galSelected.add(jid); else state.galSelected.delete(jid);
      card.classList.toggle("selected", e.target.checked);
    } else if (act === "star") {
      await api("api/anima/star", { id: jid, starred: !job.starred });
      job.starred = !job.starred;
      renderAnimaGallery();
    } else if (act === "detail") {
      openAnimaDetail(job);
    }
  });
  $("#closeAnimaDetail")?.addEventListener("click", () => $("#animaDetailModal").close());
  $("#detailActions")?.addEventListener("click", async e => {
    const modal = $("#animaDetailModal");
    const job = state.jobs.find(j => j.id === modal.dataset.jid);
    const act = e.target.dataset.dact;
    if (!job || !act) return;
    if (act === "reuse") {
      $("#animaPrompt").value = job.prompt || "";
      $("#animaSeed").value = job.seed ?? "";
      setTop("anima");
      modal.close();
      toast("已复用该图的提示词与 Seed");
    } else if (act === "toh3") {
      modal.close();
      await sendAnimaJobsToH3([job.id]).catch(err => toast(err.message, true));
    } else if (act === "del") {
      await api("api/jobs/delete", { id: job.id });
      state.galSelected.delete(job.id);
      modal.close();
      loadJobs();
    }
  });
  $("#btnAnimaToH3").addEventListener("click", () => {
    if (lastAnimaJob) imageToVideo(lastAnimaJob).catch(err => toast(err.message, true));
  });
  $("#fastMode").addEventListener("change", e => ($("#fastHint").textContent = e.target.checked ? "8 步" : "12 步"));
  $("#animeStyleStrength")?.addEventListener("input", e => ($("#animeStyleVal").textContent = (+e.target.value).toFixed(1)));
  $("#antiBurnStrength")?.addEventListener("input", e => ($("#antiBurnVal").textContent = (+e.target.value).toFixed(2)));
  $("#longTotalSec")?.addEventListener("input", e => ($("#longTotalVal").textContent = e.target.value));
  $("#longModeSelect")?.addEventListener("change", e => {
    const multi = e.target.value === "multi_shot";
    $("#longTotalWrap").hidden = multi;
    $("#longStepWrap").hidden = multi;
    $("#longMultiShotWrap").hidden = !multi;
  });
  $("#btnSplitShots")?.addEventListener("click", async () => {
    try {
      const use_local_gemma = !!$("#longUseLocalGemma")?.checked;
      const r = await api("api/long_video/split", {
        prompt: $("#prompt").value.trim(),
        total_seconds: +$("#longTotalSec").value || 20,
        use_local_gemma,
      });
      $("#longShotsInput").value = (r.shots || []).map(s => `${s.seconds} | ${s.prompt}`).join("\n");
      toast(`已拆分为 ${r.shots.length} 个详细分镜${r.director === "local_gemma4_12b_pe" ? "（本地 Gemma4 指导）" : ""} ✨`);
    } catch (e) { toast(e.message, true); }
  });
  $("#longUseLocalGemma")?.addEventListener("change", e => saveUiPrefs({ longUseLocalGemma: e.target.checked }));
  $("#btnLongVideo")?.addEventListener("click", () => startLongVideo().catch(e => toast(e.message, true)));
  $("#longPanel")?.addEventListener("click", e => {
    const id = e.target.dataset.lvstop;
    if (id) api("api/long_video/cancel", { id }).then(() => { toast("已发送取消指令"); loadLongRuns(); }).catch(err => toast(err.message, true));
  });

  $("#projGrid").addEventListener("click", e => {
    const c = e.target.closest("[data-proj]");
    if (c) location.href = projectUrl("p=" + encodeURIComponent(c.dataset.proj));
    if (e.target.closest("[data-proj-new]")) newProjectFromIdea();
  });
  $("#btnNewProject").addEventListener("click", newProjectFromIdea);
  $("#topTabs").addEventListener("click", e => { const b = e.target.closest("[data-top]"); if (b && !b.disabled) setTop(b.dataset.top); });
  $("#modeTabs").addEventListener("click", e => { const b = e.target.closest("[data-mode]"); if (b) setMode(b.dataset.mode); });
  $("#libTabs").addEventListener("click", e => {
    if (!e.target.dataset.kind) return;
    state.libKind = e.target.dataset.kind;
    for (const b of $("#libTabs").children) b.classList.toggle("active", b === e.target);
    renderLibrary();
  });
  $("#libGrid").addEventListener("click", async e => {
    const folderEl = e.target.closest(".folder");
    if (folderEl) {
      const fid = folderEl.dataset.folder;
      const fact = e.target.dataset.fact || "open";
      const f = state.folders.find(x => x.id === fid);
      if (fact === "open") { state.folder = fid; renderLibrary(); }
      if (fact === "rename") {
        const name = prompt("新的文件夹名称", f.name);
        if (name) folderAction({ action: "rename", id: fid, name }).catch(err => toast(err.message, true));
      }
      if (fact === "delete" && confirm(`删除文件夹「${f.name}」？里面的素材不会被删，会移回全部素材。`))
        folderAction({ action: "delete", id: fid }).catch(err => toast(err.message, true));
      return;
    }
    const act = e.target.dataset.act;
    const id = e.target.closest(".card")?.dataset.id;
    if (act === "add") addToTray(id);
    if (act === "first" || act === "last") {
      const other = act === "first" ? "last" : "first";
      if (state[other] === id) state[other] = null;
      state[act] = id;
      renderSlots();
    }
    if (act === "del" && confirm("确定要从素材库删除这个素材？")) {
      await api("api/library/delete", { id });
      const i = state.tray.findIndex(t => t.id === id);
      if (i >= 0) removeFromTray(i);
      await loadLibrary();
    }
  });
  $("#framesArea").addEventListener("click", e => {
    const slot = e.target.dataset.clear;
    if (slot) { state[slot] = null; renderSlots(); }
  });
  $("#tray").addEventListener("click", e => {
    const chip = e.target.closest(".chip");
    if (!chip || e.target.tagName === "INPUT") return;
    const i = +chip.dataset.i;
    if (e.target.dataset.act === "remove") removeFromTray(i);
    if (e.target.dataset.act === "insert") insertMention(trayLabels()[i].label);
  });
  $("#tray").addEventListener("change", e => {
    const i = +e.target.closest(".chip").dataset.i;
    if (e.target.dataset.act === "vaudio") state.tray[i].use_audio = e.target.checked;
    if (e.target.dataset.act === "extend") setExtend(i, e.target.checked);
  });

  const ta = $("#prompt");
  ta.addEventListener("input", () => { renderHighlight(); updateMentionMenu(); markStale(); });
  ta.addEventListener("scroll", () => ($("#editorBackdrop").scrollTop = ta.scrollTop));
  ta.addEventListener("click", updateMentionMenu);
  ta.addEventListener("blur", () => setTimeout(closeMenu, 150));
  ta.addEventListener("keydown", e => {
    if (!menu.open || !menu.items.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      menu.index = (menu.index + (e.key === "ArrowDown" ? 1 : -1) + menu.items.length) % menu.items.length;
      updateMentionMenu();
    } else if (e.key === "Enter" || e.key === "Tab") {
      e.preventDefault();
      insertMention(menu.items[menu.index].label, menu.start);
    } else if (e.key === "Escape") closeMenu();
  });
  new ResizeObserver(() => ($("#editorBackdrop").style.height = ta.offsetHeight + "px")).observe(ta);
  $("#mentionMenu").addEventListener("mousedown", e => {
    const mi = e.target.closest(".mi");
    if (mi) { e.preventDefault(); insertMention(menu.items[+mi.dataset.i].label, menu.start); }
  });

  for (const [id, key] of [["#aspectSeg", "aspect"], ["#resSeg", "resolution"], ["#intensitySeg", "intensity"], ["#imgSizeSeg", "imageSize"]])
    $(id).addEventListener("click", e => { if (e.target.dataset.v) { state[key] = e.target.dataset.v; syncSegs(); } });
  $("#seconds").addEventListener("input", e => { $("#secondsVal").textContent = e.target.value; markStale(); });
  $("#skill").addEventListener("change", markStale);
  $("#btnRewrite").addEventListener("click", () => doRewrite().catch(e => toast(e.message, true)));
  $("#btnRewriteAgain")?.addEventListener("click", () => doRewrite().catch(e => toast(e.message, true)));
  $("#btnConfirmRewriteGen")?.addEventListener("click", () => { state.rewriteConfirmed = true; doGenerate(); });
  $("#btnGenerate").addEventListener("click", doGenerate);
  $("#btnAgent").addEventListener("click", () => startAgent().catch(e => toast(e.message, true)));
  $("#agentUseLocalGemma")?.addEventListener("change", e => {
    const agPlan = $("#agentPlanner");
    if (!agPlan) return;
    if (e.target.checked) {
      if (!agPlan.querySelector('option[value="local_gemma4_12b_pe"]')?.disabled) {
        agPlan.value = "local_gemma4_12b_pe";
      }
    } else if (agPlan.value === "local_gemma4_12b_pe") {
      agPlan.value = "openai";
    }
    saveUiPrefs({ agentPlanner: agPlan.value });
    updateAgentDirectorHint();
  });
  $("#videoRewriterSelect")?.addEventListener("change", e => saveUiPrefs({ videoRewriter: e.target.value }));
  $("#agentPlanner")?.addEventListener("change", e => { saveUiPrefs({ agentPlanner: e.target.value }); updateAgentDirectorHint(); });
  $("#agentSegRewriter")?.addEventListener("change", e => saveUiPrefs({ agentSegRewriter: e.target.value }));
  $("#agentCustomSysToggle")?.addEventListener("change", e => {
    if (e.target.checked && !state.agentCustomConfirmed) {
      e.target.checked = false;
      $("#agentRiskAgree").checked = false;
      $("#btnAgentRiskConfirm").disabled = true;
      $("#agentRiskModal").showModal();
      return;
    }
    $("#agentCustomSysPrompt").disabled = !e.target.checked;
  });
  $("#agentRiskAgree")?.addEventListener("change", e => ($("#btnAgentRiskConfirm").disabled = !e.target.checked));
  $("#btnAgentRiskConfirm")?.addEventListener("click", () => {
    state.agentCustomConfirmed = true;
    $("#agentCustomSysToggle").checked = true;
    $("#agentCustomSysPrompt").disabled = false;
    $("#agentRiskModal").close();
  });
  for (const id of ["#btnAgentRiskCancel", "#btnAgentRiskClose"]) {
    $(id)?.addEventListener("click", () => {
      $("#agentCustomSysToggle").checked = false;
      $("#agentCustomSysPrompt").disabled = true;
      $("#agentRiskModal").close();
    });
  }
  $("#agentSeconds").addEventListener("input", e => ($("#agentSecondsVal").textContent = e.target.value));
  $("#agentPanel").addEventListener("click", e => {
    const run = e.target.closest(".run")?.dataset.id;
    const act = e.target.dataset.ract;
    if (!run || !act) return;
    if (act === "revise") {
      const input = e.target.closest(".run").querySelector(".revise input");
      if (!input.value.trim()) return toast("写一句想怎么改", true);
      api("api/agent/revise", { id: run, message: input.value.trim() }).then(() => { input.value = ""; toast("收到，重新规划中…"); loadRuns(); })
        .catch(err => toast(err.message, true));
    }
    if (act === "confirm") {
      api("api/agent/confirm", { id: run }).then(() => { toast("已确认规划，开始逐段生成 🎬"); loadRuns(); })
        .catch(err => toast(err.message, true));
    }
    if (act === "stop") api("api/agent/stop", { id: run }).then(() => { toast("已发送中断指令 ⏹"); loadRuns(); loadJobs(); }).catch(err => toast(err.message, true));
  });

  $("#jobList").addEventListener("click", async e => {
    const card = e.target.closest(".job");
    const job = state.jobs.find(j => j.id === card?.dataset.id);
    if (!job) return;
    if (e.target.dataset.tab) { state.videoTab[job.id] = e.target.dataset.tab; renderJobs(); return; }
    const act = e.target.dataset.act;
    try {
      if (act === "reuse") reuseJob(job);
      if (act === "copy") { await navigator.clipboard.writeText(job.final_prompt); toast("已复制"); }
      if (act === "tolib") {
        toast("加入素材库中…");
        const item = await api("api/library/from_job", { id: job.id, folder: state.folder });
        state.library.unshift(item);
        renderLibrary();
        toast("已加入素材库，可以拿来延伸或当参考 🧵");
      }
      if (act === "tovideo") await imageToVideo(job);
      if (act === "cancel") { await api("api/jobs/cancel", { id: job.id }); toast("任务已中断 ⏹"); await Promise.all([loadJobs(), loadVram()]); }
      if (act === "del") { await api("api/jobs/delete", { id: job.id }); loadJobs(); }
    } catch (err) { toast(err.message, true); }
  });

  $("#saveSettings").addEventListener("click", e => { e.preventDefault(); saveSettings().catch(err => toast(err.message, true)); });
}

(async function init() {
  const prefs = loadUiPrefs();
  if (prefs.subTabs) state.subTabs = Object.assign(state.subTabs, prefs.subTabs);
  if (typeof prefs.libCollapsed === "boolean") {
    state.libCollapsed = prefs.libCollapsed;
    $("#mainLayout").classList.toggle("lib-collapsed", state.libCollapsed);
  }
  setSubTab("main", state.subTabs.main || "basic");
  setSubTab("anima", state.subTabs.anima || "basic");
  bind();
  setMode("ref");
  document.querySelector(".proj-tab").hidden = !IN_CREATIVEBOX;
  try {
    await loadConfig();
    await loadLibrary();
  } catch (e) { toast(e.message, true); }
  if (IN_CREATIVEBOX && location.hash === "#projects") setTop("projects");
  else if (prefs.top && ["anima", "video", "agent", "settings"].includes(prefs.top)) {
    if (!(state.config?.t4_compat && (prefs.top === "video" || prefs.top === "agent"))) {
      setTop(prefs.top);
    }
  }
  loadJobs();
  checkComfy();
  loadVram();
  setInterval(checkComfy, 30000);
  setInterval(loadVram, 5000);
})();
