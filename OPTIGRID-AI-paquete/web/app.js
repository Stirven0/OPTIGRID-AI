// OPTIGRID-AI · lógica de la interfaz: parámetros, llamada a /solve y resultados

const defaults = {
  demand: [1200, 1800, 2000],
  costs: [[110, 85, 60], [45, 45, 0], [50, 50, 50], [75, 75, 75]],
  caps: [[5000, 5000, 5000], [600, 1000, 0], [500, 500, 500], [800, 800, 800]],
  emissions: [500, 0, 0, 250],
  emission_limit: 1200,
  renewable_min: 1500,
};
const BASE_COST = 422500, BASE_EMISSIONS = 2187.5;
const sources = ['Red tradicional', 'Solar fotovoltaica', 'Parque eólico', 'Cogeneración a gas'];
const short = ['Red', 'Solar', 'Eólica', 'Gas'];
const cls = ['grid', 'solar', 'wind', 'gas'];
const blocks = ['Pico', 'Medio', 'Valle'];

const $ = id => document.getElementById(id);
const fmt = n => new Intl.NumberFormat('es-CO', { maximumFractionDigits: 1 }).format(n);
const usd = n => '$' + new Intl.NumberFormat('es-CO', { maximumFractionDigits: 0 }).format(n);
const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const sw = e => `<span class="sw" style="background:var(--${cls[e]})"></span>`;

// ---------------------------------------------------------------- parámetros
// Prefijos de los campos: demanda d, costo c, capacidad k, emisiones e.
function input(id, value, label) {
  return `<input type="number" min="0" step="any" id="${id}" value="${value}" aria-label="${esc(label)}">`;
}

function buildInputs() {
  const head = '<span></span>' + blocks.map(b => `<span class="colhead">${b}</span>`).join('');
  let h = `<div class="group"><h3>Demanda mensual (MWh)</h3><div class="grid">${head}<label>Demanda</label>`
    + defaults.demand.map((v, t) => input('d' + t, v, `Demanda ${blocks[t]}`)).join('') + '</div></div>';
  for (const [key, prefix, title] of [['costs', 'c', 'Costo (USD/MWh)'], ['caps', 'k', 'Capacidad máxima (MWh)']]) {
    h += `<div class="group"><h3>${title}</h3><div class="grid">${head}`;
    sources.forEach((s, e) => {
      h += `<label>${sw(e)}${short[e]}</label>`
        + defaults[key][e].map((v, t) => input(`${prefix}${e}${t}`, v, `${title} ${s} ${blocks[t]}`)).join('');
    });
    h += '</div></div>';
  }
  h += '<div class="group"><h3>Emisiones (kg CO₂/MWh)</h3>';
  sources.forEach((s, e) => {
    h += `<div class="fieldrow"><label>${sw(e)} ${s}</label>${input('e' + e, defaults.emissions[e], `Emisiones ${s}`)}</div>`;
  });
  h += '</div><div class="group"><h3>Regulación</h3>'
    + `<div class="fieldrow"><label for="limit">Límite de emisiones (t CO₂/mes)</label>${input('limit', defaults.emission_limit, 'Límite de emisiones')}</div>`
    + `<div class="fieldrow"><label for="renew">Mínimo renovable (MWh)</label>${input('renew', defaults.renewable_min, 'Mínimo renovable')}</div></div>`;
  $('inputs').innerHTML = h;
}

function payload() {
  return {
    demand: defaults.demand.map((_, t) => +$('d' + t).value),
    costs: defaults.costs.map((r, e) => r.map((_, t) => +$('c' + e + t).value)),
    caps: defaults.caps.map((r, e) => r.map((_, t) => +$('k' + e + t).value)),
    emissions: defaults.emissions.map((_, e) => +$('e' + e).value),
    emission_limit: +$('limit').value,
    renewable_min: +$('renew').value,
  };
}

// ---------------------------------------------------------------- cálculo
let lastResult = null, lastInput = null;

function clearResults(message) {
  lastResult = null;
  for (const id of ['analysis', 'table', 'charts']) $(id).innerHTML = '';
  $('dispatch').innerHTML = '<p class="empty">Sin plan de abastecimiento. Sube el límite de emisiones, baja el mínimo renovable o amplía alguna capacidad, y vuelve a calcular.</p>';
  $('metrics').innerHTML = ['Costo mensual', 'Ahorro', 'Emisiones', 'Renovables']
    .map(k => `<div class="kpi"><dt>${k}</dt><dd>—</dd></div>`).join('');
  $('csv').disabled = $('png').disabled = true;
  $('status').innerHTML = `<div class="status error">${esc(message)}</div>`;
}

async function calculate() {
  const btn = $('solve');
  btn.disabled = true; btn.textContent = 'Calculando…';
  $('engine').textContent = 'Calculando y simulando mejoras…'; $('engine').classList.add('busy');
  try {
    const p = payload();
    const r = await fetch('/solve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }).then(x => x.json());
    if (!r.ok) { clearResults(r.message); return; }
    lastResult = r; lastInput = p;
    $('csv').disabled = $('png').disabled = false;
    render(r, p);
    requestAI(p, r);
  } catch (e) {
    clearResults('No se pudo conectar con el optimizador. Cierra y vuelve a abrir la aplicación.');
  } finally {
    btn.disabled = false; btn.textContent = 'Calcular solución';
    $('engine').textContent = 'Optimizador local listo'; $('engine').classList.remove('busy');
  }
}

// ---------------------------------------------------------------- resultados
function render(r, p) {
  renderDispatch(r, p);
  renderKpis(r, p);
  renderStatus(r, p);
  renderTable(r, p);
  renderCompare(r);
  renderAnalysis(r.analysis);
}

function renderDispatch(r, p) {
  $('legend').innerHTML = sources.map((s, e) => `<li>${sw(e)}${short[e]}</li>`).join('');
  const max = Math.max(...p.demand, 1);
  $('dispatch').innerHTML = blocks.map((b, t) => {
    const used = [0, 1, 2, 3].filter(e => r.matrix[e][t] > 0.5).sort((a, c) => p.costs[a][t] - p.costs[c][t]);
    const segs = used.map(e => {
      const v = r.matrix[e][t], share = 100 * v / p.demand[t];
      const label = share >= 9 ? `<span>${short[e]}</span><span>${fmt(v)} <small>MWh</small></span>` : '';
      return `<div class="seg ${cls[e]}" style="flex-basis:${share}%;background:var(--${cls[e]})" title="${short[e]}: ${fmt(v)} MWh a ${usd(p.costs[e][t])}">${label}</div>`;
    }).join('');
    const price = r.marginal_price ? r.marginal_price[t] : null;
    return `<div class="block">
      <div class="block-head"><strong>${b}</strong><span>${fmt(p.demand[t])} MWh</span></div>
      <div class="track"><div class="stack" style="height:${100 * p.demand[t] / max}%">${segs}</div></div>
      ${price !== null ? `<div class="price">${usd(price)}<small> /MWh marginal</small></div>` : ''}
      <div class="block-foot"><span>Costo del bloque</span><b>${usd(r.block_costs[t])}</b></div>
    </div>`;
  }).join('');
}

function renderKpis(r, p) {
  const items = [
    ['Costo mensual', usd(r.total_cost), `${usd(BASE_COST)} sin optimizar`],
    ['Ahorro', `<span class="up">${usd(r.saving_usd)}</span>`, `${fmt(r.saving_pct)} % menos cada mes`],
    ['Emisiones', `${fmt(r.emissions_tons)} t`, `Límite: ${fmt(p.emission_limit)} t CO₂`],
    ['Renovables', `${fmt(r.renewable_pct)} %`, `${fmt(r.renewable_mwh)} MWh solar y eólica`],
  ];
  $('metrics').innerHTML = items.map(([k, v, s]) => `<div class="kpi"><dt>${k}</dt><dd>${v}<small>${s}</small></dd></div>`).join('');
}

function renderStatus(r, p) {
  const ok = r.emissions_compliant && r.renewable_compliant;
  const text = ok
    ? `Cumple la regulación: ${fmt(r.emission_margin)} t de CO₂ por debajo del límite y ${fmt(r.renewable_mwh - p.renewable_min)} MWh renovables por encima del mínimo. Emite ${fmt(r.emissions_reduction_tons)} t menos que la operación sin optimizar (${fmt(r.emissions_reduction_pct)} %).`
    : 'La solución no cumple alguna restricción regulatoria. Revisa el límite de emisiones y la cuota renovable.';
  $('status').innerHTML = `<div class="status ${ok ? '' : 'warn'}">${text}</div>`;
}

function renderTable(r, p) {
  const total = a => a.reduce((x, y) => x + y, 0);
  const cell = v => `<td class="${v < 0.5 ? 'zero' : ''}">${fmt(v)}</td>`;
  const rows = sources.map((s, e) => `<tr><td>${sw(e)}${s}</td>${r.matrix[e].map(cell).join('')}<td>${fmt(total(r.matrix[e]))}</td></tr>`).join('');
  $('table').innerHTML = `<table>
    <thead><tr><th>Fuente</th>${blocks.map(b => `<th>${b}</th>`).join('')}<th>Total</th></tr></thead>
    <tbody>${rows}</tbody>
    <tfoot>
      <tr><td>Demanda cubierta</td>${p.demand.map(v => `<td>${fmt(v)}</td>`).join('')}<td>${fmt(total(p.demand))}</td></tr>
      <tr><td>Costo (USD)</td>${r.block_costs.map(v => `<td>${usd(v)}</td>`).join('')}<td>${usd(r.total_cost)}</td></tr>
    </tfoot></table>`;
}

function renderCompare(r) {
  const group = (title, base, opt, f, verb) => {
    const max = Math.max(base, opt, 1);
    return `<div class="cmp"><h3>${title}</h3>
      <div class="cmp-row"><span>Sin optimizar</span><div class="cmp-bar" style="width:${100 * base / max}%">${f(base)}</div></div>
      <div class="cmp-row"><span>Optimizado</span><div class="cmp-bar opt" style="width:${100 * opt / max}%">${f(opt)}</div></div>
      <p class="cmp-note">${fmt(100 * (base - opt) / base)} % ${verb}</p></div>`;
  };
  $('charts').innerHTML = group('Costo mensual', BASE_COST, r.total_cost, usd, 'de ahorro')
    + group('Emisiones (t CO₂)', BASE_EMISSIONS, r.emissions_tons, fmt, 'menos emisiones');
}

function co2Tag(x) {
  if (Math.abs(x.co2) < 0.05) return '';
  return `<span class="co2 ${x.co2 < 0 ? 'good' : 'bad'}">${x.co2 < 0 ? '−' : '+'}${fmt(Math.abs(x.co2))} t CO₂</span>`;
}

// ---------------------------------------------------------------- IA en la nube
let aiTicket = 0, aiState = null;

async function requestAI(p, r) {
  const ticket = ++aiTicket;  // si el usuario recalcula, se ignoran respuestas viejas
  aiState = null;
  let status;
  try { status = await fetch('/ia/estado').then(x => x.json()); } catch (e) { status = { configurada: false }; }
  if (ticket !== aiTicket) return;
  if (!status.configurada) {
    setAIBar('off', 'IA en la nube sin configurar: se muestran las recomendaciones del motor local. Para activarla, copia <code>.env.example</code> como <code>.env</code> junto a la aplicación y escribe tu clave de Groq u OpenRouter.');
    return;
  }
  setAIBar('busy', `Consultando a ${esc(status.modelo)} en ${esc(status.servicio)}… Mientras tanto se muestran las recomendaciones del motor local.`);
  let res;
  try {
    res = await fetch('/ia/recomendar', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }).then(x => x.json());
  } catch (e) { res = { ok: false, message: 'No se pudo consultar la IA.' }; }
  if (ticket !== aiTicket) return;
  if (!res.ok) { setAIBar('warn', `${esc(res.message)} Se muestran las recomendaciones del motor local.`); return; }
  aiState = { res, local: r.analysis, showing: 'ia' };
  showAI();
}

function setAIBar(kind, html) { $('ia-bar').className = `ia-bar ${kind}`; $('ia-bar').innerHTML = html; }

function showAI() {
  if (!aiState) return;
  const { res, local, showing } = aiState;
  const other = showing === 'ia' ? 'Ver versión del motor local' : 'Ver versión de la IA';
  setAIBar('on', `${showing === 'ia' ? `Redactado por <b>${esc(res.modelo)}</b> (${esc(res.servicio)}) a partir de las simulaciones del optimizador.` : 'Versión del motor local, sin IA.'} <button class="link" id="ia-toggle">${other}</button>`);
  $('ia-toggle').onclick = () => { aiState.showing = showing === 'ia' ? 'local' : 'ia'; showAI(); };
  if (showing === 'local') { renderAnalysis(local); return; }
  renderAnalysis({
    summary: local.summary,
    intro: res.resumen,
    introVerified: res.resumen_verificado,
    recommendations: [...res.recomendaciones,
      ...local.recommendations.filter(x => x.type === 'combinado' || x.saving < 1)
        .filter(x => !res.recomendaciones.some(y => y.type === x.type))],
  });
}

function renderAnalysis(a) {
  const el = $('analysis');
  if (!a) { el.innerHTML = ''; return; }
  const recs = a.recommendations;
  const gains = recs.filter(x => x.saving >= 1 && x.type !== 'combinado');
  if (!a.intro) gains.sort((x, y) => y.saving - x.saving);  // la IA ya entrega su propio orden de prioridad
  const unver = x => x.verified === false ? '<span class="unver" title="La IA mencionó un monto que no aparece en las simulaciones del optimizador">Cifras sin verificar</span>' : '';
  const combined = recs.find(x => x.type === 'combinado');
  const info = recs.filter(x => !gains.includes(x) && x !== combined);
  let h = a.intro ? `<p class="ia-intro">${esc(a.intro)}${a.introVerified === false ? ' ' + unver({ verified: false }) : ''}</p>` : '';
  if (gains.length) {
    const [top, ...rest] = gains;
    h += `<div class="featured"><div class="amount">${usd(top.saving)}<small> menos al mes</small>${co2Tag(top)}</div>
      <h3>${esc(top.title)}${unver(top)}</h3><p>${esc(top.text)}</p></div>`;
    if (rest.length) {
      h += '<ul class="reclist">' + rest.map(x => `<li><div class="rec-row"><h3>${esc(x.title)}${co2Tag(x)}${unver(x)}</h3>
        <span class="val good">−${usd(x.saving)}/mes</span></div><p>${esc(x.text)}</p></li>`).join('') + '</ul>';
    }
  } else {
    h += '<p class="lede">Con estos datos no hay una mejora que reduzca el costo.</p>';
  }
  if (combined) h += `<div class="combined"><h3>${esc(combined.title)}: ${usd(combined.saving)} menos al mes</h3><p>${esc(combined.text)}</p></div>`;
  if (info.length) {
    h += '<p class="subhead">Riesgos y límites</p><ul class="reclist">' + info.map(x => `<li><div class="rec-row"><h3>${esc(x.title)}${co2Tag(x)}</h3>
      ${x.saving <= -1 ? `<span class="val bad">+${usd(-x.saving)}/mes</span>` : ''}</div><p>${esc(x.text)}</p></li>`).join('') + '</ul>';
  }
  h += `<details class="explain"><summary>Por qué el modelo eligió este plan</summary><ul>${a.summary.map(s => `<li>${esc(s)}</li>`).join('')}</ul></details>`;
  el.innerHTML = h;
}

// ---------------------------------------------------------------- descargas
function download(name, blob) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

$('csv').onclick = () => {
  if (!lastResult) return;
  const rows = [['Fuente (MWh)', ...blocks, 'Total MWh'],
    ...sources.map((s, e) => [s, ...lastResult.matrix[e], lastResult.matrix[e].reduce((a, b) => a + b, 0)]),
    ['Costo por bloque (USD)', ...lastResult.block_costs, lastResult.total_cost]];
  download('matriz_abastecimiento.csv', new Blob(['﻿' + rows.map(r => r.map(v => String(v).replaceAll(';', ',')).join(';')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
};

$('png').onclick = () => {
  if (!lastResult) return;
  const css = getComputedStyle(document.documentElement), v = n => css.getPropertyValue(n).trim();
  const font = 'Bahnschrift, "Segoe UI", sans-serif';
  const c = document.createElement('canvas'); c.width = 1000; c.height = 480;
  const x = c.getContext('2d');
  x.fillStyle = v('--paper'); x.fillRect(0, 0, c.width, c.height);
  x.fillStyle = v('--ink'); x.font = `bold 28px ${font}`; x.fillText('OPTIGRID-AI: comparación mensual', 40, 52);
  const g = [{ title: 'Costo (USD/mes)', a: BASE_COST, b: lastResult.total_cost, f: usd },
    { title: 'Emisiones (t CO₂/mes)', a: BASE_EMISSIONS, b: lastResult.emissions_tons, f: fmt }];
  g.forEach((d, i) => {
    const left = 40 + i * 480, top = 90, max = Math.max(d.a, d.b) * 1.12;
    x.fillStyle = '#fff'; x.fillRect(left, top, 440, 340);
    x.fillStyle = v('--ink'); x.font = `bold 20px ${font}`; x.fillText(d.title, left + 18, top + 34);
    [d.a, d.b].forEach((n, j) => {
      const h = n / max * 225, bx = left + 95 + j * 180, by = top + 280 - h;
      x.fillStyle = j ? v('--ink') : '#b7c0c9'; x.fillRect(bx, by, 78, h);
      x.fillStyle = v('--ink'); x.font = `15px ${font}`;
      x.fillText(d.f(n), bx - 6, by - 8); x.fillText(j ? 'Optimizado' : 'Sin optimizar', bx - 8, top + 312);
    });
  });
  c.toBlob(b => download('comparacion_costos_emisiones.png', b), 'image/png');
};

// ---------------------------------------------------------------- inicio
buildInputs();
$('reset').onclick = () => { buildInputs(); calculate(); };
$('solve').onclick = calculate;
calculate();
