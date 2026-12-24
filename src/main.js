import { API_BASE } from './config.js';

const $ = (id) => document.getElementById(id);
let busy = false;
let lastRows = [];
let lastQuestion = '';
let lastSql = '';
let conversation = [];

/* ---------- 通用 UI ---------- */
function updateChainState() {
  const el = $('chainState');
  if (!el) return;
  const cls = [...document.querySelectorAll('#steps li')].map(li => li.className);
  if (!cls.length) return;
  let text = '未开始';
  if (cls.some(c => c.includes('err'))) text = '执行失败';
  else if (cls.some(c => c.includes('active'))) text = '进行中';
  else if (cls.every(c => c.includes('done'))) text = '已完成';
  else if (cls.some(c => c.includes('done'))) text = '部分完成';
  el.textContent = text;
  el.className = 'pill' + (text === '已完成' ? ' ok' : text === '执行失败' ? ' err' : '');
}
function setStep(i, state) {
  const li = document.querySelector(`[data-step="${i}"]`);
  if (li) li.className = state;
  updateChainState();
}
function resetSteps() {
  for (let i = 0; i < 7; i++) setStep(i, '');
}
function msg(text, type = 'ok') {
  const d = document.createElement('div');
  d.className = 'msg ' + type;
  d.textContent = text;
  $('messages').appendChild(d);
  if (type !== 'err') setTimeout(() => d.remove(), 6000);
}
function setBackendStatus(text, ok) {
  const el = $('backendStatus');
  el.textContent = text;
  el.className = 'status ' + (ok ? 'ok' : 'err');
}

/* ---------- 视图切换 ---------- */
const VIEWS = ['workbench', 'profiles', 'import', 'history', 'logs', 'chain'];
const VIEW_META = {
  workbench: '问数工作台',
  profiles: '数据源',
  import: '导入数据',
  history: '查询历史',
  logs: '日志分析',
  chain: '链路状态',
};
let currentView = 'workbench';

function showView(name) {
  if (!VIEWS.includes(name)) name = 'workbench';
  currentView = name;
  VIEWS.forEach(v => {
    const el = $('view-' + v);
    if (el) el.classList.toggle('hidden', v !== name);
  });
  document.querySelectorAll('.nav-item').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.view === name);
  });
  if ($('pageTitle')) $('pageTitle').textContent = VIEW_META[name] || VIEW_META.workbench;
  if (name === 'profiles') loadProfiles();
  if (name === 'history') setHistoryMode('recent');
  if (name === 'logs') $('logsFrame').src = '/dashboard?embed=1';
}

async function request(path, options = {}) {
  const resp = await fetch(API_BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options
  });
  const text = await resp.text();
  let data;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    throw new Error(`后端返回非 JSON（HTTP ${resp.status}）`);
  }
  if (!resp.ok) throw new Error(data.detail || data.error || `HTTP ${resp.status}`);
  return data;
}

/* ---------- 渲染 ---------- */
function renderDocs(docs) {
  const box = $('rag');
  box.innerHTML = '';
  (docs || []).forEach(d => {
    const div = document.createElement('div');
    div.className = 'rag-item';
    const b = document.createElement('b');
    b.textContent = `${d.type} · ${d.title}`;
    div.appendChild(b);
    div.appendChild(document.createTextNode(d.text));
    box.appendChild(div);
  });
  $('ragCount').textContent = (docs || []).length + ' 条';
}

function renderRows(rows) {
  const thead = $('resultTable').querySelector('thead');
  const tbody = $('resultTable').querySelector('tbody');
  thead.innerHTML = '';
  tbody.innerHTML = '';
  if (!rows || !rows.length) {
    $('rowCount').textContent = '0 行';
    return;
  }
  const fields = Object.keys(rows[0]);
  const numericFields = new Set(
    fields.filter(f => rows.some(r => typeof r[f] === 'number'))
  );
  const tr = document.createElement('tr');
  fields.forEach(f => {
    const th = document.createElement('th');
    th.textContent = f;
    if (numericFields.has(f)) th.className = 'num';
    tr.appendChild(th);
  });
  thead.appendChild(tr);

  rows.slice(0, 500).forEach(row => {
    const r = document.createElement('tr');
    fields.forEach(f => {
      const td = document.createElement('td');
      const v = row[f];
      if (v === null || v === undefined || v === '') {
        td.textContent = '（空）';
        td.className = 'empty';
      } else if (typeof v === 'number') {
        td.textContent = v.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
        td.className = 'num';
        td.title = String(v);
      } else {
        td.textContent = String(v);
        td.title = String(v);
      }
      r.appendChild(td);
    });
    tbody.appendChild(r);
  });
  $('rowCount').textContent = rows.length + ' 行';
}

function fmtNumber(v) {
  return typeof v === 'number'
    ? v.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
    : String(v ?? '');
}

function appendInline(parent, text) {
  // 只支持 **加粗**，避免把模型输出当 HTML 执行
  String(text).split(/(\*\*[^*]+\*\*)/g).forEach(part => {
    if (part.startsWith('**') && part.endsWith('**')) {
      const b = document.createElement('b');
      b.textContent = part.slice(2, -2);
      parent.appendChild(b);
    } else if (part) {
      parent.appendChild(document.createTextNode(part));
    }
  });
}

function parseSummarySections(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  const re = /(?:^|\n)\s*(事实|业务发现|业务含义|验证建议)\s*[：:]\s*/g;
  const hits = [];
  let m;
  while ((m = re.exec(raw)) !== null) {
    hits.push({ label: m[1], start: m.index, contentStart: re.lastIndex });
  }
  if (!hits.length) return null;
  const out = {};
  hits.forEach((hit, i) => {
    const end = i + 1 < hits.length ? hits[i + 1].start : raw.length;
    out[hit.label] = raw.slice(hit.contentStart, end).trim();
  });
  return out;
}

function appendInsightBlock(parent, label, text) {
  if (!text) return;
  const block = document.createElement('div');
  block.className = 'insight-block';
  const title = document.createElement('div');
  title.className = 'insight-label';
  title.textContent = label;
  const p = document.createElement('p');
  p.textContent = text;
  block.append(title, p);
  parent.appendChild(block);
}

function renderSummary(text, rows) {
  const lead = $('summaryLead');
  const hl = $('summaryHighlights');
  const notes = $('summaryNotes');
  lead.textContent = '';
  hl.innerHTML = '';
  notes.innerHTML = '';

  if (!rows || !rows.length) {
    lead.textContent = '没有返回数据。';
    hl.innerHTML = '';
    notes.textContent = text || '可以换一种问法再试。';
    return;
  }

  const fields = Object.keys(rows[0]);
  const numericFields = fields.filter(f => rows.some(r => typeof r[f] === 'number'));
  const labelField = fields.find(f => !numericFields.includes(f)) || fields[0];
  const hasLabelField = fields.some(f => !numericFields.includes(f));
  const valueField = numericFields[0];

  if (!labelField || !valueField) {
    lead.textContent = `共返回 ${rows.length} 行。`;
    hl.innerHTML = '<div class="summary-placeholder">当前结果没有可绘制的数值列</div>';
    notes.textContent = text || '';
    return;
  }

  const items = rows.map(r => {
    const rawLabel = r[labelField];
    return {
      label: rawLabel === '' || rawLabel === null || rawLabel === undefined ? '（空区域）' : String(rawLabel),
      value: Number(r[valueField]) || 0
    };
  }).sort((a, b) => b.value - a.value);

  const total = items.reduce((s, x) => s + x.value, 0);
  const max = items[0]?.value || 1;
  const emptyItems = items.filter(x => x.label === '（空区域）');
  const emptyValue = emptyItems.reduce((s, x) => s + x.value, 0);
  const validItems = items.filter(x => x.label !== '（空区域）');
  const top = validItems[0] || items[0];
  const bottom = validItems[validItems.length - 1] || items[items.length - 1];
  const pct = total > 0 ? (x => (x / total * 100).toFixed(1) + '%') : (() => '-');

  if (rows.length === 1) {
    lead.textContent = hasLabelField
      ? `共 1 行。${top.label}的 ${valueField} 为 ${fmtNumber(top.value)}。`
      : `共 1 行。${valueField} 为 ${fmtNumber(top.value)}。`;
  } else {
    lead.textContent = `共 ${rows.length} 行。${top.label}最高，为 ${fmtNumber(top.value)}，占 ${pct(top.value)}；${bottom.label}最低，为 ${fmtNumber(bottom.value)}。`;
  }
  if (emptyItems.length) {
    lead.textContent += ` 另有 ${emptyItems.length} 行空区域，金额 ${fmtNumber(emptyValue)}，建议核查。`;
  }

  items.slice(0, 6).forEach(item => {
    const row = document.createElement('div');
    row.className = 'hl-row';
    const head = document.createElement('div');
    head.className = 'hl-top';
    const label = document.createElement('span');
    label.className = 'hl-label';
    label.textContent = item.label;
    const value = document.createElement('span');
    value.className = 'hl-value';
    value.textContent = fmtNumber(item.value);
    const share = document.createElement('span');
    share.className = 'hl-pct';
    share.textContent = pct(item.value);
    head.append(label, value, share);
    const bar = document.createElement('div');
    bar.className = 'hl-bar';
    const fill = document.createElement('span');
    fill.className = 'hl-fill';
    fill.style.width = Math.max(2, item.value / max * 100) + '%';
    bar.appendChild(fill);
    row.append(head, bar);
    hl.appendChild(row);
  });

  const hasEmpty = emptyItems.length > 0;
  if (hasEmpty) {
    const p = document.createElement('p');
    p.textContent = '存在空分类记录，建议核查数据质量；这些记录没有从结果中过滤。';
    notes.appendChild(p);
  }
  const sections = parseSummarySections(text);
  const finding = sections && (sections['业务发现'] || sections['业务含义']);
  if (sections && (finding || sections['验证建议'])) {
    appendInsightBlock(notes, '业务发现', finding);
    appendInsightBlock(notes, '验证建议', sections['验证建议']);
  } else {
    const sentences = String(text || '')
      .split(/(?<=[。！？])/)
      .map(s => s.trim())
      .filter(Boolean);
    (sentences.length ? sentences.slice(0, 4) : [text]).forEach(s => {
      if (!s) return;
      const p = document.createElement('p');
      appendInline(p, s);
      notes.appendChild(p);
    });
  }
  if (!notes.childElementCount) {
    notes.textContent = '模型没有返回额外解读。';
  }
}

function renderSourceInfo(info) {
  const box = $('sourceInfo');
  const body = $('sourceInfoBody');
  if (!box || !body) return;
  const tables = info?.tables || [];
  const filter = info?.filter || '';
  const sources = [...(info?.metrics || []), ...(info?.rules || [])];
  if (!tables.length && !filter && !sources.length) {
    box.classList.add('hidden');
    body.innerHTML = '';
    return;
  }
  let html = '';
  if (tables.length) html += `<div><b>使用表</b>：${tables.map(escapeHtml).join('、')}</div>`;
  if (filter) html += `<div><b>关键过滤</b>：<code>${escapeHtml(filter)}</code></div>`;
  if (sources.length) {
    html += `<div><b>口径来源</b>：${sources.map(x => `${escapeHtml(x.title)}：${escapeHtml(x.text)}`).join('；')}</div>`;
  }
  body.innerHTML = html;
  box.classList.remove('hidden');
}

function renderCheck(check) {
  const box = $('resultCheck');
  if (!box) return;
  const reasons = (check && check.reasons) || [];
  if (!check || check.status !== 'suspect' || !reasons.length) {
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }
  box.innerHTML = '';
  const title = document.createElement('b');
  title.textContent = '结果自检：需人工确认';
  box.appendChild(title);
  const ul = document.createElement('ul');
  reasons.forEach(r => {
    const li = document.createElement('li');
    li.textContent = r.message || r.rule || '';
    ul.appendChild(li);
  });
  box.appendChild(ul);
  box.classList.remove('hidden');
}

function fillResult(data) {
  lastRows = data.rows || [];
  lastQuestion = data.question || $('question').value.trim() || 'query_result';
  lastSql = data.sql || '';
  renderDocs(data.docs || []);
  $('sqlBox').classList.remove('hidden');
  $('sqlBox').textContent = data.sql || '';
  renderRows(lastRows);
  $('rowCount').textContent = (data.row_count ?? lastRows.length) + ' 行';
  $('showChart').disabled = !lastRows.length;
  $('copyRows').disabled = !lastRows.length;
  $('downloadCsv').disabled = !lastRows.length;
  renderSummary(data.summary || '', lastRows);
  renderSourceInfo(data.source_info);
  renderCheck(data.check);
}

function resultFields() {
  return lastRows.length ? Object.keys(lastRows[0]) : [];
}

function csvCell(value) {
  const s = value === null || value === undefined ? '' : String(value);
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function tsvCell(value) {
  const s = value === null || value === undefined ? '' : String(value);
  return s.replace(/[\t\n\r]+/g, ' ');
}

async function copyText(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  document.execCommand('copy');
  ta.remove();
}

$('copyRows').onclick = async () => {
  if (!lastRows.length) return;
  const fields = resultFields();
  const lines = [fields.map(tsvCell).join('\t')];
  lastRows.forEach(row => lines.push(fields.map(f => tsvCell(row[f])).join('\t')));
  try {
    await copyText(lines.join('\n'));
    msg(`已复制 ${lastRows.length} 行结果`);
  } catch (e) {
    msg('复制失败：' + e.message, 'err');
  }
};

$('downloadCsv').onclick = async () => {
  if (!lastSql) return;
  const btn = $('downloadCsv');
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = '导出中…';
  try {
    const resp = await fetch(API_BASE + '/api/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sql: lastSql, filename: lastQuestion })
    });
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try { const j = await resp.json(); detail = j.detail || j.error || detail; } catch {}
      throw new Error(detail);
    }
    const blob = await resp.blob();
    const cd = resp.headers.get('Content-Disposition') || '';
    const m = cd.match(/filename\*=UTF-8''([^;]+)/i);
    const filename = m ? decodeURIComponent(m[1]) : `${lastQuestion}_${new Date().toISOString().slice(0, 10)}.csv`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    const n = resp.headers.get('X-Export-Rows');
    msg(`已导出${n ? ` ${Number(n).toLocaleString('zh-CN')} 行` : '完整结果'}`);
  } catch (e) {
    msg('导出失败：' + e.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
};
/* ---------- 结果图表 ---------- */
let chartType = 'bar';

function numericValue(v) {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() !== '') {
    const n = Number(v.replace(/,/g, ''));
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function chartFields() {
  const fields = resultFields();
  const numeric = [];
  const labels = [];
  fields.forEach(f => {
    const values = lastRows.slice(0, 50).map(r => r[f]).filter(v => v !== null && v !== undefined && v !== '');
    if (!values.length) return;
    const nums = values.map(numericValue).filter(v => v !== null);
    if (nums.length === values.length) numeric.push(f);
    else labels.push(f);
  });
  return { fields, numeric, labels };
}

function chartLabel(row, labelField) {
  const s = String(row[labelField] ?? '');
  return s.replace('T00:00:00', '').slice(0, 28);
}

function chartItems(rows, labelField, valueField) {
  return rows.map(r => ({
    label: chartLabel(r, labelField),
    value: numericValue(r[valueField])
  })).filter(x => x.value !== null);
}

function columnSvg(items) {
  const width = 900, height = 420;
  const m = { l: 52, r: 22, t: 28, b: 58 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  const shown = items.slice(0, 20);
  const max = Math.max(...shown.map(x => Math.abs(x.value)), 1);
  const step = plotW / Math.max(shown.length, 1);
  const barW = Math.min(48, step * .62);
  const esc = escapeHtml;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for (let i = 0; i <= 4; i++) {
    const yy = m.t + plotH * i / 4;
    svg += `<line x1="${m.l}" y1="${yy}" x2="${m.l + plotW}" y2="${yy}" stroke="#eef2f7"/>`;
  }
  const labelEvery = Math.max(1, Math.ceil(shown.length / 9));
  shown.forEach((item, i) => {
    const h = Math.max(2, Math.abs(item.value) / max * plotH);
    const x = m.l + step * i + (step - barW) / 2;
    const y = m.t + plotH - h;
    svg += `<rect x="${x}" y="${y}" width="${barW}" height="${h}" rx="3" fill="#2563eb" opacity="${Math.max(.55, 1 - i * .03)}"/>`;
    svg += `<text x="${x + barW / 2}" y="${y - 6}" text-anchor="middle" font-size="10.5" fill="#374151">${esc(fmtChartNumber(item.value))}</text>`;
    if (i % labelEvery === 0 || i === shown.length - 1) {
      svg += `<text x="${x + barW / 2}" y="${height - 26}" text-anchor="middle" font-size="10.5" fill="#6b7280">${esc(item.label.slice(0, 9))}</text>`;
    }
  });
  svg += `<line x1="${m.l}" y1="${m.t + plotH}" x2="${m.l + plotW}" y2="${m.t + plotH}" stroke="#cbd5e1"/>`;
  svg += '</svg>';
  return svg;
}

function areaSvg(items) {
  const width = 900, height = 420;
  const m = { l: 72, r: 28, t: 24, b: 48 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  const shown = items.slice(0, 60);
  const max = Math.max(...shown.map(x => Math.abs(x.value)), 1);
  const step = shown.length > 1 ? plotW / (shown.length - 1) : 0;
  const y = v => m.t + plotH - Math.max(v, 0) / max * plotH;
  const pts = shown.map((it, i) => ({ x: m.l + i * step, y: y(it.value), ...it }));
  const esc = escapeHtml;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for (let i = 0; i <= 4; i++) {
    const yy = m.t + plotH * i / 4;
    const val = max * (1 - i / 4);
    svg += `<line x1="${m.l}" y1="${yy}" x2="${m.l + plotW}" y2="${yy}" stroke="#eef2f7"/>`;
    svg += `<text x="${m.l - 8}" y="${yy + 4}" text-anchor="end" font-size="10.5" fill="#9ca3af">${esc(fmtChartNumber(val))}</text>`;
  }
  const base = m.t + plotH;
  svg += `<path d="M ${pts[0]?.x || m.l} ${base} ${pts.map(p => `L ${p.x} ${p.y}`).join(' ')} L ${pts[pts.length - 1]?.x || m.l} ${base} Z" fill="#2563eb" opacity=".14"/>`;
  svg += `<polyline points="${pts.map(p => `${p.x},${p.y}`).join(' ')}" fill="none" stroke="#2563eb" stroke-width="2.5"/>`;
  const labelEvery = Math.max(1, Math.ceil(shown.length / 8));
  pts.forEach((p, i) => {
    if (i % labelEvery === 0 || i === pts.length - 1) {
      svg += `<text x="${p.x}" y="${height - 16}" text-anchor="middle" font-size="10.5" fill="#6b7280">${esc(p.label)}</text>`;
    }
  });
  svg += '</svg>';
  return svg;
}

function pieSvg(items, donut) {
  const colors = ['#2563eb', '#0f766e', '#d97706', '#7c3aed', '#db2777', '#059669', '#dc2626', '#64748b', '#94a3b8'];
  const positive = items.filter(x => x.value > 0).sort((a, b) => b.value - a.value);
  if (!positive.length) return '<div class="chart-empty">没有可展示的正数占比数据。</div>';
  const total = positive.reduce((s, x) => s + x.value, 0);
  const shown = positive.length > 8
    ? positive.slice(0, 7).concat([{ label: '其他', value: positive.slice(7).reduce((s, x) => s + x.value, 0) }])
    : positive;
  const esc = escapeHtml;
  const width = 900, height = 420, cx = 300, cy = 210, r = 138;
  let angle = -Math.PI / 2;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  shown.forEach((item, i) => {
    const sweep = item.value / total * Math.PI * 2;
    const end = angle + sweep;
    const x1 = cx + r * Math.cos(angle), y1 = cy + r * Math.sin(angle);
    const x2 = cx + r * Math.cos(end), y2 = cy + r * Math.sin(end);
    const large = sweep > Math.PI ? 1 : 0;
    if (shown.length === 1) {
      svg += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${colors[0]}"/>`;
    } else {
      svg += `<path d="M ${cx} ${cy} L ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z" fill="${colors[i % colors.length]}" stroke="#fff" stroke-width="2"/>`;
    }
    angle = end;
  });
  if (donut) {
    svg += `<circle cx="${cx}" cy="${cy}" r="${r * .56}" fill="#fff"/>`;
    svg += `<text x="${cx}" y="${cy - 4}" text-anchor="middle" font-size="12" fill="#64748b">合计</text>`;
    svg += `<text x="${cx}" y="${cy + 17}" text-anchor="middle" font-size="16" font-weight="600" fill="#111827">${esc(fmtChartNumber(total))}</text>`;
  }
  const startY = 86, rowH = 34;
  shown.forEach((item, i) => {
    const y = startY + i * rowH;
    const pct = (item.value / total * 100).toFixed(1);
    svg += `<rect x="520" y="${y - 11}" width="12" height="12" rx="3" fill="${colors[i % colors.length]}"/>`;
    svg += `<text x="540" y="${y}" font-size="12.5" fill="#374151">${esc(item.label.slice(0, 18))}</text>`;
    svg += `<text x="700" y="${y}" text-anchor="end" font-size="12" fill="#111827">${esc(pct)}%</text>`;
    svg += `<text x="730" y="${y}" font-size="12" fill="#6b7280">${esc(fmtChartNumber(item.value))}</text>`;
  });
  if (positive.length > 8) {
    svg += `<text x="520" y="${startY + shown.length * rowH + 10}" font-size="11" fill="#9ca3af">前 7 类 + 其他</text>`;
  }
  svg += '</svg>';
  return svg;
}

function funnelSvg(items) {
  const shown = items.slice(0, 8);
  const max = Math.max(...shown.map(x => Math.abs(x.value)), 1);
  const width = 900, height = 420, top = 34, bottom = 386, cx = 450, maxW = 300;
  const step = (bottom - top) / Math.max(shown.length, 1);
  const colors = ['#2563eb', '#3b82f6', '#60a5fa', '#93c5fd', '#a5b4fc', '#c4b5fd', '#ddd6fe', '#e9d5ff'];
  const esc = escapeHtml;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  shown.forEach((item, i) => {
    const next = shown[i + 1] || item;
    const w1 = Math.max(30, maxW * Math.abs(item.value) / max);
    const w2 = Math.max(24, maxW * Math.abs(next.value) / max);
    const y1 = top + i * step + 4, y2 = top + (i + 1) * step - 4;
    const pts = `${cx - w1 / 2},${y1} ${cx + w1 / 2},${y1} ${cx + w2 / 2},${y2} ${cx - w2 / 2},${y2}`;
    svg += `<polygon points="${pts}" fill="${colors[i % colors.length]}" opacity=".9"/>`;
    svg += `<text x="${cx - w1 / 2 - 14}" y="${(y1 + y2) / 2}" text-anchor="end" font-size="12" fill="#4b5563">${esc(item.label.slice(0, 16))}</text>`;
    svg += `<text x="${cx + w1 / 2 + 14}" y="${(y1 + y2) / 2}" font-size="12" fill="#374151">${esc(fmtChartNumber(item.value))}</text>`;
  });
  svg += '</svg>';
  return svg;
}

function histogramSvg(rows, valueField) {
  const values = rows.map(r => numericValue(r[valueField])).filter(v => v !== null);
  if (!values.length) return '<div class="chart-empty">没有可用于分布的数值。</div>';
  const width = 900, height = 420;
  const m = { l: 58, r: 24, t: 28, b: 52 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  let min = Math.min(...values), max = Math.max(...values);
  if (min === max) { min -= 1; max += 1; }
  const bins = 10, binW = (max - min) / bins;
  const counts = Array(bins).fill(0);
  values.forEach(v => {
    const i = Math.min(bins - 1, Math.floor((v - min) / binW));
    counts[i] += 1;
  });
  const maxCount = Math.max(...counts, 1);
  const step = plotW / bins;
  const esc = escapeHtml;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for (let i = 0; i <= 4; i++) {
    const yy = m.t + plotH * i / 4;
    const val = maxCount * (1 - i / 4);
    svg += `<line x1="${m.l}" y1="${yy}" x2="${m.l + plotW}" y2="${yy}" stroke="#eef2f7"/>`;
    svg += `<text x="${m.l - 8}" y="${yy + 4}" text-anchor="end" font-size="10.5" fill="#9ca3af">${Math.round(val)}</text>`;
  }
  counts.forEach((count, i) => {
    const h = count / maxCount * plotH;
    const x = m.l + i * step + 3;
    svg += `<rect x="${x}" y="${m.t + plotH - h}" width="${Math.max(2, step - 6)}" height="${h}" rx="2" fill="#2563eb" opacity=".82"/>`;
    if (i % 2 === 0) {
      const label = fmtChartNumber(min + binW * i);
      svg += `<text x="${x + (step - 6) / 2}" y="${height - 22}" text-anchor="middle" font-size="10" fill="#6b7280">${esc(label)}</text>`;
    }
  });
  svg += `<text x="${m.l}" y="${height - 5}" font-size="10.5" fill="#64748b">${esc(valueField)}</text>`;
  svg += '</svg>';
  return svg;
}

function heatmapSvg(rows, xField, yField, valueField) {
  const xs = [...new Set(rows.map(r => String(r[xField] ?? '')).filter(Boolean))].slice(0, 12);
  const ys = [...new Set(rows.map(r => String(r[yField] ?? '')).filter(Boolean))].slice(0, 10);
  if (xs.length < 2 || ys.length < 2) return '<div class="chart-empty">热力图需要两个分类字段。</div>';
  const cells = new Map();
  rows.forEach(r => {
    const x = String(r[xField] ?? ''), y = String(r[yField] ?? '');
    const v = numericValue(r[valueField]);
    if (v === null) return;
    const key = x + '\u0001' + y;
    cells.set(key, (cells.get(key) || 0) + v);
  });
  const values = [...cells.values()];
  const max = Math.max(...values.map(Math.abs), 1);
  const width = 900, height = 420;
  const m = { l: 110, r: 28, t: 28, b: 76 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  const cellW = plotW / xs.length, cellH = plotH / ys.length;
  const esc = escapeHtml;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  xs.forEach((x, i) => {
    svg += `<text x="${m.l + i * cellW + cellW / 2}" y="${height - 40}" text-anchor="middle" font-size="10" fill="#64748b">${esc(x.slice(0, 8))}</text>`;
  });
  ys.forEach((y, j) => {
    svg += `<text x="${m.l - 8}" y="${m.t + j * cellH + cellH / 2 + 4}" text-anchor="end" font-size="10.5" fill="#64748b">${esc(y.slice(0, 12))}</text>`;
    xs.forEach((x, i) => {
      const v = cells.get(x + '\u0001' + y) || 0;
      const op = v === 0 ? .05 : .12 + .78 * Math.min(1, Math.abs(v) / max);
      svg += `<rect x="${m.l + i * cellW + 1}" y="${m.t + j * cellH + 1}" width="${cellW - 2}" height="${cellH - 2}" rx="3" fill="#2563eb" opacity="${op.toFixed(3)}"><title>${esc(x)} · ${esc(y)}: ${esc(fmtChartNumber(v))}</title></rect>`;
      if (cellW > 46 && cellH > 24) {
        svg += `<text x="${m.l + i * cellW + cellW / 2}" y="${m.t + j * cellH + cellH / 2 + 4}" text-anchor="middle" font-size="9.5" fill="${op > .5 ? '#fff' : '#1e3a8a'}">${esc(fmtChartNumber(v))}</text>`;
      }
    });
  });
  svg += `<text x="${m.l + plotW / 2}" y="${height - 10}" text-anchor="middle" font-size="10.5" fill="#64748b">${esc(xField)}</text>`;
  svg += `<text x="${m.l}" y="14" font-size="10.5" fill="#64748b">${esc(yField)}</text>`;
  svg += '</svg>';
  return svg;
}

function quantile(sorted, q) {
  if (!sorted.length) return 0;
  const pos = (sorted.length - 1) * q;
  const base = Math.floor(pos), rest = pos - base;
  return sorted[base + 1] !== undefined ? sorted[base] + rest * (sorted[base + 1] - sorted[base]) : sorted[base];
}

function boxplotSvg(rows, labelField, valueField) {
  const groups = new Map();
  rows.forEach(r => {
    const key = String(r[labelField] ?? '');
    const v = numericValue(r[valueField]);
    if (!key || v === null) return;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(v);
  });
  const shown = [...groups.entries()].slice(0, 12);
  if (!shown.length) return '<div class="chart-empty">没有可用于箱线图的分组数值。</div>';
  const all = shown.flatMap(([, vals]) => vals);
  let min = Math.min(...all), max = Math.max(...all);
  if (min === max) { min -= 1; max += 1; }
  const width = 900, height = 420;
  const m = { l: 62, r: 24, t: 26, b: 56 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  const y = v => m.t + plotH - (v - min) / (max - min) * plotH;
  const step = plotW / Math.max(shown.length, 1);
  const boxW = Math.min(42, step * .48);
  const esc = escapeHtml;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for (let i = 0; i <= 4; i++) {
    const yy = m.t + plotH * i / 4;
    svg += `<line x1="${m.l}" y1="${yy}" x2="${m.l + plotW}" y2="${yy}" stroke="#eef2f7"/>`;
    svg += `<text x="${m.l - 8}" y="${yy + 4}" text-anchor="end" font-size="10.5" fill="#9ca3af">${esc(fmtChartNumber(max - (max - min) * i / 4))}</text>`;
  }
  shown.forEach(([label, vals], i) => {
    const sorted = [...vals].sort((a, b) => a - b);
    const q1 = quantile(sorted, .25), med = quantile(sorted, .5), q3 = quantile(sorted, .75);
    const lo = sorted[0], hi = sorted[sorted.length - 1];
    const cx = m.l + step * i + step / 2;
    svg += `<line x1="${cx}" y1="${y(lo)}" x2="${cx}" y2="${y(hi)}" stroke="#64748b"/>`;
    svg += `<line x1="${cx - boxW * .3}" y1="${y(lo)}" x2="${cx + boxW * .3}" y2="${y(lo)}" stroke="#64748b"/>`;
    svg += `<line x1="${cx - boxW * .3}" y1="${y(hi)}" x2="${cx + boxW * .3}" y2="${y(hi)}" stroke="#64748b"/>`;
    svg += `<rect x="${cx - boxW / 2}" y="${y(q3)}" width="${boxW}" height="${Math.max(2, y(q1) - y(q3))}" fill="#dbeafe" stroke="#2563eb" rx="2"/>`;
    svg += `<line x1="${cx - boxW / 2}" y1="${y(med)}" x2="${cx + boxW / 2}" y2="${y(med)}" stroke="#1d4ed8" stroke-width="2"/>`;
    svg += `<text x="${cx}" y="${height - 24}" text-anchor="middle" font-size="10.5" fill="#6b7280">${esc(label.slice(0, 9))}</text>`;
  });
  svg += '</svg>';
  return svg;
}

function comboSvg(rows, labelField, barField, lineField) {
  const items = rows.map(r => ({
    label: chartLabel(r, labelField),
    a: numericValue(r[barField]),
    b: numericValue(r[lineField])
  })).filter(x => x.a !== null && x.b !== null).slice(0, 20);
  if (!items.length) return '<div class="chart-empty">组合图需要两个数值字段。</div>';
  const width = 900, height = 420;
  const m = { l: 62, r: 62, t: 42, b: 58 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  const maxA = Math.max(...items.map(x => Math.abs(x.a)), 1);
  const maxB = Math.max(...items.map(x => Math.abs(x.b)), 1);
  const step = plotW / Math.max(items.length, 1);
  const barW = Math.min(34, step * .52);
  const yA = v => m.t + plotH - Math.abs(v) / maxA * plotH;
  const yB = v => m.t + plotH - Math.abs(v) / maxB * plotH;
  const esc = escapeHtml;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for (let i = 0; i <= 4; i++) {
    const yy = m.t + plotH * i / 4;
    svg += `<line x1="${m.l}" y1="${yy}" x2="${m.l + plotW}" y2="${yy}" stroke="#eef2f7"/>`;
    svg += `<text x="${m.l - 8}" y="${yy + 4}" text-anchor="end" font-size="10" fill="#9ca3af">${esc(fmtChartNumber(maxA * (1 - i / 4)))}</text>`;
    svg += `<text x="${m.l + plotW + 8}" y="${yy + 4}" font-size="10" fill="#9ca3af">${esc(fmtChartNumber(maxB * (1 - i / 4)))}</text>`;
  }
  items.forEach((it, i) => {
    const x = m.l + step * i + (step - barW) / 2;
    const h = Math.abs(it.a) / maxA * plotH;
    svg += `<rect x="${x}" y="${m.t + plotH - h}" width="${barW}" height="${Math.max(2, h)}" rx="2" fill="#2563eb" opacity=".8"/>`;
    if (i % Math.max(1, Math.ceil(items.length / 9)) === 0 || i === items.length - 1) {
      svg += `<text x="${x + barW / 2}" y="${height - 24}" text-anchor="middle" font-size="10" fill="#6b7280">${esc(it.label.slice(0, 9))}</text>`;
    }
  });
  const pts = items.map((it, i) => ({ x: m.l + step * i + step / 2, y: yB(it.b), ...it }));
  svg += `<polyline points="${pts.map(p => `${p.x},${p.y}`).join(' ')}" fill="none" stroke="#d97706" stroke-width="2.5"/>`;
  pts.forEach(p => { svg += `<circle cx="${p.x}" cy="${p.y}" r="3.2" fill="#d97706"><title>${esc(p.label)} · ${esc(barField)}=${esc(fmtChartNumber(p.a))} · ${esc(lineField)}=${esc(fmtChartNumber(p.b))}</title></circle>`; });
  svg += `<rect x="${m.l}" y="14" width="10" height="10" rx="2" fill="#2563eb"/><text x="${m.l + 15}" y="23" font-size="10.5" fill="#64748b">${esc(barField)}</text>`;
  svg += `<rect x="${m.l + 150}" y="14" width="10" height="10" rx="2" fill="#d97706"/><text x="${m.l + 165}" y="23" font-size="10.5" fill="#64748b">${esc(lineField)}</text>`;
  svg += '</svg>';
  return svg;
}

function scatterSvg(rows, labelField, xField, yField) {
  const points = rows.map(r => ({
    label: chartLabel(r, labelField),
    x: numericValue(r[xField]),
    y: numericValue(r[yField])
  })).filter(p => p.x !== null && p.y !== null).slice(0, 300);
  if (points.length < 2) return '<div class="chart-empty">散点图至少需要两个数值点。</div>';
  const esc = escapeHtml;
  const width = 900, height = 420;
  const m = { l: 72, r: 28, t: 22, b: 48 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  const xs = points.map(p => p.x), ys = points.map(p => p.y);
  let xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
  if (xmin === xmax) { xmin -= 1; xmax += 1; }
  if (ymin === ymax) { ymin -= 1; ymax += 1; }
  const padX = (xmax - xmin) * .06, padY = (ymax - ymin) * .08;
  xmin -= padX; xmax += padX; ymin -= padY; ymax += padY;
  const px = x => m.l + (x - xmin) / (xmax - xmin) * plotW;
  const py = y => m.t + plotH - (y - ymin) / (ymax - ymin) * plotH;
  const fmt = v => Math.abs(v) >= 1000 ? (v / 1000).toFixed(0) + 'k' : Number(v.toFixed(1)).toLocaleString('zh-CN');
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for (let i = 0; i <= 4; i++) {
    const yy = m.t + plotH * i / 4;
    const val = ymax - (ymax - ymin) * i / 4;
    svg += `<line x1="${m.l}" y1="${yy}" x2="${m.l + plotW}" y2="${yy}" stroke="#eef2f7"/>`;
    svg += `<text x="${m.l - 8}" y="${yy + 4}" text-anchor="end" font-size="10.5" fill="#9ca3af">${esc(fmt(val))}</text>`;
  }
  for (let i = 0; i <= 4; i++) {
    const xx = m.l + plotW * i / 4;
    const val = xmin + (xmax - xmin) * i / 4;
    svg += `<line x1="${xx}" y1="${m.t}" x2="${xx}" y2="${m.t + plotH}" stroke="#f8fafc"/>`;
    svg += `<text x="${xx}" y="${height - 18}" text-anchor="middle" font-size="10.5" fill="#9ca3af">${esc(fmt(val))}</text>`;
  }
  points.forEach(p => {
    svg += `<circle cx="${px(p.x).toFixed(1)}" cy="${py(p.y).toFixed(1)}" r="4" fill="#2563eb" opacity=".72"><title>${esc(p.label)} · ${esc(xField)}=${esc(p.x.toLocaleString('zh-CN'))} · ${esc(yField)}=${esc(p.y.toLocaleString('zh-CN'))}</title></circle>`;
  });
  svg += `<text x="${m.l + plotW / 2}" y="${height - 2}" text-anchor="middle" font-size="11" fill="#64748b">${esc(xField)}</text>`;
  svg += `<text x="${m.l}" y="12" font-size="11" fill="#64748b">${esc(yField)}</text>`;
  svg += '</svg>';
  return svg;
}

function chartSvg(rows, labelField, valueField, xField, seriesField, secondaryField) {
  const items = chartItems(rows, labelField, valueField);
  if (chartType === 'histogram') return histogramSvg(rows, valueField);
  if (chartType === 'heatmap') return heatmapSvg(rows, labelField, seriesField, valueField);
  if (chartType === 'boxplot') return boxplotSvg(rows, labelField, valueField);
  if (chartType === 'scatter') return scatterSvg(rows, labelField, xField, secondaryField || valueField);
  if (chartType === 'combo') return comboSvg(rows, labelField, valueField, secondaryField);
  if (!items.length) return '<div class="chart-empty">没有可绘制的数值。</div>';
  if (chartType === 'pie' || chartType === 'donut') return pieSvg(items, chartType === 'donut');
  if (chartType === 'funnel') return funnelSvg(items);
  if (chartType === 'column') return columnSvg(items);
  if (chartType === 'area') return areaSvg(items);

  const width = 900, height = 420;
  const m = { l: 130, r: 92, t: 18, b: 38 };
  const plotW = width - m.l - m.r, plotH = height - m.t - m.b;
  const max = Math.max(...items.map(x => Math.abs(x.value)), 1);
  const esc = escapeHtml;
  if (chartType === 'bar') {
    const shown = items.slice(0, 12);
    const rowH = plotH / Math.max(shown.length, 1);
    const barH = Math.min(28, rowH * .62);
    let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
    svg += `<line x1="${m.l}" y1="${m.t}" x2="${m.l}" y2="${m.t + plotH}" stroke="#d1d5db"/>`;
    shown.forEach((item, i) => {
      const y = m.t + i * rowH + (rowH - barH) / 2;
      const w = Math.max(2, Math.abs(item.value) / max * plotW);
      svg += `<text x="${m.l - 9}" y="${y + barH * .7}" text-anchor="end" font-size="12" fill="#4b5563">${esc(item.label)}</text>`;
      svg += `<rect x="${m.l}" y="${y}" width="${w}" height="${barH}" rx="3" fill="#2563eb" opacity="${Math.max(.55, 1 - i * .04)}"/>`;
      svg += `<text x="${m.l + w + 7}" y="${y + barH * .72}" font-size="12" fill="#374151">${esc(fmtChartNumber(item.value))}</text>`;
    });
    svg += '</svg>';
    return svg;
  }
  const shown = items.slice(0, 60);
  const pointStep = shown.length > 1 ? plotW / (shown.length - 1) : 0;
  const y = v => m.t + plotH - Math.max(v, 0) / max * plotH;
  let svg = `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for (let i = 0; i <= 4; i++) {
    const yy = m.t + plotH * i / 4;
    const val = max * (1 - i / 4);
    svg += `<line x1="${m.l}" y1="${yy}" x2="${m.l + plotW}" y2="${yy}" stroke="#eef2f7"/>`;
    svg += `<text x="${m.l - 9}" y="${yy + 4}" text-anchor="end" font-size="11" fill="#9ca3af">${esc(fmtChartNumber(val))}</text>`;
  }
  const points = shown.map((it, i) => ({ x: m.l + i * pointStep, y: y(it.value), ...it }));
  svg += `<polyline points="${points.map(p => `${p.x},${p.y}`).join(' ')}" fill="none" stroke="#2563eb" stroke-width="2.5"/>`;
  points.forEach(p => { svg += `<circle cx="${p.x}" cy="${p.y}" r="3.5" fill="#2563eb"><title>${esc(p.label)}: ${esc(fmtChartNumber(p.value))}</title></circle>`; });
  const step = Math.max(1, Math.ceil(shown.length / 8));
  points.forEach((p, i) => {
    if (i % step === 0 || i === points.length - 1) {
      svg += `<text x="${p.x}" y="${height - 14}" text-anchor="middle" font-size="10.5" fill="#6b7280">${esc(p.label)}</text>`;
    }
  });
  svg += '</svg>';
  return svg;
}

function fmtChartNumber(v) {
  if (!Number.isFinite(v)) return '-';
  return v.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

function chartCapabilities() {
  const { numeric, labels } = chartFields();
  const values = numeric.length
    ? lastRows.map(r => numericValue(r[numeric[0]])).filter(v => v !== null)
    : [];
  const hasPie = !!numeric.length && !!labels.length && values.length === lastRows.length
    && values.every(v => v >= 0) && values.some(v => v > 0);
  const hasTwoNumeric = numeric.length >= 2;
  const hasTwoLabels = labels.length >= 2;
  const allowed = {
    column: !!numeric.length && !!labels.length,
    bar: !!numeric.length && !!labels.length,
    line: !!numeric.length && !!labels.length,
    area: !!numeric.length && !!labels.length,
    pie: hasPie,
    donut: hasPie,
    scatter: hasTwoNumeric && lastRows.length >= 3,
    funnel: !!numeric.length && !!labels.length && lastRows.length >= 2,
    histogram: !!numeric.length,
    heatmap: hasTwoLabels && !!numeric.length,
    boxplot: !!numeric.length && !!labels.length,
    combo: hasTwoNumeric && !!labels.length
  };
  return { numeric, labels, hasPie, hasTwoNumeric, hasTwoLabels, allowed };
}

function recommendChart(caps) {
  const { labels, hasPie, hasTwoNumeric } = caps;
  const labelValues = labels.length ? lastRows.slice(0, 8).map(r => String(r[labels[0]] ?? '')) : [];
  const looksTime = labelValues.some(v => /^\d{4}[-/]\d{1,2}/.test(v)) || (labels[0] && /月|日期|date|month/i.test(labels[0]));
  if (looksTime) return { type: 'line', reason: '时间序列看趋势' };
  if (hasPie && /占比|比例|份额|构成|分布/.test(lastQuestion || '')) return { type: 'pie', reason: '看各部分占比' };
  if (caps.hasTwoLabels && caps.allowed.heatmap && /各|按|交叉|分布/.test(lastQuestion || '')) return { type: 'heatmap', reason: '看二维交叉分布' };
  if (hasTwoNumeric) return { type: 'scatter', reason: '看两个数值的关系' };
  return { type: 'bar', reason: '对比不同类别的数值' };
}

function updateChartControls() {
  const caps = chartCapabilities();
  [...$('chartKind').options].forEach(o => { o.disabled = !caps.allowed[o.value]; });
  if (!caps.allowed[chartType]) chartType = 'bar';
  $('chartKind').value = chartType;
  $('chartMetricY').classList.toggle('hidden', chartType !== 'scatter' && chartType !== 'combo');
  $('chartSeries').classList.toggle('hidden', chartType !== 'heatmap');
  $('chartMetric').title = chartType === 'scatter' ? '散点图 X 轴' : '数值列';
  $('chartMetricY').title = '第二个数值列';
  $('chartSeries').title = '第二个分类列';
}

function renderChart() {
  const { numeric, labels } = chartFields();
  const primary = $('chartMetric').value;
  const secondary = $('chartMetricY').value;
  const seriesField = $('chartSeries').value;
  const labelField = labels[0] || resultFields()[0];
  const needsLabel = !['histogram', 'scatter'].includes(chartType) || (chartType === 'scatter' && labels.length);
  const valueField = chartType === 'scatter' ? (secondary || numeric[1] || primary) : primary;
  const xField = chartType === 'scatter' ? primary : null;
  const secondaryField = chartType === 'scatter' ? valueField : secondary;
  if (!lastRows.length || !valueField || (needsLabel && !labelField) || (chartType === 'heatmap' && !seriesField)) {
    $('chartBox').innerHTML = '<div class="chart-empty">当前结果没有适合这张图的分类列和数值列。</div>';
    $('chartMeta').textContent = '';
    return;
  }
  const sortable = ['bar', 'pie', 'donut'].includes(chartType);
  const rows = sortable
    ? [...lastRows].sort((a, b) => (numericValue(b[valueField]) || 0) - (numericValue(a[valueField]) || 0))
    : lastRows;
  if (chartType === 'heatmap') {
    $('chartMeta').textContent = `${labelField} × ${seriesField} · ${valueField} · ${rows.length} 行`;
  } else if (chartType === 'scatter') {
    $('chartMeta').textContent = `${xField} × ${valueField} · ${rows.length} 点`;
  } else if (chartType === 'combo') {
    $('chartMeta').textContent = `${labelField} · ${valueField} + ${secondary} · ${rows.length} 行`;
  } else if (chartType === 'histogram') {
    $('chartMeta').textContent = `${valueField} · ${rows.length} 个值`;
  } else {
    $('chartMeta').textContent = `${labelField} · ${valueField} · ${rows.length} 行`;
  }
  $('chartBox').innerHTML = chartSvg(rows, labelField, valueField, xField, seriesField, secondaryField);
}

function openChart() {
  if (!lastRows.length) return;
  const caps = chartCapabilities();
  if (!caps.numeric.length || (!caps.labels.length && caps.numeric.length < 2)) {
    msg('当前结果没有可绘制的分类列和数值列', 'err');
    return;
  }
  const opts = caps.numeric.map(f => `<option value="${escapeHtml(f)}">${escapeHtml(f)}</option>`).join('');
  $('chartMetric').innerHTML = opts;
  $('chartMetricY').innerHTML = opts;
  $('chartSeries').innerHTML = caps.labels.map(f => `<option value="${escapeHtml(f)}">${escapeHtml(f)}</option>`).join('');
  $('chartMetric').value = caps.numeric[0];
  $('chartMetricY').value = caps.numeric[1] || caps.numeric[0];
  $('chartSeries').value = caps.labels[1] || caps.labels[0] || '';
  const rec = recommendChart(caps);
  chartType = caps.allowed[rec.type] ? rec.type : 'bar';
  $('chartHint').textContent = `推荐：${rec.reason}`;
  updateChartControls();
  $('chartModal').classList.remove('hidden');
  renderChart();
}

$('showChart').onclick = openChart;
$('chartKind').onchange = () => { chartType = $('chartKind').value; updateChartControls(); renderChart(); };
$('chartMetric').onchange = renderChart;
$('chartMetricY').onchange = renderChart;
$('chartSeries').onchange = renderChart;
$('chartClose').onclick = () => $('chartModal').classList.add('hidden');
$('chartModal').onclick = (e) => { if (e.target === $('chartModal')) $('chartModal').classList.add('hidden'); };

function resetPanels() {
  resetSteps();
  lastRows = [];
  lastQuestion = '';
  lastSql = '';
  $('showChart').disabled = true;
  $('copyRows').disabled = true;
  $('downloadCsv').disabled = true;
  $('chartModal').classList.add('hidden');
  $('rag').innerHTML = '';
  $('ragCount').textContent = '0 条';
  $('sqlBox').classList.add('hidden');
  $('sqlBox').textContent = '';
  $('summaryLead').textContent = '';
  $('summaryHighlights').innerHTML = '';
  if ($('sourceInfo')) {
    $('sourceInfo').classList.add('hidden');
    $('sourceInfoBody').innerHTML = '';
  }
  if ($('resultCheck')) {
    $('resultCheck').classList.add('hidden');
    $('resultCheck').innerHTML = '';
  }
  $('summaryNotes').textContent = '';
  $('resultTable').querySelector('thead').innerHTML = '';
  $('resultTable').querySelector('tbody').innerHTML = '';
  $('rowCount').textContent = '0 行';
}

function setBusy(v) {
  busy = v;
  $('askBtn').disabled = v;
  $('selfTestBtn').disabled = v;
}

/* ---------- 后端元信息 ---------- */
async function loadMeta() {
  try {
    const [health, schema] = await Promise.all([
      request('/health'),
      request('/api/schema')
    ]);
    setBackendStatus(`后端已连接 · ${health.adapter}`, true);
    const tables = (health.tables || []).join('、') || '无';
    const db = schema.config?.database?.path || '未知';
    const profileMatch = db.match(/profiles[\\/]([^\\/]+)/);
    const profile = profileMatch ? profileMatch[1] : '默认';
    const dbName = db.split(/[\\/]/).pop() || db;
    const retrieval = health.retrieval || {};
    const cacheInfo = health.cache || {};
    const retrievalText = retrieval.available ? 'BM25 + 向量 + RRF + 重排' : 'BM25';
    const cacheText = cacheInfo.backend === 'redis' ? 'Redis' : '进程内';
    $('dataMeta').innerHTML =
      `<b>数据源</b>：${profile}<br>` +
      `<b>数据表</b>：${(health.tables || []).length} 张 · ${tables}<br>` +
      `<b>知识库</b>：${(schema.knowledge || []).length} 条<br>` +
      `<b>数据库</b>：<span class="meta-path" title="${db}">${dbName}</span>`;
    $('envMeta').innerHTML =
      `<b>适配器</b>：${health.adapter || '未知'}<br>` +
      `<b>检索</b>：${retrievalText}<br>` +
      `<b>缓存</b>：${cacheText}<br>` +
      `<b>SQL 安全</b>：只读 / AST 白名单<br>` +
      `<b>字段校验</b>：已启用`;

    const examples = schema.config?.examples || [];
    const box = $('examples');
    box.innerHTML = '';
    examples.forEach(q => {
      const b = document.createElement('button');
      b.className = 'chip';
      b.textContent = q;
      b.onclick = () => {
        resetConversation();
        $('question').value = q;
      };
      box.appendChild(b);
    });
  } catch (e) {
    setBackendStatus('后端未连接', false);
    $('dataMeta').textContent = '无法连接后端：' + e.message;
    $('envMeta').textContent = '';
    msg('无法连接后端：' + e.message, 'err');
  }
}

/* ---------- 提问 ---------- */
function renderContext() {
  const bar = $('contextBar');
  if (!conversation.length) {
    bar.classList.add('hidden');
    $('contextText').textContent = '';
    return;
  }
  const last = conversation[conversation.length - 1];
  bar.classList.remove('hidden');
  $('contextText').textContent = `基于上一问：${last.question}`;
  $('contextText').title = conversation.map((t, i) => `${i + 1}. ${t.question}`).join('\n');
}

function resetConversation() {
  conversation = [];
  renderContext();
}

async function askStream(question, context, onEvent) {
  const resp = await fetch(`${API_BASE}/api/ask/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, context })
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try { const j = await resp.json(); detail = j.detail || j.error || detail; } catch {}
    throw new Error(detail);
  }
  if (!resp.body) throw new Error('浏览器不支持流式读取');
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finalData = null;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      let event = 'message';
      const dataLines = [];
      block.split('\n').forEach(line => {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
      });
      if (!dataLines.length) continue;
      let payload;
      try { payload = JSON.parse(dataLines.join('\n')); }
      catch { continue; }
      if (event === 'error') throw new Error(payload.error || '流式处理失败');
      if (event === 'result') finalData = payload;
      if (onEvent) onEvent(event, payload);
    }
  }
  if (!finalData) throw new Error('流式响应没有返回结果');
  return finalData;
}

function handleStreamEvent(event, payload) {
  if (event === 'status' && Number.isFinite(Number(payload.step))) {
    const step = Number(payload.step);
    for (let i = 0; i < step; i++) setStep(i, 'done');
    setStep(step, 'active');
  } else if (event === 'docs') {
    renderDocs(payload.docs || []);
  } else if (event === 'sql') {
    lastSql = payload.sql || '';
    $('sqlBox').classList.remove('hidden');
    $('sqlBox').textContent = lastSql;
  } else if (event === 'summary_delta') {
    if ($('summaryNotes').textContent === '') {
      $('summaryNotes').textContent = '正在生成解读…';
    }
  }
}

async function ask(question) {
  if (busy) return;
  if (!question) { msg('请输入问题。', 'err'); return; }
  setBusy(true);
  resetPanels();
  setStep(0, 'done');
  setStep(1, 'active');
  try {
    const context = conversation.slice(-3);
    let data;
    try {
      data = await askStream(question, context, handleStreamEvent);
    } catch (streamError) {
      // 流式不可用时保持旧接口兼容。
      data = await request('/api/ask', {
        method: 'POST',
        body: JSON.stringify({ question, context })
      });
    }
    if (data.status !== 'ok') throw new Error(data.error || '后端处理失败');
    conversation.push({ question: data.question || question, sql: data.sql || '' });
    conversation = conversation.slice(-3);
    renderContext();
    for (let i = 1; i < 7; i++) setStep(i, 'done');
    fillResult(data);
  } catch (e) {
    msg(e.message, 'err');
    document.querySelectorAll('.steps li.active').forEach(li => li.classList.add('err'));
  } finally {
    setBusy(false);
  }
}

$('askBtn').onclick = () => ask($('question').value.trim());
$('newChatBtn').onclick = () => {
  resetConversation();
  resetPanels();
  $('question').value = '';
  $('question').focus();
  msg('已开始新对话');
};

/* ---------- 查询历史 ---------- */
const HISTORY_PAGE_SIZE = 10;
let historyMode = 'recent';
let historyStatus = '';
let historyKeyword = '';
let historyPage = 1;
let historyPages = 1;

function historyTime(ts) {
  let s = String(ts || '').trim();
  if (!s) return '';
  // 兼容旧版 UTC naive 时间和新版带 Z 的时间。
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(s)) s += 'Z';
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return ts || '';
  return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function checkReasons(raw) {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function renderHistory(items) {
  const box = $('historyList');
  box.innerHTML = '';
  if (!items.length) {
    const empty = document.createElement('div');
    empty.className = 'history-empty';
    empty.textContent = (historyKeyword || historyStatus)
      ? '没有符合条件的记录。'
      : (historyMode === 'favorites' ? '还没有收藏问题。' : '还没有查询记录。');
    box.appendChild(empty);
    return;
  }
  items.forEach(item => {
    const wrap = document.createElement('div');
    wrap.className = 'history-item-wrap';
    const row = document.createElement('div');
    row.className = 'history-item';
    const main = document.createElement('div');
    main.className = 'history-main';
    const q = document.createElement('div');
    q.className = 'history-question';
    q.textContent = item.question;
    const meta = document.createElement('div');
    meta.className = 'history-meta';
    const status = item.status === 'success' ? '成功' : item.status === 'error' ? '失败' : item.status;
    const dur = item.duration_ms ? `${(item.duration_ms / 1000).toFixed(1)}s` : '—';
    meta.textContent = `${historyTime(item.ts)} · ${status} · ${item.rows || 0} 行 · ${dur} · 点击查看详情`;
    const reasons = checkReasons(item.check_reasons);
    if (item.check_status === 'suspect' && reasons.length) {
      const badge = document.createElement('span');
      badge.className = 'badge-suspect';
      badge.textContent = '疑似口径';
      badge.title = reasons.map(r => r.message || r.rule || '').join('；');
      meta.appendChild(badge);
    }
    main.append(q, meta);

    const star = document.createElement('button');
    star.className = `history-star ${item.favorite ? 'on' : ''}`;
    star.textContent = item.favorite ? '★' : '☆';
    star.title = item.favorite ? '取消收藏' : '收藏';
    star.onclick = async (e) => {
      e.stopPropagation();
      star.disabled = true;
      try {
        const res = await request(`/api/history/${item.id}/favorite`, {
          method: 'POST',
          body: JSON.stringify({ favorite: !item.favorite })
        });
        if (res.status !== 'ok') throw new Error(res.error || '收藏失败');
        await loadHistory();
      } catch (err) {
        msg(err.message, 'err');
      } finally {
        star.disabled = false;
      }
    };

    const detail = document.createElement('div');
    detail.className = 'history-detail hidden';
    detail.onclick = (e) => e.stopPropagation();

    const sql = document.createElement('pre');
    sql.className = 'history-sql';
    sql.textContent = item.sql || '当时没有生成 SQL。';
    detail.appendChild(sql);

    if (item.error) {
      const err = document.createElement('div');
      err.className = 'history-error';
      err.textContent = `错误：${item.error}`;
      detail.appendChild(err);
    }
    if (reasons.length) {
      const warn = document.createElement('div');
      warn.className = 'history-check';
      warn.textContent = '结果自检：' + reasons.map(r => r.message || r.rule || '').join('；');
      detail.appendChild(warn);
    }

    const actions = document.createElement('div');
    actions.className = 'history-actions';
    const rerun = document.createElement('button');
    rerun.className = 'primary';
    rerun.textContent = '重新执行';
    rerun.onclick = () => {
      closeHistory();
      resetConversation();
      $('question').value = item.question;
      ask(item.question);
    };
    const copy = document.createElement('button');
    copy.textContent = '复制 SQL';
    copy.disabled = !item.sql;
    copy.onclick = async () => {
      try {
        await copyText(item.sql);
        msg('SQL 已复制');
      } catch (err) {
        msg('复制失败：' + err.message, 'err');
      }
    };
    const fill = document.createElement('button');
    fill.textContent = '回填问题';
    fill.onclick = () => {
      closeHistory();
      resetConversation();
      $('question').value = item.question;
      $('question').focus();
    };
    actions.append(rerun, copy, fill);
    detail.appendChild(actions);

    row.append(main, star);
    row.onclick = () => {
      const opening = detail.classList.contains('hidden');
      detail.classList.toggle('hidden');
      row.classList.toggle('open', opening);
    };
    wrap.append(row, detail);
    box.appendChild(wrap);
  });
}

function renderHistoryPager(data) {
  const total = Number(data.total || 0);
  const pages = Math.max(1, Math.ceil(total / HISTORY_PAGE_SIZE));
  if (historyPage > pages) historyPage = pages;
  historyPages = pages;
  $('historyJumpInput').max = String(pages);
  $('historyPageInfo').textContent = `第 ${historyPage} / ${pages} 页 · 共 ${total} 条`;
  $('historyCount').textContent = `共 ${total} 条`;
  $('historyPrevBtn').disabled = historyPage <= 1;
  $('historyNextBtn').disabled = historyPage >= pages;
}

function syncHistoryFilterUi() {
  document.querySelectorAll('#historyStatusTabs button').forEach(btn => {
    btn.classList.toggle('active', (btn.dataset.status || '') === historyStatus);
  });
  $('historyClearBtn').classList.toggle('hidden', !historyStatus && !historyKeyword);
}

async function loadHistory() {
  const box = $('historyList');
  box.innerHTML = '<div class="history-empty">加载中…</div>';
  try {
    const qs = new URLSearchParams({
      limit: String(HISTORY_PAGE_SIZE),
      offset: String((historyPage - 1) * HISTORY_PAGE_SIZE),
      favorites: String(historyMode === 'favorites')
    });
    if (historyStatus) qs.set('status', historyStatus);
    if (historyKeyword) qs.set('q', historyKeyword);
    const data = await request(`/api/history?${qs.toString()}`);
    if (data.status !== 'ok') throw new Error(data.error || '加载失败');
    renderHistory(data.history || []);
    renderHistoryPager(data);
    syncHistoryFilterUi();
  } catch (e) {
    box.innerHTML = `<div class="msg err">${escapeHtml(e.message)}</div>`;
  }
}

function setHistoryMode(mode) {
  historyMode = mode;
  historyPage = 1;
  $('historyRecentTab').classList.toggle('active', mode === 'recent');
  $('historyFavTab').classList.toggle('active', mode === 'favorites');
  loadHistory();
}

function runHistorySearch() {
  historyKeyword = $('historySearchInput').value.trim();
  historyPage = 1;
  syncHistoryFilterUi();
  loadHistory();
}

function openHistory() {
  showView('history');
}

function closeHistory() {
  showView('workbench');
}

$('historyRecentTab').onclick = () => setHistoryMode('recent');
$('historyFavTab').onclick = () => setHistoryMode('favorites');
$('historyStatusTabs').addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-status]');
  if (!btn) return;
  historyStatus = btn.dataset.status || '';
  historyPage = 1;
  syncHistoryFilterUi();
  loadHistory();
});
$('historySearchBtn').onclick = runHistorySearch;
$('historySearchInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') runHistorySearch();
});
$('historyClearBtn').onclick = () => {
  historyStatus = '';
  historyKeyword = '';
  historyPage = 1;
  $('historySearchInput').value = '';
  syncHistoryFilterUi();
  loadHistory();
};
$('historyPrevBtn').onclick = () => {
  if (historyPage <= 1) return;
  historyPage -= 1;
  loadHistory();
};
$('historyNextBtn').onclick = () => {
  historyPage += 1;
  loadHistory();
};
function jumpHistoryPage() {
  const input = $('historyJumpInput');
  const raw = input.value.trim();
  const n = parseInt(raw, 10);
  if (!raw || !Number.isFinite(n) || n < 1) {
    msg('请输入有效的页码。', 'err');
    return;
  }
  historyPage = Math.min(Math.max(1, n), historyPages);
  input.value = '';
  loadHistory();
}
$('historyJumpBtn').onclick = jumpHistoryPage;
$('historyJumpInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') jumpHistoryPage();
});

$('selfTestBtn').onclick = async () => {
  if (busy) return;
  setBusy(true);
  resetPanels();
  setStep(0, 'done');
  setStep(1, 'active');
  try {
    const data = await request('/api/selftest');
    if (data.status !== 'ok') throw new Error(data.error || '后端自检失败');
    for (let i = 1; i < 7; i++) setStep(i, 'done');
    fillResult(data);
    msg('后端自检通过');
  } catch (e) {
    msg('后端自检失败：' + e.message, 'err');
    document.querySelectorAll('.steps li.active').forEach(li => li.classList.add('err'));
  } finally {
    setBusy(false);
  }
};

$('copySql').onclick = async () => {
  try {
    await copyText($('sqlBox').textContent);
    msg('SQL 已复制');
  } catch (e) {
    msg('复制失败：' + e.message, 'err');
  }
};

/* ---------- 导入数据 ---------- */
let importState = null;
let importRelations = [];
let importAbort = null;

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function tableByName(name) {
  return (importState?.tables || []).find(t => t.table_name === name);
}

function firstColumn(tableName) {
  return tableByName(tableName)?.columns?.[0]?.name || '';
}

function makeSelect(options, value, onChange) {
  const sel = document.createElement('select');
  options.forEach(v => {
    const o = document.createElement('option');
    o.value = v;
    o.textContent = v;
    if (v === value) o.selected = true;
    sel.appendChild(o);
  });
  sel.onchange = () => onChange(sel.value);
  return sel;
}

function renderRelations() {
  const box = $('importRelations');
  box.innerHTML = '';
  if (!importRelations.length) {
    const empty = document.createElement('div');
    empty.className = 'profile-meta';
    empty.textContent = '暂无关系候选，可以手动添加。';
    box.appendChild(empty);
    return;
  }
  importRelations.forEach((rel, idx) => {
    const row = document.createElement('div');
    row.className = 'rel-row';
    const tables = (importState?.tables || []).map(t => t.table_name);
    const leftTable = makeSelect(tables, rel.left, v => {
      rel.left = v;
      rel.column = firstColumn(v);
      renderRelations();
    });
    const leftCol = makeSelect((tableByName(rel.left)?.columns || []).map(c => c.name), rel.column,
      v => { rel.column = v; });
    const rightTable = makeSelect(tables, rel.right, v => {
      rel.right = v;
      rel.rightColumn = firstColumn(v);
      renderRelations();
    });
    const rightCol = makeSelect((tableByName(rel.right)?.columns || []).map(c => c.name), rel.rightColumn,
      v => { rel.rightColumn = v; });
    const eq = document.createElement('span');
    eq.className = 'rel-eq';
    eq.textContent = '=';
    const remove = document.createElement('button');
    remove.className = 'rel-remove';
    remove.textContent = '×';
    remove.title = '删除关系';
    remove.onclick = () => {
      importRelations.splice(idx, 1);
      renderRelations();
    };
    row.append(leftTable, leftCol, eq, rightTable, rightCol, remove);
    box.appendChild(row);
  });
}

$('addRelationBtn').onclick = () => {
  const tables = (importState?.tables || []).map(t => t.table_name);
  if (tables.length < 2) { msg('至少需要两张表才能添加关系。', 'err'); return; }
  importRelations.push({
    left: tables[0], column: firstColumn(tables[0]),
    right: tables[1], rightColumn: firstColumn(tables[1])
  });
  renderRelations();
};

function updateFileSelection() {
  const file = $('importFile').files?.[0];
  $('importFileName').textContent = file ? file.name : '';
  $('clearImportFile').classList.toggle('hidden', !file);
  $('uploadZone').classList.toggle('has-file', !!file);
}

function clearImportResult() {
  if (importAbort) {
    importAbort.abort();
    importAbort = null;
  }
  importState = null;
  importRelations = [];
  $('importResult').classList.add('hidden');
  $('importFooter').classList.add('hidden');
  $('importRelationsWrap').classList.add('hidden');
  $('importQuality').classList.add('hidden');
  $('importQuality').innerHTML = '';
  $('cleanPanel').classList.add('hidden');
  $('cleanPreview').classList.add('hidden');
  $('cleanPreview').innerHTML = '';
  $('importSuggest').textContent = '';
  $('importWarnings').innerHTML = '';
  $('importColumns').querySelector('tbody').innerHTML = '';
  $('analyzeBtn').disabled = false;
  $('analyzeBtn').textContent = '分析文件';
  $('draftBtn').disabled = false;
  $('confirmBtn').disabled = false;
}

function removeImportTemp(id) {
  if (id) request(`/api/import/${id}`, { method: 'DELETE' }).catch(() => {});
}

function clearSelectedFile() {
  const importId = importState?.import_id;
  clearImportResult();
  $('importFile').value = '';
  updateFileSelection();
  removeImportTemp(importId);
}

function resetImportState() {
  clearImportResult();
  $('importFile').value = '';
  $('importProfile').value = '';
  updateFileSelection();
}

function openImport() {
  resetImportState();
  showView('import');
}

function cancelImport() {
  const importId = importState?.import_id;
  resetImportState();
  showView('workbench');
  removeImportTemp(importId);
  msg('已取消本次导入。');
}

function closeImport() {
  const importId = importState?.import_id;
  resetImportState();
  showView('workbench');
  removeImportTemp(importId);
}

function cleaningOptions() {
  return {
    trim_text: $('cleanTrim').checked,
    empty_to_null: $('cleanEmpty').checked,
    normalize_numbers: $('cleanNumbers').checked,
    normalize_dates: $('cleanDates').checked,
    dedupe: $('cleanDedupe').checked
  };
}

function setupCleanPanel(data) {
  const panel = $('cleanPanel');
  panel.classList.remove('hidden');
  $('cleanPreview').classList.add('hidden');
  $('cleanPreview').innerHTML = '';
  const tables = data.kind === 'multi' ? (data.tables || []) : [];
  const sel = $('cleanTable');
  sel.innerHTML = tables.map(t => `<option value="${escapeHtml(t.table_name)}">${escapeHtml(t.table_name)}</option>`).join('');
  sel.classList.toggle('hidden', tables.length < 2);
  const source = tables[0]?.source_file || data.source_file || '';
  const isCsv = /\.(csv|tsv|txt)$/i.test(source);
  $('cleanMeta').textContent = isCsv
    ? '默认只做安全格式清洗，不改业务含义；先预览再确认'
    : 'Excel 文件也可应用规则；预览当前仅支持 CSV / TSV';
}

function cleanTableNode(title, columns, rows) {
  const box = document.createElement('div');
  const h = document.createElement('h4');
  h.textContent = title;
  const wrap = document.createElement('div');
  wrap.className = 'clean-table-wrap';
  const table = document.createElement('table');
  const thead = document.createElement('thead');
  const htr = document.createElement('tr');
  columns.forEach(c => {
    const th = document.createElement('th');
    th.textContent = c;
    htr.appendChild(th);
  });
  thead.appendChild(htr);
  const tbody = document.createElement('tbody');
  rows.forEach(row => {
    const tr = document.createElement('tr');
    row.forEach(v => {
      const td = document.createElement('td');
      td.textContent = v === null || v === undefined ? 'NULL' : String(v);
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.append(thead, tbody);
  wrap.appendChild(table);
  box.append(h, wrap);
  return box;
}

function renderCleanPreview(p) {
  const box = $('cleanPreview');
  box.innerHTML = '';
  box.classList.remove('hidden');
  const summary = document.createElement('div');
  summary.className = 'clean-summary';
  const dedupeOn = p.options?.dedupe;
  let summaryText = `原始 ${p.raw_rows.toLocaleString('zh-CN')} 行 → 清洗后 ${p.clean_rows.toLocaleString('zh-CN')} 行`;
  if (dedupeOn) {
    summaryText += `；去重后 ${p.deduped_rows.toLocaleString('zh-CN')} 行（去除 ${p.removed_by_dedupe.toLocaleString('zh-CN')} 行）`;
  } else if (p.removed_by_dedupe > 0) {
    summaryText += `；勾选去重可再减少 ${p.removed_by_dedupe.toLocaleString('zh-CN')} 行`;
  }
  summary.textContent = summaryText;
  const compare = document.createElement('div');
  compare.className = 'clean-compare';
  compare.append(
    cleanTableNode('清洗前（前 5 行）', p.before_columns, p.before),
    cleanTableNode('清洗后（前 5 行）', p.after_columns, p.after)
  );
  box.append(summary, compare);
}

function renderImport(data) {
  importState = data;
  $('importResult').classList.remove('hidden');
  $('importFooter').classList.remove('hidden');
  if (!$('importProfile').value) {
    $('importProfile').value = (data.filename || 'dataset').replace(/\.[^.]+$/, '');
  }

  const multi = data.kind === 'multi';
  const head = $('importColumns').querySelector('thead');
  const tbody = $('importColumns').querySelector('tbody');
  tbody.innerHTML = '';
  $('importWarnings').innerHTML = '';
  $('importTableRow').classList.toggle('hidden', multi);
  $('importRelationsWrap').classList.toggle('hidden', !multi);

  if (multi) {
    importRelations = (data.relationships || []).map(r => ({
      left: r.left, column: r.column, right: r.right, rightColumn: r.column
    }));
    renderRelations();
    $('importMeta').textContent =
      `文件：${data.filename}　表：${(data.tables || []).length}　总行数：${data.row_count}`;
    head.innerHTML = '<tr><th>表</th><th>行数</th><th>字段数</th><th>候选关系</th></tr>';
    const relByTable = {};
    (data.relationships || []).forEach(r => {
      const text = `${r.left}.${r.column} = ${r.right}.${r.column}`;
      [r.left, r.right].forEach(t => {
        (relByTable[t] ||= []).push(text);
      });
    });
    (data.tables || []).forEach(t => {
      const tr = document.createElement('tr');
      const name = document.createElement('td');
      name.textContent = t.table_name;
      const rows = document.createElement('td');
      rows.textContent = t.row_count;
      const cols = document.createElement('td');
      cols.textContent = (t.columns || []).length;
      const rel = document.createElement('td');
      rel.className = 'sample';
      rel.textContent = (relByTable[t.table_name] || []).join('；') || '—';
      tr.append(name, rows, cols, rel);
      tbody.appendChild(tr);
    });
  } else {
    $('importMeta').textContent =
      `文件：${data.filename}　行数：${data.row_count}　工作表：${data.sheet || 'CSV'}`;
    $('importTable').value = data.table_name || '';
    head.innerHTML = '<tr><th>字段</th><th>类型</th><th>非空样例</th></tr>';
    (data.columns || []).forEach(c => {
      const tr = document.createElement('tr');
      tr.dataset.name = c.name;
      const name = document.createElement('td');
      name.textContent = c.name;
      const type = document.createElement('td');
      const sel = document.createElement('select');
      ['text', 'integer', 'number', 'date', 'timestamp'].forEach(t => {
        const o = document.createElement('option');
        o.value = t;
        o.textContent = t;
        if (t === c.type) o.selected = true;
        sel.appendChild(o);
      });
      type.appendChild(sel);
      const sample = document.createElement('td');
      sample.className = 'sample';
      sample.textContent = (c.samples || []).map(v => v === null ? '空' : String(v)).join('、') || '（空）';
      tr.append(name, type, sample);
      tbody.appendChild(tr);
    });
  }

  renderSuggestions(data);
  renderImportQuality(data);
  setupCleanPanel(data);
}

function fmtPct(v) {
  return v === null || v === undefined ? '—' : `${(Number(v) * 100).toFixed(1)}%`;
}

function qualityRow(q) {
  const row = document.createElement('div');
  row.className = 'quality-row';
  const rel = document.createElement('span');
  rel.className = 'quality-rel';
  rel.textContent = `${q.parent || q.left}.${q.column} → ${q.child || q.right}.${q.column}`;
  const cov = document.createElement('span');
  cov.className = `qbadge ${q.status === 'ok' ? 'ok' : 'warn'}`;
  cov.textContent = `覆盖 ${fmtPct(q.coverage)}`;
  const uniq = document.createElement('span');
  uniq.className = `qbadge ${q.parent_unique ? 'ok' : 'warn'}`;
  uniq.textContent = q.parent_unique ? '父键唯一' : '父键不唯一';
  const nul = document.createElement('span');
  nul.className = `qbadge ${Number(q.child_null_rate) > 0.2 ? 'warn' : ''}`;
  nul.textContent = `子键空值 ${fmtPct(q.child_null_rate)}`;
  row.append(rel, cov, uniq, nul);
  return row;
}

function renderImportQuality(data) {
  const box = $('importQuality');
  box.innerHTML = '';
  const quality = data.kind === 'multi' ? (data.quality || []) : [];
  box.classList.toggle('hidden', !quality.length);
  if (!quality.length) return;
  const head = document.createElement('div');
  head.className = 'quality-head';
  head.textContent = '数据质量（覆盖率按完整键集合，唯一性/空值按样本）';
  box.appendChild(head);
  quality.forEach(q => box.appendChild(qualityRow(q)));
}

function renderSuggestions(data) {
  const draft = data.draft || {};
  const multi = data.kind === 'multi';
  const metrics = (draft.metrics || []).map(x => x.name).filter(Boolean).join('、') || '暂无';
  const rules = (draft.rules || []).map(x =>
    `${escapeHtml(x.title || '')}：${escapeHtml(x.text || '')}`
  ).join('<br>') || '暂无';
  const examples = (draft.examples || []).join(' / ') || '暂无';
  const relCount = (data.relationships || []).length;
  $('importSuggest').innerHTML =
    (multi ? `<b>关系候选</b>：${relCount} 条（确认前请核对）<br>` : '') +
    `<b>指标建议</b>：${escapeHtml(metrics)}<br>` +
    `<b>规则建议</b>：${rules}<br>` +
    `<b>示例问题</b>：${escapeHtml(examples)}`;
}

$('cancelImportFooter').onclick = cancelImport;
$('clearImportFile').onclick = clearSelectedFile;
$('importFile').addEventListener('change', () => {
  clearImportResult();
  updateFileSelection();
});
$('uploadZone').addEventListener('click', (e) => {
  if (e.target.closest('#clearImportFile') || e.target.closest('#repickBtn')) return;
  $('importFile').click();
});
['dragenter', 'dragover'].forEach(ev => {
  $('uploadZone').addEventListener(ev, (e) => {
    e.preventDefault();
    $('uploadZone').classList.add('dragover');
  });
});
['dragleave', 'drop'].forEach(ev => {
  $('uploadZone').addEventListener(ev, (e) => {
    e.preventDefault();
    $('uploadZone').classList.remove('dragover');
  });
});
$('uploadZone').addEventListener('drop', (e) => {
  const file = e.dataTransfer?.files?.[0];
  if (!file) return;
  if (!/\.(csv|tsv|xlsx|zip)$/i.test(file.name)) {
    msg('仅支持 CSV / TSV / Excel / ZIP 文件。', 'err');
    return;
  }
  const dt = new DataTransfer();
  dt.items.add(file);
  $('importFile').files = dt.files;
  $('importFile').dispatchEvent(new Event('change'));
});

$('analyzeBtn').onclick = async () => {
  const file = $('importFile').files?.[0];
  if (!file) { msg('请选择 CSV 或 Excel 文件。', 'err'); return; }
  const btn = $('analyzeBtn');
  btn.disabled = true;
  btn.textContent = '分析中…';
  importAbort = new AbortController();
  try {
    const resp = await fetch(
      `${API_BASE}/api/import/upload?filename=${encodeURIComponent(file.name)}`,
      { method: 'POST', body: file, signal: importAbort.signal }
    );
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || data.error || `HTTP ${resp.status}`);
    if (data.status !== 'ok') throw new Error(data.error || '分析失败');
    renderImport(data);
  } catch (e) {
    if (e.name === 'AbortError') return;
    msg('分析失败：' + e.message, 'err');
  } finally {
    importAbort = null;
    btn.disabled = false;
    btn.textContent = '分析文件';
  }
};

$('draftBtn').onclick = async () => {
  if (!importState) return;
  const btn = $('draftBtn');
  btn.disabled = true;
  btn.textContent = 'AI 思考中…';
  $('importWarnings').innerHTML = '';
  try {
    const data = await request('/api/import/draft', {
      method: 'POST',
      body: JSON.stringify({ import_id: importState.import_id })
    });
    if (data.status !== 'ok') throw new Error(data.error || '生成失败');
    importState.draft = data.draft;
    if (importState.kind === 'multi') {
      renderSuggestions(importState);
    } else {
      renderImport(importState);
    }
    const warnings = data.warnings || [];
    $('importWarnings').innerHTML = warnings.length
      ? `<div class="msg err">${escapeHtml(warnings.join('；'))}</div>`
      : `<div class="msg ok">大模型建议已应用，请确认字段类型、指标和关系。</div>`;
  } catch (e) {
    $('importWarnings').innerHTML = `<div class="msg err">${escapeHtml(e.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = 'AI 建议';
  }
};

$('cleanPreviewBtn').onclick = async () => {
  if (!importState) return;
  const btn = $('cleanPreviewBtn');
  const tableName = $('cleanTable').value || (importState.kind === 'multi'
    ? (importState.tables?.[0]?.table_name || '')
    : (importState.table_name || ''));
  btn.disabled = true;
  btn.textContent = '预览中…';
  try {
    const data = await request('/api/import/clean-preview', {
      method: 'POST',
      body: JSON.stringify({
        import_id: importState.import_id,
        table_name: tableName,
        options: cleaningOptions()
      })
    });
    if (data.status !== 'ok') throw new Error(data.error || '预览失败');
    renderCleanPreview(data.preview);
  } catch (e) {
    $('cleanPreview').classList.remove('hidden');
    $('cleanPreview').innerHTML = `<div class="msg err">${escapeHtml(e.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = '预览清洗结果';
  }
};

$('confirmBtn').onclick = async () => {
  if (!importState) return;
  const multi = importState.kind === 'multi';
  const rows = [...$('importColumns').querySelectorAll('tbody tr')];
  const columns = multi ? [] : rows.map(tr => ({
    name: tr.dataset.name,
    type: tr.querySelector('select').value
  }));
  const tables = multi ? (importState.tables || []).map(t => ({
    name: t.table_name,
    columns: (t.columns || []).map(c => ({ name: c.name, type: c.type }))
  })) : null;
  const relationships = multi ? importRelations
    .filter(r => r.left && r.column && r.right && r.rightColumn)
    .map(r => `${r.left}.${r.column} = ${r.right}.${r.rightColumn}`) : null;
  const draft = importState.draft || {};
  const btn = $('confirmBtn');
  btn.disabled = true;
  btn.textContent = '建库中…';
  try {
    const data = await request('/api/import/confirm', {
      method: 'POST',
      body: JSON.stringify({
        import_id: importState.import_id,
        profile_name: $('importProfile').value.trim() || (multi ? 'dataset' : importState.table_name),
        table_name: multi ? '' : ($('importTable').value.trim() || importState.table_name),
        columns,
        tables,
        relationships,
        metrics: draft.metrics || [],
        rules: draft.rules || [],
        examples: draft.examples || [],
        cleaning: cleaningOptions()
      })
    });
    if (data.status !== 'ok') throw new Error(data.error || '导入失败');
    closeImport();
    await loadMeta();
    resetPanels();
    msg(`已导入「${data.profile}」，${data.tables || 1} 张表，共 ${data.row_count} 行，当前已切换。`);
    importState = null;
    $('importFile').value = '';
    $('importProfile').value = '';
  } catch (e) {
    $('importWarnings').innerHTML = `<div class="msg err">${escapeHtml(e.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = '确认导入';
  }
};

/* ---------- 数据源管理 ---------- */
function fmtSize(n) {
  if (!n) return '0 B';
  if (n < 1024 * 1024) return Math.round(n / 1024) + ' KB';
  return (n / 1024 / 1024).toFixed(1) + ' MB';
}

function showProfilesList() {
  $('profilesListView').classList.remove('hidden');
  $('profileDetailView').classList.add('hidden');
}

async function loadProfiles() {
  showProfilesList();
  const box = $('profilesList');
  box.innerHTML = '<div class="profile-meta">加载中…</div>';
  try {
    const data = await request('/api/profiles');
    const profiles = data.profiles || [];
    $('profilesCount').textContent = `${profiles.length} 个数据源`;
    box.innerHTML = '';
    if (!profiles.length) {
      box.innerHTML = '<div class="profile-meta">还没有导入过数据源。</div>';
      return;
    }
    profiles.forEach(p => {
      const item = document.createElement('div');
      item.className = 'profile-item' + (p.active ? ' active' : '');
      const main = document.createElement('div');
      main.className = 'profile-main';
      const name = document.createElement('div');
      name.className = 'profile-name';
      name.textContent = p.name;
      if (p.active) {
        const badge = document.createElement('span');
        badge.className = 'profile-badge';
        badge.textContent = '当前';
        name.appendChild(badge);
      }
      const meta = document.createElement('div');
      meta.className = 'profile-meta';
      meta.textContent = `${p.tables} 张表 · ${fmtSize(p.db_size)}`;
      main.append(name, meta);

      const actions = document.createElement('div');
      actions.className = 'profile-actions';
      const detail = document.createElement('button');
      detail.textContent = '详情';
      detail.onclick = () => openProfileDetail(p.name);
      actions.appendChild(detail);
      if (!p.active) {
        const sw = document.createElement('button');
        sw.textContent = '切换';
        sw.onclick = () => activateProfile(p.name, sw);
        actions.appendChild(sw);
      }
      const del = document.createElement('button');
      del.textContent = '删除';
      del.onclick = () => deleteProfile(p.name, del);
      actions.appendChild(del);
      item.append(main, actions);
      box.appendChild(item);
    });
  } catch (e) {
    box.innerHTML = `<div class="msg err">${escapeHtml(e.message)}</div>`;
  }
}

async function openProfileDetail(name) {
  const body = $('profileDetailBody');
  $('profilesListView').classList.add('hidden');
  $('profileDetailView').classList.remove('hidden');
  body.innerHTML = '<div class="profile-meta">加载中…</div>';
  try {
    const data = await request(`/api/profiles/${encodeURIComponent(name)}`);
    if (data.status !== 'ok') throw new Error(data.error || '加载失败');
    renderProfileDetail(data.profile);
  } catch (e) {
    body.innerHTML = `<div class="msg err">${escapeHtml(e.message)}</div>`;
  }
}

async function runFullQuality(name, btn) {
  const old = document.getElementById('fullQualitySection');
  if (old) old.remove();
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = '检查中…';
  try {
    const data = await request(`/api/profiles/${encodeURIComponent(name)}/quality`, { method: 'POST' });
    if (data.status !== 'ok') throw new Error(data.error || '检查失败');
    renderFullQuality(data.report);
    msg('全量质量检查完成');
  } catch (e) {
    msg('全量检查失败：' + e.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

function renderFullQuality(report) {
  const body = $('profileDetailBody');
  const old = document.getElementById('fullQualitySection');
  if (old) old.remove();
  const section = document.createElement('div');
  section.id = 'fullQualitySection';
  section.className = 'detail-section full-quality';

  const h = document.createElement('h5');
  h.textContent = '全量质量检查';
  const meta = document.createElement('div');
  meta.className = 'profile-meta';
  const totalRows = (report.tables || []).reduce((n, t) => n + (t.row_count || 0), 0);
  meta.textContent = `${historyTime(report.generated_at)} · 耗时 ${(report.elapsed_ms / 1000).toFixed(1)}s · ${totalRows.toLocaleString('zh-CN')} 行 · ${report.warnings || 0} 个警告`;
  section.append(h, meta);

  (report.tables || []).forEach(t => {
    const box = document.createElement('div');
    box.className = 'fq-table';
    const head = document.createElement('div');
    head.className = 'fq-head';
    const name = document.createElement('b');
    name.textContent = t.name;
    const info = document.createElement('span');
    info.textContent = `${(t.row_count || 0).toLocaleString('zh-CN')} 行 · ${t.column_count || 0} 列`;
    head.append(name, info);
    if (t.theoretical_pk) {
      const pk = document.createElement('span');
      pk.className = 'fq-pk';
      pk.textContent = `主键 ${t.theoretical_pk}`;
      head.appendChild(pk);
    }
    box.appendChild(head);

    const nulls = (t.columns || [])
      .filter(c => c.null_rate > 0)
      .sort((a, b) => b.null_rate - a.null_rate)
      .slice(0, 8);
    const cols = document.createElement('div');
    cols.className = 'fq-nulls';
    if (!nulls.length) {
      cols.textContent = '所有字段无空值';
    } else {
      nulls.forEach(c => {
        const chip = document.createElement('span');
        chip.className = 'fq-null';
        chip.textContent = `${c.name} ${(c.null_rate * 100).toFixed(1)}%`;
        cols.appendChild(chip);
      });
    }
    box.appendChild(cols);
    section.appendChild(box);
  });

  const relTitle = document.createElement('h5');
  relTitle.textContent = `关系质量（${(report.relationships || []).length}）`;
  relTitle.style.marginTop = '10px';
  section.appendChild(relTitle);
  if ((report.relationships || []).length) {
    const box = document.createElement('div');
    box.className = 'import-quality';
    report.relationships.forEach(q => box.appendChild(qualityRow(q)));
    section.appendChild(box);
  } else {
    const none = document.createElement('div');
    none.className = 'profile-meta';
    none.textContent = '暂无关系';
    section.appendChild(none);
  }
  body.appendChild(section);
}

function renderProfileDetail(p) {
  const body = $('profileDetailBody');
  body.innerHTML = '';

  const head = document.createElement('div');
  head.className = 'detail-head';
  const titleWrap = document.createElement('div');
  const h = document.createElement('h4');
  h.textContent = p.name;
  if (p.active) {
    const badge = document.createElement('span');
    badge.className = 'profile-badge';
    badge.textContent = '当前';
    h.appendChild(badge);
  }
  const meta = document.createElement('div');
  meta.className = 'profile-meta';
  meta.textContent = `${(p.tables || []).length} 张表 · ${fmtSize(p.db_size)}`;
  titleWrap.append(h, meta);
  head.appendChild(titleWrap);

  const actions = document.createElement('div');
  actions.className = 'detail-actions';
  if (!p.active) {
    const activeBtn = document.createElement('button');
    activeBtn.className = 'primary';
    activeBtn.textContent = '设为当前';
    activeBtn.onclick = () => activateProfile(p.name, activeBtn);
    actions.appendChild(activeBtn);
  }
  const qualityBtn = document.createElement('button');
  qualityBtn.textContent = '全量检查';
  qualityBtn.onclick = () => runFullQuality(p.name, qualityBtn);
  actions.appendChild(qualityBtn);
  const reimport = document.createElement('button');
  reimport.textContent = '重新导入';
  reimport.onclick = () => {
    openImport();
    $('importProfile').value = p.name;
    msg(`重新导入会覆盖数据源「${p.name}」，请选择新文件。`);
  };
  actions.appendChild(reimport);
  const del = document.createElement('button');
  del.textContent = '删除';
  del.onclick = () => deleteProfile(p.name, del);
  actions.appendChild(del);

  const tables = document.createElement('div');
  tables.className = 'detail-section';
  const th = document.createElement('h5');
  th.textContent = '数据表';
  tables.appendChild(th);
  (p.tables || []).forEach(t => {
    const box = document.createElement('div');
    box.className = 'detail-table';
    const headRow = document.createElement('div');
    headRow.className = 'detail-table-head';
    const b = document.createElement('b');
    b.textContent = t.name;
    const info = document.createElement('span');
    info.textContent = `${t.row_count ?? '—'} 行 · ${(t.columns || []).length} 列`;
    headRow.append(b, info);
    const cols = document.createElement('div');
    cols.className = 'detail-cols';
    (t.columns || []).forEach(c => {
      const chip = document.createElement('span');
      chip.className = 'detail-col';
      chip.textContent = c.name;
      const typ = document.createElement('i');
      typ.textContent = c.type;
      chip.appendChild(typ);
      cols.appendChild(chip);
    });
    box.append(headRow, cols);
    tables.appendChild(box);
  });

  const rels = document.createElement('div');
  rels.className = 'detail-section';
  const rh = document.createElement('h5');
  rh.textContent = `表关系（${(p.relationships || []).length}）`;
  rels.appendChild(rh);
  if ((p.relationships || []).length) {
    p.relationships.forEach(r => {
      const row = document.createElement('div');
      row.className = 'detail-rel';
      row.textContent = r;
      rels.appendChild(row);
    });
  } else {
    const none = document.createElement('div');
    none.className = 'profile-meta';
    none.textContent = '暂无';
    rels.appendChild(none);
  }

  let qualitySection = null;
  if ((p.quality || []).length) {
    qualitySection = document.createElement('div');
    qualitySection.className = 'detail-section';
    const qh = document.createElement('h5');
    qh.textContent = '数据质量（导入时检查）';
    qualitySection.appendChild(qh);
    const qbox = document.createElement('div');
    qbox.className = 'import-quality';
    p.quality.forEach(q => qbox.appendChild(qualityRow(q)));
    qualitySection.appendChild(qbox);
  }

  const metrics = document.createElement('div');
  metrics.className = 'detail-section';
  const mh = document.createElement('h5');
  mh.textContent = '指标口径';
  metrics.appendChild(mh);
  const ul = document.createElement('ul');
  ul.className = 'detail-list';
  (p.metrics || []).slice(0, 12).forEach(m => {
    const li = document.createElement('li');
    li.textContent = `${m.name || ''}${m.description ? '：' + m.description : ''}`;
    ul.appendChild(li);
  });
  if (!ul.children.length) {
    const li = document.createElement('li');
    li.textContent = '暂无';
    ul.appendChild(li);
  }
  metrics.appendChild(ul);

  const sections = [head, actions, tables, rels];
  if (qualitySection) sections.push(qualitySection);
  sections.push(metrics);
  body.append(...sections);
}

async function activateProfile(name, btn) {
  btn.disabled = true;
  try {
    const data = await request(`/api/profiles/${encodeURIComponent(name)}/activate`, { method: 'POST' });
    if (data.status !== 'ok') throw new Error(data.error || '切换失败');
    await loadMeta();
    resetPanels();
    showView('workbench');
    msg(`已切换到数据源「${name}」。`);
  } catch (e) {
    msg('切换失败：' + e.message, 'err');
    btn.disabled = false;
  }
}

async function deleteProfile(name, btn) {
  if (!window.confirm(`确定删除数据源「${name}」？本地 schema 和 DuckDB 文件会一起删除。`)) return;
  btn.disabled = true;
  try {
    const data = await request(`/api/profiles/${encodeURIComponent(name)}`, { method: 'DELETE' });
    if (data.status !== 'ok') throw new Error(data.error || '删除失败');
    await loadProfiles();
    await loadMeta();
    resetPanels();
    msg(`已删除数据源「${name}」。`);
  } catch (e) {
    msg('删除失败：' + e.message, 'err');
    btn.disabled = false;
  }
}

$('profilesRefresh').onclick = loadProfiles;
$('profileBack').onclick = showProfilesList;
document.querySelectorAll('.nav-item').forEach(btn => {
  btn.onclick = () => showView(btn.dataset.view);
});
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (!$('chartModal').classList.contains('hidden')) {
    $('chartModal').classList.add('hidden');
    return;
  }
  if (currentView !== 'workbench') showView('workbench');
});

await loadMeta();
showView((location.hash || '#workbench').replace('#', ''));
