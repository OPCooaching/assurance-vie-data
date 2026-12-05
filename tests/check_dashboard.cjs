/* Smoke-test the actual page scripts against their published data. */
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

async function check(page, entry, required, charts = true) {
  const nodes = new Map();
  const node = () => ({innerHTML:"", textContent:"", append(){}, prepend(){}, after(){}, querySelector(){return null}});
  const context = vm.createContext({
    console,
    document: {querySelector(s) {if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},
      querySelectorAll(){return [];}, createElement:node},
    ...(charts ? {Chart: class {destroy(){}}} : {}),
    fetch: async path => ({ok:true, json:async()=>JSON.parse(fs.readFileSync("docs/"+path.split("?")[0],"utf8"))}),
  });
  const html = fs.readFileSync("docs/"+page,"utf8");
  for (const match of html.matchAll(/<script([^>]*)>([\s\S]*?)<\/script>/g)) {
    const src = match[1].match(/src="([^"]+)"/)?.[1];
    if (src?.startsWith("https:"))continue;
    const code = src ? fs.readFileSync("docs/"+src.split("?")[0],"utf8") : match[2];
    if (!src && code.trim().startsWith("init"))continue;
    vm.runInContext(code,context);
  }
  await vm.runInContext(entry,context);
  await new Promise(resolve => setImmediate(resolve));
  for (const selector of required) {
    const value=nodes.get(selector);
    assert(value && (value.innerHTML || value.textContent),page+": empty "+selector);
    assert(!value.innerHTML.includes("NaN"),page+": NaN "+selector);
  }
  console.log("PASS",page,charts ? "" : "(sans Chart.js)");
}
(async()=>{
  await check("chatgpt.html",'initDashboard("data/chatgpt.json")',
    ["#summary","#strategy-details","#history-body","#status"]);
  await check("academic.html",'initDashboard("data/academic.json")',
    ["#summary","#strategy-details","#history-body","#status"]);
  await check("index.html",'initOverview(["data/academic.json","data/chatgpt.json","data/claude.json"])',
    ["#summary","#metrics-body","#group-breakdown","#status","#review-banner"]);
  await check("claude.html", 'initDashboard("data/claude.json")',
    ["#summary","#strategy-details","#metrics-body","#status","#mouvements"], false);
  await check("academic.html", 'initDashboard("data/academic.json")', ["#metrics-body"], false);
  await check("screener.html", 'loadJSON("data/indicators.json").then(data=>{renderGroups(data.groups);renderExternal(data.external_observations);})',
    ["#indicator-groups","#external-observations"]);
})().catch(error=>{console.error(error);process.exitCode=1;});
