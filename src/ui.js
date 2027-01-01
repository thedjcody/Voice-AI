const $ = (id) => document.getElementById(id),
  send = (op, params = {}) =>
    window.ipc.postMessage(JSON.stringify({ ...params, op })),
  esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (k) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[k],
    );
window.onerror = (message, url, line, col) =>
  send("uiError", { message, line, col });
const button = (key, fn, style = "") =>
    '<button class="' +
    style +
    '" onclick="' +
    fn +
    '">' +
    esc(t(key)) +
    "</button>",
  opt = (v, label) =>
    '<option value="' + esc(v) + '">' + esc(label) + "</option>",
  fill = (id, arr, val) => {
    $(id).innerHTML = arr.map(([v, n]) => opt(v, n)).join("");
    if (arr.some((a) => a[0] === val)) $(id).value = val;
  };
let hold = false,
  percent = 0;
let state = {},
  cfg = {},
  dict = {},
  files = [],
  voices = [],
  selected = "",
  online = false,
  running = null,
  queue = [],
  downloads = [],
  down = null,
  cancelingActive = null,
  paused = false,
  dialog = "",
  selectedProfile = "",
  notice,
  playNext = false,
  activeModel = "", activeRoute = "", releaseNotesPending = false, downloadNoticeModel = "";
const cancelingDownloads = new Set();
const t = (k) =>
    dict.strings?.[k] || (cfg.locale === "es" ? k : state.english?.[k]) || k,
  profile = () => state.profiles[cfg.model] || {},
  isTTS = (p) => p?.tts_only === true || (!p?.voice_ref && p?.task === "tts" && !p?.adaptive_design),
  zonosAuto = (p=profile(),c=cfg) => p?.family==="zonos3_small" && c?.zonosAuto===true && !c.design,
  needsReference = () => !cfg.design && !zonosAuto() && !isTTS(profile()),
  ttsSupports = (key, p = profile()) => !isTTS(p) ||
    (Array.isArray(p.tts_controls) ? p.tts_controls.includes(key) :
      key === "speaker_id" ? !!p.voices?.length :
      key === "language" ? !!p.language_key :
      key === "instructions" ? p.instructions === true :
      key === "seed" ? p.seed_supported === true : false),
  isTTSAudio = (f) => !!f && (f.tts_only === true || f.mode === "tts" || isTTS(state.profiles?.[f.model])),
  supportsInstructions = (p) => p?.instructions === true && ttsSupports("instructions", p),
  instructionVisible = (p=profile(), c=cfg) => !zonosAuto(p,c) && supportsInstructions(p) && (p.family !== "omnivoice" || !!c.design),
  canReuseInstructions = (f) => typeof f?.instructions === "string" && !!f.instructions.trim() &&
    supportsInstructions(state.profiles?.[f.model]) && instructionVisible() && canonicalInstruction(profile(), f.instructions) !== null,
  label = (n) => state.profiles?.[n]?.family === "zonos3_small" ? state.profiles[n].label : n.replace(/\.gguf$/i, ""),
  lang = (k) => dict.languages?.[k] || k,
  gb = (n) => (n / 1e9).toFixed(2) + " GB";
function toast(s, duration = 5500, animated = false) {
  clearTimeout(notice);
  let e = $("toast");
  ($("modal").open ? $("modal") : document.body).append(e);
  e.textContent = s;
  e.classList.remove("queue-toast");
  e.hidden = false;
  if (animated) {
    // Restart the entrance even when the user adds several jobs quickly.
    void e.offsetWidth;
    e.classList.add("queue-toast");
  }
  notice = setTimeout(() => {
    e.hidden = true;
    e.classList.remove("queue-toast");
  }, duration);
}
function persist() {
  send("jobs", {
    value: [...(running?.op === "run" ? [running] : []), ...queue],
  });
}
function save() {
  send("settings", { value: cfg });
}
function translate() {
  document.documentElement.lang = cfg.locale;
  document.documentElement.dir = cfg.locale === "ckb" ? "rtl" : "ltr";
  document
    .querySelectorAll("[data-t]")
    .forEach((e) => (e.textContent = t(e.dataset.t)));
  $("script").placeholder = t("Escribe aquí el texto que quieras generar.");
  $("script").oninput();
  updateHardware();
  interfaceLanguages();
  refreshModels();
  library();
  status();
  refreshHelp();
  refreshUpdateStatus();
  refreshDownloadNotice();
}
// Fixed engine-style choices use compact selects; the original field retains
// the canonical string for jobs, history and backend compatibility.
let instructionPresetKey = "", freeInstructionDraft = "";
const instructionPresetDrafts = new Map();
function presetGroups(p) {
  if (Array.isArray(p.instruction_groups) && p.instruction_groups.length) return p.instruction_groups;
  return Array.isArray(p.instruction_values) && p.instruction_values.length ?
    [{label: t("Estilo"), values: p.instruction_values}] : [];
}
function canonicalInstruction(p, raw) {
  const groups = presetGroups(p); raw = String(raw || "").trim();
  if (!groups.length || !raw) return raw;
  if (groups.length === 1) {
    const low = raw.toLowerCase();
    return groups[0].values.find(v => v.toLowerCase() === low || p.instruction_aliases?.[v]?.some(a => a.toLowerCase() === low)) ?? null;
  }
  const tokens = raw.split(/[,，]/).map(v => v.trim()).filter(Boolean);
  const out = groups.map(g => g.values.find(v => tokens.some(t => t.toLowerCase() === v.toLowerCase()))).filter(Boolean);
  // A group may only have one value. Accent and dialect apply to different speech languages.
  if (out.length !== tokens.length) return null;
  return out.join(", ");
}
function setInstructionValue(value) {
  const p = profile(), canonical = canonicalInstruction(p, value);
  if (canonical === null) return false;
  $("instructions").value = canonical;
  const tokens = canonical.split(", ");
  $("instructionPresets").querySelectorAll("select").forEach(s => {
    s.value = [...s.options].find(o => tokens.includes(o.value))?.value || "";
  });
  return true;
}
// Read the controls the user can actually see; the hidden canonical textarea
// is not the source of truth for a preset-based model.
function currentInstruction(p = profile(), c = cfg) {
  if (!instructionVisible(p,c)) return "";
  const groups = presetGroups(p);
  const raw = groups.length
    ? [...$("instructionPresets").querySelectorAll("select")].map(s=>s.value).filter(Boolean).join(", ")
    : $("instructions").value;
  return canonicalInstruction(p, raw);
}
function routeFor(job) {
  const p=state.profiles?.[job.model] || {};
  let task = p.task;
  if (p.family === "zonos3_small") task = job.design || zonosAuto(p,job) ? "tts" : "clon";
  else if (p.tts_only || p.adaptive_design) task="tts";
  else if (job.design) task="vdes";
  else if (["cosyvoice3","index_tts2"].includes(p.family) && String(job.instructions||"").trim()) task="tts";
  return job.model + ":" + task;
}
function requireInstructions(instructions) {
  if (instructions === null || (cfg.design && !instructions)) {
    toast(t("Faltan las instrucciones de voz."));
    focusInstructions();
    return false;
  }
  return true;
}
function focusInstructions() {
  const selector = $("instructionPresets").querySelector("select");
  (selector && !$("instructionPresets").hidden ? selector : $("instructions")).focus();
}
function refreshInstructionControls(p) {
  const field = $("instructions"), box = $("instructionPresets"), groups = presetGroups(p);
  const next = groups.length ? p.family : "";
  if (next !== instructionPresetKey) {
    if (instructionPresetKey) instructionPresetDrafts.set(instructionPresetKey, field.value);
    else freeInstructionDraft = field.value;
    field.value = next ? instructionPresetDrafts.get(next) || "" : freeInstructionDraft;
    instructionPresetKey = next;
  }
  field.hidden = !!next; box.hidden = !next; box.replaceChildren();
  box.classList.toggle("omnivoice-grid", p.family === "omnivoice");
  $("instructionsBox").classList.toggle("preset-instructions", !!next);
  if (!next) return;
  const canonical = canonicalInstruction(p, field.value); field.value = canonical ?? "";
  const change = () => field.value = [...box.querySelectorAll("select")].map(s => s.value).filter(Boolean).join(", ");
  groups.forEach((g, i) => {
    const sel = document.createElement("select"); sel.id = "instructionPreset" + i;
    sel.setAttribute("aria-label", t("Estilos predefinidos") + " · " + g.label);
    const blank = document.createElement("option"); blank.value=""; blank.textContent=groups.length === 1 ? "—" : "— " + g.label; sel.append(blank);
    g.values.forEach(v => { const o=document.createElement("option"); o.value=v; o.textContent=v; sel.append(o); });
    sel.onchange = change; box.append(sel);
  });
  $("instructionsBox").querySelector("label").htmlFor = "instructionPreset0";
  if (groups.length === 1) $("instructionsBox").querySelector("label").textContent = t("Estilo");
  setInstructionValue(field.value);
}
function compareModelLabels(a, b) {
  return label(a).localeCompare(label(b), "en", { sensitivity: "base", numeric: true }) || a.localeCompare(b, "en");
}
function refreshModels() {
  const installedSorted = [...state.installed].sort(compareModelLabels);
  if (!state.installed.includes(cfg.model))
    cfg.model = installedSorted[0] || "";
  fill(
    "model",
    state.installed.length
      ? installedSorted.map((n) => [n, label(n) + "   ·   " + purpose(n)])
      : [["", t("Descargar modelos") + "…"]],
    cfg.model,
  );
  let p = profile();
  if (p.family === "zonos3_small" && !cfg.disk) {
    cfg.disk = true;
    save();
  } else if (!["fish_drama3","zonos3_small"].includes(p.family) && cfg.disk) {
    cfg.disk = false;
    save();
  }
  if (p.family !== "zonos3_small") cfg.zonosAuto = false;
  else {
    cfg.zonosExpertCache = Math.min(256,Math.max(16,Math.round(Number(cfg.zonosExpertCache)||16)));
    if (cfg.design) cfg.zonosAuto=false;
  }
  if (!p.adaptive_design) cfg.design = p.task === "vdes";
  $("mode").disabled = !p.adaptive_design || !!running;
  $("mode").textContent = t(
    isTTS(p) || zonosAuto(p) ? "Modo TTS" : cfg.design ? "Modo diseño de voz" : "Modo clonación",
  );
  $("mode").className = cfg.design || zonosAuto(p) ? "" : "clone";
  refreshVoice();
  $("instructionsBox").hidden = !instructionVisible(p,cfg);
  if (isTTS(p)) $("instructionsBox").querySelector("label").textContent = t("Instrucciones");
  else $("instructionsBox").querySelector("label").textContent = t("Descripción de voz");
  $("language").closest(".generation-control-group").hidden = !ttsSupports("language", p);
  $("seedMode").closest(".generation-control-group").hidden = !ttsSupports("seed", p);
  const seedSpec = isTTS(p) ? p.tts_primary?.find(o => o.name === "seed") : null;
  $("seed").min = seedSpec?.min ?? 0;
  $("seed").max = seedSpec?.max ?? 2147483647;
  const compact = zonosAuto(p);
  const inlineSeedActions = ["piper-en-us-lessac-medium-orig.gguf","inflect-micro-v2-orig.gguf","phonon-40m-multilingual-q8_0.gguf","phonon-40m-fr-q8_0.gguf","chatterbox-turbo-q8_0.gguf"].includes(cfg.model);
  const oneRow = compact || inlineSeedActions;
  document.querySelector('[data-action="seeds"]').hidden = compact || !ttsSupports("seed", p);
  document.querySelector('[data-action="guide"]').hidden = compact || (isTTS(p) && !p.guide?.custom_tags && !ttsSupports("tags", p));
  const controls = document.querySelector(".generation-controls"), actions=controls.querySelector(".generation-actions"),
    base=$("voiceActions"), enqueueButton=document.querySelector('[data-action="enqueue"]'),
    generateButton=document.querySelector('[data-action="generate"]');
  const actionTarget=oneRow ? actions : base, seedsButton=actions.querySelector('[data-action="seeds"]');
  if (inlineSeedActions) {
    if(enqueueButton.nextElementSibling!==seedsButton || generateButton.previousElementSibling!==seedsButton) {
      actions.insertBefore(enqueueButton,seedsButton);
      actions.append(generateButton);
    }
  } else if (enqueueButton.parentElement!==actionTarget || generateButton.parentElement!==actionTarget || enqueueButton.nextElementSibling!==generateButton) {
    actionTarget.append(enqueueButton,generateButton);
  }
  base.hidden=oneRow;
  controls.classList.toggle("zonos-auto-controls",compact);
  controls.classList.toggle("single-generation-row",oneRow);
  controls.hidden = isTTS(p) && !ttsSupports("language",p) && !ttsSupports("seed",p) &&
    document.querySelector('[data-action="guide"]').hidden;
  const instructionLabel = t(cfg.design ? "Descripción de voz" : "Instrucciones");
  $("instructions").setAttribute("aria-label", instructionLabel);
  $("instructions").placeholder = instructionHint(p) || instructionLabel;
  $("instructionsBox").querySelector("label").htmlFor = "instructions";
  refreshInstructionControls(p);
  let langs = langsFor(cfg.model);
  if (!langs.includes(cfg.language))
    cfg.language = langs.includes(systemLang)
      ? systemLang
      : langs.includes("en")
        ? "en"
        : langs[0] || "";
  $("language").disabled = langs.length <= 1 || !p.language_key;
  $("language").textContent =
    langs.length === 1
      ? modelLang(cfg.model,langs[0])
      : p.language_key
        ? modelLang(cfg.model,cfg.language) || "Auto"
        : "Auto";
}
function purpose(n) {
  const p = state.profiles[n];
  return [
    isTTS(p) || p.family==="zonos3_small" ? t("TTS") : "",
    p.voice_ref ? t("Clonación") : "",
    p.adaptive_design || p.task === "vdes" ? t("Diseño de voz") : "",
    p.instructions ? t("Instrucciones") : "",
  ]
    .filter(Boolean)
    .join(" / ");
}
let batch = null, generationProgress = null, stopping = false;
function hardwareText() {
  if (!state.gpu) return "";
  const c = running || cfg;
  const backend = state.profiles?.[c.model]?.cpu === true
    ? "cpu"
    : c.backend === "auto" ? state.gpu.backend : c.backend;
  return state.gpu.name + "   ·   VRAM " + gb(state.gpu.vram) +
    "   ·   RAM +" + gb(state.gpu.shared) + "   ·   " + String(backend || state.gpu.backend).toUpperCase();
}
function blockProgressText() {
  if (running?.op !== "run" || !generationProgress) return "";
  const {part, total, start} = generationProgress;
  return t(total > 1 ? "Generando {part}/{total}: {time}" : "Generando: {time}")
    .replace("{part}", part).replace("{total}", total)
    .replace("{time}", timeText(Math.max(0, performance.now() - start)));
}
function updateHardware() {
  const base = hardwareText(), progress = blockProgressText();
  const text = progress ? "   ·   " + progress : "";
  if ($("hardwareBase").textContent !== base) $("hardwareBase").textContent = base;
  if ($("generationProgress").textContent !== text) $("generationProgress").textContent = text;
}
function timeText(ms) {
  const seconds = Math.floor(ms / 1000);
  return [
    Math.floor(seconds / 3600),
    Math.floor(seconds / 60) % 60,
    seconds % 60,
  ]
    .map((x) => String(x).padStart(2, "0"))
    .join(":");
}
function generationTimeText() {
  if (!batch || running?.op !== "run") return "";
  const part = batch.completed + 1,
    total = part + queue.length;
  const duration = timeText(performance.now() - batch.start);
  const format =
    total > 1 ? t("Generando {part}/{total}: {time}") : t("Generando: {time}");
  return format
    .replace("{part}", part)
    .replace("{total}", total)
    .replace(
      "{time}",
      total > 1 ? t("Tiempo total") + " " + duration : duration,
    );
}
function updateTimer() {
  updateHardware();
  if (dialog === "queue" && $("queueTime"))
    $("queueTime").textContent = generationTimeText();
}
setInterval(updateTimer, 250);
function updateGenerateAvailability() {
  const generate = document.querySelector('[data-action="generate"]');
  const starting = !online && !!running && !stopping;
  generate.disabled = starting || stopping || running?.op === "start" || !!running?.discard ||
    (running?.op !== "run" && !queue.length && !$("script").value.trim());
}
function status() {
  $("queue").disabled = running?.op !== "run" && !queue.length;
  $("model").disabled = !!running;
  $("mode").disabled = !!running || !profile().adaptive_design;
  $("status").textContent = online
    ? t("Servidor encendido") + (activeModel ? ": " + label(activeModel) : "")
    : running
      ? "…"
      : t("Servidor apagado");
  $("status").title = $("status").textContent;
  $("status").className = online ? "on" : "";
  const starting = !online && !!running && !stopping;
  $("power").textContent = t(starting
    ? "Iniciando servidor…"
    : online ? "Apagar servidor" : "Iniciar servidor");
  $("power").classList.toggle("danger", online);
  $("power").disabled = starting || stopping;
  $("queue").textContent = t("Ver cola") + " · " + queue.length;
  const generate = document.querySelector('[data-action="generate"]');
  const generating = running?.op === "run";
  generate.textContent = t(generating ? "Cancelar" : "Generar");
  generate.classList.toggle("primary", !generating);
  generate.classList.toggle("danger", generating);
  updateGenerateAvailability();
  explainControl({target:generate});
  updateTimer();
  if (dialog === "queue") {
    if (running?.op !== "run" && !queue.length) closeModal(false);
    else queueDialog();
  }
}
function choose(n, force = false) {
  if (running || !state.installed.includes(n)) {
    refreshModels();
    if (running) toast(t("Ver cola"));
    return;
  }
  cfg.model = n;
  cfg.language = "";
  cfg.design = false;
  cfg.zonosAuto = false;
  refreshModels();
  save();
  if (!running && (online || force)) start();
  else warnModelMemory(n);
}
function start() {
  if (!cfg.model) return modelsDialog();
  if (!running) {
    warnModelMemory(cfg.model);
    running = { ...jobConfig(), op: "start" };
    online = false;
    send("start", running);
    status();
  }
}
// TTS settings belong to the selected model; never overwrite cloning/design defaults.
const ttsGenerationKeys = ["temperature", "top_p", "top_k", "max_tokens", "repetition_penalty", "steps", "guidance"];
function ttsValue(key, def) {
  return cfg.ttsSettings?.[cfg.model]?.[key] ?? def;
}
function setTtsValue(key, value) {
  cfg.ttsSettings ??= {};
  cfg.ttsSettings[cfg.model] ??= {};
  if (value === undefined) delete cfg.ttsSettings[cfg.model][key];
  else cfg.ttsSettings[cfg.model][key] = value;
}
function normalizeTokenLimit(value, spec) {
  let n = Number(value);
  if (!Number.isFinite(n)) n = spec.default;
  n = Math.round(n);
  if (spec.auto !== undefined && n === spec.auto) return spec.auto;
  return Math.min(spec.max, Math.max(Math.max(1,spec.min), n));
}
function selectedTokenLimit(p = profile()) {
  const spec = p.token_limit;
  if (!spec) return undefined;
  const saved = cfg.tokenLimits?.[cfg.model] ?? (isTTS(p) ? ttsValue("max_tokens",spec.default) : spec.default);
  return normalizeTokenLimit(saved, spec);
}
function setTokenLimit(value, p = profile()) {
  cfg.tokenLimits ??= {};
  cfg.tokenLimits[cfg.model] = normalizeTokenLimit(value,p.token_limit);
  save();
  return cfg.tokenLimits[cfg.model];
}
function stepTokenLimit(delta,p=profile(),raw=selectedTokenLimit(p)) {
  const spec=p.token_limit, value=normalizeTokenLimit(raw,spec);
  if (delta>0 && spec.auto!==undefined && value===spec.auto)
    return setTokenLimit(Math.min(spec.max,Math.max(128,spec.min)),p);
  return setTokenLimit(value+delta*128,p);
}
function jobConfig() {
  const p = profile(), job = {...cfg};
  job.instructions = currentInstruction(p,cfg) ?? "";
  delete job.ttsSettings;
  delete job.tokenLimits;
  delete job.speakerChoices;
  const limit=selectedTokenLimit(p);
  if (limit!==undefined) job.max_tokens=limit;
  else delete job.max_tokens;
  delete job.chunk;
  delete job.blockPreference;
  // New jobs carry an explicit mode. Existing saved jobs are not rewritten.
  job.splitMode = !cfg.design && !zonosAuto(p) && !isTTS(p) ? cfg.splitMode : "none";
  job.pause = 0;
  job.memoryTrim = cfg.memoryTrimByModel?.[cfg.model] ?? (p.family==="zonos3_small");
  delete job.memoryTrimByModel;
  if (p.family!=="zonos3_small") delete job.zonosAuto;
  if (zonosAuto(p)) {job.design=false;delete job.voice;job.instructions="";return job;}
  if (!isTTS(p)) return job;
  job.design = false;
  delete job.voice;
  if (!ttsSupports("speaker_id", p)) delete job.speaker_id;
  if (!ttsSupports("language", p)) delete job.language;
  if (!ttsSupports("seed", p)) {delete job.seed; delete job.seedMode;}
  for (const k of ttsGenerationKeys) {
    if (k==="max_tokens") continue;
    const value = ttsValue(k, p.tts_defaults?.[k]);
    if (ttsSupports(k, p) && value !== undefined) job[k] = value;
    else delete job[k];
  }
  job.tts_options = Object.fromEntries((p.tts_options || [])
    .map(o => [o.name, ttsValue("tts_" + o.name, o.default)])
    .filter(([,value]) => value !== undefined && value !== null && value !== ""));
  return job;
}
let pendingSaveFolder = null;
function chooseSaveDestination(file = "") {
  if (pendingSaveFolder) return;
  pendingSaveFolder = { file, fromSettings: dialog === "settings" };
  send("chooseSaveFolder", {folder: cfg.saveFolder || ""});
}
function saveAudio() {
  if (!selected) return;
  if (cfg.saveFolder) return send("save", {file: selected, folder: cfg.saveFolder});
  const file = selected;
  pop("saveFolder", "Carpeta predeterminada para guardar audios",
    '<p class="save-folder-hint">' + esc(t("Puedes cambiar esta carpeta en Opciones avanzadas.")) + '</p>' +
    '<div class="row save-folder-actions">' + button("Cancelar", "closeModal()") +
    '<button id="chooseDefaultSaveFolder" class="primary">' + esc(t("Cambiar carpeta")) + '</button></div>');
  $("chooseDefaultSaveFolder").onclick = () => chooseSaveDestination(file);
}
// Each queued job owns its voice reference; never silently substitute a different voice.
function jobNeedsVoice(job) {
  const p = state.profiles?.[job.model];
  return !job.design && !zonosAuto(p,job) && !isTTS(p) && p?.voice_ref === true;
}
function jobVoiceChoices(job) {
  const p = state.profiles?.[job.model];
  return voices.filter(v => v.file && (p?.ref_text_required !== true || String(v.text || "").trim()));
}
function validJobVoice(job, voice = job.voice) {
  return !jobNeedsVoice(job) || jobVoiceChoices(job).some(v => v.file === voice);
}
let lastJob = 0;
function enqueue(go, forced) {
  if (!cfg.model) return modelsDialog();
  let text = $("script").value.trim(),
    instructions = currentInstruction();
  if (!text) return $("script").focus();
  if (!requireInstructions(instructions)) return;
  if (jobNeedsVoice(cfg)) {
    // The selector is the source of truth for a new job, not a stale saved setting.
    const selectedVoice = $("voice").value;
    if (validJobVoice(cfg, selectedVoice)) cfg.voice = selectedVoice;
    if (!validJobVoice(cfg)) return profilesDialog();
  } else if (needsReference() && !cfg.voice) return profilesDialog();
  const max = +$("seed").max, min = +$("seed").min;
  const random = () => isTTS(profile()) ? crypto.getRandomValues(new Uint32Array(1))[0] % (max + 1) :
    crypto.getRandomValues(new Uint32Array(1))[0] & max;
  let seed = ttsSupports("seed") ?
    Math.max(min, Math.min(max, Math.floor(forced ?? (cfg.seedMode === "random" ? random() : +$("seed").value)))) : undefined;
  const job = {
    ...jobConfig(),
    job: (lastJob = Math.max(lastJob + 1, Date.now() * 1000)),
    seed,
    text,
    instructions,
    op: "run",
  };
  if (go && !running && queue.length) {
    // Generate starts the current editor text first, then processes the saved queue.
    queue.unshift(job);
    batch = null;
  } else {
    queue.push(job);
  }
  cfg.seed = cfg.seedMode === "step" ? (seed + 1) & max : seed;
  $("seed").value = cfg.seed;
  save();
  if (go) paused = false;
  else if (!running) paused = true;
  next();
  if (!go && forced === undefined) toast(t("Agregado a la cola"), 2500, true);
}
function next() {
  persist();
  if (!running && queue.length && !paused && dialog !== "queueEdit") {
    // Old queues can refer to a removed or recreated profile. Keep every job
    // and its settings intact; ask for a replacement before starting inference.
    if (!validJobVoice(queue[0])) {
      paused = true;
      batch = null;
      persist();
      status();
      return editQueuedText(0, true);
    }
    batch ??= { start: performance.now(), completed: 0 };
    running = queue.shift();
    generationProgress = null;
    if (activeModel !== running.model || (activeRoute && activeRoute !== routeFor(running))) online = false;
    send("run", running);
  }
  status();
  maybeSupportPrompt();
  maybeUpdatePrompt();
}
function queueDialog() {
  pop("queue", "Ver cola",
    '<div id="queueTime">' + esc(generationTimeText()) + '</div>' +
    '<div class="queue-items scroll">' +
    [running?.op === "run" ? running : null, ...queue].map((j, i) => {
      if (!j) return "";
      const cancel = button("Cancelar", i
        ? "queue.splice(" + (i - 1) + ",1).forEach(discardParts);persist();status()"
        : "cancelJob()");
      return '<div class="item queue-item"><div class="space">' +
        esc((j.text || j.model).slice(0, 100)) + "<small>" +
        esc(label(j.model)) + (j.seed == null ? "" : " · " + esc(t("Semilla")) + " " + esc(j.seed)) +
        (jobNeedsVoice(j) ? " · " + esc(t("Perfil")) + ": " + esc(j.voice?.replace(/\.wav$/i, "") || "—") +
          (!validJobVoice(j) ? " (" + esc(t("Elegir")) + ")" : "") : "") +
        '</small></div>' + (i ? button("Editar", "editQueuedText(" + (i - 1) + ")") : "") +
        (!i && (!online || stopping) ? cancel.replace("<button ", "<button disabled ") : cancel) +
        "</div>";
    }).join("") + '</div><div class="row queue-actions">' +
    button("Limpiar", "queue.splice(0).forEach(discardParts);persist();closeModal(false);status()") +
    button("Generar", "paused=false;next()", "primary") + "</div>");
}
function editQueuedText(i, resume = false) {
  const job = queue[i];
  if (!job) return;
  const needsVoice = jobNeedsVoice(job);
  const back = () => { queueDialog(); next(); };
  pop("queueEdit", resume ? "Editar perfil" : "Texto",
    '<textarea id="queueEditText" rows="7" aria-label="' + esc(t("Texto")) + '">' +
    esc(job.text || "") + '</textarea>' +
    (needsVoice ? '<label for="queueEditVoice">' + esc(t("Perfil")) + '</label><select id="queueEditVoice" aria-label="' + esc(t("Perfil")) + '"></select>' : "") +
    '<div class="row queue-actions">' +
    button("Cancelar", "closeModal()") +
    '<button id="saveQueueText" class="primary">' + esc(t("Guardar")) + "</button></div>", back);
  const input = $("queueEditText"), voice = $("queueEditVoice");
  if (voice) {
    const choices = jobVoiceChoices(job).map(v => [v.file, v.file.replace(/\.wav$/i, "")]);
    const preferred = validJobVoice(job) ? job.voice : choices.some(v => v[0] === cfg.voice) ? cfg.voice : "";
    fill("queueEditVoice", [["", t("Elegir")], ...choices], preferred);
  }
  const check = () => $("saveQueueText").disabled = !input.value.trim() || (needsVoice && !validJobVoice(job, voice.value));
  input.oninput = check;
  if (voice) voice.onchange = check;
  check();
  if (resume && voice) voice.focus(); else input.focus();
  $("saveQueueText").onclick = () => {
    const text = input.value.trim(), newVoice = voice ? voice.value : job.voice;
    if (!text || !queue.includes(job) || !validJobVoice(job, newVoice)) return;
    if (text !== job.text || (needsVoice && newVoice !== job.voice)) {
      // Cached audio from a different voice must never be joined to this job.
      discardParts(job);
      job.job = lastJob = Math.max(lastJob + 1, Date.now() * 1000);
      job.text = text;
      if (needsVoice) job.voice = newVoice;
      persist();
    }
    if (resume) paused = false;
    closeModal(false);
    back();
  };
}
const size = (n) =>
  state.catalog.models[n].files.reduce((s, f) => s + f.size, 0);
let names = [],
  sort = "name",
  search = "",
  filter = "";
// Cache only a bounded envelope and duration, never a whole WAV in JavaScript.
// The native side persists the same data beside the export metadata, separately.
const waveformMemory = new Map();
const WAVE_MEMORY_LIMIT=64;
function validWaveform(wave) {
  return wave && typeof wave.key==="string" && Number.isFinite(wave.duration) && wave.duration>0 &&
    Array.isArray(wave.peaks) && wave.peaks.length>0 && wave.peaks.length<=2048 &&
    wave.peaks.every(n=>Number.isInteger(n)&&n>=0&&n<=4095);
}
function rememberWaveform(file,wave) {
  if(!validWaveform(wave))return;
  waveformMemory.delete(file);
  waveformMemory.set(file,wave);
  while(waveformMemory.size>WAVE_MEMORY_LIMIT)
    waveformMemory.delete(waveformMemory.keys().next().value);
}
function rememberedWaveform(file) {
  const wave=waveformMemory.get(file);
  const item=files.find(f=>f.file===file);
  if(!wave || (item?.waveformKey && wave.key!==item.waveformKey)){
    waveformMemory.delete(file);
    return null;
  }
  waveformMemory.delete(file);
  waveformMemory.set(file,wave);
  return wave;
}
function waveform(wave,selectionToken) {
  if(selectionToken!==token || !selected || !validWaveform(wave))return;
  showAudioDuration(wave.duration,selectionToken);
  const canvas=$("wave"), ctx=canvas.getContext("2d");
  canvas.width=Math.max(0,Math.floor(canvas.clientWidth*2));
  if(!ctx)return;
  ctx.clearRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle="#ad9aff";
  const peaks=wave.peaks, n=peaks.length, bars=Math.ceil(canvas.width/6);
  for(let i=0;i<bars;i++){
    let h=1;
    const begin=Math.min(n-1,Math.floor(i*n/bars)),
      end=Math.min(n,Math.max(begin+1,Math.ceil((i+1)*n/bars)));
    for(let j=begin;j<end;j++)h=Math.max(h,peaks[j]*76/4095);
    h=Math.min(h,40);
    ctx.fillRect(i*6,42-h,4,h*2);
  }
}
function redrawWaveform(){
  const wave=rememberedWaveform(selected);
  if(wave)waveform(wave,token);
}
window.addEventListener("resize",redrawWaveform);
if(typeof ResizeObserver==="function"){
  const waveObserver=new ResizeObserver(redrawWaveform);
  waveObserver.observe($("visual"));
}
let streamFallbackToken=-1;
let documentImportBusy=false;
function importDocument(op="importDocument",params={}){
  if(documentImportBusy)return false;
  documentImportBusy=true;
  $("loadText").disabled=true;
  send(op,params);
  return true;
}
function acceptDocumentDrop(v){
  const scale=window.devicePixelRatio||1;
  // Native coordinates are physical webview pixels; DOM hit testing uses CSS pixels.
  const target=document.elementFromPoint(v.x/scale,v.y/scale);
  if(target===$("script")&&!$("modal").open&&!$("languageModal").open&&importDocument("importDocumentDrop",{token:v.token}))return;
  send("discardDocumentDrop",{token:v.token});
}
window.receive = (v) => {
  switch (v.event) {
    case "documentDrop":
      acceptDocumentDrop(v);
      break;
    case "documentImport":
      documentImportBusy=false;
      $("loadText").disabled=false;
      if(v.cancelled)break;
      if(typeof v.text==="string"){
        $("script").value=v.text;
        $("script").oninput();
        $("script").focus();
      }else{
        toast(t(v.error==="empty"?"El documento no contiene texto legible.":"No se pudo cargar el documento."));
      }
      break;
    case "init": {
      state = v;
      releaseNotesPending = Array.isArray(v.releaseNotes) && v.releaseNotes.length > 0;
      supportPending = !!v.supportPending;
      dict = v.dict;
      queue = (v.jobs || []).filter(j => j?.op === "run");
      downloads = v.partial || [];
      hold = downloads.length > 0;
      paused = queue.length > 0;
      cfg = {
        backend: "auto",
        threads: v.cpu,

        device: 0,
        steps: 10,
        guidance: 2,
        disk: false,
        prefill: "auto",
        notify: true,
        temperature: 1,
        top_k: 50,
        top_p: 0.95,
        max_tokens: 4096,
        repetition_penalty: 1.1,
        seed: 123456,
        seedMode: "random",
        format: "pcm16",
        gain: 0,
        limit: false,
        voice: "Woman.wav",
        ...v.settings,
        locale: v.locale,
        threads: v.settings.threadsSet ? v.settings.threads : v.cpu,
        splitMode: ["point", "paragraph"].includes(v.settings.splitMode) ? v.settings.splitMode : "none",
        port: v.settings.portPreference ? v.settings.port : v.settings.port || 9876,
      };
      cfg.tokenLimits = cfg.tokenLimits && typeof cfg.tokenLimits === "object" && !Array.isArray(cfg.tokenLimits) ? cfg.tokenLimits : {};
      delete cfg.max_tokens;
      cfg.saveFolder = typeof cfg.saveFolder === "string" ? cfg.saveFolder : "";
      delete cfg.chunk;
      delete cfg.pause;
      delete cfg.blockPreference;
      systemLang = systemLanguage();
      transferStatus();
      $("seedMode").value = cfg.seedMode;
      $("seed").value = cfg.seed;
      library(v.library);
      translate();
      $("script").oninput();
      boot();
      maybeReleaseNotes();
      maybeSupportPrompt();
      checkUpdates(false);
      send("mounted", {
        models: Object.keys(v.profiles).length,
        locale: cfg.locale,
        voices: voices.length,
        model: cfg.model,
      });
      break;
    }
    case "language":
      dict = v.dict;
      translate();
      break;
    case "saveFolder": {
      const pending = pendingSaveFolder;
      pendingSaveFolder = null;
      if (!pending || !v.folder) break;
      cfg.saveFolder = v.folder;
      save();
      if (pending.file) {
        closeModal(false);
        send("save", {file: pending.file, folder: cfg.saveFolder});
      } else if (pending.fromSettings && dialog === "settings") {
        settings(5);
      }
      break;
    }
    case "savedAudio":
      toast(t("Audio guardado") + " · " + v.file);
      break;
    case "picked":
      if (dialog === "profileForm" && micForm && v.form === micForm && micState === "idle" && $("chooseVoice") && $("sourceFile")) $("sourceFile").use(v);
      break;
    case "recording":
      if (dialog === "profileForm" && micForm && v.form === micForm && v.attempt === micAttempt && $("sourceFile"))
        $("sourceFile").recordingEvent?.(v);
      break;
    case "library":
      library(v);
      if (v.created && dialog === "profileForm") {
        selectedProfile = cfg.voice = v.created + ".wav";
        save();
        library();
        closeModal();
      }
      break;
    case "sourceAudio":
      if (dialog !== "profileForm" || v.token !== previewToken || !$("previewSource")) break;
      $("previewSource").disabled = false;
      if (v.error) {
        updatePreview();
        toast(v.error);
        break;
      }
      sample.src = "data:audio/wav;base64," + v.data;
      sample.play().catch(updatePreview);
      break;
    case "waveform": {
      const file=files.find(f=>f.file===v.file);
      // An older request may populate the cache, but never change the selection.
      if(validWaveform(v.wave) && (file && (!file.waveformKey || file.waveformKey===v.wave.key) ||
          v.token===token && v.file===selected)){
        if(file && v.token===token && v.file===selected)file.waveformKey=v.wave.key;
        rememberWaveform(v.file,v.wave);
      }
      if(v.token!==token || v.file!==selected)break;
      if(!validWaveform(v.wave) && !v.wave?.unchanged){
        waveformMemory.delete(v.file);
        $("wave").getContext("2d").clearRect(0,0,$("wave").width,84);
        break;
      }
      const wave=rememberedWaveform(v.file);
      if(wave)waveform(wave,v.token);
      break;
    }
    case "audio": {
      if (v.profile) {
        if (v.token===previewToken && dialog === "profiles" && typeof v.data==="string") {
          sample.src = "data:audio/wav;base64," + v.data;
          sample.play().catch(updatePreview);
        }
        break;
      }
      if (v.token !== token || !selected) break;
      const isStream=typeof v.url==="string" && /^http:\/\/voiceaudio\.localhost\/wav\/\d+$/.test(v.url);
      if(!isStream && typeof v.data!=="string")break;
      const initialPlay=playNext;
      player.onloadedmetadata = () => showAudioDuration(player.duration, v.token);
      // Older WebView2 runtimes may reject custom-protocol media. Fall back once
      // to native Base64 playback, still without recalculating the waveform.
      player.onerror=isStream?()=>{
        if(v.token!==token || streamFallbackToken===v.token || !selected)return;
        streamFallbackToken=v.token;
        player.onerror=null;
        playNext=(initialPlay||playNext||!player.paused)&&!dialog;
        send("play",{file:selected,token,stream:false});
      }:null;
      player.src=isStream?v.url:"data:audio/wav;base64,"+v.data;
      if(playNext && !dialog)player.play().catch(()=>{});
      else playNext=false;
      break;
    }
    case "paste":
      if (editTarget) {
        editTarget.setRangeText(
          v.value,
          editTarget.selectionStart,
          editTarget.selectionEnd,
          "end",
        );
        editTarget.dispatchEvent(new Event("input"));
        editTarget.focus();
      }
      break;
    case "seeds":
      for (let seed of v.seeds) enqueue(false, seed);
      paused = false;
      next();
      break;
    case "ready":
      online = true;
      activeModel = v.model;
      activeRoute = routeFor(running || {...cfg,model:v.model,instructions:currentInstruction() ?? ""});
      status();
      break;
    case "health":
      if (!running && !v.alive) {
        online = false;
        activeRoute = "";
        status();
      }
      break;
    case "progress":
      if (running?.op === "run" && Number.isInteger(v.part) && Number.isInteger(v.total) &&
          v.part >= 1 && v.part <= v.total && Number.isFinite(v.elapsedMs)) {
        generationProgress = {part: v.part, total: v.total, start: performance.now() - Math.max(0, v.elapsedMs)};
        updateTimer();
      }
      break;
    case "wav":
      generationProgress = null;
      updateTimer();
      selected = v.file;
      send("list");
      loadAudio(false);
      playCompletionSound();
      if (v.design && !cfg.tip) {
        cfg.tip = true;
        save();
        pop(
          "tip",
          "Crear perfil",
          "<p>" +
            esc(t("Haz clic derecho en el audio y elige Crear perfil.")) +
            "</p>" +
            button("Aceptar", "closeModal()", "primary"),
        );
      }
      break;
    case "updateCheck":
    case "updateProgress":
    case "updateReady":
    case "updateError":
      receiveUpdate(v);
      break;
    case "support":
      supportClaiming = false;
      supportPending = false;
      supportReady = !!v.show;
      maybeSupportPrompt();
      break;
    case "done":
      if (v.supportPending) supportPending = true;
      online = v.alive;
      if (!online) activeRoute = "";
      if (v.error && running?.op === "run" && !running.discard) {
        queue.unshift(running);
        paused = true;
      }
      if (running?.op === "run" && batch) {
        if (!v.error) batch.completed++;
        if (!queue.length || paused) batch = null;
      }
      const discarded = running?.discard;
      if (discarded) discardParts(running);
      running = null;
      stopping = false;
      generationProgress = null;
      if (v.error && !discarded && v.error !== "Cancelled") toast(v.error);
      next();
      break;
    case "inventory":
      // Concurrent transfers/removals may return inventory snapshots in either order.
      // Apply the result for the affected model only, instead of undoing another operation.
      if (v.model) {
        const installed = new Set(state.installed);
        if (v.installed.includes(v.model)) installed.add(v.model);
        else installed.delete(v.model);
        state.installed = [...installed];
      } else state.installed = v.installed;
      if (v.op === "download") {
        const completedModel=v.model || cancelingActive || down;
        const canceled=completedModel && cancelingDownloads.has(completedModel);
        if (completedModel===cancelingActive) cancelingActive=null;
        if (canceled) cancelingDownloads.delete(completedModel);
        if (!canceled && down && down === completedModel && !v.error && state.installed.includes(completedModel)) {
          downloadNoticeModel = completedModel;
          refreshDownloadNotice();
          playCompletionSound();
        }
        if (down===completedModel) down=null;
        downloads = downloads.filter((n) => !state.installed.includes(n));
      } else if (v.op === "discardDownload" && v.model) {
        cancelingDownloads.delete(v.model);
      }
      refreshModels();
      if (v.error && v.error !== "Cancelled") toast(t(v.error));
      pump();
      break;
    case "bytes":
      if (down && (!v.model || v.model===down) && !cancelingDownloads.has(down)) transferStatus(v);
      break;
    case "error":
      if (v.op === "chooseSaveFolder") pendingSaveFolder = null;
      if (v.op === "save") {
        toast(t("No se pudo guardar {name}:\n{exc}").replace("{name}", v.file || "").replace("{exc}", t("Puedes cambiar esta carpeta en Opciones avanzadas.")));
        break;
      }
      if (dialog === "profileForm" && micState === "idle") {
        if ($("chooseVoice")) $("chooseVoice").disabled = false;
        if ($("recordSource")) $("recordSource").disabled = false;
        if ($("previewSource")) $("previewSource").disabled = !$("sourceFile").textContent;
        $("ref").oninput();
      }
      if (v.error !== "Cancelled") toast(v.error);
      break;
  }
};
document
  .querySelectorAll("[data-action]")
  .forEach((b) => (b.onclick = () => action(b.dataset.action)));
$("power").onclick = () => {
  if ($("power").disabled) return;
  if (!online && !running) return start();
  pop("confirmStop",
      running?.op === "run"
        ? "Hay una generación en curso. ¿Detenerla y apagar el servidor?"
        : "¿Desea detener el servidor?",
      '<div class="row stop-confirm-actions">' +
      button("Cancelar", "closeModal()") +
      '<button class="primary" id="yes">' + esc(t("Aceptar")) + "</button></div>");
  $("yes").onclick = () => {
    closeModal(false);
    if (online || running) action("stop");
  };
};
$("model").onchange = (e) => choose(e.target.value);
$("mode").onclick = () => {
  if (running || !profile().adaptive_design) return;
  if (profile().family==="zonos3_small") {
    if (cfg.zonosAuto) {cfg.zonosAuto=false;cfg.design=false;}
    else if (cfg.design) {cfg.design=false;cfg.zonosAuto=true;}
    else {cfg.design=true;cfg.zonosAuto=false;}
  } else cfg.design = !cfg.design;
  refreshModels();
  save();
};
$("script").oninput = () => {
  $("count").textContent =
    ($("script").value.trim().match(/\S+/g) || []).length + " " + t("Palabras");
  updateGenerateAvailability();
};
$("wave").onclick = (e) => {
  $("wave").focus({ preventScroll: true });
  let p = $("player");
  if (p.duration)
    p.currentTime = (p.duration * e.offsetX) / e.target.clientWidth;
};
for (let k of ["voice", "seed", "seedMode", "locale"])
  $(k).onchange = (e) => {
    if (k === "voice" && isTTS(profile())) {
      cfg.speakerChoices ??= {};
      cfg.speakerChoices[cfg.model] = cfg.speaker_id = e.target.value;
    } else cfg[k] = k === "seed" ? Number(e.target.value) : e.target.value;
    save();
    if (k === "locale") send("language", { locale: cfg.locale });
  };
setInterval(() => {
  if (online && !running) send("heartbeat");
}, 4000);

const player = $("player"),
  sample = new Audio();
let token = 0,
  editTarget = null,
  systemLang = "",
  onDismiss = null;
function systemLanguage() {
  const tag = navigator.language.toLowerCase();
  if (/^ku-(arab|iq|ir)/.test(tag)) return "ckb";
  return tag.split("-")[0] === "kmr" ? "ku" : tag.split("-")[0];
}
function interfaceLanguages() {
  // Native language names are part of each language pack, independent of the
  // current interface language. Keep the list stable while switching locales.
  const arr = Object.entries(state.langs).filter(([,name]) => typeof name === "string" && name.trim());
  fill("locale", arr.sort((a,b) => a[1].localeCompare(b[1], "en")), cfg.locale);
}
function boot() {
  if (selected) loadAudio(false);
  if (!cfg.welcomeV2 || state.missing.length) {
    pop(
      "welcome",
      "Voice AI",
      '<div class="hero"><b>' +
        esc(t("Bienvenido a Voice AI")) +
        "</b><p>" +
        esc(t("Comprobación de dependencias")) +
        " · " +
        (state.missing.length ? "⚠ " + esc(state.missing.join(", ")) : "✓") +
        "</p><p>" +
        esc(
          cfg.model ? label(cfg.model) : t("Descarga un modelo para comenzar."),
        ) +
        "</p>" +
        button("Modelos de voz", "modelsDialog()", "primary") +
        " " +
        button("Aceptar", "closeModal()") +
        "</div>",
    );
    cfg.welcomeV2 = true;
    save();
  } else if (queue.length) queueDialog();
}
let previewToken = 0;
function updatePreview() {
  const button = $("previewSource");
  if (button) button.textContent = t(sample.paused ? "Reproducir" : "Pausar");
}
sample.onplay = sample.onpause = sample.onended = updatePreview;
function stopSample() {
  previewToken++;
  sample.pause();
  sample.removeAttribute("src");
  sample.load();
}
let micFormSerial = 0, micAttemptSerial = 0, micForm = 0, micAttempt = 0, micState = "idle", micTimer = null;
function dismissRecordingForm() {
  clearTimeout(micTimer);
  micTimer = null;
  if (micForm) send("recordClose", {form:micForm});
  micForm = micAttempt = 0;
  micState = "idle";
}
let closing = null;
function pop(name, title, html, back = null) {
  if (micForm) dismissRecordingForm();
  if ($("languageModal").open) dismissLanguages();
  if (closing) {
    closing = null;
    $("modal").inert = false;
    $("modal").close();
  }
  player.pause();
  playNext = false;
  stopSample();
  hideMenu();
  const m = $("modal");
  dialog = name;
  onDismiss = back;
  m.dataset.page = name;
  $("close").hidden = ["confirmStop", "downloads", "confirmDelete", "releaseNotes", "saveFolder"].includes(name);
  $("heading").textContent = t(title);
  $("content").innerHTML = html;
  if (!m.open) m.showModal();
  refreshHelp(m);
}
async function closeModal(back = true) {
  const m = $("modal");
  if (!m.open || closing) return;
  if (micForm) dismissRecordingForm();
  stopSample();
  hideMenu();
  const cb = onDismiss;
  onDismiss = null;
  dialog = "";
  const anim = m.getAnimations?.().find((a) => a.animationName === "enter");
  if (anim && anim.effect.getTiming().duration > 0 && anim.currentTime > 0) {
    closing = anim;
    m.inert = true;
    anim.playbackRate = 2;
    anim.reverse();
    await anim.finished.catch(() => {});
    if (closing !== anim) return;
    closing = null;
    m.inert = false;
  }
  m.close();
  $("toast").hidden = true;
  document.body.append($("toast"));
  if (back && cb) cb();
  maybeReleaseNotes();
  maybeSupportPrompt();
  maybeUpdatePrompt();
}
$("close").onclick = () => closeModal();
$("modal").oncancel = (e) => {
  e.preventDefault();
  closeModal();
};
function ask(title, body, yes, no = null, compact = false) {
  pop(
    compact ? "confirmDelete" : "confirm",
    title,
    "<p>" +
      esc(body) +
      (compact ? '</p><div class="row stop-confirm-actions">' : '</p><div class="row"><span class="space"></span>') +
      button("Cancelar", "closeModal()") +
      '<button class="primary" id="yes">' +
      esc(t("Aceptar")) +
      "</button></div>",
    no,
  );
  $("yes").onclick = () => {
    closeModal(false);
    yes();
  };
}
function refreshVoice() {
  const p = profile(), e = $("voice");
  if (isTTS(p) || zonosAuto(p)) {
    const options = (!zonosAuto(p) && ttsSupports("speaker_id", p) ? p.voices || [] : []).map(v => typeof v === "string" ? [v, v] : [v.id, v.label || v.id]);
    e.hidden = !options.length;
    if (options.length) {
      const stored = cfg.speakerChoices?.[cfg.model];
      const preferred = options.some(([id]) => id === stored) ? stored : p.default_voice;
      fill("voice", options, preferred);
      cfg.speaker_id = e.value;
      e.disabled = false;
    } else {
      fill("voice", [["", t("Voz predeterminada")]], "");
      delete cfg.speaker_id;
      e.disabled = true;
    }
    e.setAttribute("aria-label", t("Voz"));
  } else {
    e.hidden = false;
    delete cfg.speaker_id;
    fill("voice", voices.map(p => [p.file, p.file.slice(0, -4)]), cfg.voice);
    cfg.voice = e.value;
    e.disabled = cfg.design;
    e.setAttribute("aria-label", t("Voz ref."));
  }
  const profilesButton = document.querySelector('[data-action="profiles"]');
  profilesButton.disabled = profilesButton.hidden = isTTS(p) || zonosAuto(p);
}
function library(v) {
  const oldKey=current()?.waveformKey;
  if (v) {
    files = v.files;
    voices = v.voices;
    const existing=new Map(files.map(f=>[f.file,f.waveformKey]));
    for(const [name,wave] of waveformMemory){
      if(!existing.has(name)||(existing.get(name)&&existing.get(name)!==wave.key))
        waveformMemory.delete(name);
    }
  }
  refreshVoice();
  let old = selected;
  if (!files.some((f) => f.file === selected)) selected = files[0]?.file || "";
  $("files").innerHTML =
    files
      .map(
        (f, i) =>
          '<div class="audioRow" data-index="' +
          i +
          '"><button class="listen" title="' +
          esc(t("Reproducir o pausar")) +
          '"></button><div class="space"><strong>' +
          esc(f.file) +
          "</strong><small>" +
          esc(
            [
              f.date && new Date(f.date).toLocaleString(cfg.locale),
              f.model && label(f.model),
              !isTTSAudio(f) || ttsSupports("seed", state.profiles?.[f.model]) && f.seed != null ? "#" + (f.seed ?? "") : "",
            ]
              .filter(Boolean)
              .join("  ·  "),
          ) +
          "</small>" +
          (Number.isFinite(f.seconds) && f.seconds >= 0
            ? '<small class="audio-generation-meta"><span class="audio-generation-time good">' +
              esc(t("Tiempo de generación: {secs} s").replace("{secs}",
                f.seconds.toLocaleString(cfg.locale, {minimumFractionDigits: 1, maximumFractionDigits: 1}))) +
              "</span>" +
              (typeof f.design === "boolean" ? ' · <span class="audio-generation-mode">' +
                esc(t(isTTS(state.profiles?.[f.model]) ? "TTS" : f.design ? "Diseño de voz" : "Clonación")) + "</span>" : "") +
              "</small>" : "") +
          "</div></div>",
      )
      .join("") ||
    '<div class="empty"><b>ıılıılıı</b>' +
      esc(t("Tu biblioteca está vacía")) +
      "</div>";
  markAudio();
  if ((old !== selected || (oldKey && oldKey!==current()?.waveformKey)) && v && state.settings) loadAudio(false);
  if (dialog === "profiles") profilesDialog();
}
function current() {
  return files.find((f) => f.file === selected);
}
function markAudio() {
  document.querySelectorAll(".audioRow").forEach((el, i) => {
    let sel = files[i]?.file === selected;
    el.classList.toggle("sel", sel);
    el.querySelector("button").classList.toggle(
      "playing",
      sel && !player.paused,
    );
  });
  $("fromAudio").hidden = !current()?.design || isTTSAudio(current());
  document
    .querySelectorAll('#fromAudio,[data-action="save"],[data-action="remove"]')
    .forEach((b) => (b.disabled = !selected));
}
function showAudioDuration(seconds, selectionToken) {
  if (selectionToken !== token || !selected || !Number.isFinite(seconds) || seconds < 0) return;
  const el = $("audioDuration");
  el.textContent = timeText(seconds * 1000);
  el.hidden = false;
}
function loadAudio(play) {
  token++;
  player.onloadedmetadata = null;
  player.onerror = null;
  $("audioDuration").hidden = true;
  $("audioDuration").textContent = "";
  player.pause();
  player.removeAttribute("src");
  player.load();
  playNext = play;
  $("cursor").style.left = "0";
  $("wave").getContext("2d").clearRect(0, 0, $("wave").width, 84);
  if (selected) {
    const wave=rememberedWaveform(selected);
    if(wave)waveform(wave,token);
    // A cached hit only asks the native side for a cheap file identity check.
    // Playback is independent; its request contains only an opaque URL token.
    send("waveform",{file:selected,token,knownKey:wave?.key||""});
    send("play", { file: selected, token, stream:true });
  }
}
function selectAudio(i, play) {
  const same = selected === files[i].file;
  selected = files[i].file;
  if (!same || !player.getAttribute("src")) loadAudio(play);
  else if (play) {
    if (player.paused) {playNext=true;player.play().catch(()=>{});}
    else {playNext=false;player.pause();}
  }
  markAudio();
}
$("files").onclick = (e) => {
  const r = e.target.closest(".audioRow");
  if (r) {
    $("files").focus({ preventScroll: true });
    selectAudio(+r.dataset.index, !!e.target.closest(".listen"));
  }
};
function cursor() {
  $("cursor").style.left =
    (player.currentTime / player.duration || 0) * 100 + "%";
  if (!player.paused) requestAnimationFrame(cursor);
}
player.onplay = () => {
  playNext=false;
  markAudio();
  cursor();
};
player.onpause = markAudio;
player.onseeked = () => {
  if (player.paused) cursor();
};
function hideMenu() {
  $("menu").hidden = true;
}
document.addEventListener("pointerdown", (e) => {
  if (!e.target.closest("#menu")) hideMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") hideMenu();
  if (
    (e.code === "Space" || e.key === " ") &&
    !e.altKey &&
    !e.ctrlKey &&
    !e.metaKey &&
    !e.shiftKey &&
    !$("modal").open &&
    $("menu").hidden &&
    e.target.closest("#files,#wave")
  ) {
    e.preventDefault();
    const index = files.findIndex((x) => x.file === selected);
    if (!e.repeat && index >= 0) selectAudio(index, true);
  }
});
window.addEventListener("blur", hideMenu);
document.oncontextmenu = (e) => {
  e.preventDefault();
  hideMenu();
  let actions = [];
  const row = e.target.closest(".audioRow");
  if (row) {
    selectAudio(+row.dataset.index, false);
    let f = current();
    if (f.design && !isTTSAudio(f)) actions.push(["Crear perfil", () => profileForm(f)]);
    actions.push(["Usar texto", () => {
      $("script").value = f.text || ""; $("script").oninput();
    }]);
    if (!isTTSAudio(f) || f.seed != null && ttsSupports("seed", state.profiles?.[f.model]))
      actions.push(["Usar semilla", () => {
        if (f.seed != null && ttsSupports("seed")) {
          $("seed").value = cfg.seed = Number(f.seed);
          $("seedMode").value = cfg.seedMode = "fixed";save();
        }
      }]);
    if (canReuseInstructions(f)) actions.push(["Usar instrucciones", () => {
      if (canReuseInstructions(f)) setInstructionValue(f.instructions);
    }]);
  } else if (["script", "instructions"].includes(e.target.id)) {
    editTarget = e.target;
    actions = [
      [
        "Copiar",
        () =>
          send("copy", {
            value: editTarget.value.slice(
              editTarget.selectionStart,
              editTarget.selectionEnd,
            ),
          }),
      ],
      ["Pegar", () => send("paste")],
    ];
  } else return;
  const m = $("menu");
  m.replaceChildren();
  for (let [k, fn] of actions) {
    let b = document.createElement("button");
    b.dataset.help = {
      "Crear perfil": "create",
      "Usar texto": "reuseText",
      "Usar semilla": "reuseSeed",
      "Usar instrucciones": "reuseInstructions",
      Copiar: "copy",
      Pegar: "paste",
    }[k];
    b.textContent = t(k);
    b.onmousedown = (e) => e.preventDefault();
    b.onclick = () => {
      hideMenu();
      fn();
    };
    m.append(b);
  }
  m.hidden = false;
  m.style.left =
    Math.max(4, Math.min(e.clientX, innerWidth - m.offsetWidth - 8)) + "px";
  m.style.top =
    Math.max(4, Math.min(e.clientY, innerHeight - m.offsetHeight - 8)) + "px";
};
let logTimer;
window.appendLog = (text) => {
  const el = $("logBody");
  const follow = el.scrollHeight - el.scrollTop - el.clientHeight < 36;
  el.textContent = (el.textContent + text).slice(-120000);
  if (follow) el.scrollTop = el.scrollHeight;
};
$("logEnd").onclick = () => {
  $("logBody").scrollTop = $("logBody").scrollHeight;
};
async function toggleConsole() {
  const panel = $("consolePanel");
  if (panel.inert) return;
  if (!panel.hidden) {
    clearInterval(logTimer);
    const anim = panel.getAnimations?.()[0];
    if (anim && anim.currentTime > 0 && anim.effect.getTiming().duration > 0) {
      panel.inert = true;
      anim.playbackRate = 2;
      anim.reverse();
      await anim.finished.catch(() => {});
      panel.inert = false;
    }
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  $("logBody").textContent = "";
  $("logBackend").textContent = hardwareText();
  send("log");
  logTimer = setInterval(() => send("tail"), 350);
}
function profileForm(f) {
  if (isTTSAudio(f)) return;
  let source = f;
  pop(
    "profileForm",
    "Crear perfil",
    '<div class="stack"><label>' +
      esc(t("Nombre")) +
      '</label><input id="newName" maxlength="80"><div class="row profile-reference-label"><label for="ref">' +
      esc(t("Texto ref.")) +
      '</label><small class="space" id="sourceFile" dir="auto"></small>' +
      (f ? "" : '<small id="micStatus" class="good" role="status" aria-live="polite" hidden></small><button id="cancelRecording" hidden>' +
        esc(t("Cancelar")) + '</button>') + '</div>' +
      (f ? '<div id="ref" class="profile-reference-static" dir="auto">' + esc(f.text || "") + '</div>' :
        '<textarea id="ref" rows="4"></textarea>') +
      '<div class="row profile-actions' + (f ? ' profile-actions-direct' : '') + '">' +
      button("Cancelar", "closeModal()") +
      (f ? "" : '<button id="chooseVoice">' +
        esc(t("Seleccionar archivo")) + '</button><button id="recordSource">' +
        esc(t("Grabar")) + '</button><button id="previewSource">' +
        esc(t("Reproducir")) + "</button>") +
      '<button id="make" class="primary">' +
      esc(t("Crear perfil")) +
      "</button></div></div>",
    f ? null : profilesDialog,
  );
  const refText = () => f ? String(f.text || "").trim() : $("ref").value.trim();
  const check = () =>
    ($("make").disabled =
      micState !== "idle" || !source || !$("newName").value.trim() || !refText());
  const display = $("sourceFile");
  if (!f) micForm = ++micFormSerial;
  const preview = $("previewSource");
  if (preview) {
    preview.disabled = !source;
    preview.onclick = () => {
    if (!sample.paused) return sample.pause();
    if (sample.getAttribute("src")) return sample.play().catch(updatePreview);
    preview.disabled = true;
    preview.textContent = "…";
    send("previewSource", {
      external: !!source.external,
      file: source.file,
      form: micForm,
      recordingAttempt: source.recordingAttempt,
      token: ++previewToken,
    });
    };
  }
  display.textContent = display.title = f?.file || "";
  if (preview) display.use = (v, external = true) => {
    stopSample();
    preview.disabled = false;
    updatePreview();
    if (!$("ref").value.trim() || $("ref").value === source?.text)
      $("ref").value = v.text || "";
    source = { ...v, external };
    display.textContent = display.title = v.file;
    check();
  };
  if ($("chooseVoice")) {
    const choose = $("chooseVoice"), record = $("recordSource"), cancelRecord = $("cancelRecording"), micStatus = $("micStatus");
    const form = micForm;
    const setRecordingState = state => {
      micState = state;
      const busy = state !== "idle";
      record.textContent = t(state === "recording" || state === "stopping" ? "Detener" : "Grabar");
      record.disabled = ["starting","stopping","cancelling"].includes(state);
      choose.disabled = busy;
      preview.disabled = busy || !source;
      micStatus.hidden = !busy;
      micStatus.textContent = busy ? t("Grabando...") : "";
      cancelRecord.hidden = !["starting","recording"].includes(state);
      check();
    };
    const stopRecording = () => {
      if (micForm !== form || micState !== "recording") return;
      clearTimeout(micTimer);
      setRecordingState("stopping");
      send("recordStop", {form,attempt:micAttempt});
    };
    record.onclick = () => {
      if (micState === "recording") return stopRecording();
      if (micState !== "idle") return;
      stopSample();
      micAttempt = ++micAttemptSerial;
      setRecordingState("starting");
      send("recordStart", {form,attempt:micAttempt});
    };
    cancelRecord.onclick = () => {
      if (!["starting","recording"].includes(micState)) return;
      clearTimeout(micTimer);
      setRecordingState("cancelling");
      send("recordCancel", {form,attempt:micAttempt});
    };
    display.recordingEvent = v => {
      if (v.status === "started") {
        if (micState !== "starting") return;
        setRecordingState("recording");
        micTimer = setTimeout(stopRecording,300000);
      } else if (v.status === "saved" && micState === "stopping") {
        clearTimeout(micTimer);
        setRecordingState("idle");
        display.use({file:t("Grabación de voz")+".wav",text:"",recordingAttempt:v.attempt},true);
      } else if (v.status === "cancelled" && micState === "cancelling") {
        clearTimeout(micTimer);
        setRecordingState("idle");
      } else if (v.status === "failed" && micState !== "idle") {
        if (micState === "cancelling") return;
        clearTimeout(micTimer);
        setRecordingState("idle");
        toast(t("No se pudo grabar el micrófono. Comprueba el dispositivo y los permisos."));
      }
    };
    choose.onclick = () => {
      if (micState !== "idle") return;
      stopSample();
      preview.disabled = !source;
      updatePreview();
      send("pickVoice",{form});
    };
  }
  $("ref").oninput = $("newName").oninput = check;
  check();
  $("newName").focus();
  $("make").onclick = () => {
    let name = $("newName").value.trim(),
      text = refText();
    if (
      !name ||
      !text ||
      voices.some((x) => x.file.toLowerCase() === (name + ".wav").toLowerCase())
    )
      return toast(t("Escribe el nombre del perfil."));
    stopSample();
    $("make").disabled = true;
    if ($("chooseVoice")) $("chooseVoice").disabled = true;
    if ($("recordSource")) $("recordSource").disabled = true;
    if ($("previewSource")) $("previewSource").disabled = true;
    send(source.external ? "import" : "create", {
      name,
      text,
      file: source.file,
      form: micForm,
      recordingAttempt: source.recordingAttempt,
    });
  };
}
function profilesDialog() {
  if (!voices.some((x) => x.file === selectedProfile))
    selectedProfile = cfg.voice;
  const p = voices.find((v) => v.file === selectedProfile);
  pop(
    "profiles",
    "Perfiles",
    '<div class="stack"><div class="row"><select id="who" class="space" onchange="selectedProfile=this.value;profilesDialog()"></select>' +
      button("Reproducir", "previewVoice()") +
      button("Eliminar", "deleteProfile()", "danger") +
      "</div><label>" +
      esc(t("Texto ref.")) +
      '</label><textarea id="ref" rows="4">' +
      esc(p?.text) +
      '</textarea><div class="row">' +
      button("Crear perfil", "profileForm()") +
      '<span class="space"></span>' +
      button("Guardar", "editProfile()", "primary") +
      "</div></div>",
  );
  fill(
    "who",
    voices.map((v) => [v.file, v.file.slice(0, -4)]),
    selectedProfile,
  );
}
function previewVoice() {
  if (!selectedProfile) return;
  if (!sample.paused) return stopSample();
  send("play", { profile: true, file: selectedProfile, token: ++previewToken });
}
function editProfile() {
  if (!$("ref").value.trim())
    return toast(t("Introduce el texto de referencia."));
  cfg.voice = selectedProfile;
  save();
  send("edit", { profile: true, file: selectedProfile, text: $("ref").value });
  closeModal();
}
function deleteProfile() {
  if (selectedProfile)
    ask(
      "Eliminar",
      selectedProfile,
      () => send("remove", { profile: true, file: selectedProfile }),
      profilesDialog,
    );
}
function discardParts(j) {
  if (j?.job) send("discard", { job: j.job });
}
function cancelJob() {
  if (running && (!online || stopping)) return;
  if (running) running.discard = true;
  action("stop");
}
function action(a) {
  switch (a) {
    case "loadText":
      return importDocument();
    case "models":
      return modelsDialog();
    case "downloads":
      return downloadsDialog();
    case "profiles":
      selectedProfile = cfg.voice;
      return profilesDialog();
    case "settings":
      return settings();
    case "guide":
      if (cfg.model && !zonosAuto()) send("link", { kind: "guide", model: cfg.model });
      return;
    case "queue":
      return queueDialog();
    case "stop":
      if (running && (!online || stopping)) return;
      paused = true;
      stopping = !!running;
      send("stop");
      online = false;
      return status();
    case "generate":
      if (running?.op === "run") return running.discard || !online || stopping ? undefined : cancelJob();
      if (running) return;
      if (!$("script").value.trim() && queue.length) {
        paused = false;
        batch = null;
        return next();
      }
      return enqueue(true);
    case "enqueue":
      return enqueue(false);
    case "clear":
      $("script").value = "";
      setInstructionValue("");
      return $("script").oninput();
    case "seeds":
      if (zonosAuto() || !ttsSupports("seed")) return;
      if (!cfg.model) return modelsDialog();
      if (!$("script").value.trim()) return $("script").focus();
      if (!requireInstructions(currentInstruction())) return;
      if (needsReference() && !cfg.voice) return profilesDialog();
      pop(
        "seeds",
        "Probar semillas",
        '<div class="stack"><label>' +
          esc(t("Cantidad de semillas")) +
          ' · 1–50</label><input type="number" id="runs" min="1" max="50" step="1" value="3" required><div class="row"><span class="space"></span>' +
          button("Cancelar", "closeModal()") +
          button("Probar", "seedRun()", "primary") +
          "</div></div>",
      );
      return;
    case "create":
      if (current()?.design && !isTTSAudio(current())) profileForm(current());
      return;
    case "remove":
    case "removeAll": {
      if (!selected) return;
      const target = selected;
      return ask(
        a === "remove" ? "Eliminar" : "Eliminar todos los audios",
        a === "remove" ? target : files.length + " · " + t("Audios"),
        () => {
          player.pause();
          send(a, { file: target });
        }, null, true
      );
    }
    case "log":
      return toggleConsole();
    case "folder":
      player.pause();
      send(a, { file: selected });
      return;
    case "save":
      player.pause();
      return saveAudio();
  }
}
function seedRun() {
  if (zonosAuto() || !ttsSupports("seed")) return closeModal();
  if (
    !$("script").value.trim() ||
    (cfg.design && !$("instructions").value.trim()) ||
    (needsReference() && !cfg.voice)
  ) {
    closeModal();
    return enqueue(false);
  }
  if (!$("runs").checkValidity()) return;
  send("seeds", {
    count: +$("runs").value,
    text: $("script").value,
    seed: +$("seed").value,
  });
  closeModal();
}

function modelLang(n, code) {
  if (dict.languages?.[code] || !isTTS(state.profiles[n])) return lang(code);
  try {return new Intl.DisplayNames([cfg.locale],{type:"language"}).of(code) || code;} catch {return code;}
}
function langsFor(n) {
  if (!n) return [];
  if (isTTS(state.profiles[n]) && Array.isArray(state.profiles[n].languages))
    return [...state.profiles[n].languages].sort((a,b)=>modelLang(n,a).localeCompare(modelLang(n,b),cfg.locale));
  if (n.startsWith("english-")) return ["en"];
  if (n.startsWith("pocket-tts-")) {
    let code = {
      english: "en",
      spanish: "es",
      german: "de",
      italian: "it",
      french: "fr",
      portuguese: "pt",
      dutch: "nl",
      greek: "el",
    }[n.split("-")[2]];
    if (code) return [code];
  }
  return [
    ...(state.catalog.families[state.profiles[n].family]?.languages || []),
  ].sort((a, b) => lang(a).localeCompare(lang(b), cfg.locale));
}
function instructionHint(p) {
  if (!p.instructions) return "";
  // Model-specific preset identifiers stay in their native engine spelling.
  if (Array.isArray(p.instruction_values) && p.instruction_values.length)
    return t("Instrucciones") + " · " + p.instruction_values.join(" / ");
  if (isTTS(p) && !p.guide?.help && !p.instr_tip) return t("Instrucciones");
  let code = {
    qwen3_tts: "en",
    omnivoice: "en",
    breeze_tts: "en",
    cosyvoice3: "en",
    maya1: "en",
    moss_voicegen: "en",
    voxcpm2: "en",
    fireredtts3: "zh",
    index_tts2: "zh",
    irodori_tts: "ja",
    irodori_tts_v5: "ja",
  }[p.family];
  if (p.family === "fish_drama3")
    return (
      t("Las instrucciones son independientes del idioma del texto.") +
      "  [whispers]  [sighs]  [laughs]"
    );
  return (
    (code ? t("Guía del modelo") + " · " + lang(code) + "   " : "") +
    t(
      p.guide?.help ||
        p.instr_tip ||
        "Idioma de las instrucciones no especificado.",
    )
  );
}
function dismissLanguages() {
  const child = $("languageModal");
  child.close();
  child.inert = false;
  $("languageContent").replaceChildren();
}
async function closeLanguages() {
  const child = $("languageModal");
  if (!child.open || child.inert) return;
  const animation = child
    .getAnimations?.()
    .find((a) => a.animationName === "enter");
  if (
    animation &&
    animation.currentTime > 0 &&
    animation.effect.getTiming().duration > 0
  ) {
    child.inert = true;
    animation.playbackRate = 2;
    animation.reverse();
    await animation.finished.catch(() => {});
    if (!child.inert) return;
  }
  dismissLanguages();
}
$("languageClose").onclick = closeLanguages;
$("languageModal").oncancel = (e) => {
  e.preventDefault();
  closeLanguages();
};
function languages(n, pick) {
  let ls = langsFor(n);
  const html =
    '<div class="stack">' +
    (ls.length > 10 || !pick
      ? '<input id="findLang" placeholder="' + esc(t("Buscar idioma")) + '">'
      : "") +
    '<div id="languageList" class="scroll"></div></div>';
  if (pick) pop("languages", "Idiomas compatibles", html);
  else {
    $("languageContent").innerHTML = html;
    $("languageModal").showModal();
  }
  const render = () => {
    let query = ($("findLang")?.value || "").toLowerCase();
    $("languageList").replaceChildren();
    for (let code of ls.filter((code) =>
      (modelLang(n,code) + " " + code).toLowerCase().includes(query),
    )) {
      let el = document.createElement(pick ? "button" : "span");
      el.textContent = modelLang(n,code) + " · " + code;
      if (pick) {
        el.dataset.help = "language";
        el.className = code === cfg.language ? "soft" : "";
        el.onclick = () => {
          cfg.language = code;
          save();
          closeModal();
          refreshModels();
        };
      }
      $("languageList").append(el);
    }
  };
  if ($("findLang")) {
    $("findLang").oninput = render;
    $("findLang").focus();
  }
  render();
}
$("language").onclick = () => languages(cfg.model, true);
let focusModel = "",
  lastBytes = 0,
  startTime = 0,
  rate = "";
function modelsDialog() {
  pop(
    "models",
    "Modelos de voz",
    '<div class="stack"><div class="row"><input class="space" id="search" oninput="search=this.value;renderModels()" placeholder="' +
      esc(t("Modelo")) +
      '"><select id="filter" onchange="filter=this.value;renderModels()">' +
      opt("", t("Todos")) +
      opt("clone", t("Clonación")) +
      opt("design", t("Diseño de voz")) +
      opt("tts", t("TTS")) +
      opt("local", t("Descargados")) +
      '</select><select id="sort" onchange="sort=this.value;renderModels()">' +
      opt("name", "A → Z") +
      opt("small", "GB ↑") +
      opt("large", "GB ↓") +
      '</select></div><div id="transfers" class="scroll"></div><div id="catalog" class="scroll"></div><div class="row">' +
      button("Repositorio y licencia", "linkTo('repo')") +
      button("Guía del modelo", "linkTo('guide')") +
      '<span class="space"></span><small id="total"></small></div></div>',
  );
  $("search").value = search;
  $("sort").value = sort;
  $("filter").value = filter;
  renderModels();
  transferStatus();
}
function linkTo(kind, n = focusModel) {
  if (n) send("link", { kind, model: n });
}
function modelMemoryWarning(n) {
  const p = state.profiles[n], vram = state.gpu?.vram;
  if (!p || !vram || size(n) <= vram || p.cpu ||
      (cfg.backend === "auto" ? state.gpu.backend : cfg.backend) === "cpu") return "";
  const supportsDisk = ["fish_drama3", "zonos3_small"].includes(p.family);
  const options = supportsDisk ? new Intl.ListFormat(cfg.locale || "es").format(["MoE Disk", "RAM Trim"]) : "RAM Trim";
  let message = t("El modelo supera la memoria de vídeo dedicada y podría no funcionar.") +
    " (" + gb(size(n)) + " / " + gb(vram) + " VRAM).";
  message += "\n\n" + t("Si el modelo no funciona, prueba a activar {options} en {path}. RAM Trim reduce el uso de RAM residente del servidor.")
    .replace("{options}", options).replace("{path}", t("Opciones avanzadas") + " > " + t("Servidor"));
  if (supportsDisk) message += "\nMoE Disk: " + t("El modo de disco usa el SSD para reducir la memoria de vídeo a costa de velocidad.");
  return message;
}
function warnModelMemory(n) {
  const message = modelMemoryWarning(n);
  if (message) toast(message, 10000);
}
function renderModels() {
  names = Object.keys(state.profiles).filter(
    (n) =>
      (n.toLowerCase().includes(search.toLowerCase()) || label(n).toLowerCase().includes(search.toLowerCase())) &&
      (!filter ||
        (filter === "local"
          ? state.installed.includes(n)
          : filter === "clone"
            ? state.profiles[n].voice_ref
            : filter === "tts"
              ? isTTS(state.profiles[n]) || state.profiles[n].family==="zonos3_small"
              : state.profiles[n].adaptive_design ||
                state.profiles[n].task === "vdes")),
  );
  names.sort((a, b) =>
    sort === "name"
      ? compareModelLabels(a, b)
      : (size(a) - size(b)) * (sort === "small" ? 1 : -1) || compareModelLabels(a, b),
  );
  if (!names.includes(focusModel)) focusModel = names[0] || "";
  $("total").textContent =
    names.length + " / " + Object.keys(state.profiles).length;
  $("catalog").innerHTML = names
    .map((n, i) => {
      const p = state.profiles[n],
        ls = langsFor(n),
        local = state.installed.includes(n),
        pending = down === n || downloads.includes(n);
      const warn = modelMemoryWarning(n);
      const main = ["en", "pt", "fr", "ru", "es"].filter((code) =>
        ls.includes(code),
      );
      const top =
        ls.length <= 5 ? ls : [...new Set([...main, ...ls])].slice(0, 5);
      return (
        '<div class="item ' +
        (n === focusModel ? "selected" : "") +
        '" data-item="' +
        i +
        '"><div class="space"><b>' +
        esc(label(n)) +
        '</b> <button class="link" onclick="linkTo(\'license\',names[' +
        i +
        '])">' +
        esc(state.catalog.models[n].license) +
        '</button>' + (state.catalog.models[n].family === "fish_drama3" ? '<small>Built with Fish Audio</small>' : '') +
        '<small class="good">' +
        esc(purpose(n)) +
        "</small><small>" +
        esc(top.map(code=>modelLang(n,code)).join(", ")) +
        (ls.length > 5
          ? ' <button class="link" title="' +
            esc(t("Idiomas compatibles")) +
            '" onclick="languages(names[' +
            i +
            '],false)">+' +
            (ls.length - 5) +
            "</button>"
          : "") +
        '</small></div><span class="' +
        (warn ? "danger" : "") +
        '" title="' +
        esc(
          warn || helpText("size"),
        ) +
        '">' +
        (warn ? "⚠ " : "") +
        gb(size(n)) +
        "</span>" +
        (local
          ? button("Usar modelo", "useModel(" + i + ")", "primary") +
            button("Eliminar", "uninstall(" + i + ")", "danger")
          : pending
            ? button("Cancelar", "cancelDL(" + i + ")")
            : button("Descargar", "download(" + i + ")", "soft")) +
        "</div>"
      );
    })
    .join("");
  $("catalog").onpointerdown = (e) => {
    let row = e.target.closest(".item");
    if (row) {
      focusModel = names[+row.dataset.item];
      $("catalog").querySelector(".selected")?.classList.remove("selected");
      row.classList.add("selected");
    }
  };
}
function useModel(i) {
  if (running) return toast(t("Ver cola"));
  let n = names[i];
  closeModal();
  choose(n, true);
}
function modelRemovalBlocked(n) {
  if (down === n || downloads.includes(n) || cancelingDownloads.has(n)) return "Cola de descargas";
  if (running?.model === n || (running && activeModel === n) ||
      queue.some(j => j.model === n)) return "Ver cola";
  return "";
}
function uninstall(i) {
  const n = names[i];
  if (!n || !state.installed.includes(n)) return;
  const blocked = modelRemovalBlocked(n);
  if (blocked) return toast(t(blocked));
  ask(
    "Eliminar modelo",
    n,
    () => {
      const blocked = modelRemovalBlocked(n);
      if (blocked) {
        modelsDialog();
        return toast(t(blocked));
      }
      if (online && activeModel === n && !running) action("stop");
      send("uninstall", { model: n });
      modelsDialog();
    },
    modelsDialog,
  );
}
function download(i) {
  const n = names[i];
  if (!n || down === n || downloads.includes(n)) return;
  downloads.push(n);
  pump();
  warnModelMemory(n);
}
function pump() {
  if (!hold && !down && !cancelingActive && downloads.length && !cancelingDownloads.has(downloads[0])) {
    down = downloads.shift();
    percent = 0;
    lastBytes = 0;
    rate = "";
    startTime = performance.now();
    send("download", { model: down });
  }
  if (dialog === "models") renderModels();
  transferStatus();
}
function downloadsDialog() {
  pop("downloads", "Cola de descargas",
      '<div id="downloadQueueCount"></div><div id="transfers" class="scroll"></div>' +
      '<div class="row download-close">' + button("Cerrar", "closeModal()") + '</div>');
  transferStatus();
}
function transferStatus(v) {
  if (v && down) {
    percent = Math.max(percent, Math.floor((100 * v.done) / v.total));
    let d = performance.now() - startTime;
    if (d > 500) {
      rate = (Math.max(0, v.done - lastBytes) / 1000 / d).toFixed(1) + " MB/s";
      lastBytes = v.done;
      startTime = performance.now();
    }
  }
  const jobs = [...new Set([down, ...downloads].filter(Boolean))];
  const footerText = jobs.length
    ? "↓ " + t("Cola de descargas") + " · " + jobs.length + " · " +
      (down ? percent + "% " + rate : t("Reanudar"))
    : "";
  if ($("downloadStatus").textContent !== footerText) $("downloadStatus").textContent=footerText;
  // A progress event must never recreate action buttons. If a packet arrives
  // between pointerdown and pointerup, replacing the button suppresses its click.
  if (v) {
    const detail=percent+"% "+(percent===100?t("Verificar archivos"):rate);
    document.querySelectorAll("#transfers [data-transfer-progress]").forEach(e=>{if(e.value!==percent)e.value=percent;});
    document.querySelectorAll("#transfers [data-transfer-detail]").forEach(e=>{if(e.textContent!==detail)e.textContent=detail;});
    return;
  }
  if (dialog === "downloads") {
    $("downloadQueueCount").textContent = String(jobs.length);
    $("transfers").hidden = !jobs.length;
    $("transfers").innerHTML = jobs.length ?
      '<div class="row download-controls">' +
      button(hold ? "Reanudar" : "Pausar", "toggleTransfers()") + '</div>' +
      jobs.map(n => '<div class="download-item"><span class="transfer-name" title="' + esc(label(n)) + '">' + esc(label(n)) + '</span>' +
        (n === down ? '<progress data-transfer-progress value="' + percent + '" max="100"></progress><small data-transfer-detail>' +
          percent + "% " + esc(percent === 100 ? t("Verificar archivos") : rate) + '</small>' : '<span class="transfer-waiting"></span><span class="transfer-waiting"></span>') +
        button("Cancelar", "cancelByName(" + Object.keys(state.profiles).indexOf(n) + ")") +
        '</div>').join("") : "";
    return;
  }
  if (dialog !== "models") return;
  $("transfers").hidden = !jobs.length;
  if (!jobs.length) return;
  $("transfers").innerHTML =
    '<div class="row"><strong class="space">' +
    esc(t("Cola de descargas")) +
    " · " +
    jobs.length +
    "</strong>" +
    button(hold ? "Reanudar" : "Pausar", "toggleTransfers()") +
    "</div>" +
    jobs
      .map(
        (n) =>
          '<div class="row"><span class="space">' +
          esc(label(n)) +
          "</span>" +
          (n === down
            ? '<progress data-transfer-progress value="' +
              percent +
              '" max="100"></progress><span data-transfer-detail>' +
              percent +
              "% " +
              esc(percent === 100 ? t("Verificar archivos") : rate) + '</span>'
            : "") +
          button(
            "Cancelar",
            "cancelByName(" + Object.keys(state.profiles).indexOf(n) + ")",
          ) +
          "</div>",
      )
      .join("");
}
function toggleTransfers() {
  hold = !hold;
  if (hold && down) {
    if (!downloads.includes(down)) downloads.unshift(down);
    send("pauseDownload");
  }
  pump();
}
function cancelDL(i) {
  cancelByName(Object.keys(state.profiles).indexOf(names[i]));
}
function cancelByName(i) {
  const n = Object.keys(state.profiles)[i];
  if (!n || cancelingDownloads.has(n) || (n!==down && !downloads.includes(n))) return;
  downloads = downloads.filter((v) => v !== n);
  cancelingDownloads.add(n);
  if (n === down) {
    cancelingActive=n;
    down=null;
    percent=0;lastBytes=0;rate="";
    send("cancelDownload",{model:n});
  } else send("discardDownload",{model:n});
  if (!downloads.length) hold = false;
  pump();
  toast(t("Descarga cancelada")+" · "+label(n),2500,true);
}
const fields = [
  [
    ["backend", "Backend", ["auto", "vulkan", "cuda", "hip", "cpu"]],
    ["device", "Dispositivo", 0, 31, 1],
    ["threads", "Hilos de CPU", 1, 256, 1],
    ["port", "Puerto del servidor", 0, 65535, 1],
    ["prefill", "Higgs prefill", ["auto", "exact"]],
    ["memoryTrim", "RAM Trim"],
    ["disk", "MoE disk"],
  ],
  [
    ["temperature", "Temperatura", 0, 2, 0.05],
    ["top_p", "Top P", 0, 1, 0.01],
    ["top_k", "Top K", 1, 512, 1],
    ["max_tokens", "Límite de tokens", 16, 32768, 1],
    ["repetition_penalty", "Repetition penalty", 0.1, 4, 0.05],
    ["steps", "VoxCPM steps", 1, 100, 1],
    ["guidance", "VoxCPM guidance", 0, 10, 0.1],
  ],
  [],
  [
    ["format", "WAV", ["pcm16", "pcm24", "float32"]],
    ["gain", "Ganancia", -36, 24, 0.5],
    ["limit", "Limitador"],
    ["notify", "Sonido fin"],
  ],
];
const UPDATE_INTERVAL_MS = 60_000;
let updateState = { status: "idle", version: "", size: 0, percent: 0, notes: null, noticeDismissed: false, polling: false, previous: "idle" };
setInterval(() => { if (state.instance === 1) checkUpdates(false); }, UPDATE_INTERVAL_MS);
function updateSize(n) {
  return n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : (n / 1e6).toFixed(2) + " MB";
}
function updateMessage() {
  const s = updateState;
  switch (s.status) {
    case "checking": return t("Comprobando actualizaciones…");
    case "current": return t("Voice AI está actualizado.");
    case "available": return t("Actualización disponible") + " · " + s.version + " · " + updateSize(s.size);
    case "incompatible": return t("No hay una actualización incremental compatible con esta versión.") + " · " + s.version;
    case "downloading": return t("Descargando actualización…") + " " + s.percent + "%";
    case "ready": return t("Actualización verificada") + " · " + s.version;
    case "installing": return t("Reinicia Voice AI para instalar la actualización.");
    case "error": return t("No se pudo comprobar si hay actualizaciones.");
    case "download_error": return t("No se pudo descargar o verificar la actualización.");
  }
  return "";
}
function updateButton(key,action,help,style="") {
  return '<button class="'+style+'" data-help="'+help+'" onclick="'+action+'">'+esc(t(key))+'</button>';
}
function updateSection() {
  const busy = updateState.polling || ["checking", "downloading", "installing"].includes(updateState.status);
  return '<div class="update-section"><button id="checkUpdates" data-help="checkUpdates" onclick="checkUpdates(true)" '+(busy?'disabled':'')+'>'+
    esc(t("Buscar actualizaciones"))+'</button><small id="updateStatus" aria-live="polite">'+esc(updateMessage())+'</small></div>';
}
function playCompletionSound() {
  if (cfg.notify && state.notification)
    new Audio("data:audio/wav;base64," + state.notification).play().catch(() => {});
}
function refreshDownloadNotice() {
  const notice = $("modelDownloadNotice");
  if (!notice) return;
  notice.hidden = !downloadNoticeModel;
  if (!downloadNoticeModel) return;
  $("modelDownloadTitle").textContent = t("Descarga completada");
  $("modelDownloadName").textContent = label(downloadNoticeModel);
  $("dismissModelDownloadNotice").setAttribute("aria-label", t("Cerrar"));
}
function dismissModelDownloadNotice() {
  downloadNoticeModel = "";
  refreshDownloadNotice();
}
function refreshUpdateBanner() {
  const notice = $("updateNotice");
  if (!notice) return;
  const s = updateState, action = $("updateNoticeAction");
  notice.hidden = s.noticeDismissed || !["available", "incompatible", "downloading", "ready", "installing"].includes(s.status);
  if (notice.hidden) return;
  const title = t(s.status === "ready" || s.status === "installing" ? "Actualización verificada" : "Nueva actualización detectada");
  const version = s.status === "downloading" ? updateMessage() : s.version + (s.size ? "  ·  " + updateSize(s.size) : "");
  if ($("updateNoticeTitle").textContent !== title) $("updateNoticeTitle").textContent = title;
  if ($("updateNoticeVersion").textContent !== version) $("updateNoticeVersion").textContent = version;
  action.textContent = t(s.status === "ready" || s.status === "installing" ? "Reiniciar e instalar" : s.status === "incompatible" ? "Ver releases" : "Actualizar aplicación");
  action.dataset.help = s.status === "ready" || s.status === "installing" ? "installUpdate" : s.status === "incompatible" ? "updatePage" : "updateNow";
  action.disabled = s.polling || s.status === "installing";
  explainControl({target:action});
  const dismiss = $("dismissUpdateNotice");
  dismiss.setAttribute("aria-label", t("Cerrar"));
  explainControl({target:dismiss});
}
function dismissUpdateNotice() {
  updateState.noticeDismissed = true;
  $("updateNotice").hidden = true;
}
function refreshUpdateStatus() {
  if ($("updateStatus")) $("updateStatus").textContent = updateMessage();
  if ($("checkUpdates")) $("checkUpdates").disabled = updateState.polling || ["checking","downloading","installing"].includes(updateState.status);
  if ($("updateProgressText")) $("updateProgressText").textContent = updateMessage();
  if ($("updateProgressBar")) $("updateProgressBar").value = updateState.percent;
  refreshUpdateBanner();
}
function checkUpdates(manual) {
  if (updateState.polling || ["checking","downloading","installing"].includes(updateState.status)) return;
  if (manual && ["available","ready","incompatible"].includes(updateState.status)) return openUpdateDialog();
  if (!manual && dialog === "update" && $("modal").open) return;
  updateState.previous = updateState.status;
  updateState.polling = true;
  if (manual || !["available","ready","incompatible"].includes(updateState.status)) updateState.status = "checking";
  refreshUpdateStatus();
  send("updateCheck", {manual});
}
function updatePreviewNotes() {
  const notes=updateState.notes;
  const valid=a=>Array.isArray(a)&&a.length>0&&a.every(x=>typeof x==="string"&&x.trim());
  const localized=notes?.[cfg.locale];
  const entries=valid(localized)?localized:notes?.en;
  if(!valid(entries))return "";
  return '<h3 class="update-preview-heading">'+esc(t("Registro de cambios"))+
    (!valid(localized)&&cfg.locale!=="en"?' (English)':'')+'</h3><ul class="update-preview-list">'+
    entries.map(note=>'<li>'+esc(note)+'</li>').join("")+'</ul>';
}
function openUpdateDialog() {
  const s = updateState;
  let title="Actualización disponible", body='<div class="update-dialog"><p><b>'+esc(t("Versión disponible"))+': '+esc(s.version)+'</b></p>';
  if (s.status === "available") {
    body += '<p>'+esc(t("Tamaño de descarga"))+': '+esc(updateSize(s.size))+'</p>'+updatePreviewNotes()+'<div class="row">' +
      updateButton("Actualizar ahora","downloadUpdate()","updateNow","primary") +
      button("Más tarde","closeModal()")+'</div>';
  } else if (s.status === "incompatible") {
    body += '<p>'+esc(t("No hay una actualización incremental compatible con esta versión."))+'</p><div class="row">'+
      updateButton("Ver releases","send('updatePage')","updatePage")+button("Más tarde","closeModal()")+'</div>';
  } else if (s.status === "downloading") {
    body += '<p id="updateProgressText" aria-live="polite">'+esc(updateMessage())+'</p><progress id="updateProgressBar" max="100" value="'+s.percent+'"></progress>'+
      button("Cerrar","closeModal()");
  } else if (s.status === "ready" || s.status === "installing") {
    title="Actualización verificada";
    body += '<p>'+esc(t("Reinicia Voice AI para instalar la actualización."))+'</p><div class="row">'+
      updateButton("Reiniciar e instalar","installUpdate()","installUpdate","primary")+button("Más tarde","closeModal()")+'</div>';
  } else return;
  dismissUpdateNotice();
  pop("update",title,body+"</div>");
}
function maybeReleaseNotes() {
  if (!releaseNotesPending || running || $("modal").open || $("languageModal").open || closing) return;
  releaseNotesPending = false;
  pop("releaseNotes", "Registro de cambios",
    '<div class="release-notes-version">' + esc(state.appVersion) + '</div>' +
    '<ul class="release-notes-list">' + state.releaseNotes.map(note => '<li>' + esc(note) + '</li>').join("") + '</ul>' +
    '<div class="row release-notes-close">' + button("Cerrar", "closeModal()", "primary") + '</div>');
}
function maybeUpdatePrompt() {
  refreshUpdateBanner();
}
function downloadUpdate() {
  if (updateState.status !== "available") return;
  updateState.status="downloading";
  updateState.percent=0;
  openUpdateDialog();
  send("updateDownload");
}
function installUpdate() {
  if (updateState.status !== "ready") return;
  if (state.development) return toast(t("La copia de desarrollo no se actualiza automáticamente."));
  if (running || queue.length || down || downloads.length || cancelingDownloads.size)
    return toast(t("Espera a que terminen las tareas y cierra las otras instancias antes de actualizar."));
  updateState.status="installing";
  refreshUpdateStatus();
  send("updateInstall");
}
function receiveUpdate(v) {
  if (v.event==="updateCheck") {
    updateState.polling = false;
    if (v.status === "error" && !v.manual && ["available","ready","incompatible"].includes(updateState.previous)) {
      updateState.status=updateState.previous;
    } else {
      updateState.status=v.status;
      updateState.version=v.version||"";
      updateState.size=+v.size||0;
      updateState.notes=v.status==="available"||v.status==="ready"?v.notes||null:null;
      if (v.manual && !running && ["available","incompatible","ready"].includes(v.status)) openUpdateDialog();
    }
  } else if (v.event==="updateProgress") {
    updateState.percent=Math.max(0,Math.min(100,+v.percent||0));
  } else if (v.event==="updateReady") {
    updateState.status="ready";
    updateState.version=v.version;
    updateState.size=+v.size||updateState.size;
    if (dialog==="update") openUpdateDialog();
    else refreshUpdateBanner();
  } else if (v.event==="updateError") {
    if (v.stage==="download") {
      updateState.status="download_error";
      if (dialog==="update") closeModal();
      toast(t("No se pudo descargar o verificar la actualización."));
    } else {
      updateState.status="ready";
      toast(t(v.stage==="development"?"La copia de desarrollo no se actualiza automáticamente.":v.stage==="busy"?"Espera a que terminen las tareas y cierra las otras instancias antes de actualizar.":"No se pudo iniciar la instalación de la actualización."));
    }
  }
  refreshUpdateStatus();
}

const donationAddress = "0x2f265261e7216a356b9c6eae204f10ace58d66c9";
function donationCards() {
  return '<div class="donation-grid"><div class="about-card"><b>Buy Me a Coffee</b>' +
    '<img class="about-qr" draggable="false" ondragstart="return false" alt="Buy Me a Coffee" src="data:image/png;base64,' +
    esc(state.aboutQr || "") + '">' +
    '<button data-help="coffee" onclick="send(\'coffee\')">Buy Me a Coffee</button></div>' +
    '<div class="about-card"><b>BTC &middot; BNB Smart Chain (BEP-20)</b>' +
    '<code id="donationAddress" dir="ltr">' + donationAddress + '</code>' +
    '<button id="copyDonation" onclick="send(\'copy\',{value:donationAddress})">' +
    esc(t("Copiar")) + '</button></div></div>';
}
function aboutPanel() {
  return '<div class="about-panel"><h2>Voice AI <small>' +
    esc(state.appVersion || "") + '</small></h2>' + updateSection() +
    '<h3 class="about-name">Álvaro Castillo</h3><p>' +
    esc(t("Soy brasileño y me apasionan la clonación de voz y la IA local.")) +
    '</p><h3>' + esc(t("Apoyar el desarrollo")) + '</h3><p>' +
    esc(t("¿Te gusta Voice AI? Tu apoyo me ayuda a seguir mejorando el proyecto. ¡Gracias!")) +
    '</p>' + donationCards() + '</div>';
}
let supportPending = false, supportClaiming = false, supportReady = false;
function maybeSupportPrompt() {
  if (running || $("modal").open || $("languageModal").open || closing) return;
  if (supportReady) {
    supportReady = false;
    pop("support", "Apoyar el desarrollo",
      '<div class="about-panel support-panel"><h3 class="about-name">Álvaro Castillo</h3><p>' +
      esc(t("¿Te gusta Voice AI? Tu apoyo me ayuda a seguir mejorando el proyecto. ¡Gracias!")) +
      '</p>' + donationCards() + button("Cerrar", "closeModal()") + '</div>');
  } else if (supportPending && !supportClaiming) {
    supportClaiming = true;
    send("supportClaim");
  }
}
// Only TTS controls explicitly advertised by the installed model contract are shown.
const ttsOptionLabels = {
  speed: "Velocidad", length_scale: "Duración", duration: "Duración",
  steps: "Pasos", num_inference_steps: "Pasos", guidance_scale: "Guía",
  temperature: "Temperatura", pitch: "Ajuste de tono", rate: "Velocidad",
  variation: "Variación", emotion: "Emoción", pace: "Ritmo",
};
function settingLabel(name) {
  if (name === "duration_variation") return t("Duración") + " · " + t("Variación");
  if (name === "subtalker_temperature") return "Subtalker · " + t("Temperatura");
  if (name === "subtalker_top_k") return "Subtalker · Top K";
  if (name === "subtalker_top_p") return "Subtalker · Top P";
  if (name === "min_tokens") return t("Límite de tokens") + " (min.)";
  return t(ttsOptionLabels[name] || name);
}
function settingsFields(i, p = profile()) {
  const tokenRow = ([key,title,min,max,step]) => key==="max_tokens" && p.token_limit ?
    [key,title,p.token_limit.min,p.token_limit.max,128,p.token_limit] : [key,title,min,max,step];
  if (i===0 && p.family==="zonos3_small") return [...fields[0].slice(0,-2),["zonosExpertCache","MoE Cache (16–256)",16,256,1],...fields[0].slice(-2)];
  if (!isTTS(p)) return i===1 ? fields[i].filter(([key])=>(key!=="max_tokens" || p.token_limit) && !(p.native_sampling && ["temperature","top_k","top_p","repetition_penalty"].includes(key))).map(tokenRow) : fields[i];
  if (i === 0) return fields[i].filter(([key]) => ["backend","device","threads","port","memoryTrim"].includes(key));
  if (i === 2) return [];
  if (i !== 1) return fields[i];
  return [
    ...fields[1].filter(([key]) => ttsSupports(key, p) && (key!=="max_tokens" || p.token_limit)).map(([key,title,min,max,step]) => {
      if (key==="max_tokens") return tokenRow([key,title,min,max,step]);
      const spec = p.tts_primary?.find(o => o.name === key);
      return spec ? [key,title,spec.min ?? "",spec.max ?? "",spec.step ?? (/int/i.test(spec.type) ? 1 : "any"),spec] : [key,title,min,max,step];
    }),
    ...(p.tts_options || []).filter(o => /^[A-Za-z0-9_]+$/.test(o.name)).map(o => {
      const choice = Array.isArray(o.values) && o.values.length;
      const type = choice ? o.values : /bool/i.test(o.type) ? undefined :
        /^(float|double|number|integer|int|f32|f64|i32|i64)$/i.test(o.type) ? (o.min ?? "") : "text";
      return ["tts_" + o.name, o.label || ttsOptionLabels[o.name] || o.name, type, o.max ?? "",
              /^(integer|int|i32|i64)$/i.test(o.type) ? 1 : "any", o];
    }),
  ];
}
function settings(i = 5) {
  const pure = isTTS(profile()), p = profile();
  const tabsAvailable = [5,0,1,2,3,4].filter(j => !pure || j !== 2 && (j !== 1 || settingsFields(1,p).length));
  if (!tabsAvailable.includes(i)) i = 5;
  const tabNames = ["Servidor", "Generación", "Dividir", "Audio", "Acerca de", "General"];
  const tabs = tabsAvailable.map(j => button(tabNames[j], "settings(" + j + ")", i === j ? "soft" : "")).join("");
  if (i === 5) {
    pop("settings", "Opciones avanzadas",
      '<div class="settings"><aside>' + tabs + '</aside><div>' +
      '<div class="save-folder-label">' + esc(t("Carpeta predeterminada para guardar audios")) + '</div>' +
      '<div class="save-folder-row"><div id="saveFolderPath" dir="auto" class="save-folder-path">' +
      esc(cfg.saveFolder || "") + '</div>' +
      button("Cambiar carpeta", "chooseSaveDestination()") +
      '</div></div></div>');
    return;
  }
  if (i === 4) {
    pop("settings", "Opciones avanzadas",
      '<div class="settings"><aside>' + tabs + '</aside><div>' + aboutPanel() + '</div></div>');
    return;
  }
  if (i === 2) {
    const disabled = cfg.design || zonosAuto() ? " disabled" : "";
    pop("settings", "Opciones avanzadas",
      '<div class="settings"><aside>' + tabs + '</aside><div>' +
      '<label>' + esc(t("Por punto")) + '<input id="s_splitPoint" type="checkbox"' + disabled + '></label>' +
      '<label>' + esc(t("Por párrafo")) + '<input id="s_splitParagraph" type="checkbox"' + disabled + '></label>' +
      '<p><small id="splitExplanation" aria-live="polite"></small></p></div></div>');
    const point = $("s_splitPoint"), paragraph = $("s_splitParagraph");
    const refresh = () => {
      const mode = cfg.design || zonosAuto() ? "none" : cfg.splitMode;
      point.checked = mode === "point";
      paragraph.checked = mode === "paragraph";
      $("splitExplanation").textContent = t(mode === "point" ?
        "Cada punto (.) separa una generación. Los audios se unen al final." :
        mode === "paragraph" ?
        "Cada salto de línea separa una generación. Los audios se unen al final." :
        "Sin división: se genera todo el texto de una vez.");
    };
    point.onchange = () => { cfg.splitMode = point.checked ? "point" : "none"; refresh(); save(); };
    paragraph.onchange = () => { cfg.splitMode = paragraph.checked ? "paragraph" : "none"; refresh(); save(); };
    refresh();
    return;
  }
  const shown = settingsFields(i,p);
  pop(
    "settings",
    "Opciones avanzadas",
    '<div class="settings"><aside>' + tabs + "</aside><div>" +
      shown.map(([k, title, type, max, step, spec]) =>
        k === "max_tokens" ?
          '<label>' + esc(t(title)) + '<div class="token-stepper"><input id="s_max_tokens" type="number" min="' +
          esc(type) + '" max="' + esc(max) + '" step="128"><div class="token-stepper-arrows">' +
          '<button type="button" id="tokenUp" data-help="s_max_tokens" aria-label="' + esc(t(title)) + ' +128">▲</button>' +
          '<button type="button" id="tokenDown" data-help="s_max_tokens" aria-label="' + esc(t(title)) + ' -128">▼</button>' +
          '</div>' + (spec.auto !== undefined ? '<button type="button" id="tokenAuto">' + esc(t("Auto")) + '</button>' : '') + '</div></label>' :
        "<label>" + esc(k.startsWith("tts_") && !spec?.label ? settingLabel(spec.name) : t(title)) +
        (Array.isArray(type)
          ? '<select id="s_' + esc(k) + '">' + (spec && spec.default == null ? opt("", "Auto") : "") + type.map(x =>
              typeof x === "object" ? opt(x.value ?? x.id, x.label ?? x.value ?? x.id) : opt(x,x)
            ).join("") + "</select>"
          : type === undefined
            ? '<input id="s_' + esc(k) + '" type="checkbox">'
            : type === "text"
              ? '<input id="s_' + esc(k) + '" type="text" maxlength="200">'
              : '<input id="s_' + esc(k) + '" type="number" min="' + esc(type) + '" max="' +
                esc(max) + '" step="' + esc(step) + '">') + "</label>"
      ).join("") +

      "</div></div>",
  );
  for (let [k, , , , , spec] of shown) {
    let e = $("s_" + k);
    if (k==="max_tokens") {
      const refresh=()=>{
        const v=selectedTokenLimit(p);
        const automatic=spec.auto!==undefined && v===spec.auto;
        e.value=automatic?"":v;
        e.placeholder=automatic?t("Auto"):"";
        if ($("tokenAuto")) {
          $("tokenAuto").classList.toggle("soft",automatic);
          $("tokenAuto").setAttribute("aria-pressed",String(automatic));
        }
        $("tokenUp").disabled=!automatic && v>=spec.max;
        $("tokenDown").disabled=automatic || v<=spec.min;
      };
      const change=(delta)=>{
        stepTokenLimit(delta,p,e.value===""?selectedTokenLimit(p):e.value);refresh();
      };
      $("tokenUp").onclick=()=>change(1);
      $("tokenDown").onclick=()=>change(-1);
      if ($("tokenAuto")) $("tokenAuto").onclick=()=>{setTokenLimit(spec.auto,p);refresh();};
      e.onkeydown=(ev)=>{if(ev.key==="ArrowUp"||ev.key==="ArrowDown"){ev.preventDefault();change(ev.key==="ArrowUp"?1:-1);}};
      e.onchange=()=>{if(e.value!=="")setTokenLimit(Math.max(spec.min,Number(e.value)),p);refresh();};
      refresh();
      continue;
    }
    let prop = e.type === "checkbox" ? "checked" : "value";
    const value = () => k==="memoryTrim" ? (cfg.memoryTrimByModel?.[cfg.model] ?? (p.family==="zonos3_small")) : pure && i === 1 ? ttsValue(k,spec?.default ?? p.tts_defaults?.[k]) : cfg[k];
    e[prop] = value() ?? (e.type === "checkbox" ? false : "");
    if (k === "disk") e.disabled = profile().family !== "fish_drama3"; // ZONOS3 uses mandatory MoE Disk
    if (k === "tts_pace" && p.family === "libra_tts") { e.disabled = !$("instructions").value.trim(); if(e.disabled)e.value=""; }
    if (k === "steps" || k === "guidance")
      e.disabled = !pure && !profile().family?.startsWith("voxcpm");
    e.onchange = () => {
      if (pure && i === 1 && spec && spec.default == null && e.value === "") {
        setTtsValue(k,undefined);save();return;
      }
      if (!e.checkValidity() || e.value === "") {
        e[prop] = value() ?? (e.type === "checkbox" ? false : "");
        return;
      }
      let v = e.type === "number" ? +e.value : e[prop];
      if (spec?.values && e.tagName === "SELECT") {
        const match = spec.values.find(x => String(typeof x === "object" ? x.value ?? x.id : x) === e.value);
        if (match !== undefined) v = typeof match === "object" ? match.value ?? match.id : match;
      }
      if (k==="memoryTrim") {cfg.memoryTrimByModel ??={};cfg.memoryTrimByModel[cfg.model]=!!v;}
      else if (pure && i === 1) setTtsValue(k,v);
      else cfg[k] = v;
      if (k === "port") cfg.portPreference = true;
      if (k === "threads") cfg.threadsSet = true;
      save();
      translate();
    };
  }
}
const translatedHelp = {
  log: "Muestra u oculta la consola con lo que escribe el motor mientras genera.",
  locale:
    "Idioma de la interfaz: cambia los textos y las ayudas de todo el programa.",
  power:
    "Con el servidor encendido el modelo elegido queda cargado entre generaciones.",
  voice:
    "Elige la voz que se va a clonar. El WAV y el texto de referencia cambian solos.",
  who: "Elige la voz que se va a clonar. El WAV y el texto de referencia cambian solos.",
  previewSource: "Escucha o detiene el WAV de referencia.",
  previewVoice: "Escucha o detiene el WAV de referencia.",
  profileForm: "Crea un perfil con su nombre, texto de referencia y WAV.",
  listen:
    "Reproduce o detiene el audio seleccionado. Atajo: barra espaciadora.",
  seed: "Número de la semilla. Cámbialo para obtener otra versión de la voz.",
  language: "Idioma en el que habla la voz (solo para modelos que lo admiten).",
  elapsed:
    "Tiempo de la última generación, o progreso de la que está en curso.",
  close: "Cierra esta ventana.",
  languageClose: "Cierra esta ventana.",
  closeModal: "Cierra esta ventana.",
  runs: "Genera el texto del guion una vez con cada semilla nueva.",
  seedRun: "Genera el texto del guion una vez con cada semilla nueva.",
  s_backend: "Auto elige el motor según la tarjeta. ROCm usa el backend HIP.",
  s_temperature:
    "Aleatoriedad de la voz. Valores bajos: más estable y monótona; altos: más expresiva pero con más riesgo de fallos.",
  s_top_p:
    "Solo se consideran las opciones más probables cuya probabilidad suma este valor (entre 0 y 1).",
  s_top_k: "En cada paso solo se consideran las K opciones más probables.",
  s_max_tokens:
    "Máximo de tokens de audio que se generan en cada bloque. Más tokens permiten audios más largos.",
  s_repetition_penalty:
    "Penalización por repetir. Por encima de 1 evita que la voz se repita o se atasque.",
  s_disk:
    "En modelos MoE compatibles, lee parte de los expertos desde el SSD. Reduce el uso de VRAM y la velocidad de generación.",
  s_steps:
    "Pasos de generación (10 por defecto). Más pasos: más lento y quizá más limpio.",
  s_guidance:
    "Cuánto se sigue el texto y la emoción (2.0 por defecto). Muy alto puede sonar forzado.",
  s_splitPoint: "Cada punto (.) separa una generación. Los audios se unen al final.",
  s_splitParagraph: "Cada salto de línea separa una generación. Los audios se unen al final.",
  settings5: "Carpeta predeterminada para guardar audios",
  s_format:
    "Formato del WAV generado: pcm16 (16 bits), pcm24 (24 bits) o float32.",
  s_prefill:
    "Cómo se usa la voz de referencia: auto lo decide el motor; exact la usa tal cual.",
  folder: "Abre la carpeta de salida en el Explorador.",
  downloadStatus: "Se descarga un modelo a la vez, en el orden de la lista.",
  settings0: "Auto elige el motor según la tarjeta. ROCm usa el backend HIP.",
  settings1:
    "Parámetros del modelo (temperatura, top_p…), hilos y dispositivo.",
  settings2:
    "Divide un texto largo en bloques, los genera por separado y los une en un solo audio.",
  settings3: "Formato, nivel y sonido de aviso del audio generado.",
  settings4: "Apoyar el desarrollo",
};
function helpText(key) {
  if (key === "s_memoryTrim") return "RAM Trim · Windows working set · " + t("El modelo podría no cargar. La memoria compartida depende de la RAM y no equivale a VRAM dedicada.");
  if (key === "s_zonosExpertCache") return "MoE Cache · 16–256 · " + t("El modelo supera la memoria de vídeo dedicada y podría no funcionar.");
  return (
    dict.tips?.[key] ||
    (translatedHelp[key] && t(translatedHelp[key])) ||
    state.englishTips?.[key] ||
    ""
  );
}
const suppressedTooltipSelector = [
  "#power", "#locale", "#model", "#queue", "#script", "#instructions", "#language", "#loadText", "#instructionPresets select",
  "#seedMode", "#seed", "#voice", "#who", "#fromAudio", "#make", "#downloadStatus", "#recordSource", "#cancelRecording",
  '[data-action="settings"]', '[data-action="models"]', '[data-action="clear"]',
  '[data-action="queue"]', '[data-action="guide"]', '[data-action="profiles"]',
  '[data-action="enqueue"]', '[data-action="generate"]', '[data-action="folder"]',
  '[data-action="save"]', '[data-action="remove"]', '[data-action="removeAll"]',
  '[data-action="create"]', '[data-action="downloads"]', '[data-action="log"]',
  'button[onclick^="profileForm("]'
].join(",");
function explainControl(event) {
  const b = event.target.closest(
    "button,select,input,textarea,canvas,.audioRow,.settings label",
  );
  if (!b || !state) return;
  if (b.matches(suppressedTooltipSelector)) {
    b.removeAttribute("title");
    return;
  }
  const command = b.getAttribute("onclick") || "";
  let key = b.dataset.help || b.dataset.action || b.id || command.split("(")[0];
  if (b.id === "downloadStatus") key = b.id;
  if (b.matches(".settings label")) key = b.querySelector("input,select")?.id;
  if (b.matches(".listen")) key = "listen";
  if (b.matches(".audioRow")) key = "audioRow";
  if (key === "power" && (online || running)) key = "powerOff";
  if (key === "generate" && running?.op === "run") key = "cancelJob";
  if (key === "mode" && b.disabled) key = "lockedMode";
  if (key === "language" && b.disabled) key = "singleLanguage";
  if (key === "voice" && b.disabled) key = "disabledVoice";
  if (key === "modelsDialog") key = "models";
  if (key === "toggleTransfers") key = hold ? "resumeDL" : "pauseDL";
  if (key === "cancelByName") key = "cancelDL";
  if (command.startsWith("linkTo"))
    key = command.includes("license")
      ? "license"
      : command.includes("repo")
        ? "repo"
        : "guide";
  if (command.startsWith("settings("))
    key = "settings" + command.match(/\d+/)[0];
  if (command.startsWith("queue.splice"))
    key = command.startsWith("queue.splice(0).") ? "clearQueue" : "dropJob";
  if (command.startsWith("paused=false")) key = "resume";
  let text =
    key === "instructions" ? instructionHint(profile()) : helpText(key);
  if (key === "s_steps" || key === "s_guidance") text = "VoxCPM · " + text;
  if (key === "s_prefill") text = "Higgs · " + text;
  if (key === "language" && b.dataset.help) text += " " + b.textContent;
  if (text) b.title = text;
}
function refreshHelp(root = document) {
  root.querySelectorAll("button,select,input,textarea,canvas,.audioRow,.settings label")
    .forEach(target => explainControl({target}));
}
document.addEventListener("mouseover", explainControl);
document.addEventListener("focusin", explainControl);
send("init", { locale: systemLanguage() });

// File imports are handled by the native drop callback, not browser navigation.
document.addEventListener("dragover",e=>{if(Array.from(e.dataTransfer?.types||[]).includes("Files"))e.preventDefault();});
document.addEventListener("drop",e=>{if(Array.from(e.dataTransfer?.types||[]).includes("Files"))e.preventDefault();});
