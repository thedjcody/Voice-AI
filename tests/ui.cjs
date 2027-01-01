const fs = require("fs"),
  { JSDOM } = require("jsdom");
const src = fs.readFileSync("src/ui.js", "utf8"),
  html = fs.readFileSync("src/index.html", "utf8");
const profiles = require("../assets/profiles.json"),
  catalog = require("../assets/models.json"),
  english = require("../assets/languages/en.json").strings;
const packs = fs.readdirSync("assets/languages").map((n) => n.split(".")[0]);
const langs = Object.fromEntries(packs.map((l) => [l, require("../assets/languages/" + l + ".json").name]));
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
  const nativeNames = [...w.document.getElementById("locale").options];
  if (nativeNames.length !== 101 || nativeNames.some(o => o.textContent !== langs[o.value]))
    throw Error("Native interface language names: "+locale);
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
  // Importing a document affects only the main script field, never the instructions.
  const importModal=w.document.getElementById("modal"), importLanguageModal=w.document.getElementById("languageModal");
  const originalModal=importModal.open, originalLanguageModal=importLanguageModal.open;
  importModal.open=false;importLanguageModal.open=false;
  const loadText=w.document.getElementById("loadText");
  if(loadText.nextElementSibling.id!=="mode"||loadText.textContent!==dict.strings["Cargar texto"])throw Error("Document import control: "+locale);
  scriptElement.value="Original text";
  instructionsElement.value="Voice description";
  loadText.click();
  if(requests.at(-1).op!=="importDocument"||!loadText.disabled)throw Error("Document picker: "+locale);
  w.receive({event:"documentImport",cancelled:true});
  if(scriptElement.value!=="Original text"||loadText.disabled)throw Error("Document cancellation: "+locale);
  loadText.click();
  w.receive({event:"documentImport",error:"empty"});
  if(scriptElement.value!=="Original text"||w.document.getElementById("toast").textContent!==dict.strings["El documento no contiene texto legible."])throw Error("Document error: "+locale);
  w.document.elementFromPoint=()=>instructionsElement;
  w.receive({event:"documentDrop",token:11,x:10,y:10});
  if(requests.at(-1).op!=="discardDocumentDrop")throw Error("Incorrect drop target: "+locale);
  w.document.elementFromPoint=()=>scriptElement;
  w.receive({event:"documentDrop",token:12,x:10,y:10});
  if(requests.at(-1).op!=="importDocumentDrop"||requests.at(-1).token!==12)throw Error("Script drop: "+locale);
  const imported="First paragraph.\n\nSecond paragraph.";
  w.receive({event:"documentImport",text:imported});
  if(scriptElement.value!==imported||instructionsElement.value!=="Voice description"||loadText.disabled)throw Error("Imported text: "+locale);
  scriptElement.value="";instructionsElement.value="";scriptElement.oninput();
  w.document.getElementById("toast").hidden=true;
  importModal.open=originalModal;importLanguageModal.open=originalLanguageModal;

  const activeTestModel = "test-model-with-a-name-longer-than-27-characters.gguf";
  if (!dict.strings["Servidor encendido"])
    throw Error("Missing server on translation: " + locale);
  w.receive({event:"ready",model:activeTestModel});
  const expectedStatus = dict.strings["Servidor encendido"] + ": " + activeTestModel.replace(/\.gguf$/i, "");
  if (statusElement.textContent !== expectedStatus || !statusElement.classList.contains("on"))
    throw Error("Active server status: " + locale);
  // Stopping the server requires explicit confirmation, in every locale.
  const power = w.document.getElementById("power");
  w.check("online=false;running={op:'start',model:'test-model.gguf'};status()");
  if (power.textContent !== dict.strings["Iniciando servidor…"] || power.classList.contains("danger") || !power.disabled ||
      !w.document.querySelector('[data-action="generate"]').disabled)
    throw Error("Starting server label: " + locale);
  const beforeStartStop = requests.filter(r=>r.op==="stop").length;
  power.click();
  w.check("cancelJob();action('stop')");
  if (requests.filter(r=>r.op==="stop").length !== beforeStartStop) throw Error("Server stopped while starting: " + locale);
  w.receive({event:"ready",model:activeTestModel});
  w.check("running=null;status()");
  if (power.textContent !== dict.strings["Apagar servidor"] || !power.classList.contains("danger")) throw Error("Active stop must be red: " + locale);
  const stopCount = () => requests.filter(r=>r.op==="stop").length;
  const stops = stopCount();
  power.click();
  if (stopCount() !== stops || w.document.getElementById("heading").textContent !== dict.strings["¿Desea detener el servidor?"] ||
      w.document.getElementById("modal").dataset.page !== "confirmStop" ||
      !w.document.getElementById("close").hidden ||
      w.document.getElementById("content").querySelector("p") ||
      w.document.querySelectorAll(".stop-confirm-actions button").length !== 2)
    throw Error("Compact stop confirmation: " + locale);
  w.check("closeModal()");
  if (stopCount() !== stops || !w.check("online")) throw Error("Cancel must not stop: " + locale);
  power.click();
  w.document.getElementById("yes").click();
  if (stopCount() !== stops+1 || w.check("online") || power.classList.contains("danger"))
    throw Error("Confirmed stop and reset: " + locale);
  w.receive({event:"ready",model:activeTestModel});
  w.check("running={op:'run',model:'test-model.gguf'};status()");
  power.click();
  if (w.document.getElementById("heading").textContent !== dict.strings["Hay una generación en curso. ¿Detenerla y apagar el servidor?"])
    throw Error("Missing active generation warning: " + locale);
  w.check("closeModal();running=null;status()");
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
  // Generate is disabled only when both the editor and pending queue are empty.
  const generateAvailability=w.document.querySelector('[data-action="generate"]');
  if(!generateAvailability.disabled)throw Error("Empty Generate enabled: "+locale);
  scriptElement.value="   \n  "; scriptElement.oninput();
  if(!generateAvailability.disabled)throw Error("Whitespace enabled Generate: "+locale);
  scriptElement.value="Test";scriptElement.oninput();
  if(generateAvailability.disabled)throw Error("Text did not enable Generate: "+locale);
  scriptElement.value="";scriptElement.oninput();
  w.check("queue=[{op:'run',job:9001,text:'Pending',model:'omnivoice-bf16.gguf'}];status()");
  if(generateAvailability.disabled)throw Error("Pending queue must enable Generate: "+locale);
  w.check("queue=[];running={op:'run',model:'test-model.gguf'};online=true;status()");
  if(generateAvailability.disabled || generateAvailability.textContent!==dict.strings["Cancelar"])throw Error("Active Cancel disabled by empty field: "+locale);
  w.check("running=null;online=false;status()");
  if(!generateAvailability.disabled)throw Error("Empty Generate not restored: "+locale);
  // The footer uses real text-block progress, not the generation queue length.
  w.check("running={op:'run',backend:'cuda'};updateTimer()");
  w.receive({event:"progress",part:1,total:4,elapsedMs:9000});
  const hw = w.document.getElementById("hardware");
  if (!w.document.getElementById("generationProgress").classList.contains("good"))
    throw Error("Progress must be green: " + locale);
  let expected = dict.strings["Generando {part}/{total}: {time}"]
    .replace("{part}",1).replace("{total}",4).replace("{time}","00:00:09");
  if (!hw.textContent.includes("CUDA") || !hw.textContent.includes(expected))
    throw Error("Block progress / backend: " + locale + " " + hw.textContent);
  w.receive({event:"progress",part:2,total:4,elapsedMs:21000});
  if (!hw.textContent.includes(dict.strings["Generando {part}/{total}: {time}"].replace("{part}",2).replace("{total}",4).replace("{time}","00:00:21")))
    throw Error("Next block progress: " + locale);
  w.receive({event:"progress",part:1,total:1,elapsedMs:1000});
  if (!hw.textContent.includes(dict.strings["Generando: {time}"].replace("{time}","00:00:01")))
    throw Error("Single block progress: " + locale);
  w.check("running=null;generationProgress=null;updateTimer()");
  if (hw.textContent.includes("CUDA") || !hw.textContent.includes("VULKAN") || w.check("blockProgressText()"))
    throw Error("Progress cleared / automatic backend: " + locale);
  w.check("library({voices:[],files:[{file:'timed.wav',model:'model.gguf',seconds:9.2,seed:42,design:false,date:'2026-12-28T12:00:00Z'},{file:'design.wav',model:'model.gguf',seconds:5,design:true},{file:'unknown.wav',model:'old.gguf'}]})");
  const rows = w.document.querySelectorAll(".audioRow");
  const generationLine = rows[0].querySelector(".audio-generation-time");
  if (!generationLine || !rows[0].textContent.includes("model") || !rows[0].textContent.includes("#42") ||
      generationLine.textContent !== dict.strings["Tiempo de generación: {secs} s"].replace("{secs}",(9.2).toLocaleString(locale,{minimumFractionDigits:1,maximumFractionDigits:1})) ||
      !generationLine.classList.contains("good") ||
      rows[0].querySelector(".audio-generation-mode")?.textContent !== dict.strings["Clonación"] ||
      rows[1].querySelector(".audio-generation-mode")?.textContent !== dict.strings["Diseño de voz"] ||
      rows[2].querySelector(".audio-generation-time") || rows[2].querySelector(".audio-generation-mode"))
    throw Error("Audio generation time and mode row: " + locale);
  const beforeRemove = requests.filter(r=>r.op==="remove"||r.op==="removeAll").length;
  for (const op of ["remove","removeAll"]) {
    w.check("action("+JSON.stringify(op)+")");
    if (w.document.getElementById("modal").dataset.page !== "confirmDelete" ||
        !w.document.getElementById("close").hidden ||
        w.document.querySelectorAll(".stop-confirm-actions button").length !== 2)
      throw Error("Compact audio removal: " + locale);
    w.check("closeModal()");
  }
  if (requests.filter(r=>r.op==="remove"||r.op==="removeAll").length !== beforeRemove)
    throw Error("Unconfirmed audio removal");
  w.check("library({voices:[],files:[]})");
  w.check("profileForm({file:'design.wav',text:'Reference',design:true})");
  if (w.document.getElementById("close").hidden) throw Error("Close hidden outside stop dialog: " + locale);
  const form = w.document.getElementById("make").parentElement;
  if (!form.classList.contains("profile-actions-direct") || form.querySelectorAll("button").length !== 2 ||
      w.document.getElementById("chooseVoice") || w.document.getElementById("previewSource") ||
      !w.document.getElementById("ref").classList.contains("profile-reference-static"))
    throw Error("Generated profile actions in " + locale);
  w.check("profileForm()");
  if (w.document.getElementById("make").parentElement.querySelectorAll("button").length !== 5 ||
      w.document.getElementById("make").parentElement.classList.contains("profile-actions-direct") ||
      !w.document.getElementById("chooseVoice") || w.document.getElementById("ref").readOnly)
    throw Error("Manual profile actions in " + locale);
  // Synthetic recording lifecycle only: no native microphone request is executed by JSDOM.
  const rr=w.document.getElementById("recordSource"),rc=w.document.getElementById("cancelRecording");
  const rf=w.check("micForm");
  if(!rr||rr.previousElementSibling.id!=="chooseVoice"||rr.nextElementSibling.id!=="previewSource"||
     rr.textContent!==dict.strings["Grabar"])throw Error("Localized Record action: "+locale);
  w.document.getElementById("newName").value="Recorded voice";
  w.document.getElementById("ref").value="Manual transcript";
  w.receive({event:"picked",form:rf,file:"Keep.wav",text:"Original"});
  rr.click();
  const ra=w.check("micAttempt");
  if(requests.at(-1).op!=="recordStart"||!w.document.getElementById("chooseVoice").disabled||
     !w.document.getElementById("make").disabled)throw Error("Recording start controls: "+locale);
  w.receive({event:"recording",form:rf,attempt:ra,status:"started"});
  if(rr.textContent!==dict.strings["Detener"]||rc.hidden)throw Error("Recording state: "+locale);
  rc.click();
  w.receive({event:"recording",form:rf,attempt:ra,status:"cancelled"});
  if(w.document.getElementById("sourceFile").textContent!=="Keep.wav"||
     w.document.getElementById("ref").value!=="Manual transcript"||w.document.getElementById("make").disabled)
    throw Error("Recording cancellation lost previous source: "+locale);
  rr.click();
  const ra2=w.check("micAttempt");
  w.receive({event:"recording",form:rf,attempt:ra2,status:"started"});
  rr.click();
  if(requests.at(-1).op!=="recordStop")throw Error("Recording stop: "+locale);
  w.receive({event:"recording",form:rf,attempt:ra2,status:"saved"});
  if(w.document.getElementById("sourceFile").textContent!==dict.strings["Grabación de voz"]+".wav"||
     w.document.getElementById("ref").value!=="Manual transcript"||w.document.getElementById("make").disabled)
    throw Error("Recording source selection: "+locale);
  w.document.getElementById("previewSource").click();
  if(requests.at(-1).op!=="previewSource"||requests.at(-1).recordingAttempt!==ra2||requests.at(-1).form!==rf)
    throw Error("Recording preview selection: "+locale);
  w.document.getElementById("make").click();
  if(requests.at(-1).op!=="import"||requests.at(-1).recordingAttempt!==ra2||
     requests.at(-1).text!=="Manual transcript")throw Error("Recording import selection: "+locale);
  w.check("closeModal(false)");
  if(!requests.some(r=>r.op==="recordClose"&&r.form===rf))throw Error("Recording cleanup: "+locale);
  w.check("down='omnivoice-bf16.gguf';downloads=[];hold=false;percent=35;transferStatus()");
  w.document.getElementById("downloadStatus").click();
  if (w.document.getElementById("modal").dataset.page !== "downloads" ||
      !w.document.getElementById("close").hidden ||
      w.document.getElementById("heading").textContent !== dict.strings["Cola de descargas"] ||
      w.document.getElementById("downloadQueueCount").textContent !== "1" ||
      w.document.querySelector("#transfers progress").value !== 35 ||
      w.document.getElementById("catalog"))
    throw Error("Compact independent download dialog: " + locale);
  w.check("closeModal();down=null;downloads=[];transferStatus()");
  w.check("state.releaseNotes=['First change','<script>not markup</script>'];releaseNotesPending=true;maybeReleaseNotes()");
  if (w.document.getElementById("modal").dataset.page !== "releaseNotes" ||
      !w.document.getElementById("close").hidden ||
      w.document.getElementById("heading").textContent !== dict.strings["Registro de cambios"] ||
      w.document.querySelectorAll(".release-notes-list li").length !== 2 ||
      w.document.querySelector(".release-notes-list script") ||
      w.document.querySelectorAll(".release-notes-close button").length !== 1)
    throw Error("Localized post-update changelog: " + locale);
  w.check("closeModal();maybeReleaseNotes()");
  if (w.document.getElementById("modal").open) throw Error("Changelog repeated: " + locale);
  for (const k of Object.keys(english))
    if (!dict.strings[k] && locale != "es") missing.add(k);
  const suppressed = w.check("suppressedTooltipSelector");
  w.check("refreshHelp()");
  for (const el of w.document.querySelectorAll(suppressed)) {
    el.dispatchEvent(new w.MouseEvent("mouseover",{bubbles:true}));
    el.dispatchEvent(new w.FocusEvent("focusin",{bubbles:true}));
    if (el.hasAttribute("title")) throw Error("Removed main tooltip returned: "+locale+" "+el.outerHTML);
  }
  const canonicalTips = require("../assets/languages/en.json").tips;
  if (Object.keys(canonicalTips).length !== 103) throw Error("English tip keys");
  for (const [key, englishTip] of Object.entries(canonicalTips)) {
    const tip = dict.tips?.[key];
    if (!tip || (locale !== "en" && tip === englishTip) || w.check("helpText("+JSON.stringify(key)+")") !== tip)
      throw Error("Unlocalized tooltip: " + locale + "/" + key);
  }
  w.check("settings(4)");
  const about = w.document.querySelector(".about-panel");
  if (about.querySelector(".about-qr").draggable || about.querySelector(".about-qr").getAttribute("ondragstart") !== "return false")
    throw Error("Buy Me a Coffee QR must not be draggable: " + locale);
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
  // Exercise both split options and localized explanations in every locale.
  w.check("cfg.design=false;cfg.splitMode='none';settings(2)");
  const splitPoint = w.document.getElementById("s_splitPoint"), splitParagraph = w.document.getElementById("s_splitParagraph");
  if (splitPoint && splitParagraph) {
    const explanation = w.document.getElementById("splitExplanation");
    splitPoint.checked = true; splitPoint.onchange();
    if (splitParagraph.checked || explanation.textContent !== dict.strings["Cada punto (.) separa una generación. Los audios se unen al final."]) throw Error("Split point locale: "+locale);
    splitParagraph.checked = true; splitParagraph.onchange();
    if (splitPoint.checked || explanation.textContent !== dict.strings["Cada salto de línea separa una generación. Los audios se unen al final."]) throw Error("Split paragraph locale: "+locale);
    splitParagraph.checked = false; splitParagraph.onchange();
    if (explanation.textContent !== dict.strings["Sin división: se genera todo el texto de una vez."]) throw Error("Split off locale: "+locale);
  }
  w.check("settings(5)");
  if (!w.document.querySelector(".settings aside button").textContent.includes(dict.strings["General"]) ||
      !w.document.querySelector(".settings").textContent.includes(dict.strings["Carpeta predeterminada para guardar audios"])) throw Error("General save settings: "+locale);
  w.check("chooseSaveDestination()");
  if (requests.at(-1).op !== "chooseSaveFolder") throw Error("Choose save folder");
  w.receive({event:"saveFolder",folder:"C:/Test/Audio"});
  const pathField=w.document.getElementById("saveFolderPath");
  if (pathField.textContent !== "C:/Test/Audio" || pathField.tagName !== "DIV" || pathField.hasAttribute("tabindex") ||
      pathField.parentElement.querySelector("button").textContent !== dict.strings["Cambiar carpeta"] ||
      w.document.querySelector(".settings > div p")) throw Error("Compact read-only save folder");
  if ("Elige la carpeta donde quieres guardar tus audios." in dict.strings) throw Error("Obsolete save folder instruction");
  w.check("cfg.saveFolder='';selected='test.wav';action('save')");
  if (!w.document.getElementById("content").textContent.includes(dict.strings["Puedes cambiar esta carpeta en Opciones avanzadas."]) ||
      !w.document.getElementById("close").hidden) throw Error("Save folder explanation and compact close: "+locale);
  w.document.getElementById("chooseDefaultSaveFolder").onclick();
  w.receive({event:"saveFolder",folder:""});
  if (w.check("cfg.saveFolder")) throw Error("Cancelled folder changed setting");
  w.document.getElementById("chooseDefaultSaveFolder").onclick();
  w.receive({event:"saveFolder",folder:"C:/Test/Audio"});
  if (requests.at(-1).op !== "save" || requests.at(-1).file !== "test.wav" || requests.at(-1).folder !== "C:/Test/Audio") throw Error("First saved audio");
  w.check("selected='test.wav';action('save')");
  if (requests.at(-1).op !== "save") throw Error("Existing folder save");
  w.check("cfg.saveFolder='';selected='';settings(4)");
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
  // Changelog is localized, escaped, and shown before explicit download consent.
  const priorDownloads=requests.filter(r=>r.op==="updateDownload").length;
  w.receive({event:"updateCheck",status:"available",version:"2.1.0",size:4500000,manual:false,
    notes:{en:["English change"],[locale]:["Localized change","<script>display only</script>"]}});
  w.check("openUpdateDialog()");
  const beforeDownload=w.document.querySelector(".update-preview-list");
  if(!beforeDownload || !beforeDownload.textContent.includes("Localized change") || beforeDownload.querySelector("script") ||
    requests.filter(r=>r.op==="updateDownload").length!==priorDownloads)
    throw Error("Preview missing or initiated download: "+locale);
  w.check("closeModal();updateState.noticeDismissed=false");
  w.receive({event:"updateCheck",status:"available",version:"2.1.0",size:4500000,manual:false,notes:{en:["English fallback"]}});
  w.check("openUpdateDialog()");
  if(w.document.querySelector(".update-preview-list")?.textContent!=="English fallback")throw Error("English fallback: "+locale);
  w.check("closeModal();updateState.noticeDismissed=false");
  w.receive({event:"updateCheck",status:"available",version:"2.1.0",size:4500000,manual:false});
  w.check("openUpdateDialog()");
  if(w.document.querySelector(".update-preview-list"))throw Error("Missing notes should retain normal dialog: "+locale);
  w.check("closeModal();updateState.noticeDismissed=false");
  w.receive({event:"updateCheck",status:"current",manual:false});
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
        if (el.matches(suppressed)) {
          if (el.hasAttribute("title")) throw Error("Suppressed tooltip: "+el.outerHTML.slice(0,120));
          continue;
        }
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
    if (doc.getElementById("s_disk").title !== dict.tips.s_disk)
      throw Error("MoE disk tooltip prefix");
    if (!doc.getElementById("s_disk").disabled) throw Error("MoE enabled on unsupported model");
    const diskModel = w.check("Object.keys(state.profiles).find(n=>state.profiles[n].family==='fish_drama3')");
    const warning = w.check("cfg.backend='vulkan';cfg.disk=false;modelMemoryWarning("+JSON.stringify(diskModel)+")");
    if (!warning.includes("MoE Disk") || !warning.includes(dict.strings["El modelo supera la memoria de vídeo dedicada y podría no funcionar."]))
      throw Error("Missing compatible MoE VRAM warning");
    if (!warning.includes("RAM Trim") || warning.includes("?")) throw Error("Memory warning should be guidance, not a question");
    const originalVram = w.check("state.gpu.vram");
    w.check("state.gpu.vram=1;cfg.disk=true");
    const normalWarning = w.check("modelMemoryWarning('omnivoice-bf16.gguf')");
    const zonosWarning = w.check("modelMemoryWarning('backbone-q4_0.gguf')");
    if (!normalWarning.includes("RAM Trim") || normalWarning.includes("MoE Disk") || !zonosWarning.includes("RAM Trim") || !zonosWarning.includes("MoE Disk")) throw Error("Model-specific memory advice");
    w.check("state.gpu.vram=1e15");
    if (w.check("modelMemoryWarning('backbone-q4_0.gguf')") || w.check("modelMemoryWarning("+JSON.stringify(diskModel)+")") || w.check("modelMemoryWarning('omnivoice-bf16.gguf')")) throw Error("No warning when VRAM is sufficient");
    w.check("state.gpu.vram="+originalVram+";cfg.disk=false");
    if (w.check("modelMemoryWarning('omnivoice-bf16.gguf')").includes("MoE Disk"))
      throw Error("Unsupported model recommended MoE Disk");
    w.check("cfg.backend='cpu'");
    if (w.check("modelMemoryWarning("+JSON.stringify(diskModel)+")")) throw Error("CPU VRAM warning");
    w.check("cfg.backend='auto'");
    const beforeDiskModel = w.check("cfg.model");
    const beforeDiskInventory = w.check("[...state.installed]");
    w.check("state.installed=['omnivoice-bf16.gguf',"+JSON.stringify(diskModel)+"];cfg.model="+JSON.stringify(diskModel)+";refreshModels();settings(0)");
    if (doc.getElementById("s_disk").disabled) throw Error("MoE disk disabled for Drama 3");
    w.check("cfg.disk=true;cfg.model='omnivoice-bf16.gguf';refreshModels();settings(0)");
    if (w.check("cfg.disk") || !doc.getElementById("s_disk").disabled || doc.getElementById("s_disk").checked)
      throw Error("MoE disk not reset when switching away from Drama 3");
    w.check("state.installed=['backbone-q4_0.gguf','omnivoice-bf16.gguf'];cfg.model='backbone-q4_0.gguf';cfg.disk=false;refreshModels();settings(0)");
    if (!w.check("cfg.disk") || !doc.getElementById("s_disk").checked || !doc.getElementById("s_disk").disabled)
      throw Error("ZONOS3 must force MoE Disk");
    if (!w.check("label(cfg.model)").includes("ZONOS3-Small Q4")) throw Error("ZONOS3 readable label");
    if ([...doc.getElementById("model").options].map(o=>o.value).join(",") !== "omnivoice-bf16.gguf,backbone-q4_0.gguf" || doc.getElementById("model").value !== "backbone-q4_0.gguf") throw Error("Installed models must sort by visible label, preserving selection");
    const cache=doc.getElementById("s_zonosExpertCache");
    if (!cache || cache.value!=="16" || cache.min!=="16" || cache.max!=="256") throw Error("ZONOS3 expert cache selector");
    const trim=doc.getElementById("s_memoryTrim");
    if (!trim || !trim.checked || trim.closest("label").nextElementSibling?.querySelector("input")?.id!=="s_disk")
      throw Error("RAM Trim must be checked by default for ZONOS, immediately above MoE Disk");
    w.check("$('s_memoryTrim').checked=false;$('s_memoryTrim').onchange()");
    if (w.check("jobConfig().memoryTrim")) throw Error("RAM Trim setting not propagated");
    w.check("$('s_memoryTrim').checked=true;$('s_memoryTrim').onchange()");

    w.check("cfg.zonosExpertCache=32;cfg.design=false;cfg.zonosAuto=false;refreshModels();$('mode').click();$('mode').click()");
    if (!w.check("zonosAuto() && !jobNeedsVoice(cfg) && !jobConfig().voice && jobConfig().zonosExpertCache===32")) throw Error("ZONOS3 TTS mode");
    if (!doc.getElementById("instructionsBox").hidden) throw Error("ZONOS3 auto TTS instructions");
    const enqueueZ=doc.querySelector('[data-action="enqueue"]'),generateZ=doc.querySelector('[data-action="generate"]'),guideZ=doc.querySelector('[data-action="guide"]'),seedsZ=doc.querySelector('[data-action="seeds"]');
    if (!guideZ.hidden || !seedsZ.hidden || !doc.getElementById("voiceActions").hidden ||
        enqueueZ.nextElementSibling!==generateZ || !generateZ.closest(".zonos-auto-controls") ||
        doc.getElementById("language").closest(".generation-controls")!==generateZ.closest(".generation-controls"))
      throw Error("ZONOS TTS must use one row with Generate on the right");
    w.check("$('mode').click();cfg.zonosExpertCache=16");
    if (!w.check("jobNeedsVoice(cfg) && !zonosAuto() && !cfg.design")) throw Error("ZONOS3 clone mode");
    if (guideZ.hidden || seedsZ.hidden || doc.getElementById("voiceActions").hidden || generateZ.parentElement.id!=="voiceActions" || enqueueZ.nextElementSibling!==generateZ)
      throw Error("ZONOS clone controls must be restored");
    if (!w.check("modelMemoryWarning(cfg.model)").includes("MoE Disk")) throw Error("ZONOS3 memory warning");
    w.check("state.installed="+JSON.stringify(beforeDiskInventory)+";cfg.model="+JSON.stringify(beforeDiskModel)+";refreshModels();settings(0)");
    if (doc.querySelector(".settings p"))
      throw Error("Redundant MoE disk explanation below server fields");
    w.check("profileForm()");
    verifyTips();
    const make = doc.getElementById("make");
    doc.getElementById("newName").value = "Test";
    doc.getElementById("ref").value = "Keep this transcript";
    doc.getElementById("chooseVoice").click();
    if (!make.disabled) throw Error("No file");
    w.receive({ event: "picked", form:w.check("micForm"), file: "Sample.wav", text: "From file" });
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
    if (doc.getElementById("s_splitPoint")) throw Error("Generation tab");
    w.check("cfg.design=false; cfg.splitMode='none';settings(2)");
    const point = doc.getElementById("s_splitPoint"),
      para = doc.getElementById("s_splitParagraph"), explain = doc.getElementById("splitExplanation");
    if (![...doc.querySelectorAll(".settings aside button")].some(b=>b.textContent===dict.strings["Dividir"]) ||
        explain.textContent !== dict.strings["Sin división: se genera todo el texto de una vez."])
      throw Error("Split settings explanatory text");
    point.checked=true; point.onchange();
    if (!point.checked || para.checked || w.check("jobConfig().splitMode") !== "point" ||
        explain.textContent !== dict.strings["Cada punto (.) separa una generación. Los audios se unen al final."])
      throw Error("Point split");
    para.checked=true; para.onchange();
    if (point.checked || !para.checked || w.check("jobConfig().splitMode") !== "paragraph" ||
        explain.textContent !== dict.strings["Cada salto de línea separa una generación. Los audios se unen al final."])
      throw Error("Paragraph split");
    para.checked=false; para.onchange();
    if (point.checked || para.checked || w.check("jobConfig().splitMode") !== "none")
      throw Error("Split disabled");
    if (doc.getElementById("s_chunk") || doc.getElementById("s_pause")) throw Error("Old splitting controls");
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
    if (locale === "en") {
      w.check("search='';filter='';sort='name';renderModels()");
      if (!w.check("names.slice(-2).join(',')==='backbone-q4_0.gguf,backbone-q8_0.gguf'")) throw Error("ZONOS must sort by visible label at the end");
      if (!w.check("names.every((n,i)=>i===0||compareModelLabels(names[i-1],n)<=0)")) throw Error("Visible catalog alphabetical order");
      let count=0;
      for (const row of doc.querySelectorAll("#catalog .item")) {
        const link=row.querySelector("button.link");
        if(!link || !link.getAttribute("onclick").includes("linkTo('license'")) throw Error("Missing license button");
        const model=w.check("names["+row.dataset.item+"]");
        w.check(link.getAttribute("onclick"));
        if(requests.at(-1).op!=="link" || requests.at(-1).kind!=="license" ||
           requests.at(-1).model!==model) throw Error("Wrong license link: "+model);
        count++;
      }
      if(count!==140) throw Error("License link coverage: "+count);
    }
    if (locale === "pt") {
      w.check("download(names.findIndex(n=>!state.installed.includes(n)))");
      verifyTips();
      const activeTransfer=w.check("down");
      const transferCancel=doc.querySelector("#transfers button[onclick*='cancelByName']");
      for(let i=1;i<=50;i++)w.receive({event:"bytes",model:activeTransfer,done:i,total:100});
      if(!transferCancel.isConnected||transferCancel!==doc.querySelector("#transfers button[onclick*='cancelByName']"))
        throw Error("Progress must never replace active download cancel button");
      w.check("toggleTransfers()");
      if (requests.at(-1).op !== "pauseDownload") throw Error("Pause");
      w.receive({
        event: "inventory",
        op: "download",
        installed: ["omnivoice-bf16.gguf"],
      });
      const pausedDownload=w.check("downloads[0]");
      w.check("cancelByName(Object.keys(state.profiles).indexOf(downloads[0]))");
      if (requests.at(-1).op !== "discardDownload" || w.check("downloads.length")!==0 ||
          !doc.getElementById("toast").textContent.includes(dict.strings["Descarga cancelada"]))
        throw Error("Discard paused");
      w.receive({event:"inventory",op:"discardDownload",model:pausedDownload,installed:["omnivoice-bf16.gguf"]});
      w.check(
        "download(names.findIndex(n=>!state.installed.includes(n)));cancelByName(Object.keys(state.profiles).indexOf(down))",
      );
      if (requests.at(-1).op !== "cancelDownload") throw Error("Cancel");
      const canceledModel=requests.at(-1).model;
      if(w.check("down!==null || downloads.length!==0")||doc.getElementById("downloadStatus").textContent||
         !doc.getElementById("toast").textContent.includes(dict.strings["Descarga cancelada"]))throw Error("Cancellation must disappear immediately");
      w.receive({event:"bytes",model:canceledModel,done:99,total:100});
      if(doc.getElementById("downloadStatus").textContent)throw Error("Stale bytes resurrected canceled download");
      w.receive({event:"inventory",op:"download",model:canceledModel,installed:["omnivoice-bf16.gguf"]});
      if(w.check("cancelingActive!==null || cancelingDownloads.size"))throw Error("Cancellation cleanup acknowledgement");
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
    if (managerActions.length !== 5 || managerActions[1].id !== "chooseVoice" ||
        managerActions[2].id !== "recordSource" || managerActions[3].id !== "previewSource" || managerActions[4].id !== "make" ||
        doc.getElementById("useSelected") ||
        doc.getElementById("sourceFile").textContent !== "" ||
        !doc.getElementById("make").disabled)
      throw Error("Selected audio appeared automatically in profile manager form");
    w.check("profileForm(current())");
    const generatedActions = [...doc.getElementById("make").parentElement.querySelectorAll("button")];
    if (generatedActions.length !== 2 ||
        generatedActions[0].textContent !== dict.strings["Cancelar"] ||
        generatedActions[1].id !== "make" || doc.getElementById("previewSource") ||
        doc.getElementById("chooseVoice") || !doc.getElementById("ref").classList.contains("profile-reference-static") ||
        doc.getElementById("useSelected") ||
        doc.getElementById("sourceFile").textContent !== "test.wav" ||
        doc.getElementById("ref").textContent !== "Generated reference transcript")
      throw Error("Generated profile actions must be Cancel and Create profile; transcript locked");
    // A delayed picker reply cannot change an already-selected generated source.
    w.receive({event:"picked",file:"wrong.wav",text:"Wrong reference"});
    if (doc.getElementById("sourceFile").textContent !== "test.wav") throw Error("Generated source was replaced");
    doc.getElementById("newName").value = "Designed voice";
    doc.getElementById("newName").oninput();
    doc.getElementById("make").click();
    if (requests.at(-1).op !== "create" || requests.at(-1).file !== "test.wav")
      throw Error("Generated profile create without file picker");
    w.receive({event:"error",error:"Test recoverable error"});
    if (doc.getElementById("make").disabled) throw Error("Generated profile could not retry after failure");
    w.check("settings();profilesDialog();queueDialog()");
  }
  if (locale === "pt") {
    w.check(
      "closeModal();document.getElementById('script').value='Hello';setInstructionValue('female, young adult');cfg.design=true",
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
    if (doc.getElementById("modal").open || !doc.getElementById("queue").disabled || w.check("running || queue.length"))
      throw Error("Queue must close when the last of 50 jobs completes");
    w.check("closeModal();enqueue(true,123)");
    if (w.check("generationTimeText()").includes("Tempo total"))
      throw Error("Single run");
    w.receive({event:"done",alive:true});
    // Downloading/starting a model is not a generation job; another installed
    // model can be removed while transfer and server work continue.
    w.check("closeModal();queue=[];paused=false;running={op:'start',model:'omnivoice-bf16.gguf'};activeModel='';status();queueDialog()");
    if (!doc.getElementById("queue").disabled || doc.getElementById("content").textContent.includes("omnivoice-bf16"))
      throw Error("Server startup must not appear in generation queue");
    const removable = "qwen3-tts-12hz-1.7b-voicedesign-q8_0.gguf";
    const downloadName = w.check("Object.keys(state.profiles).find(n=>n!=='omnivoice-bf16.gguf' && n!=="+JSON.stringify(removable)+")");
    w.check("state.installed.push("+JSON.stringify(removable)+");down="+JSON.stringify(downloadName)+";modelsDialog();uninstall(names.indexOf("+JSON.stringify(removable)+"))");
    if (!doc.getElementById("yes")) throw Error("Unrelated uninstall was blocked");
    doc.getElementById("yes").click();
    if (!requests.some(r=>r.op==="uninstall" && r.model===removable) || w.check("down")!==downloadName)
      throw Error("Uninstall did not preserve active download");
    w.receive({event:"inventory",op:"uninstall",model:removable,installed:["omnivoice-bf16.gguf"]});
    w.receive({event:"inventory",op:"download",model:downloadName,installed:["omnivoice-bf16.gguf",removable,downloadName]});
    if (w.check("state.installed.includes("+JSON.stringify(removable)+")"))
      throw Error("Stale download snapshot resurrected removed model");
    w.check("if(!modelRemovalBlocked('omnivoice-bf16.gguf')) throw Error('Unprotected running model');queue=[{op:'run',model:"+JSON.stringify(downloadName)+"}];if(!modelRemovalBlocked("+JSON.stringify(downloadName)+")) throw Error('Unprotected queued model');queue=[];running=null;activeModel='';state.installed=['omnivoice-bf16.gguf'];closeModal();refreshModels()");
    w.check("voices=[{file:'test.wav',text:'Reference text'}];cfg.voice='test.wav';refreshVoice()");
    // Editing a pending job preserves other jobs and invalidates cached chunks.
    w.check("queue=[{op:'run',job:123,voice:'test.wav',model:'omnivoice-bf16.gguf',text:'original',seed:42},{op:'run',job:124,voice:'test.wav',model:'omnivoice-bf16.gguf',text:'second',seed:43}];paused=true;queueDialog()");
    const foot = [...doc.querySelectorAll(".queue-actions button")];
    if (doc.getElementById("close").hidden || foot.map(b=>b.textContent).join("|")!==[dict.strings["Limpiar"],dict.strings["Generar"]].join("|"))
      throw Error("Queue footer layout");
    w.check("editQueuedText(0)");
    doc.getElementById("queueEditText").value="edited full text";
    doc.getElementById("queueEditText").oninput();
    doc.getElementById("saveQueueText").click();
    if (!w.check("queue[0].text==='edited full text' && queue[0].seed===42 && queue[0].job!==123 && queue[1].text==='second'") ||
        !requests.some(r=>r.op==="discard" && r.job===123))
      throw Error("Queued edit and stale chunks");
    w.check("editQueuedText(1);closeModal()");
    w.check(doc.querySelector(".queue-actions button").getAttribute("onclick"));
    if (w.check("queue.length") || doc.getElementById("modal").open || !doc.getElementById("queue").disabled)
      throw Error("Clearing generation queue did not close dialog");
    w.check("running={op:'run',model:'omnivoice-bf16.gguf',job:999,text:'active'};queue=[{op:'run',model:'omnivoice-bf16.gguf',job:998,voice:'test.wav',text:'pending'}];queueDialog()");
    const beforeClearStop = requests.filter(r=>r.op==="stop").length;
    w.check(doc.querySelector(".queue-actions button").getAttribute("onclick"));
    if (w.check("queue.length") || w.check("running?.job")!==999 || doc.getElementById("modal").open ||
        requests.filter(r=>r.op==="stop").length!==beforeClearStop)
      throw Error("Clearing pending queue interrupted active work");
    w.check("running=null;status()");
    // The empty editor resumes the saved queue with its existing settings.
    w.check("document.getElementById('script').value='  ';queue=[{model:'omnivoice-bf16.gguf',job:86,voice:'test.wav',op:'run',text:'first'},{model:'omnivoice-bf16.gguf',job:87,voice:'test.wav',op:'run',text:'second'}];paused=true;batch=null;action('generate');queueDialog()");
    if (requests.at(-1).op !== "run" || requests.at(-1).job !== 86 || w.check("queue.length") !== 1)
      throw Error("Empty editor did not start the pending queue");
    w.receive({event:"done",alive:true});
    if (requests.at(-1).op !== "run" || requests.at(-1).job !== 87 || !doc.getElementById("modal").open)
      throw Error("Queue did not continue to second job");
    w.receive({event:"done",alive:true});
    if (doc.getElementById("modal").open || w.check("running || queue.length")) throw Error("Empty queue did not close");
    // Generate runs the editor text first, then older queued jobs.
    w.check("document.getElementById('script').value='Hello';queue=[{model:'old-model.gguf',job:88,op:'run',text:'old'},{model:'old-model.gguf',job:89,op:'run',text:'old second'}];paused=true;batch=null;action('generate')");
    if (requests.at(-1).op !== "run" || requests.at(-1).model !== "omnivoice-bf16.gguf" ||
        w.check("queue.length") !== 2 || w.check("queue[0].model") !== "old-model.gguf")
      throw Error("Generate started the old queued model");
    const generate = doc.querySelector('[data-action="generate"]');
    if (generate.textContent !== dict.strings["Cancelar"] || generate.hasAttribute("title"))
      throw Error("Cancel control while generating");
    w.receive({event:"done",alive:true});
    if (w.check("running?.job!==88 || paused || queue.length!==1") ||
        generate.textContent !== dict.strings["Cancelar"] || doc.getElementById("queue").disabled)
      throw Error("Older queued jobs must automatically continue");
    w.receive({event:"ready",model:"old-model.gguf"});
    w.check("action('generate')");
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
    w.check("setInstructionValue('A warm adult voice');action('generate')");
    if (requests.at(-1).op !== "run" || requests.at(-1).model !== qwen ||
        w.check("queue[0].model") !== "old-model.gguf")
      throw Error("Generation must use selected Qwen even with old queue");
    w.receive({event:"done",alive:true});
    if (requests.at(-1).op !== "run" || requests.at(-1).job !== 89) throw Error("Queue did not follow current Qwen text");
    w.receive({event:"done",alive:true});
    if (w.check("running || queue.length")) throw Error("Queue not drained");
    // ZONOS can switch between three different modes while a server is ready.
    // Read the newly visible description and capture the correct native route.
    w.check("state.installed.push('backbone-q4_0.gguf');choose('backbone-q4_0.gguf',true)");
    w.receive({event:"ready",model:"backbone-q4_0.gguf"});w.receive({event:"done",alive:true});
    w.check("$('mode').click();setInstructionValue('A deep, calm storyteller');$('script').value='Mode regression';action('generate')");
    if (requests.at(-1).op!=="run" || !requests.at(-1).design || requests.at(-1).instructions!=="A deep, calm storyteller" || w.check("online"))
      throw Error("ZONOS design must use current description and correct server route");
    w.receive({event:"ready",model:"backbone-q4_0.gguf"});w.receive({event:"done",alive:true});
    w.check("$('mode').click();action('generate')");
    if (requests.at(-1).op!=="run" || !requests.at(-1).zonosAuto || requests.at(-1).instructions || !w.check("online"))
      throw Error("ZONOS automatic TTS must reuse TTS session without description");
    w.receive({event:"done",alive:true});
    w.check("$('mode').click();voices=[{file:'qa.wav',text:'Reference'}];cfg.voice='qa.wav';refreshVoice();setInstructionValue('');action('generate')");
    if (requests.at(-1).op!=="run" || requests.at(-1).design || requests.at(-1).zonosAuto || requests.at(-1).instructions || w.check("online"))
      throw Error("ZONOS cloning must work without description after TTS");
    w.receive({event:"ready",model:"backbone-q4_0.gguf"});w.receive({event:"done",alive:true});
    w.check("choose('omnivoice-bf16.gguf',true)");
    w.receive({event:"ready",model:"omnivoice-bf16.gguf"});w.receive({event:"done",alive:true});
    w.check("$('mode').click();setInstructionValue('female, young adult');$('instructionPreset0').value='male';action('generate')");
    if (requests.at(-1).op!=="run" || !requests.at(-1).instructions.includes("male") || requests.at(-1).instructions.includes("female"))
      throw Error("Preset generation must use current visible selectors, not stale hidden field");
    w.receive({event:"ready",model:"omnivoice-bf16.gguf"});w.receive({event:"done",alive:true});

  }
  // Only successful model installation announces completion; it is independent of the update notice.
  const modelNotice = w.document.getElementById("modelDownloadNotice");
  const modelName = "qwen3-tts-12hz-1.7b-voicedesign-q8_0.gguf";
  const beforeSound = plays;
  w.check("closeModal(false);running=null;down="+JSON.stringify(modelName)+";hold=false;downloads=[];cfg.notify=true;state.notification='AAAA';state.installed=state.installed.filter(n=>n!=="+JSON.stringify(modelName)+")");
  w.receive({event:"inventory",op:"download",model:modelName,installed:[modelName],error:null});
  if (modelNotice.hidden || w.document.getElementById("modelDownloadTitle").textContent !== dict.strings["Descarga completada"] ||
      w.document.getElementById("modelDownloadName").textContent !== modelName.replace(/\.gguf$/i,"") || plays !== beforeSound+1 ||
      modelNotice.parentElement !== w.document.getElementById("updateNotice").parentElement)
    throw Error("Localized model completion banner: " + locale);
  w.check("dismissModelDownloadNotice()");
  w.receive({event:"inventory",op:"download",model:modelName,installed:[modelName],error:null});
  if (!modelNotice.hidden || plays !== beforeSound+1) throw Error("Duplicate model completion: " + locale);
  w.check("down="+JSON.stringify(modelName));
  w.receive({event:"inventory",op:"download",model:modelName,installed:[],error:"Cancelled"});
  if (!modelNotice.hidden || plays !== beforeSound+1) throw Error("Cancelled download announcement: " + locale);
  w.check("down="+JSON.stringify(modelName)+";cfg.notify=false");
  w.receive({event:"inventory",op:"download",model:modelName,installed:[modelName],error:null});
  if (modelNotice.hidden || plays !== beforeSound+1) throw Error("Completion sound setting ignored: " + locale);
  w.check("dismissModelDownloadNotice()");
  // Duration is media playback time, not generation time, and stale selections are ignored.
  const duration = w.document.getElementById("audioDuration");
  w.check("selected='duration.wav';loadAudio(false);showAudioDuration(65.2,token)");
  if (duration.hidden || duration.textContent !== "00:01:05" || duration.parentElement.id !== "visual")
    throw Error("Selected audio duration overlay: " + locale);
  w.check("selected='other.wav';loadAudio(false);showAudioDuration(65.2,token-1)");
  if (!duration.hidden || duration.textContent) throw Error("Stale audio duration: " + locale);
  w.check("showAudioDuration(12.9,token)");
  if (duration.hidden || duration.textContent !== "00:00:12") throw Error("New audio duration: " + locale);
  w.check("selected='';loadAudio(false)");
  // A queued job must keep its own valid reference; stale ones are recoverable.
  const drama = "drama-3-backbone-8bit-experts-q2_k.gguf";
  w.check(`closeModal(false);running=null;queue=[];paused=true;cfg.model=${JSON.stringify(drama)};cfg.design=false;
    voices=[{file:'QA A.wav',text:'Reference A'},{file:'QA B.wav',text:'Reference B'},{file:'No transcript.wav'}];cfg.voice='QA B.wav';refreshVoice();
    queue=[{job:7201,model:cfg.model,op:'run',text:'First text',voice:'Removed.wav',seed:42,backend:'cpu',max_tokens:128},
      {job:7202,model:cfg.model,op:'run',text:'Second text',voice:'QA A.wav',seed:43}];
    queueDialog();`);
  const beforeProfileRun=requests.filter(r=>r.op==="run").length;
  w.check("paused=false;next()");
  const recoverVoice=w.document.getElementById("queueEditVoice");
  if (!recoverVoice || recoverVoice.value!=="QA B.wav" ||
      requests.filter(r=>r.op==="run").length!==beforeProfileRun ||
      !w.check("paused&&queue.length===2&&!running&&queue[0].voice==='Removed.wav'"))
    throw Error("Missing queued profile must pause and offer replacement: "+locale);
  recoverVoice.value="";recoverVoice.onchange();
  if(!w.document.getElementById("saveQueueText").disabled)throw Error("Missing profile accepted: "+locale);
  recoverVoice.value="QA B.wav";recoverVoice.onchange();
  w.document.getElementById("saveQueueText").click();
  if(requests.at(-1).op!=="run" || requests.at(-1).voice!=="QA B.wav" ||
       requests.at(-1).text!=="First text" || requests.at(-1).seed!==42 || requests.at(-1).backend!=="cpu" ||
       requests.at(-1).max_tokens!==128 || !requests.some(r=>r.op==="discard"&&r.job===7201))
    throw Error("Profile repair lost job settings: "+locale);
  w.receive({event:"done",alive:true});
  if(requests.at(-1).op!=="run" || requests.at(-1).voice!=="QA A.wav" || requests.at(-1).job!==7202)
    throw Error("Valid second job changed profile: "+locale);
  w.receive({event:"done",alive:true});
  // All model variants use their own catalog capability, independent of the selected editor model.
  if(locale==="en"){
    let cloneCount=0;
    for(const [name,p] of Object.entries(profiles)){
      const j={model:name,design:false,voice:"QA A.wav"};
      const need=p.voice_ref===true && p.tts_only!==true;
      if(w.check("jobNeedsVoice("+JSON.stringify(j)+")")!==need)throw Error("Queue capability mismatch: "+name);
      if(!w.check("validJobVoice("+JSON.stringify(j)+")"))throw Error("Valid profile rejected: "+name);
      if(w.check("validJobVoice("+JSON.stringify({...j,voice:"Removed.wav"})+")")===need)throw Error("Invalid profile policy: "+name);
      if(!w.check("validJobVoice("+JSON.stringify({...j,design:true,voice:"Removed.wav"})+")"))throw Error("Design requires reference: "+name);
      if(need)cloneCount++;
    }
    if(cloneCount!==106||Object.keys(profiles).length!==140)throw Error("Catalog coverage mismatch: "+cloneCount);
    console.log("Queue capability checks: 140 variants, 106 clone-reference routes");
    // Snapshot the selected profile, even if a stale cfg value was restored.
    w.check("cfg.model='"+drama+"';cfg.design=false;cfg.voice='QA A.wav';refreshVoice();document.getElementById('voice').value='QA B.wav';document.getElementById('script').value='Fresh queue test';action('enqueue')");
    if(!w.check("queue.length===1&&queue[0].voice==='QA B.wav'"))throw Error("New job used stale profile");
  }
  w.check("closeModal(false);running=null;queue=[];paused=true");
  // Successful direct enqueue shows a localized toast; validation failure does not.
  w.check("closeModal(false);running=null;queue=[];paused=true;cfg.model='omnivoice-bf16.gguf';cfg.design=false;voices=[{file:'test.wav',text:'QA reference'}];cfg.voice='test.wav';refreshVoice();document.getElementById('script').value='';document.getElementById('toast').hidden=true;action('enqueue')");
  if (!w.document.getElementById("toast").hidden || w.check("queue.length")) throw Error("False enqueue confirmation: " + locale);
  w.check("document.getElementById('script').value='Queue test';action('enqueue')");
  if (!dict.strings["Agregado a la cola"] || w.document.getElementById("toast").hidden ||
      w.document.getElementById("toast").textContent !== dict.strings["Agregado a la cola"] ||
      !w.document.getElementById("toast").classList.contains("queue-toast") ||
      w.check("queue.length") !== 1 || w.check("running"))
    throw Error("Missing localized enqueue confirmation: " + locale);
  w.check("action('enqueue')");
  if (!w.document.getElementById("toast").classList.contains("queue-toast") || w.check("queue.length") !== 2)
    throw Error("Repeated enqueue animation: " + locale);
  w.check("toast('Other notice')");
  if (w.document.getElementById("toast").classList.contains("queue-toast"))
    throw Error("Animation unexpectedly applied to unrelated notice: " + locale);
  // Pure TTS catalog and generation: no reference WAV or description, keep cloning settings.
  const syntheticTTS = "test-tts-preset.gguf", syntheticDefault = "test-tts-default.gguf";
  w.check(`closeModal(false);running=null;online=false;queue=[];paused=true;
    const a=${JSON.stringify(syntheticTTS)}, b=${JSON.stringify(syntheticDefault)};
    const base=state.profiles["omnivoice-bf16.gguf"], entry=state.catalog.models["omnivoice-bf16.gguf"];
    state.profiles={...state.profiles,[a]:{family:base.family,task:"tts",tts_only:true,voice_ref:false,voices:["speaker-one","speaker-two"],default_voice:"speaker-two",tts_controls:["speaker_id","temperature"],tts_defaults:{temperature:0.6},tts_primary:[{name:"temperature",type:"float",default:0.6,min:0.1,max:0.9}],tts_options:[{name:"speed",type:"float",default:1,min:0.5,max:2},{name:"pace",type:"enum",values:["slow","fast"]}]},[b]:{family:base.family,task:"tts",tts_only:true,voice_ref:false,tts_controls:[]}};
    state.catalog={...state.catalog,models:{...state.catalog.models,[a]:entry,[b]:entry}};
    state.installed=[...new Set([...state.installed,a,b,"omnivoice-bf16.gguf"])];
    voices=[{file:"saved-reference.wav",text:"Hi"}];cfg.voice="saved-reference.wav";choose(a);modelsDialog();`);
  if (Array.from(w.document.getElementById("filter").options).map(o=>o.value).join(",") !== ",clone,design,tts,local")
    throw Error("Wrong TTS filter order: "+locale);
  if (w.document.getElementById("filter").querySelector('[value="tts"]').textContent !== "TTS")
    throw Error("TTS acronym translated: "+locale);
  w.check("filter='tts';renderModels()");
  if (!w.check(`names.includes(${JSON.stringify(syntheticTTS)})&&names.includes(${JSON.stringify(syntheticDefault)})&&!names.includes("omnivoice-bf16.gguf")&&names.includes("backbone-q4_0.gguf")&&names.includes("backbone-q8_0.gguf")&&names.every(n=>isTTS(state.profiles[n])||state.profiles[n].family==="zonos3_small")`))
    throw Error("TTS filter classification: "+locale);
  w.check("closeModal(false)");
  const ttsVoice=w.document.getElementById("voice");
  if (ttsVoice.disabled || ttsVoice.value!=="speaker-two" || w.check("cfg.voice")!=="saved-reference.wav" ||
      !w.document.getElementById("instructionsBox").hidden || !w.document.getElementById("mode").disabled ||
      w.document.getElementById("mode").textContent!==dict.strings["Modo TTS"])
    throw Error("TTS preset controls/default: "+locale);
  if (!w.document.getElementById("language").closest(".generation-control-group").hidden ||
      !w.document.getElementById("seedMode").closest(".generation-control-group").hidden ||
      !w.document.querySelector('[data-action="seeds"]').hidden ||
      !w.document.querySelector('[data-action="profiles"]').hidden)
    throw Error("Unsupported TTS controls still visible: "+locale);
  w.check("cfg.temperature=1.2;settings(1)");
  const temperature=w.document.getElementById("s_temperature");
  const speed=w.document.getElementById("s_tts_speed");
  const pace=w.document.getElementById("s_tts_pace");
  if (!temperature || temperature.value!=="0.6" || temperature.min!=="0.1" || temperature.max!=="0.9" ||
      !speed || speed.value!=="1" || !pace || pace.value!=="" ||
      w.document.getElementById("s_top_p") || w.document.getElementById("s_max_tokens"))
    throw Error("Wrong model-specific TTS advanced settings: "+locale);
  temperature.value="0.7";temperature.onchange();
  speed.value="1.25";speed.onchange();
  pace.value="fast";pace.onchange();
  w.check("settings(0)");
  if (w.document.getElementById("s_prefill") || w.document.getElementById("s_disk") ||
      Array.from(w.document.querySelectorAll(".settings aside button")).some(b=>b.textContent===dict.strings["Dividir"]))
    throw Error("Clone-only TTS advanced settings still visible: "+locale);
  w.check("closeModal(false)");
  ttsVoice.value="speaker-one";ttsVoice.onchange({target:ttsVoice});
  w.check("document.getElementById('script').value='TTS test';document.getElementById('instructions').value='unneeded';action('enqueue')");
  if (!w.check("queue.length===1&&queue[0].speaker_id==='speaker-one'&&!queue[0].design&&queue[0].instructions===''&&queue[0].seed===undefined&&queue[0].language===undefined&&queue[0].voice===undefined&&queue[0].temperature===0.7&&queue[0].tts_options.speed===1.25&&queue[0].tts_options.pace==='fast'&&cfg.temperature===1.2"))
    throw Error("TTS queued job must preserve exact preset without instructions: "+locale);
  w.check(`choose(${JSON.stringify(syntheticDefault)});cfg.voice="";document.getElementById('script').value='No reference';action('enqueue')`);
  if (!ttsVoice.disabled || !ttsVoice.hidden || ttsVoice.options[0].textContent!==dict.strings["Voz predeterminada"] ||
      w.check("queue.length")!==2 || w.check("queue[1].speaker_id")!==undefined ||
      w.document.getElementById("modal").open)
    throw Error("TTS requires neither reference nor preset: "+locale);
  w.check(`cfg.voice="saved-reference.wav";choose(${JSON.stringify(syntheticTTS)})`);
  if (ttsVoice.value!=="speaker-one") throw Error("Lost model-specific preset: "+locale);
  w.check('choose("omnivoice-bf16.gguf")');
  if (ttsVoice.value!=="saved-reference.wav" || ttsVoice.disabled || w.check("cfg.speaker_id")!==undefined)
    throw Error("TTS affected existing cloning profile: "+locale);
  // Saved TTS history keeps a TTS-specific menu after switching back to cloning.
  w.check(`library({voices:[{file:"saved-reference.wav",text:"Hi"}],files:[{file:"tts-history.wav",model:${JSON.stringify(syntheticTTS)},mode:"tts",tts_only:true,design:true,instructions:"do not reuse",seed:123,seconds:1.2}]})`);
  w.document.querySelector(".audioRow").dispatchEvent(new w.MouseEvent("contextmenu",{bubbles:true,clientX:20,clientY:20}));
  const menuButtons=Array.from(w.document.querySelectorAll("#menu button")).map(b=>b.dataset.help);
  if (menuButtons.includes("create") || menuButtons.includes("reuseInstructions") || menuButtons.includes("reuseSeed") ||
      !menuButtons.includes("reuseText") || !w.document.getElementById("fromAudio").hidden)
    throw Error("TTS history exposes clone/design context menu: "+locale);
  w.check("hideMenu()");
  // Positive and negative history instruction capability checks. Reuse is
  // independent of cloning/design profile creation and of the current model.
  const instructedTTS="qwen3-tts-12hz-1.7b-customvoice-q8_0.gguf";
  w.check("state.installed.push("+JSON.stringify(instructedTTS)+");choose("+JSON.stringify(instructedTTS)+")");
  w.check("library({voices:[],files:[{file:'instructed.wav',model:"+JSON.stringify(instructedTTS)+",mode:'tts',tts_only:true,instructions:'Speak calmly',seconds:1}]})");
  w.document.querySelector(".audioRow").dispatchEvent(new w.MouseEvent("contextmenu",{bubbles:true,clientX:20,clientY:20}));
  const reuseInstruction=w.document.querySelector("#menu button[data-help='reuseInstructions']");
  if (!reuseInstruction || w.document.querySelector("#menu button[data-help='create']")) throw Error("Instruction-compatible TTS history: "+locale);
  reuseInstruction.onclick();
  if (w.document.getElementById("instructions").value!=="Speak calmly") throw Error("Reuse TTS instructions: "+locale);
  w.check("hideMenu()");
  // Exercise all 140 model token controls and ensure the persisted selection
  // belongs to its exact model, not the previously selected model.
  if (locale === "en") {
    for (const [name,p] of Object.entries(profiles)) {
      w.check("state.installed.push("+JSON.stringify(name)+");choose("+JSON.stringify(name)+");settings(1)");
      const input=w.document.getElementById("s_max_tokens"), spec=p.token_limit;
      if (!spec) {
        if(input || w.check("jobConfig().max_tokens")!==undefined) throw Error("Unsupported token limit: "+name);
        continue;
      }
      if (!input || +input.min!==spec.min || +input.max!==spec.max || +input.step!==128) throw Error("Token range: "+name);
      const up=w.document.getElementById("tokenUp"), down=w.document.getElementById("tokenDown");
      input.value=Math.min(spec.max,Math.max(spec.min,256));input.onchange();
      let base=+input.value;up.onclick();
      if (+input.value!==Math.min(spec.max,base+128)) throw Error("Token step up: "+name);
      base=+input.value;down.onclick();
      let lower=Math.max(spec.min,base-128);
      if (+input.value!==lower) throw Error("Token step down: "+name);
      input.value=999999;input.onchange();
      if (+input.value!==spec.max || !up.disabled || w.check("jobConfig().max_tokens")!==spec.max ||
        w.check("cfg.tokenLimits["+JSON.stringify(name)+"]")!==spec.max) throw Error("Token upper clamp/persistence: "+name);
      input.value=-999999;input.onchange();
      if (+input.value!==128 || spec.min!==128 || !down.disabled) throw Error("Token lower clamp: "+name);
      if(spec.auto!==undefined){
        w.document.getElementById("tokenAuto").click();
        if(input.value!=="" || !down.disabled || w.check("jobConfig().max_tokens")!==spec.auto) throw Error("Automatic token mode: "+name);
        up.click();
        if(+input.value!==128) throw Error("Automatic to minimum: "+name);
      }
      input.value=Math.min(spec.max,Math.max(spec.min,384));input.onchange();
    }
    const a="m5-tts-50m-voiceclone-q8_0.gguf", b="qwen3-tts-12hz-1.7b-voicedesign-q8_0.gguf";
    w.check("choose("+JSON.stringify(a)+");settings(1)");w.document.getElementById("s_max_tokens").value=500;w.document.getElementById("s_max_tokens").onchange();
    w.check("choose("+JSON.stringify(b)+");settings(1)");w.document.getElementById("s_max_tokens").value=1024;w.document.getElementById("s_max_tokens").onchange();
    w.check("choose("+JSON.stringify(a)+");settings(1)");
    if (+w.document.getElementById("s_max_tokens").value!==500 ||
        w.check("cfg.tokenLimits["+JSON.stringify(b)+"]")!==1024) throw Error("Independent token preferences");
  }
  // Test each actual TTS model contract against the selected UI once.
  if (locale === "en") {
    const pureProfiles=Object.entries(profiles).filter(([,p])=>p.tts_only);
    for (const [name,p] of pureProfiles) {
      w.check(`state.installed.push(${JSON.stringify(name)});choose(${JSON.stringify(name)});settings(1)`);
      const expected=[...["temperature","top_p","top_k","max_tokens","repetition_penalty","steps","guidance"].filter(k=>p.tts_controls.includes(k)),
        ...(p.tts_options||[]).map(o=>"tts_"+o.name)];
      const actual=Array.from(w.document.querySelectorAll(".settings input[id^=s_],.settings select[id^=s_]")).map(e=>e.id.slice(2));
      if (expected.length && actual.join(",")!==expected.join(","))
        throw Error("Wrong advanced controls for "+name+": "+actual+" expected "+expected);
      if (w.document.getElementById("seedMode").closest(".generation-control-group").hidden===p.tts_controls.includes("seed") ||
          w.document.getElementById("language").closest(".generation-control-group").hidden===p.tts_controls.includes("language") ||
          w.document.getElementById("instructionsBox").hidden===p.tts_controls.includes("instructions") ||
          w.document.getElementById("voice").hidden===!!p.voices?.length)
        throw Error("Wrong model-specific controls for "+name);
      w.check("closeModal(false)");
    }
  }
  w.close();
}
if (missing.size || packs.length < 101) throw Error([...missing].join(","));
console.log(packs.length, missing.size, [...missing].slice(0, 8));
