import { API_BASE } from './config.js';

const $ = (id) => document.getElementById(id);
let busy = false;

/* ---------- 通用 UI ---------- */
function setStep(i, state) {
  const li = document.querySelector(`[data-step="${i}"]`);
  if (li) li.className = state;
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

function renderSummary(text, rows) {
  const lead = $('summaryLead');
  const hl = $('summaryHighlights');
  const notes = $('summaryNotes');
  lead.textContent = '';
  hl.innerHTML = '';
  notes.innerHTML = '';

  if (!rows || !rows.length) {
    lead.textContent = '没有返回数据。';
    hl.innerHTML = '<div class="summary-placeholder">暂无数据</div>';
    notes.textContent = text || '可以换一种问法再试。';
    return;
  }

  const fields = Object.keys(rows[0]);
  const numericFields = fields.filter(f => rows.some(r => typeof r[f] === 'number'));
  const labelField = fields.find(f => !numericFields.includes(f)) || fields[0];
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

  lead.textContent = `共 ${rows.length} 行。${top.label}最高，为 ${fmtNumber(top.value)}，占 ${pct(top.value)}；${bottom.label}最低，为 ${fmtNumber(bottom.value)}。`;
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
  const sentences = String(text || '')
    .split(/(?<=[。！？])/)
    .map(s => s.trim())
    .filter(Boolean);
  if (hasEmpty) {
    const p = document.createElement('p');
    p.textContent = '存在空分类记录，建议核查数据质量；这些记录没有从结果中过滤。';
    notes.appendChild(p);
  }
  (sentences.length ? sentences.slice(0, 4) : [text]).forEach(s => {
    if (!s) return;
    const p = document.createElement('p');
    appendInline(p, s);
    notes.appendChild(p);
  });
  if (!notes.childElementCount) {
    notes.textContent = '模型没有返回额外解读。';
  }
}

function fillResult(data) {
  renderDocs(data.docs || []);
  $('sqlBox').classList.remove('hidden');
  $('sqlBox').textContent = data.sql || '';
  renderRows(data.rows || []);
  $('rowCount').textContent = (data.row_count ?? (data.rows || []).length) + ' 行';
  renderSummary(data.summary || '', data.rows || []);
}

function resetPanels() {
  resetSteps();
  $('rag').innerHTML = '';
  $('ragCount').textContent = '0 条';
  $('sqlBox').classList.add('hidden');
  $('sqlBox').textContent = '';
  $('summaryLead').textContent = '提问后自动生成关键结论。';
  $('summaryHighlights').innerHTML = '<div class="summary-placeholder">暂无数据</div>';
  $('summaryNotes').textContent = '连接模型后，这里会显示更自然的业务解读。';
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
    $('dataMeta').innerHTML =
      `<b>数据表</b>：${tables}<br>` +
      `<b>知识库</b>：${(schema.knowledge || []).length} 条<br>` +
      `<b>数据库</b>：${db}`;

    const examples = schema.config?.examples || [];
    const box = $('examples');
    box.innerHTML = '';
    examples.forEach(q => {
      const b = document.createElement('button');
      b.className = 'chip';
      b.textContent = q;
      b.onclick = () => { $('question').value = q; };
      box.appendChild(b);
    });
  } catch (e) {
    setBackendStatus('后端未连接', false);
    $('dataMeta').textContent = '无法连接后端：' + e.message;
    msg('无法连接后端：' + e.message, 'err');
  }
}

/* ---------- 提问 ---------- */
async function ask(question) {
  if (busy) return;
  if (!question) { msg('请输入问题。', 'err'); return; }
  setBusy(true);
  resetPanels();
  setStep(0, 'done');
  setStep(1, 'active');
  try {
    const data = await request('/api/ask', {
      method: 'POST',
      body: JSON.stringify({ question })
    });
    if (data.status !== 'ok') throw new Error(data.error || '后端处理失败');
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

$('copySql').onclick = () => {
  navigator.clipboard?.writeText($('sqlBox').textContent);
  msg('SQL 已复制');
};

await loadMeta();
