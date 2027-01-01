const fs=require("fs"),{JSDOM}=require("jsdom");
const profiles=require("../assets/profiles.json"),catalog=require("../assets/models.json"),english=require("../assets/languages/en.json");
const source=fs.readFileSync("src/ui.js","utf8"),html=fs.readFileSync("src/index.html","utf8"),css=fs.readFileSync("src/style.css","utf8");
if(!/#instructionPresets\.omnivoice-grid\s*\{[^}]*grid-template-columns:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\)/.test(css))throw Error("OmniVoice requires 3 columns");
const files=fs.readdirSync("assets/languages").filter(x=>x.endsWith(".json"));
const langs=Object.fromEntries(files.map(n=>[n.slice(0,-5),require("../assets/languages/"+n).name]));
for(const f of files){
 const locale=f.slice(0,-5),dict=require("../assets/languages/"+f),w=new JSDOM(html,{runScripts:"outside-only",pretendToBeVisual:true}).window;
 w.ipc={postMessage:()=>{}};w.HTMLDialogElement.prototype.showModal=function(){this.open=true};w.HTMLDialogElement.prototype.close=function(){this.open=false};w.HTMLMediaElement.prototype.pause=w.HTMLMediaElement.prototype.load=()=>{};w.HTMLCanvasElement.prototype.getContext=()=>({clearRect(){}});
 w.eval(source+"\nwindow.check=(s)=>eval(s)");
 const fixed=Object.keys(profiles).filter(k=>profiles[k].instruction_values||profiles[k].instruction_groups);const free="qwen3-tts-12hz-1.7b-voicedesign-q8_0.gguf";
 w.receive({event:"init",appVersion:"2.0.8",cpu:4,instance:1,dict,langs,locale,english:english.strings,englishTips:english.tips,profiles,catalog,installed:[...fixed,free],jobs:[],settings:{},library:{voices:[],files:[]},gpu:{name:"Test",backend:"vulkan",vram:8192},missing:[]});
 for(const name of fixed){
  w.check(`cfg.model=${JSON.stringify(name)};cfg.design=${profiles[name].family==="omnivoice"};refreshModels();setInstructionValue("")`);
  const p=profiles[name],group=p.instruction_groups||[{values:p.instruction_values}];const field=w.document.getElementById("instructions"),box=w.document.getElementById("instructionPresets"),sel=[...box.querySelectorAll("select")];
  if(!field.hidden||box.hidden||sel.length!==group.length)throw Error(`Selector geometry ${name} ${locale}`);
  sel.forEach((s,i)=>{if(JSON.stringify([...s.options].map(o=>o.value))!==JSON.stringify(["",...group[i].values]))throw Error(`Allowed values ${name} ${locale}`);});
  // Every listed value feeds the canonical backend field, and blank stays blank.
  sel.forEach((s,i)=>{for(const v of group[i].values){s.value=v;s.dispatchEvent(new w.Event("change",{bubbles:true}));if(!field.value.split(", ").includes(v))throw Error(`Lost preset ${name} ${v} ${locale}`);}s.value="";s.dispatchEvent(new w.Event("change",{bubbles:true}));});
  if(field.value!=="")throw Error(`Blank optional field ${name} ${locale}`);
  if(p.family==="libra_tts"&&!w.check('setInstructionValue("calm and soothing")'))throw Error("Trained style alias");
  if(p.family==="libra_tts"&&field.value!=="calm")throw Error("Trained style canonical");
  if(p.family==="omnivoice"){sel[0].value="female";sel[0].dispatchEvent(new w.Event("change"));sel[1].value="young adult";sel[1].dispatchEvent(new w.Event("change"));if(field.value!=="female, young adult")throw Error("Combined attributes");
    if(!box.classList.contains("omnivoice-grid")||w.document.getElementById("instructionsBox").hidden||sel.length!==6)throw Error("OmniVoice design grid");
    w.check("cfg.design=false;refreshModels()");
    if(!w.document.getElementById("instructionsBox").hidden||w.check("currentInstruction()")!==""||w.check("jobConfig().instructions")!=="")throw Error("OmniVoice cloning must hide and omit attributes");
    w.check("cfg.design=true;refreshModels()");
    if(w.document.getElementById("instructionsBox").hidden||w.check("currentInstruction()")!=="female, young adult")throw Error("OmniVoice design attributes must survive mode switch");}
 }
 w.check(`cfg.model=${JSON.stringify(free)};cfg.design=true;refreshModels()`);if(w.document.getElementById("instructions").hidden||!w.document.getElementById("instructionPresets").hidden)throw Error("Free text model changed "+locale);
 w.close();
}
console.log(`${files.length} locales: fixed style/attribute selectors, blank, aliases, combinations and free text passed`);
