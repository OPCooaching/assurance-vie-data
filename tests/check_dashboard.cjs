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
    ["#summary","#strategy-details","#history-body","#status","#bernard-momentum"]);
  await check("index.html",'initOverview(["data/academic.json","data/chatgpt.json","data/claude.json"])',
    ["#summary","#metrics-body","#group-breakdown","#status","#review-banner"]);
  await check("claude.html", 'initDashboard("data/claude.json")',
    ["#summary","#strategy-details","#metrics-body","#status","#mouvements"], false);
  await check("academic.html", 'initDashboard("data/academic.json")', ["#metrics-body"], false);
  await check("screener.html", 'loadJSON("data/indicators.json").then(data=>{renderGroups(data.groups);renderExternal(data.external_observations);})',
    ["#indicator-groups","#external-observations"]);
  await Promise.all([
    verifyPortfolioChart('index.html', 'overview', 7),
    verifyPortfolioChart('academic.html', 'academic', 8),
    verifyPortfolioChart('chatgpt.html', 'chatgpt', 6),
    verifyPortfolioChart('claude.html', 'claude', 9)
  ]);
  console.log('PASS portfolio charts and legend toggles');
})().catch(error=>{console.error(error);process.exitCode=1;});

async function verifyPortfolioChart(page, scope, size) {
  const section = element();
  const legend = element();
  const canvas = element();
  canvas.id = 'portfolio-comparison';
  section.dataset = {portfolioChart: scope};
  const start = element(), end = element(), preset = element(), period = element();
  section.querySelector = selector => ({
    canvas, '.portfolio-legend': legend, '.portfolio-chart-period': period,
    '.portfolio-start': start, '.portfolio-end': end, '.portfolio-preset': preset,
    '.portfolio-chart-status': element(), '.portfolio-plot': element()
  })[selector] || null;

  function element() {
    return {
      children: [], attributes: {}, style: {setProperty() {}},
      append(...children) {this.children.push(...children);},
      setAttribute(name, value) {this.attributes[name] = value;},
      addEventListener(name, callback) {this[name] = callback;}
    };
  }

  let rendered;
  const context = vm.createContext({
    console,
    document: {querySelector: () => section, createElement: element},
    fetch: async path => ({ok:true, json:async () => JSON.parse(fs.readFileSync('docs/' + path,'utf8'))}),
    Chart: class {
      constructor(_, configuration) {this.data = configuration.data; this.options = configuration.options; rendered = this;}
      isDatasetVisible(position) {return this.data.datasets[position].hidden !== true;}
      setDatasetVisibility(position, visible) {this.data.datasets[position].hidden = !visible;}
      update() {}
    }
  });
  const html = fs.readFileSync('docs/' + page, 'utf8');
  assert.equal((html.match(/data-portfolio-chart=/g) || []).length, 1, page);
  vm.runInContext(fs.readFileSync('docs/assets/strategy-colors.js', 'utf8'), context);
  vm.runInContext(fs.readFileSync('docs/assets/bernard-real.js', 'utf8'), context);
  await new Promise(resolve => setImmediate(resolve));
  const datasets = rendered.data.datasets;
  assert.equal(datasets.length, size, page);
  assert.equal(datasets[0].label, 'Bernard réel');
  assert.equal(datasets[0].borderColor, '#ffffff');
  if (scope === 'academic') {
    const momentum = datasets.find(curve => curve.label === 'Momentum académique 12 mois');
    const lookup = vm.runInContext('colorFor("academic_momentum")', context);
    assert.equal(momentum.borderColor, '#5ddaab');
    assert.equal(momentum.borderColor, lookup);
  }
  if (scope === 'academic' || scope === 'overview') {
    for (const category of ['ETF', 'OPCVM', 'Actions']) {
      const scenario = datasets.find(curve => curve.label === 'Variante Momentum · ' + category);
      assert(scenario, 'missing ' + category);
      assert(scenario.data.every(point => Number.isFinite(point.x)));
    }
  }
  assert.equal(datasets[0].borderWidth, 4);
  assert.equal(datasets[0].data[0].y, 0);
  assert(datasets[0].data.some(point => point.y === 1.17));
  assert.equal(start.value, '2026-09-08');
  assert(end.value >= '2026-12-22' || scope === 'chatgpt' || scope === 'claude');
  const entire = rendered.options.scales.x.min;
  preset.value = '30';
  preset.change();
  assert(rendered.options.scales.x.min > entire);
  preset.value = 'all';
  preset.change();
  assert.equal(rendered.options.scales.x.min, entire);
  assert(period.textContent.includes('septembre'));
  const historical = datasets[1].data.find(point => Number.isFinite(point.y));
  assert(historical.x < Date.parse('2026-12-10') / 86400000);

  assert(datasets.every(curve => curve.label !== 'Bernard origine'));
  if (scope === 'chatgpt' || scope === 'claude') {
    assert(datasets.slice(1).every(curve => curve.label.toLowerCase().startsWith(scope + ' ')));
  }
  assert(legend.children.every(button => button.attributes['aria-pressed'] === 'true'));
  legend.children[1].click();
  assert.equal(legend.children[1].attributes['aria-pressed'], 'false');
  assert(!rendered.isDatasetVisible(1));
  assert(rendered.isDatasetVisible(0));
}
