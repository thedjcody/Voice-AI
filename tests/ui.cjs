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
  if (locale === "en") {
    if (w.check("UPDATE_INTERVAL_MS")!==60000) throw Error("One minute check");
    w.receive({event:"updateCheck",status:"available",version:"2.0.3",size:4500000,manual:false});
    const banner = w.document.querySelector("#updateNotice");
    if (banner.hidden || w.document.querySelector("#modal").open ||
        !banner.textContent.includes("New update detected") || !banner.textContent.includes("2.0.3") ||
        banner.querySelector("button").textContent !== dict.strings["Actualizar aplicación"]) throw Error("Nonmodal update banner");
    w.check("openUpdateDialog()");
    if (w.document.querySelector("#modal").dataset.page !== "update") throw Error("Banner action");
    w.check("closeModal()");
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
      "closeModal();files=[{file:'test.wav',design:true}];selected='test.wav';player.src='test.wav';library()",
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
    w.check("profileForm(current())");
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
    if (!doc.getElementById("jobTime").textContent.includes("1/50"))
      throw Error("Count");
    w.receive({ event: "done", alive: true });
    let timer = doc.getElementById("jobTime").textContent;
    if (!timer.includes("2/50") || !timer.includes("Tempo total 00:01:02"))
      throw Error(timer);
    for (let i = 1; i < 50; i++) w.receive({ event: "done", alive: true });
    w.check("closeModal();enqueue(true,123)");
    if (doc.getElementById("jobTime").textContent.includes("Tempo total"))
      throw Error("Single run");
  }
  w.close();
}
if (missing.size || packs.length < 101) throw Error([...missing].join(","));
console.log(packs.length, missing.size, [...missing].slice(0, 8));
