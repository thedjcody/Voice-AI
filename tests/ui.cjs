const fs = require("fs"),
  { JSDOM } = require("jsdom");
const src = fs.readFileSync("src/ui.js", "utf8"),
  html = fs.readFileSync("src/index.html", "utf8");
const profiles = require("../assets/profiles.json"),
  catalog = require("../assets/models.json"),
  english = require("../assets/languages/en.json").strings;
const packs = fs.readdirSync("assets/languages").map((n) => n.split(".")[0]);
const langs = Object.fromEntries(packs.map((l) => [l, l]));
let missing = new Set();
for (const locale of packs) {
  const dict = require("../assets/languages/" + locale + ".json");
  const w = new JSDOM(html, {
    runScripts: "outside-only",
    pretendToBeVisual: true,
  }).window;
  const requests = [];
  w.ipc = { postMessage: (msg) => requests.push(JSON.parse(msg)) };
  let plays = 0;
  w.HTMLMediaElement.prototype.play = function () {
    plays++;
    return Promise.resolve();
  };

  w.HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  w.HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  w.HTMLMediaElement.prototype.pause = w.HTMLMediaElement.prototype.load =
    () => {};
  w.HTMLCanvasElement.prototype.getContext = () => ({ clearRect() {} });
  w.eval(src + "\nwindow.check=(s)=>eval(s)");
  w.receive({
    event: "init",
    appVersion: "2.0.0",
    aboutQr: fs.readFileSync("assets/buy-me-a-coffee.png").toString("base64"),
    cpu: 12,
    instance: 1,
    dict,
    langs,
    locale,
    english,
    englishTips: require("../assets/languages/en.json").tips,
    profiles,
    catalog,
    installed: locale === "es" ? [] : ["omnivoice-bf16.gguf"],
    jobs: [],
    settings: {},
    library: { voices: [], files: [] },
    gpu: { backend: "vulkan", name: "Test", vram: 4096 },
    missing: [],
  });
  const voiceLanguage = w.document.getElementById("language");
  const seedInput = w.document.getElementById("seed");
  const guideButton = w.document.querySelector('[data-action="guide"]');
  const seedsButton = w.document.querySelector('[data-action="seeds"]');
  if (voiceLanguage.closest(".generation-controls") !== seedInput.closest(".generation-controls") ||
      !(voiceLanguage.compareDocumentPosition(seedInput) & w.Node.DOCUMENT_POSITION_FOLLOWING) ||
      guideButton.nextElementSibling !== seedsButton)
    throw Error("Voice language and seed controls out of order: " + locale);
  const instructionsElement = w.document.getElementById("instructions");
  const instructionPlaceholder = w.check('instructionHint(profile()) || t(cfg.design ? "Descripción de voz" : "Instrucciones")');
  if (w.document.getElementById("hint") || instructionsElement.placeholder !== instructionPlaceholder)
    throw Error("Voice instructions hint must be inside the textarea: " + locale);
  if (instructionsElement.value !== "") throw Error("Hint must not enter the value: " + locale);
  const statusElement = w.document.getElementById("status");
  const scriptElement = w.document.getElementById("script");
  const countElement = w.document.getElementById("count");
  const activeTestModel = "test-model-with-a-name-longer-than-27-characters.gguf";
  if (!dict.strings["Servidor encendido"])
    throw Error("Missing server on translation: " + locale);
  w.receive({event:"ready",model:activeTestModel});
  const expectedStatus = dict.strings["Servidor encendido"] + ": " + activeTestModel.replace(/\.gguf$/i, "");
  if (statusElement.textContent !== expectedStatus || !statusElement.classList.contains("on"))
    throw Error("Active server status: " + locale);
  w.receive({event:"health",alive:false});
  if (statusElement.textContent !== dict.strings["Servidor apagado"] || statusElement.classList.contains("on"))
    throw Error("Offline server status: " + locale);
  scriptElement.value = "  One two\nthree  ";
  scriptElement.oninput();
  if (countElement.textContent !== "3 " + dict.strings["Palabras"])
    throw Error("Word count without character count: " + locale);
  scriptElement.value = "";
  scriptElement.oninput();
  if (countElement.textContent !== "0 " + dict.strings["Palabras"])
    throw Error("Empty word count: " + locale);
  for (const k of Object.keys(english))
    if (!dict.strings[k] && locale != "es") missing.add(k);
  const canonicalTips = require("../assets/languages/en.json").tips;
  if (Object.keys(canonicalTips).length !== 103) throw Error("English tip keys");
  for (const [key, englishTip] of Object.entries(canonicalTips)) {
    const tip = dict.tips?.[key];
    if (!tip || (locale !== "en" && tip === englishTip) || w.check("helpText("+JSON.stringify(key)+")") !== tip)
      throw Error("Unlocalized tooltip: " + locale + "/" + key);
  }
  w.check("settings(4)");
  const about = w.document.querySelector(".about-panel");
  const updateButton = about.querySelector("#checkUpdates");
  if (!updateButton || updateButton.textContent !== dict.strings["Buscar actualizaciones"] ||
      updateButton.title !== dict.tips.checkUpdates) throw Error("Update control: "+locale);
  w.receive({event:"updateCheck",status:"current",manual:false});
  if (about.querySelector("#updateStatus").textContent !== dict.strings["Voice AI está actualizado."]) throw Error("Update status: "+locale);
  if (!about || !about.textContent.includes("Álvaro Castillo") || about.textContent.includes("thedjcody") ||
      !about.textContent.includes(dict.strings["Soy brasileño y me apasionan la clonación de voz y la IA local."]) ||
      !about.textContent.includes(dict.strings["Apoyar el desarrollo"]) ||
      !about.textContent.includes("2.0.0") ||
      about.querySelector("img").getAttribute("src") !== "data:image/png;base64," + fs.readFileSync("assets/buy-me-a-coffee.png").toString("base64") ||
      about.querySelector("#donationAddress").textContent !== "0x2f265261e7216a356b9c6eae204f10ace58d66c9" ||
      w.document.querySelector(".settings aside button:last-child").textContent !== dict.strings["Acerca de"])
    throw Error("About tab: " + locale);
  for (const [selector, key] of [["#copyDonation","copyDonation"],["[data-help='coffee']","coffee"]]) {
    const el = about.querySelector(selector);
    if (el.title !== dict.tips[key]) throw Error("Localized action tooltip: "+locale+"/"+key);
  }
  for (let i=0;i<4;i++) {
    w.check("settings("+i+")");
    for (const el of w.document.querySelectorAll(".settings input,.settings select"))
      if (!el.title) throw Error("Missing settings tooltip: "+locale+"/"+el.id);
  }
  w.check("settings(4)");
  w.check(w.document.querySelector("#copyDonation").getAttribute("onclick"));
  if (requests.at(-1).op !== "copy" || requests.at(-1).value !== "0x2f265261e7216a356b9c6eae204f10ace58d66c9")
    throw Error("Copy donation address: " + locale);
  w.check(w.document.querySelector("button[data-help='coffee']").getAttribute("onclick"));
  if (requests.at(-1).op !== "coffee") throw Error("Coffee link: " + locale);
  w.check("closeModal()");
  const before= requests.length;
  w.receive({ event: "done", alive: false, supportPending: true });
  if (!requests.slice(before).some(r => r.op === "supportClaim")) throw Error("Missing claim: " + locale);
  w.receive({ event: "support", show: true });
  const prompt = w.document.querySelector(".support-panel");
  if (!prompt || !prompt.textContent.includes(dict.strings["¿Te gusta Voice AI? Tu apoyo me ayuda a seguir mejorando el proyecto. ¡Gracias!"]) ||
      !prompt.querySelector("img") || !prompt.querySelector("#donationAddress") ||
      !prompt.textContent.includes(dict.strings["Cerrar"])) throw Error("Support prompt: " + locale);
  w.check("closeModal()");
  if (w.document.querySelector("#modal").open) throw Error("Support prompt is not dismissible: " + locale);
  if (locale !== "en") {
    w.receive({event:"updateCheck",status:"available",version:"2.0.3",size:4500000,manual:false});
    const notice = w.document.getElementById("updateNotice");
    const dismiss = w.document.getElementById("dismissUpdateNotice");
    if (notice.hidden || dismiss.getAttribute("aria-label") !== dict.strings["Cerrar"] ||
        dismiss.title !== dict.tips.closeModal) throw Error("Localized session notification: "+locale);
    w.check("dismissUpdateNotice()");
    w.receive({event:"updateCheck",status:"available",version:"2.0.3",size:4500000,manual:false});
    if (!notice.hidden) throw Error("Dismissed notice resurfaced: "+locale);
    w.receive({event:"updateCheck",status:"current",manual:false});
  }
  if (locale === "en") {
    if (w.check("UPDATE_INTERVAL_MS")!==60000) throw Error("One minute check");
    w.receive({event:"updateCheck",status:"available",version:"2.0.3",size:4500000,manual:false});
    const banner = w.document.querySelector("#updateNotice");
    if (banner.hidden || w.document.querySelector("#modal").open ||
        !banner.textContent.includes("New update detected") || !banner.textContent.includes("2.0.3") ||
        banner.querySelector("button").textContent !== dict.strings["Actualizar aplicación"]) throw Error("Nonmodal update banner");
    if (banner.querySelector("#dismissUpdateNotice").getAttribute("aria-label") !== dict.strings["Cerrar"])
      throw Error("Localized dismiss button");
    w.check("openUpdateDialog()");
    if (w.document.querySelector("#modal").dataset.page !== "update") throw Error("Banner action");
    w.check("closeModal()");
    w.receive({event:"updateCheck",status:"available",version:"2.0.3",size:4500000,manual:false});
    if (!banner.hidden) throw Error("Deferred banner repeated in same session");
    w.receive({event:"updateCheck",status:"current",manual:false});
    if (!banner.hidden) throw Error("Banner remains after current");
    w.check("settings(4)");
    w.check("checkUpdates(true)");
    if (requests.at(-1).op !== "updateCheck" || !requests.at(-1).manual) throw Error("Manual check");
    w.receive({event:"updateCheck",status:"available",version:"2.0.3",size:4500000,manual:true});
    if (w.document.querySelector("#modal").dataset.page!=="update" || !w.document.querySelector(".update-dialog").textContent.includes("4.50 MB")) throw Error("Incremental offer");
    w.check("downloadUpdate()");
    if (requests.at(-1).op!=="updateDownload") throw Error("Download request");
    w.receive({event:"updateProgress",percent:42});
    if (w.document.querySelector("#updateProgressBar").value!==42) throw Error("Update progress");
    w.receive({event:"updateReady",version:"2.0.3",size:4500000});
    w.check("installUpdate()");
    if (requests.at(-1).op!=="updateInstall") throw Error("Explicit install");
    w.receive({event:"updateError",stage:"busy"});
    w.check("closeModal()");
  }
  if (["pt", "es", "en", "ar", "ckb", "ku"].includes(locale)) {
    const doc = w.document;
    function verifyTips() {
      for (const el of doc.querySelectorAll(
        "button,select,textarea,input,canvas",
      )) {
        if (
          !el.closest("dialog[open]") &&
          (el.closest("dialog") || el.closest("[hidden]"))
        )
          continue;
        el.dispatchEvent(new w.MouseEvent("mouseover", { bubbles: true }));
        if (!el.title || el.title === el.textContent.trim())
          throw Error("Tooltip: " + el.outerHTML.slice(0, 120));
      }
    }
    verifyTips();
    for (let i = 0; i <= 4; i++) {
      w.check("settings(" + i + ")");
      verifyTips();
    }
    const actions = [...doc.querySelectorAll("#audioActions button")].map(
      (b) => b.dataset.action,
    );
    if (
      actions.join() !== "folder,save,remove,removeAll" ||
      doc.querySelector("audio[controls]")
    )
      throw Error("Audio toolbar");
    if (doc.documentElement.dir !== (locale === "ckb" ? "rtl" : "ltr"))
      throw Error("Direction");
    w.check("settings(0)");
    if (doc.querySelector(".settings label:last-of-type input")?.id !== "s_disk")
      throw Error("MoE disk must be the final server option");
    if (doc.getElementById("s_port").value !== "9876")
      throw Error("Default port");
    w.check("profileForm()");
    verifyTips();
    const make = doc.getElementById("make");
    doc.getElementById("newName").value = "Test";
    doc.getElementById("ref").value = "Keep this transcript";
    doc.getElementById("chooseVoice").click();
    if (!make.disabled) throw Error("No file");
    w.receive({ event: "picked", file: "Sample.wav", text: "From file" });
    if (
      make.disabled ||
      doc.getElementById("sourceFile").textContent !== "Sample.wav" ||
      doc.getElementById("ref").value !== "Keep this transcript"
    )
      throw Error("File selection");
    doc.getElementById("previewSource").click();
    const preview = requests.at(-1);
    if (preview.op !== "previewSource" || !preview.external)
      throw Error("External preview");
    w.receive({ event: "sourceAudio", token: preview.token, data: "AAAA" });
    if (plays !== 1) throw Error("Source playback");
    make.click();
    if (!doc.getElementById("modal").open) throw Error("Premature close");
    w.check("toggleConsole()");
    w.appendLog("Example");
    if (doc.getElementById("logBody").textContent !== "Example")
      throw Error("Console");
    w.check("toggleConsole();settings(1)");
    if (doc.getElementById("s_chunk")) throw Error("Generation tab");
    w.check("settings(2)");
    const chunk = doc.getElementById("s_chunk"),
      pause = doc.getElementById("s_pause");
    if (!pause.disabled) throw Error("Pause should be disabled");
    chunk.value = 300;
    chunk.onchange();
    if (pause.disabled) throw Error("Pause should be enabled");
    chunk.value = 0;
    chunk.onchange();
    if (!pause.disabled) throw Error("Pause reset");
    const modal = doc.getElementById("modal");
    let reversed = false;
    modal.getAnimations = () => [
      {
        animationName: "enter",
        currentTime: 450,
        effect: { getTiming: () => ({ duration: 450 }) },
        reverse() {
          reversed = this.playbackRate === 2;
        },
        finished: Promise.resolve(),
      },
    ];
    w.check("closeModal()");
    if (!reversed || !modal.open) throw Error("Exit animation");
    delete modal.getAnimations;
    w.check("modelsDialog()");
    verifyTips();
    if (locale === "pt") {
      w.check("download(names.findIndex(n=>!state.installed.includes(n)))");
      verifyTips();
      w.check("toggleTransfers()");
      if (requests.at(-1).op !== "pauseDownload") throw Error("Pause");
      w.receive({
        event: "inventory",
        op: "download",
        installed: ["omnivoice-bf16.gguf"],
      });
      w.check(
        "cancelByName(Object.keys(state.profiles).indexOf(downloads[0]))",
      );
      if (requests.at(-1).op !== "discardDownload")
        throw Error("Discard paused");
      w.check(
        "download(names.findIndex(n=>!state.installed.includes(n)));cancelByName(Object.keys(state.profiles).indexOf(down))",
      );
      if (requests.at(-1).op !== "cancelDownload") throw Error("Cancel");
      w.receive({
        event: "inventory",
        op: "download",
        installed: ["omnivoice-bf16.gguf"],
      });
    }
    const search = doc.getElementById("search"),
      catalogNode = doc.getElementById("catalog");
    search.value = "omni";
    search.oninput?.();
    catalogNode.scrollTop = 30;
    w.check("languages('omnivoice-bf16.gguf',false)");
    if (
      !modal.open ||
      !doc.getElementById("languageModal").open ||
      !doc.getElementById("languageList").children.length
    )
      throw Error("Nested languages");
    doc.getElementById("languageClose").click();
    if (
      !modal.open ||
      search !== doc.getElementById("search") ||
      catalogNode.scrollTop !== 30 ||
      search.value !== "omni"
    )
      throw Error("Lost catalog state");
    w.check(
      "closeModal();files=[{file:'test.wav',text:'Generated reference transcript',design:true}];selected='test.wav';player.src='test.wav';library()",
    );
    const space = (id) =>
      doc.getElementById(id).dispatchEvent(
        new w.KeyboardEvent("keydown", {
          bubbles: true,
          cancelable: true,
          key: " ",
          code: "Space",
        }),
      );
    space("files");
    space("wave");
    space("script");
    if (plays !== 3) throw Error("Space key");
    // Opening from the profile manager with a selected design must not insert a fourth action.
    w.check("profilesDialog();profileForm()");
    const managerActions = [...doc.getElementById("make").parentElement.querySelectorAll("button")];
    if (managerActions.length !== 4 || managerActions[1].id !== "chooseVoice" ||
        managerActions[2].id !== "previewSource" || managerActions[3].id !== "make" ||
        doc.getElementById("useSelected") ||
        doc.getElementById("sourceFile").textContent !== "" ||
        !doc.getElementById("make").disabled)
      throw Error("Selected audio appeared automatically in profile manager form");
    w.check("profileForm(current())");
    const generatedActions = [...doc.getElementById("make").parentElement.querySelectorAll("button")];
    if (generatedActions.length !== 4 ||
        generatedActions[0].textContent !== dict.strings["Cancelar"] ||
        generatedActions[1].id !== "chooseVoice" ||
        generatedActions[2].id !== "previewSource" ||
        generatedActions[3].id !== "make" ||
        doc.getElementById("useSelected") ||
        doc.getElementById("sourceFile").textContent !== "test.wav" ||
        doc.getElementById("ref").value !== "Generated reference transcript")
      throw Error("Generated profile actions must be Cancel, Choose file, Play, and Create profile");
    doc.getElementById("previewSource").click();
    if (requests.at(-1).external || requests.at(-1).file !== "test.wav")
      throw Error("Generated preview");
    w.check("settings();profilesDialog();queueDialog()");
  }
  if (locale === "pt") {
    w.check(
      "closeModal();document.getElementById('script').value='Hello';document.getElementById('instructions').value='warm';cfg.design=true",
    );
    w.receive({
      event: "seeds",
      seeds: Array.from({ length: 50 }, (_, i) => i),
    });
    w.check(
      "if(!running || queue.length!==49 || new Set([running,...queue].map(j=>j.job)).size!==50) throw Error('queue')",
    );
    const doc = w.document;
    w.check("queueDialog();batch.start-=62000;updateTimer()");
    if (!doc.getElementById("content").textContent.includes("Semente 49"))
      throw Error("Missing seed");
    if (doc.getElementById("now") || doc.getElementById("elapsed") ||
        doc.querySelector('[data-action="generate"]').textContent !== dict.strings["Cancelar"])
      throw Error("Generate must become Cancel with no duplicate row or last time");
    if (!doc.getElementById("queueTime").textContent.includes("1/50"))
      throw Error("Count");
    w.receive({ event: "done", alive: true });
    let timer = doc.getElementById("queueTime").textContent;
    if (!timer.includes("2/50") || !timer.includes("Tempo total 00:01:02"))
      throw Error(timer);
    for (let i = 1; i < 50; i++) w.receive({ event: "done", alive: true });
    w.check("closeModal();enqueue(true,123)");
    if (w.check("generationTimeText()").includes("Tempo total"))
      throw Error("Single run");
    w.receive({event:"done",alive:true});
    // A previous model retained in the paused queue must not hijack Generate.
    w.check("queue=[{model:'old-model.gguf',job:88,op:'run',text:'old'}];paused=true;batch=null;action('generate')");
    if (requests.at(-1).op !== "run" || requests.at(-1).model !== "omnivoice-bf16.gguf" ||
        w.check("queue.length") !== 1 || w.check("queue[0].model") !== "old-model.gguf")
      throw Error("Generate started the old queued model");
    const generate = doc.querySelector('[data-action="generate"]');
    if (generate.textContent !== dict.strings["Cancelar"] || generate.title !== dict.tips.cancelJob)
      throw Error("Cancel control while generating");
    w.receive({event:"done",alive:true});
    if (w.check("running!==null || !paused || queue.length!==1") ||
        generate.textContent !== dict.strings["Generar"] || doc.getElementById("queue").disabled)
      throw Error("Old queue must remain paused, accessible and intact");
    w.check("action('generate');action('generate')");
    if (requests.at(-1).op !== "stop" || !w.check("running.discard"))
      throw Error("Generate button did not cancel current generation");
    w.receive({event:"done",alive:false,error:"Cancelled"});
    if (generate.textContent !== dict.strings["Generar"] || w.check("queue.length") !== 1)
      throw Error("Cancel did not restore Generate and preserve queue");
    // Switching the mode of an adaptive loaded model must not start a new server.
    w.receive({event:"ready",model:"omnivoice-bf16.gguf"});
    const beforeSwitch = requests.length;
    const initialMode = w.check("cfg.design");
    w.check("document.getElementById('mode').click()");
    if (w.check("cfg.design") === initialMode || !w.check("online") ||
        requests.slice(beforeSwitch).some(r => r.op === "start" || r.op === "stop"))
      throw Error("Adaptive mode switch restarted the server");
    w.check("document.getElementById('mode').click()");
    const qwen = "qwen3-tts-12hz-1.7b-voicedesign-q8_0.gguf";
    w.check("state.installed.push("+JSON.stringify(qwen)+");choose("+JSON.stringify(qwen)+",true)");
    if (requests.at(-1).op !== "start" || requests.at(-1).model !== qwen)
      throw Error("Selected Qwen did not start");
    w.check("choose('omnivoice-bf16.gguf',true)");
    if (w.check("cfg.model") !== qwen || !doc.getElementById("model").disabled)
      throw Error("Model changed during server startup");
    w.receive({event:"ready",model:qwen});
    w.receive({event:"done",alive:true});
    w.check("action('generate')");
    if (requests.at(-1).op !== "run" || requests.at(-1).model !== qwen ||
        w.check("queue[0].model") !== "old-model.gguf")
      throw Error("Generation must use selected Qwen even with old queue");
    w.receive({event:"done",alive:true});
  }
  w.close();
}
if (missing.size || packs.length < 101) throw Error([...missing].join(","));
console.log(packs.length, missing.size, [...missing].slice(0, 8));
