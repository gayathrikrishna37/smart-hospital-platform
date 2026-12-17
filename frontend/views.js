/* CityCare - clinical, operations and SRE workspaces. Loaded after app.js. */
'use strict';
const C3 = ['#257de0', '#f47230', '#00b894']; // validated categorical slots (fixed order)
const pct = v => (v * 100).toFixed(0) + '%';
let CATALOG = null, DRUGS = null;
const catalog = async () => CATALOG ||= await GET('lab/v1/lab/catalog');
const drugs = async () => DRUGS ||= await GET('pharmacy/v1/drugs');

/* ---------------- charts (inline SVG, hover tooltips via data-tip) ---------------- */
function barChart(items, { unit = '', max, color = C3[0], fmt = v => v, h = 220 } = {}) {
  if (!items.length) return empty('No data yet', 'chart');
  const W = 560, H = h, pl = 40, pb = 46, pt = 12;
  const ints = items.every(i => Number.isInteger(i.value));
  const raw = (max || Math.max(1, ...items.map(i => i.value)) * 1.1) / 4, mag = 10 ** Math.floor(Math.log10(raw));
  let stp = [1, 2, 2.5, 5, 10].map(x => x * mag).find(x => x >= raw); if (ints) stp = Math.max(1, Math.ceil(stp));
  const M = max || stp * 4;
  const bw = Math.min(46, (W - pl - 10) / items.length - 10);
  const step = (W - pl - 10) / items.length;
  const y = v => pt + (H - pt - pb) * (1 - v / M);
  const ticks = [0, .25, .5, .75, 1].map(t => t * M);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img">${ticks.map(t => `<line x1="${pl}" x2="${W}" y1="${y(t)}" y2="${y(t)}" stroke="#EFE7DE" stroke-width="1"/><text x="${pl - 6}" y="${y(t) + 4}" text-anchor="end" font-size="10" fill="#6E7C84">${fmt(+t.toFixed(stp < 1 ? 1 : 0))}</text>`).join('')}
  ${items.map((it, i) => { const x = pl + i * step + (step - bw) / 2, yy = y(it.value), hh = Math.max(1, H - pb - yy); return `<g data-tip="<b>${esc(it.label)}</b><br>${esc(fmt(it.value))}${unit}${it.tip ? '<br>' + it.tip : ''}">
    <rect x="${x - 4}" y="${pt}" width="${bw + 8}" height="${H - pb - pt}" fill="transparent"/>
    <path d="M${x},${H - pb} V${yy + 4} Q${x},${yy} ${x + 4},${yy} H${x + bw - 4} Q${x + bw},${yy} ${x + bw},${yy + 4} V${H - pb} Z" fill="${it.color || color}"/>
    <text x="${x + bw / 2}" y="${H - pb + 16}" text-anchor="middle" font-size="10.5" fill="#44535C">${esc(it.label.length > 12 ? it.label.slice(0, 11) + '...' : it.label)}</text></g>`; }).join('')}
  <line x1="${pl}" x2="${W}" y1="${H - pb}" y2="${H - pb}" stroke="#C9BFB4"/></svg>`;
}
function lineChart(series, { h = 220, unit = '' } = {}) {
  // series: [{name, points:[[minuteEpoch, value]]}] - up to 3, one shared axis
  const all = series.flatMap(s => s.points);
  if (!all.length) return empty('No traffic recorded yet - use the app and come back', 'activity');
  const W = 560, H = h, pl = 40, pb = 28, pt = 12, pr = 10;
  const xs = [...new Set(all.map(p => p[0]))].sort((a, b) => a - b);
  const x0 = xs[0], x1 = Math.max(xs[xs.length - 1], x0 + 1), M = Math.max(1, ...all.map(p => p[1])) * 1.15;
  const X = m => pl + (W - pl - pr) * (m - x0) / (x1 - x0), Y = v => pt + (H - pt - pb) * (1 - v / M);
  const lbl = m => new Date(m * 60000).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
  const grid = [0, .5, 1].map(t => t * M).map(t => `<line x1="${pl}" x2="${W - pr}" y1="${Y(t)}" y2="${Y(t)}" stroke="#EFE7DE"/><text x="${pl - 6}" y="${Y(t) + 4}" text-anchor="end" font-size="10" fill="#6E7C84">${t.toFixed(0)}</text>`).join('');
  const lines = series.map((s, i) => { const pts = new Map(s.points); const d = xs.map((m, j) => `${j ? 'L' : 'M'}${X(m).toFixed(1)},${Y(pts.get(m) || 0).toFixed(1)}`).join(' '); return `<path d="${d}" fill="none" stroke="${C3[i]}" stroke-width="2" stroke-linejoin="round"/>` + xs.map(m => `<circle cx="${X(m)}" cy="${Y(pts.get(m) || 0)}" r="${xs.length > 40 ? 0 : 3}" fill="${C3[i]}" stroke="#fff" stroke-width="2"/>`).join(''); }).join('');
  const colW = (W - pl - pr) / Math.max(1, xs.length);
  const hits = xs.map(m => `<rect x="${X(m) - colW / 2}" y="${pt}" width="${colW}" height="${H - pt - pb}" fill="transparent" data-tip="<b>${lbl(m)}</b>${series.map((s, i) => `<br><span style='color:${C3[i]}'>&#9679;</span> ${esc(s.name)}: ${(new Map(s.points).get(m) || 0)}${unit}`).join('')}"/>`).join('');
  const xl = [xs[0], xs[Math.floor(xs.length / 2)], xs[xs.length - 1]].map(m => `<text x="${X(m)}" y="${H - 8}" text-anchor="middle" font-size="10" fill="#6E7C84">${lbl(m)}</text>`).join('');
  return `<svg class="chart" viewBox="0 0 ${W} ${H}">${grid}${lines}${xl}${hits}</svg>` + (series.length > 1 ? `<div class="legend">${series.map((s, i) => `<span><i style="background:${C3[i]}"></i>${esc(s.name)}</span>`).join('')}</div>` : '');
}
const sumSeries = (metrics, name, filter = () => true) => { const acc = {}; Object.entries(metrics).filter(([svc]) => filter(svc)).forEach(([, m]) => (m.series?.[name] || []).forEach(([k, v]) => acc[k] = (acc[k] || 0) + v)); return Object.entries(acc).map(([k, v]) => [+k, v]).sort((a, b) => a[0] - b[0]); };
const counters = (metrics, name) => Object.entries(metrics).flatMap(([svc, m]) => (m.counters || []).filter(c => c.name === name).map(c => ({ ...c, svc })));
const meter = (v, warnAt = .85) => `<div class="meter"><i style="width:${Math.min(100, v * 100)}%;background:${v >= warnAt ? 'var(--bad)' : v >= .7 ? 'var(--warn)' : 'var(--brand)'}"></i></div>`;

/* ================================================================== NURSE */
VIEWS.triage = async el => {
  const encs = (await GET('emr/v1/encounters?status=open')).filter(e => e.status === 'open');
  el.innerHTML = `<div class="grid" style="grid-template-columns:320px 1fr;align-items:start"><div class="card"><div class="card-head"><h3>${ic('users')} Open encounters</h3><span class="pill">${encs.length}</span></div>
    <div id="elist">${encs.length ? encs.map(e => `<div class="list-item" data-e="${e.id}"><div class="row between"><b>${e.patient_id}</b>${e.triage_json ? statusPill(JSON.parse(e.triage_json).urgency) : '<span class="pill warn">Needs triage</span>'}</div><div class="small muted">${e.id} &middot; ${e.kind.toUpperCase()} &middot; ${ago(e.opened_at)}</div><div class="small">${esc(e.complaints || '')}</div></div>`).join('') : empty('No open encounters. Patients appear here after check-in.')}</div></div>
    <div id="tri">${empty('Select a patient to record vitals and run AI triage', 'activity')}</div></div>`;
  $$('[data-e]', el).forEach(x => x.onclick = () => { $$('[data-e]', el).forEach(y => y.classList.remove('on')); x.classList.add('on'); triageForm($('#tri'), encs.find(e => e.id === x.dataset.e)); });
};
async function triageForm(el, e) {
  const hist = await GET(`emr/v1/patients/${e.patient_id}/history`);
  el.innerHTML = `${hist.allergies.length ? `<div class="alert-banner bad mb">${ic('alert')}<div><b>Allergies:</b> ${hist.allergies.map(a => esc(a.substance)).join(', ')}</div></div>` : ''}
  <div class="card"><div class="card-head"><h3>${ic('activity')} Vitals &amp; symptoms - ${e.patient_id}</h3><span class="small muted">${e.id}</span></div>
  <form id="vf" class="grid g3"><div><label class="f">Temperature (&deg;C)</label><input class="input" name="temp_c" type="number" step="0.1" placeholder="37.0"></div><div><label class="f">Pulse (bpm)</label><input class="input" name="pulse" type="number" placeholder="80"></div><div><label class="f">SpO&#8322; (%)</label><input class="input" name="spo2" type="number" placeholder="98"></div>
  <div><label class="f">BP systolic</label><input class="input" name="bp_sys" type="number" placeholder="120"></div><div><label class="f">BP diastolic</label><input class="input" name="bp_dia" type="number" placeholder="80"></div><div><label class="f">Resp. rate</label><input class="input" name="resp_rate" type="number" placeholder="16"></div>
  <div style="grid-column:span 2"><label class="f">Symptoms (what the patient reports)</label><textarea class="input" name="symptoms" rows="3" required>${esc(e.complaints || '')}</textarea></div><div><label class="f">Age</label><input class="input" name="age" type="number" min="0" max="120"></div>
  <div style="grid-column:1/-1" class="row"><button class="btn" name="save">${ic('check')} Save vitals</button><button class="btn ai" type="button" id="ait">${ic('sparkle')} Save &amp; run AI triage</button></div></form></div><div id="tout" class="mt"></div>`;
  const vitals = () => { const f = form($('#vf')); const v = {}; ['temp_c', 'pulse', 'spo2', 'bp_sys', 'bp_dia', 'resp_rate'].forEach(k => f[k] !== '' && (v[k] = +f[k])); return { v, f }; };
  const save = async () => { const { v } = vitals(); if (Object.keys(v).length) await POST(`emr/v1/encounters/${e.id}/vitals`, v); return v; };
  $('#vf').onsubmit = async ev => { ev.preventDefault(); await save(); toast('Vitals recorded', 'good'); };
  $('#ait').onclick = ev => busy(ev.currentTarget, async () => {
    const v = await save(); const { f } = vitals();
    const r = await POST('agents/v1/triage', { symptoms: f.symptoms || 'not stated', vitals: v, age: f.age ? +f.age : null, encounter_id: e.id });
    const d = r.data || {};
    $('#tout').innerHTML = `<div class="card ${d.urgency === 'emergency' || r.red_flags?.length ? 'danger-card' : ''}"><div class="card-head"><h3>${ic('sparkle')} AI triage suggestion</h3>${statusPill(d.urgency || r.status)}</div>
      ${r.red_flags?.length || d.escalated ? `<div class="alert-banner bad mb">${ic('siren')}<div><b>Red flags: ${esc((r.red_flags.length ? r.red_flags : d.red_flags || []).join(', '))}</b><div class="small">Escalated to the emergency pathway. Inform the duty doctor now - do not wait for a queue.</div></div></div>` : ''}
      ${aiBox(r.reply)}${d.reasons?.length ? `<ul class="small mt">${d.reasons.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}${srcList(r.sources)}
      <div class="small muted mt">Suggested department: <b>${esc(d.department_name || '-')}</b>. The nurse makes the final triage decision.</div></div>`;
  });
}
VIEWS.beds = async el => {
  const [occ, beds, adms] = await Promise.all([GET('bed_ward/v1/occupancy'), GET('bed_ward/v1/beds'), S.user.role === 'receptionist' ? [] : GET('bed_ward/v1/admissions?status=admitted', { quiet: true }).catch(() => [])]);
  const canEdit = ['nurse', 'doctor'].includes(S.user.role);
  const active = adms.filter(a => a.status === 'admitted');
  const tot = occ.wards.reduce((a, w) => ({ b: a.b + w.beds, o: a.o + w.occupied }), { b: 0, o: 0 });
  el.innerHTML = `<div class="grid g4">${kpi('Occupancy', pct(tot.o / tot.b), `${tot.o} of ${tot.b} beds`, 'bed', 0)}${kpi('Available', occ.wards.reduce((a, w) => a + w.available, 0), 'ready for admission', 'check', 5)}${kpi('Cleaning', occ.wards.reduce((a, w) => a + w.cleaning, 0), 'turnaround in progress', 'refresh', 6)}${kpi('In-patients', active.length, 'currently admitted', 'users', 1)}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('bed')} Bed board</h3><div class="row"><span class="legend" style="margin:0"><span><i style="background:var(--brand)"></i>Occupied</span><span><i style="background:var(--sage)"></i>Available</span><span><i style="background:var(--warn)"></i>Cleaning</span></span>${canEdit ? `<button class="btn sm" id="admit">${ic('plus')} Admit patient</button>` : ''}</div></div>
  ${occ.wards.map(w => `<div class="mb2"><div class="row between mb"><div><b>${esc(w.name)}</b> <span class="small muted">Floor ${w.floor} &middot; INR ${w.daily_rate}/day</span></div><div class="row small" style="min-width:220px">${meter(w.occupancy)}<b>${pct(w.occupancy)}</b></div></div>
    <div class="bed-grid">${beds.filter(b => b.ward_id === w.id).map(b => `<div class="bed ${b.status}" data-tip="<b>${b.id}</b><br>${title(b.status)}${b.patient_id ? '<br>Patient ' + b.patient_id : ''}" ${b.status === 'cleaning' && S.user.role === 'nurse' ? `data-clean="${b.id}"` : ''}>${ic('bed')}<span>${b.id.split('-').pop()}</span></div>`).join('')}</div></div>`).join('')}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('users')} Current in-patients</h3></div>${tbl(['Admission', 'Patient', 'Ward / bed', 'Reason', 'Admitted', ''], active.map(a => [a.id, a.patient_id, `${esc(a.ward_name)} &middot; ${a.bed_id.split('-').pop()}`, esc(a.reason), ago(a.admitted_at), canEdit ? `<div class="row"><button class="btn ghost sm" data-tr="${a.id}">Transfer</button><button class="btn sm" data-dc="${a.id}">Discharge</button></div>` : '']), 'No current in-patients')}</div>`;
  const reload = () => VIEWS.beds(el);
  $$('[data-clean]', el).forEach(b => b.onclick = async () => { await PUT(`bed_ward/v1/beds/${b.dataset.clean}`, { status: 'available' }); toast('Bed marked available', 'good'); reload(); });
  $('#admit') && ($('#admit').onclick = () => modal('Admit patient', `<form id="af" class="grid"><div><label class="f">Patient ID</label><input class="input" name="patient_id" required placeholder="P-1004"></div>
    <div><label class="f">Ward</label><select class="input" name="ward_id">${occ.wards.map(w => `<option value="${w.id}" ${w.available ? '' : 'disabled'}>${esc(w.name)} (${w.available} free)</option>`).join('')}</select></div>
    <div><label class="f">Reason for admission</label><input class="input" name="reason" maxlength="200" required></div><button class="btn">Admit &amp; allocate bed</button></form>`, { onMount: (m, close) => $('#af', m).onsubmit = async e => { e.preventDefault(); const a = await POST('bed_ward/v1/admissions', form(e.target)); close(); toast(`Admitted to bed ${a.bed_id}`, 'good'); reload(); } }));
  $$('[data-tr]', el).forEach(b => b.onclick = () => { const free = beds.filter(x => x.status === 'available'); modal('Transfer patient', `<label class="f">New bed</label><select class="input mb" id="nb">${free.map(x => `<option>${x.id}</option>`).join('')}</select><button class="btn" id="go">Transfer</button>`, { onMount: (m, close) => $('#go', m).onclick = async () => { await POST(`bed_ward/v1/admissions/${b.dataset.tr}/transfer`, { bed_id: $('#nb', m).value }); close(); toast('Transferred', 'good'); reload(); } }); });
  $$('[data-dc]', el).forEach(b => b.onclick = () => modal('Discharge patient?', `<p>This releases the bed (it goes to cleaning) and triggers the in-patient invoice in Billing.</p><div class="alert-banner info mb">${ic('clip')}<div class="small">Make sure the doctor has approved the discharge summary first; insurance claims need it.</div></div><div class="row"><button class="btn ghost" data-close>Not yet</button><button class="btn" id="go">Discharge</button></div>`, { onMount: (m, close) => $('#go', m).onclick = async () => { await POST(`bed_ward/v1/admissions/${b.dataset.dc}/discharge`); close(); toast('Discharged - invoice is being generated', 'good'); reload(); } }));
};

/* ================================================================== DOCTOR */
VIEWS.queue = async el => {
  const [appts, encs] = await Promise.all([GET(`appointment/v1/appointments?date=${today()}`), GET('emr/v1/encounters?status=open')]);
  const mine = appts.filter(a => !S.user.doctor_id || a.doctor_id === S.user.doctor_id);
  const open = encs.filter(e => e.status === 'open');
  el.innerHTML = `<div class="grid g4">${kpi('Today', mine.length, 'appointments', 'calendar', 0)}${kpi('Waiting', mine.filter(a => a.status === 'checked_in').length, 'checked in', 'users', 3)}${kpi('Seen', mine.filter(a => a.status === 'completed').length, 'completed today', 'check', 5)}${kpi('Open encounters', open.length, 'OPD + IPD', 'stethoscope', 1)}</div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('clock')} Today's queue</h3></div>${tbl(['Time', 'Patient', 'Reason', 'Status', ''], mine.map(a => [`<b>${a.slot_start.slice(11)}</b>`, a.patient_id, esc(a.reason || '-'), statusPill(a.status), a.status === 'checked_in' ? `<button class="btn sm" data-start="${a.id}">Start consult</button>` : '']), 'No appointments today')}</div>
  <div class="card"><div class="card-head"><h3>${ic('stethoscope')} Open encounters</h3></div>${tbl(['Encounter', 'Patient', 'Type', 'Opened', ''], open.map(e => [e.id, `${e.patient_id}${e.has_allergies ? ` <span class="pill bad" title="Allergies recorded">${ic('alert', 'sm')}</span>` : ''}`, e.kind.toUpperCase(), ago(e.opened_at), `<a class="btn ghost sm" href="#/portal/encounter?${e.id}">Open</a>`]), 'No open encounters')}</div></div>`;
  $$('[data-start]', el).forEach(b => b.onclick = () => busy(b, async () => {
    await POST(`appointment/v1/appointments/${b.dataset.start}/start`);
    const e = (await GET('emr/v1/encounters?status=open')).find(x => x.appointment_id === b.dataset.start);
    location.hash = '#/portal/encounter' + (e ? '?' + e.id : '');
  }));
};
VIEWS.encounter = async (el, eid) => {
  if (!eid) {
    const open = (await GET('emr/v1/encounters?status=open')).filter(e => e.status === 'open');
    el.innerHTML = `<div class="card"><div class="card-head"><h3>Choose an encounter</h3><div class="row"><input class="input" id="eid" placeholder="E-XXXXXX"><button class="btn" id="go">Open</button></div></div>${tbl(['Encounter', 'Patient', 'Type', 'Complaint', ''], open.map(e => [e.id, e.patient_id, e.kind.toUpperCase(), esc(e.complaints), `<a class="btn sm" href="#/portal/encounter?${e.id}">Open</a>`]), 'No open encounters')}</div>`;
    $('#go').onclick = () => location.hash = '#/portal/encounter?' + $('#eid').value.trim(); return;
  }
  const [e, cat, dr] = await Promise.all([GET(`emr/v1/encounters/${eid}`), catalog(), drugs()]);
  const hist = await GET(`emr/v1/patients/${e.patient_id}/history`);
  const tri = e.triage_json ? JSON.parse(e.triage_json) : null;
  const open = e.status === 'open';
  const lastV = e.vitals[e.vitals.length - 1];
  el.innerHTML = `${hist.allergies.length ? `<div class="alert-banner bad mb">${ic('alert')}<div><b>ALLERGY ALERT:</b> ${hist.allergies.map(a => `${esc(a.substance)} (${esc(a.reaction || a.severity)})`).join('; ')}</div></div>` : `<div class="alert-banner good mb">${ic('check')} No known allergies recorded</div>`}
  <div class="card"><div class="row between"><div class="row"><span class="avatar" style="background:${AV[hash(e.patient_id) % 6]}">${e.patient_id.slice(-2)}</span><div><h3 style="margin:0">${e.patient_id} &middot; ${e.kind.toUpperCase()} encounter ${e.id}</h3><div class="small muted">Opened ${fmtDT(e.opened_at)} ${e.admission_id ? '&middot; Admission ' + e.admission_id : ''}</div></div></div>
    <div class="row">${statusPill(e.status)}${tri ? statusPill(tri.urgency) : ''}<button class="btn ai sm" id="draft">${ic('sparkle')} Draft ${e.kind === 'ipd' ? 'discharge' : 'visit'} summary</button>${open ? `<button class="btn sm" id="close">${ic('check')} Close encounter</button>` : ''}</div></div></div>
  <div id="dout"></div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('activity')} Vitals</h3>${open ? '<button class="btn ghost sm" id="addv">Record</button>' : ''}</div>
    ${lastV ? `<div class="grid g3 vit">${[['Temp', lastV.temp_c, '&deg;C', v => v >= 38 || v < 35], ['Pulse', lastV.pulse, 'bpm', v => v > 110 || v < 50], ['SpO&#8322;', lastV.spo2, '%', v => v < 94], ['BP', lastV.bp_sys && `${lastV.bp_sys}/${lastV.bp_dia}`, '', () => lastV.bp_sys >= 160 || lastV.bp_sys < 90], ['Resp', lastV.resp_rate, '/min', v => v > 24]].map(([l, v, u, bad]) => `<div class="vital ${v != null && bad(v) ? 'abn' : ''}"><span>${l}</span><b>${v ?? '-'}</b><small>${v != null ? u : ''}</small></div>`).join('')}</div><div class="small muted mt">Recorded ${ago(lastV.recorded_at)} by ${esc(lastV.recorded_by || '-')}</div>` : empty('No vitals yet')}
    ${tri ? `<div class="ai-box mt"><div class="ai-label">${ic('sparkle')} Triage suggestion</div>${esc(title(tri.urgency))} - ${esc(tri.department_name || '')}${tri.reasons ? '<br><span class="small">' + tri.reasons.map(esc).join(' &middot; ') + '</span>' : ''}</div>` : ''}</div>
  <div class="card"><div class="card-head"><h3>${ic('file')} Clinical notes</h3></div>
    <div class="timeline">${e.notes.map(n => `<div class="tl"><div class="small muted">${fmtDT(n.created_at)} &middot; ${esc(n.author)}${n.amended ? ' &middot; amended' : ''}</div><div>${esc(n.text)}</div></div>`).join('') || empty('No notes yet')}</div>
    ${open ? `<form id="nf" class="row mt"><input class="input grow" name="text" placeholder="Add a clinical note..." required maxlength="5000"><button class="btn sm">Add</button></form>` : ''}</div></div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('flask')} Lab orders</h3></div>
    ${e.orders.length ? e.orders.map(o => `<div class="row between" style="padding:8px 0;border-bottom:1px solid var(--line-2)"><div><b>${o.id}</b> <span class="small muted">${o.tests.join(', ')}</span></div><div class="row">${statusPill(o.status)}${o.status === 'resulted' ? `<button class="btn ai sm" data-lx="${o.id}">${ic('sparkle')} Explain</button>` : ''}</div></div>`).join('') : empty('No lab orders')}
    ${open ? `<div class="mt"><label class="f">Order tests</label><div class="chips" style="padding:0;border:0">${cat.map(t => `<label class="chip"><input type="checkbox" value="${t.code}" class="lt"> ${esc(t.name)}</label>`).join('')}</div><button class="btn sm mt" id="order">${ic('flask')} Place order</button></div>` : ''}</div>
  <div class="card"><div class="card-head"><h3>${ic('pill')} Prescriptions</h3></div>
    ${e.prescriptions.length ? e.prescriptions.map(p => `<div class="mb"><div class="row between"><b>${p.id}</b><div class="row">${statusPill(p.status)}<button class="btn ai sm" data-rx="${p.id}">${ic('shield')} Safety check</button></div></div><ul class="small" style="margin:6px 0">${p.items.map(i => `<li>${esc(i.name)} - ${esc(i.dose)}, ${esc(i.frequency)} x ${i.days}d</li>`).join('')}</ul></div>`).join('') : empty('No prescriptions')}
    ${open ? `<form id="rxf" class="grid mt" style="grid-template-columns:2fr 1fr 1fr 70px auto;align-items:end"><div><label class="f">Medicine</label><select class="input" name="drug">${dr.map(d => `<option value="${d.id}">${esc(d.name)}</option>`).join('')}</select></div><div><label class="f">Dose</label><input class="input" name="dose" value="1 tab"></div><div><label class="f">Frequency</label><select class="input" name="frequency"><option>1-0-1</option><option>1-1-1</option><option>1-0-0</option><option>0-0-1</option><option>SOS</option></select></div><div><label class="f">Days</label><input class="input" type="number" name="days" value="5" min="1" max="90"></div><button class="btn sm" style="height:40px">${ic('plus')} Prescribe</button></form>` : ''}<div id="rxout"></div></div></div>`;
  const reload = () => VIEWS.encounter(el, eid);
  $('#nf') && ($('#nf').onsubmit = async ev => { ev.preventDefault(); await POST(`emr/v1/encounters/${eid}/notes`, form(ev.target)); reload(); });
  $('#addv') && ($('#addv').onclick = () => modal('Record vitals', `<form id="vv" class="grid g3">${[['temp_c', 'Temp &deg;C', '0.1'], ['pulse', 'Pulse', '1'], ['spo2', 'SpO&#8322;', '1'], ['bp_sys', 'BP sys', '1'], ['bp_dia', 'BP dia', '1'], ['resp_rate', 'Resp rate', '1']].map(([n, l, s]) => `<div><label class="f">${l}</label><input class="input" type="number" step="${s}" name="${n}"></div>`).join('')}<button class="btn" style="grid-column:1/-1">Save</button></form>`, { onMount: (m, close) => $('#vv', m).onsubmit = async ev => { ev.preventDefault(); const f = form(ev.target), v = {}; Object.entries(f).forEach(([k, x]) => x !== '' && (v[k] = +x)); await POST(`emr/v1/encounters/${eid}/vitals`, v); close(); reload(); } }));
  $('#order') && ($('#order').onclick = async () => { const tests = $$('.lt:checked', el).map(x => x.value); if (!tests.length) return toast('Select at least one test', 'bad'); await POST(`emr/v1/encounters/${eid}/orders`, { tests }); toast('Lab order sent to the laboratory', 'good'); reload(); });
  $('#rxf') && ($('#rxf').onsubmit = async ev => {
    ev.preventDefault(); const f = form(ev.target); const d = dr.find(x => x.id === f.drug);
    const freq = f.frequency === 'SOS' ? 1 : f.frequency.split('-').reduce((a, b) => a + +b, 0);
    const rx = await POST('emr/v1/prescriptions', { encounter_id: eid, items: [{ drug_id: d.id, name: d.name, dose: f.dose, frequency: f.frequency, days: +f.days, qty: Math.max(1, freq * +f.days) }] });
    toast(`Prescription ${rx.id} sent to pharmacy - safety check running`, 'good'); reload();
  });
  $$('[data-rx]', el).forEach(b => b.onclick = () => busy(b, async () => { const r = await POST('agents/v1/pharmacy/check', { prescription_id: b.dataset.rx }); $('#rxout').innerHTML = `<div class="mt">${rxWarnings(r.data)}${aiBox(r.reply)}${srcList(r.sources)}</div>`; }));
  $$('[data-lx]', el).forEach(b => b.onclick = () => busy(b, async () => { const r = await POST('agents/v1/lab/explain', { order_id: b.dataset.lx }); approvalCard($('#dout'), r, 'Patient-friendly explanation drafted. Review and approve to release the results to the patient.'); }));
  $('#draft').onclick = ev => busy(ev.currentTarget, async () => { const r = await POST('agents/v1/documentation/draft', { encounter_id: eid, kind: e.kind === 'ipd' ? 'discharge' : 'encounter' }); approvalCard($('#dout'), r, 'Draft grounded in this encounter\'s records. Nothing is saved until you approve.'); });
  $('#close') && ($('#close').onclick = () => modal('Close encounter', `<form id="cf" class="grid"><div><label class="f">Diagnosis (doctor's own)</label><input class="input" name="diagnosis" required></div><div><label class="f">Plan / advice</label><textarea class="input" name="plan" rows="3" required></textarea></div><button class="btn">Close &amp; send to billing</button></form>`, { onMount: (m, close) => $('#cf', m).onsubmit = async ev => { ev.preventDefault(); await PUT(`emr/v1/encounters/${eid}`, form(ev.target)); await POST(`emr/v1/encounters/${eid}/close`); close(); toast('Encounter closed - consultation charge sent to billing', 'good'); reload(); } }));
}
function rxWarnings(d) {
  const w = d?.warnings || []; if (!w.length) return `<div class="alert-banner good mb">${ic('check')} No safety warnings found</div>`;
  return w.map(x => `<div class="alert-banner ${x.severity === 'contraindicated' || x.severity === 'major' ? 'bad' : 'warn'} mb">${ic('alert')}<div><b>${esc(title(x.type))} - ${esc(title(x.severity))}</b><div class="small">${esc(x.message)}</div>${x.citation ? `<div class="small muted" data-tip="${esc(x.citation.excerpt || '')}">${ic('file', 'sm')} ${esc(x.citation.source)}</div>` : ''}</div></div>`).join('');
}
function approvalCard(host, r, intro) {
  host.innerHTML = `<div class="card mt ai-card"><div class="card-head"><h3>${ic('sparkle')} ${esc(title(r.agent))} draft</h3>${r.approval_id ? `<span class="pill warn">Awaiting your approval &middot; ${r.approval_id}</span>` : statusPill(r.status)}</div><p class="small muted">${intro}</p>
    <textarea class="input" id="atext" rows="9">${esc(r.reply)}</textarea>${srcList(r.sources)}
    ${r.approval_id ? `<div class="row mt"><button class="btn" id="ap">${ic('check')} Approve</button><button class="btn ghost" id="rj">Reject</button></div>` : ''}</div>`;
  if (!r.approval_id) return;
  $('#ap', host).onclick = ev => busy(ev.currentTarget, async () => { const d = await POST(`agents/v1/approvals/${r.approval_id}/decide`, { decision: 'approve', edited_text: $('#atext', host).value }); toast('Approved - ' + (d.result?.message || 'action completed'), 'good'); host.innerHTML = `<div class="alert-banner good mt">${ic('check')} Approved and saved (${r.approval_id}).</div>`; });
  $('#rj', host).onclick = async () => { await POST(`agents/v1/approvals/${r.approval_id}/decide`, { decision: 'reject', reason: 'Rejected by clinician' }); host.innerHTML = `<div class="alert-banner warn mt">${ic('x')} Draft rejected - nothing was saved.</div>`; };
}
VIEWS.critical = async el => {
  const alerts = await GET('lab/v1/lab/critical-alerts');
  const open = alerts.filter(a => a.status !== 'acknowledged');
  el.innerHTML = `${open.length ? `<div class="alert-banner bad pulse mb">${ic('siren')}<div><b>${open.length} critical result(s) need acknowledgement.</b> Target: within 5 minutes of the result.</div></div>` : `<div class="alert-banner good mb">${ic('check')} All critical results acknowledged</div>`}
  <div class="card"><div class="card-head"><h3>${ic('alert')} Critical lab alerts</h3></div>${tbl(['Alert', 'Patient', 'Test', 'Flag', 'Raised', 'Ack time', 'Status', ''], alerts.map(a => [a.id, a.patient_id, esc(a.test_name), statusPill(a.flag), ago(a.raised_at), a.ack_seconds != null ? `${a.ack_seconds}s ${a.ack_seconds <= 300 ? '' : '<span class="pill bad">over target</span>'}` : '-', statusPill(a.status),
    a.status !== 'acknowledged' && S.user.role === 'doctor' ? `<button class="btn danger sm" data-ack="${a.id}">Acknowledge</button>` : a.status === 'acknowledged' && S.user.role === 'doctor' ? `<button class="btn ai sm" data-lx="${a.order_id}">${ic('sparkle')} Explain</button>` : '']), 'No critical alerts')}</div><div id="dout"></div>`;
  $$('[data-ack]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST(`lab/v1/lab/critical-alerts/${b.dataset.ack}/ack`); toast('Acknowledged - time recorded', 'good'); VIEWS.critical(el); }));
  $$('[data-lx]', el).forEach(b => b.onclick = () => busy(b, async () => approvalCard($('#dout'), await POST('agents/v1/lab/explain', { order_id: b.dataset.lx }), 'Explanation for the patient. Approving releases the results to the patient portal.')));
  S.timers.push(setInterval(async () => { if (S.view !== 'critical') return; const n = (await GET('lab/v1/lab/critical-alerts', { quiet: true })).filter(a => a.status !== 'acknowledged').length; if (n !== open.length) VIEWS.critical(el); }, 8000));
};
VIEWS.approvals = async el => {
  const list = await GET('agents/v1/approvals?status=pending');
  el.innerHTML = `<div class="alert-banner info mb">${ic('shield')}<div class="small">AI agents never save clinical text, release results or submit claims on their own. Each action waits here for a named human decision, and every decision is audited.</div></div>
  ${list.length ? list.map(a => `<div class="card mb ai-card"><div class="card-head"><div><h3>${esc(a.title)}</h3><div class="small muted">${a.id} &middot; ${esc(title(a.agent))} &middot; requested by ${esc(a.requested_by)} ${ago(a.created_at)}</div></div><span class="pill warn">${esc(title(a.action))}</span></div>
    <textarea class="input" rows="7" data-t="${a.id}">${esc(a.draft_text)}</textarea>${srcList(JSON.parse(a.sources_json || '[]'))}
    <div class="row mt"><button class="btn" data-ap="${a.id}">${ic('check')} Approve</button><button class="btn ghost" data-rj="${a.id}">Reject</button></div></div>`).join('') : empty('No drafts waiting for approval', 'clip')}`;
  $$('[data-ap]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST(`agents/v1/approvals/${b.dataset.ap}/decide`, { decision: 'approve', edited_text: $(`[data-t="${b.dataset.ap}"]`, el).value }); toast('Approved', 'good'); VIEWS.approvals(el); }));
  $$('[data-rj]', el).forEach(b => b.onclick = async () => { const reason = prompt('Reason for rejecting?') || 'Rejected'; await POST(`agents/v1/approvals/${b.dataset.rj}/decide`, { decision: 'reject', reason }); VIEWS.approvals(el); });
};

/* ================================================================== LAB */
VIEWS.worklist = async el => {
  const [orders, cat, st] = await Promise.all([GET('lab/v1/lab/orders'), catalog(), GET('lab/v1/lab/stats')]);
  const pend = orders.filter(o => o.status !== 'resulted');
  el.innerHTML = `<div class="grid g4">${kpi('Pending', st.pending, 'orders to process', 'flask', 3)}${kpi('Resulted', st.resulted, 'all time', 'check', 5)}${kpi('Avg turnaround', st.avg_turnaround_min + ' min', 'order to result', 'clock', 1)}${kpi('Open critical', st.critical_open, 'awaiting doctor ack', 'alert', 8)}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('flask')} Worklist</h3></div>${tbl(['Order', 'Patient', 'Tests', 'Ordered', 'Status', ''], pend.map(o => [o.id, o.patient_id, o.tests.map(t => cat.find(c => c.code === t)?.name || t).join(', '), ago(o.ordered_at), statusPill(o.status), `<div class="row">${o.status === 'ordered' ? `<button class="btn ghost sm" data-sm="${o.id}">Collect sample</button>` : ''}<button class="btn sm" data-res="${o.id}">Enter results</button></div>`]), 'Worklist is clear')}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('check')} Recently resulted</h3></div>${tbl(['Order', 'Patient', 'Tests', 'Resulted'], orders.filter(o => o.status === 'resulted').slice(0, 10).map(o => [o.id, o.patient_id, o.tests.join(', '), ago(o.resulted_at)]))}</div>`;
  $$('[data-sm]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST(`lab/v1/lab/orders/${b.dataset.sm}/sample`); VIEWS.worklist(el); }));
  $$('[data-res]', el).forEach(b => b.onclick = () => { const o = orders.find(x => x.id === b.dataset.res); modal('Enter results - ' + o.id, `<form id="rf" class="grid">${o.tests.map(t => { const c = cat.find(x => x.code === t) || { name: t, unit: '' }; return `<div class="row"><label class="grow"><b>${esc(c.name)}</b><div class="small muted">Range ${c.low ?? '-'}-${c.high ?? '-'} ${esc(c.unit)} &middot; critical &lt;${c.crit_low ?? '-'} or &gt;${c.crit_high ?? '-'}</div></label><input class="input" style="width:140px" type="number" step="any" name="${t}" required></div>`; }).join('')}
    <div class="alert-banner warn small">${ic('alert')} Values outside critical limits immediately alert the ordering doctor.</div><button class="btn">Submit results</button></form>`, { onMount: (m, close) => $('#rf', m).onsubmit = async ev => { ev.preventDefault(); const f = form(ev.target); const r = await POST(`lab/v1/lab/orders/${o.id}/results`, { results: Object.entries(f).map(([test_code, value]) => ({ test_code, value: +value })) }); close(); const crit = (r.results || []).filter(x => x.flag?.startsWith('critical')); toast(crit.length ? `CRITICAL value - doctor alerted (${crit.map(x => x.test_name).join(', ')})` : 'Results saved', crit.length ? 'bad' : 'good'); VIEWS.worklist(el); } }); });
};

/* ================================================================== PHARMACY */
VIEWS.rxqueue = async el => {
  const [q, st] = await Promise.all([GET('pharmacy/v1/pharmacy/queue'), GET('pharmacy/v1/pharmacy/stats')]);
  const act = q.filter(x => !['dispensed', 'rejected'].includes(x.status));
  el.innerHTML = `<div class="grid g4">${kpi('To verify', st.pending, 'awaiting pharmacist', 'pill', 3)}${kpi('Verified', st.verified, 'ready to dispense', 'check', 1)}${kpi('Dispensed', st.dispensed, 'all time', 'clip', 5)}${kpi('Low stock', st.low_stock.length, 'below reorder level', 'alert', 8)}</div>
  <div class="mt">${act.length ? act.map(x => `<div class="card mb ${x.safety_status === 'contraindicated' ? 'danger-card' : ''}"><div class="card-head"><div><h3>${x.prescription_id} &middot; ${x.patient_id}</h3><div class="small muted">Encounter ${x.encounter_id} &middot; ${esc(x.doctor_id)}</div></div><div class="row">${statusPill(x.safety_status)}${statusPill(x.status)}</div></div>
    ${tbl(['Medicine', 'Dose', 'Frequency', 'Days', 'Qty'], x.items.map(i => [`<b>${esc(i.name)}</b>`, esc(i.dose), esc(i.frequency), i.days, i.qty]))}
    <div class="mt">${x.safety_status === 'unchecked' ? `<div class="alert-banner info mb">${ic('clock')} AI safety check pending</div>` : rxWarnings({ warnings: x.warnings })}</div>
    <div class="row"><button class="btn ai sm" data-chk="${x.prescription_id}">${ic('sparkle')} Re-run AI check</button>
    ${x.status === 'pending' ? `<button class="btn sm" data-v="${x.prescription_id}" data-d="${x.safety_status === 'clear' ? 'approve' : 'override'}">${x.safety_status === 'clear' ? 'Verify' : 'Override &amp; verify'}</button><button class="btn ghost sm" data-v="${x.prescription_id}" data-d="reject" style="color:var(--bad)">Reject</button>` : ''}
    ${x.status === 'verified' ? `<button class="btn sm" data-disp="${x.prescription_id}">${ic('check')} Dispense</button>` : ''}</div></div>`).join('') : `<div class="card">${empty('No prescriptions waiting', 'pill')}</div>`}</div>`;
  const reload = () => VIEWS.rxqueue(el);
  $$('[data-chk]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST('agents/v1/pharmacy/check', { prescription_id: b.dataset.chk }); reload(); }));
  $$('[data-disp]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST('pharmacy/v1/dispense', { prescription_id: b.dataset.disp }); toast('Dispensed - stock and billing updated', 'good'); reload(); }));
  $$('[data-v]', el).forEach(b => b.onclick = async () => {
    const d = b.dataset.d; let reason = null;
    if (d !== 'approve') { reason = prompt(d === 'override' ? 'Clinical reason for overriding the warning (required, audited):' : 'Reason for rejecting:'); if (!reason) return; }
    await POST(`pharmacy/v1/pharmacy/queue/${b.dataset.v}/verify`, { decision: d, reason }); toast('Decision recorded', 'good'); reload();
  });
};
VIEWS.stock = async el => {
  const st = await GET('pharmacy/v1/stock');
  const low = st.filter(d => d.low);
  el.innerHTML = `${low.length ? `<div class="alert-banner warn mb">${ic('alert')}<div><b>${low.length} medicine(s) below reorder level:</b> ${low.map(d => esc(d.name)).join(', ')}</div></div>` : ''}
  <div class="card"><div class="card-head"><h3>${ic('layers')} Inventory</h3></div>${tbl(['ID', 'Medicine', 'Class', 'Unit price', 'Stock', 'Level', ''], st.map(d => [d.id, `<b>${esc(d.name)}</b>`, esc(d.drug_class), inr(d.unit_price), `<b>${d.stock}</b> <span class="small muted">/ reorder ${d.reorder_level}</span>`, `<div style="width:120px">${meter(Math.min(1, d.stock / (d.reorder_level * 3)), 2)}</div>${d.low ? '<span class="pill bad">Low</span>' : ''}`, `<button class="btn ghost sm" data-rs="${d.id}">Restock</button>`]))}</div>`;
  $$('[data-rs]', el).forEach(b => b.onclick = async () => { const n = +prompt('Quantity received:', '100'); if (n > 0) { await POST(`pharmacy/v1/stock/${b.dataset.rs}/restock`, { quantity: n }); toast('Stock updated', 'good'); VIEWS.stock(el); } });
};

/* ================================================================== BILLING */
VIEWS.billing = async el => {
  const [pend, st] = await Promise.all([GET('billing/v1/billing/pending'), GET('billing/v1/billing/stats')]);
  el.innerHTML = `<div class="grid g4">${kpi('Invoices', st.invoices, `${st.unpaid} unpaid`, 'receipt', 0)}${kpi('Billed', inr(st.billed), 'all time', 'chart', 1)}${kpi('Collected', inr(st.collected), st.billed ? pct(st.collected / st.billed) + ' of billed' : '', 'card', 5)}${kpi('Claims ready', st.claims_ready, 'passed pre-check', 'shield', 4)}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('clock')} Unbilled charges</h3><span class="small muted">Captured automatically from consultations, lab, pharmacy and bed events</span></div>${tbl(['Patient', 'Charge lines', 'Amount', ''], pend.map(p => [p.patient_id, p.items, inr(p.amount), `<button class="btn sm" data-inv="${p.patient_id}">${ic('receipt')} Generate invoice</button>`]), 'No unbilled charges')}</div>`;
  $$('[data-inv]', el).forEach(b => b.onclick = () => busy(b, async () => { const i = await POST('billing/v1/invoices', { patient_id: b.dataset.inv, type: 'opd' }); toast(`Invoice ${i.id} generated - ${inr(i.total)}`, 'good'); location.hash = '#/portal/invoices'; }));
};
VIEWS.invoices = async el => {
  const invs = await GET('billing/v1/invoices');
  el.innerHTML = `<div class="card"><div class="card-head"><h3>${ic('file')} Invoices</h3></div>${tbl(['Invoice', 'Patient', 'Type', 'Total', 'Paid', 'Status', 'Claim', ''], invs.map(i => [i.id, i.patient_id, i.type.toUpperCase(), inr(i.total), inr(i.paid), statusPill(i.status), statusPill(i.claim_status || 'none'),
    `<div class="row"><button class="btn ghost sm" data-open="${i.id}">Details</button><button class="btn ai sm" data-pc="${i.id}">${ic('sparkle')} Pre-check</button>${i.status !== 'paid' ? `<button class="btn sm" data-pay="${i.id}" data-due="${(i.total - i.paid).toFixed(2)}">Payment</button>` : ''}</div>`]), 'No invoices yet')}</div><div id="bx" class="mt"></div>`;
  invoiceActions(el, () => VIEWS.invoices(el));
  $$('[data-open]', el).forEach(b => b.onclick = () => { const i = invs.find(x => x.id === b.dataset.open); $('#bx').innerHTML = `<div class="card"><div class="card-head"><h3>${i.id} &middot; ${i.patient_id}</h3><div class="row"><button class="btn ai sm" data-ex="${i.id}">${ic('sparkle')} Explain bill</button><button class="btn ghost sm" data-pdf="${i.id}">${ic('download')} PDF</button></div></div>
    ${tbl(['Code', 'Description', 'Qty', 'Unit', 'Amount'], i.items.map(x => [x.code, esc(x.description), x.qty, inr(x.unit_price), inr(x.amount)]))}<div class="row between mt"><div class="small muted">Documents: ${i.documents.length ? i.documents.map(d => `<span class="pill good">${title(d)}</span>`).join(' ') : 'none'}</div><div><span class="muted">Subtotal ${inr(i.subtotal)} &middot; Tax ${inr(i.tax)} &middot;</span> <b>Total ${inr(i.total)}</b></div></div>
    <div class="row mt"><select class="input" id="dk" style="width:220px">${['id_proof', 'policy_card', 'discharge_summary', 'prescription', 'lab_reports', 'pre_authorization'].map(k => `<option value="${k}">${title(k)}</option>`).join('')}</select><button class="btn ghost sm" id="adddoc">${ic('plus')} Attach document</button></div></div><div id="bx2"></div>`;
    invoiceActions($('#bx'), () => VIEWS.invoices(el));
    $('#adddoc').onclick = async () => { await POST(`billing/v1/invoices/${i.id}/documents`, { kind: $('#dk').value }); toast('Document attached', 'good'); VIEWS.invoices(el); };
  });
  $$('[data-pc]', el).forEach(b => b.onclick = () => busy(b, async () => {
    const r = await POST('agents/v1/billing/precheck', { invoice_id: b.dataset.pc }); const d = r.data || {};
    $('#bx').innerHTML = `<div class="card ai-card"><div class="card-head"><h3>${ic('sparkle')} Claim pre-check - ${b.dataset.pc}</h3>${d.ready ? '<span class="pill good">Ready</span>' : '<span class="pill warn">Needs attention</span>'}</div>
      ${(d.findings || []).map(f => `<div class="alert-banner ${f.severity === 'blocker' || f.severity === 'error' ? 'bad' : 'warn'} mb">${ic('alert')}<div><b>${esc(f.code)}</b> ${esc(f.message)}${f.citation ? `<div class="small muted">${ic('file', 'sm')} ${esc(f.citation.source)}</div>` : ''}</div></div>`).join('') || `<div class="alert-banner good mb">${ic('check')} All checks passed for ${esc(d.insurer || 'the insurer')}</div>`}
      ${r.approval_id ? `<div class="row"><span class="small muted grow">Submitting the claim needs a human decision.</span><a class="btn" href="#/portal/approvals">${ic('clip')} Review &amp; submit</a></div>` : ''}</div>`;
  }));
};

/* ================================================================== ADMIN */
VIEWS.ops = async el => {
  const [ap, occ, lab, ph, bl, pt] = await Promise.all([GET('appointment/v1/stats'), GET('bed_ward/v1/occupancy'), GET('lab/v1/lab/stats'), GET('pharmacy/v1/pharmacy/stats'), GET('billing/v1/billing/stats'), GET('patient/v1/stats')]);
  el.innerHTML = `<div class="grid g4">${kpi('Appointments today', ap.total, `${ap.waiting_now} waiting now`, 'calendar', 0)}${kpi('Avg OPD wait', ap.avg_wait_min + ' min', 'target under 30 min', 'clock', ap.avg_wait_min > 30 ? 8 : 1)}${kpi('Bed occupancy', pct(occ.occupancy), `${occ.occupied}/${occ.beds} beds`, 'bed', occ.occupancy >= .85 ? 8 : 5)}${kpi('No-show rate', (ap.no_show_rate * 100).toFixed(1) + '%', 'today', 'x', 3)}</div>
  <div class="grid g4 mt">${kpi('Registered patients', pt.patients, '', 'users', 4)}${kpi('Lab pending', lab.pending, `TAT ${lab.avg_turnaround_min} min`, 'flask', 7)}${kpi('Critical alerts open', lab.critical_open, 'target: ack under 5 min', 'alert', lab.critical_open ? 8 : 5)}${kpi('Collected', inr(bl.collected), `of ${inr(bl.billed)} billed`, 'receipt', 6)}</div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('bed')} Occupancy by ward</h3><span class="small muted">85% surge line</span></div>${barChart(occ.wards.map(w => ({ label: w.name.replace('General ', 'Gen. '), value: +(w.occupancy * 100).toFixed(0), tip: `${w.occupied}/${w.beds} beds occupied`, color: w.occupancy >= .85 ? '#dc2626' : C3[0] })), { max: 100, unit: '%' })}</div>
  <div class="card"><div class="card-head"><h3>${ic('calendar')} Today's appointments by status</h3></div>${barChart(Object.entries(ap.by_status).map(([k, v]) => ({ label: title(k), value: v })))}</div>
  <div class="card"><div class="card-head"><h3>${ic('layers')} Bookings by channel</h3></div>${barChart(Object.entries(ap.by_channel).map(([k, v]) => ({ label: title(k), value: v, color: C3[1] })))}</div>
  <div class="card"><div class="card-head"><h3>${ic('pill')} Medicines below reorder level</h3></div>${tbl(['Medicine', 'Stock', 'Reorder at'], ph.low_stock.map(d => [esc(d.name), `<b>${d.stock}</b>`, d.reorder_level]), 'Stock levels are healthy')}</div></div>`;
};
VIEWS.brief = async el => {
  el.innerHTML = `<div class="card"><div class="row between"><div><h3>${ic('sparkle')} Daily operations brief</h3><p class="small muted" style="margin:4px 0 0">The Operations agent pulls live figures from bed, appointment, pharmacy, lab and billing services in parallel. Each figure shows where it came from.</p></div><button class="btn ai" id="gen">${ic('sparkle')} Generate brief</button></div></div><div id="bo" class="mt"></div>`;
  const gen = () => busy($('#gen'), async () => {
    const r = await GET('agents/v1/ops/brief'); const d = r.data || {};
    $('#bo').innerHTML = `${d.surge ? `<div class="alert-banner bad mb">${ic('siren')}<div><b>Surge warnings</b><ul class="small" style="margin:4px 0 0">${d.warnings.map(w => `<li>${esc(w)}</li>`).join('')}</ul></div></div>` : `<div class="alert-banner good mb">${ic('check')} Operations within normal limits</div>`}
    <div class="grid g4">${(d.figures || []).map(f => `<div class="kpi" data-tip="Source: ${esc(f.source)}"><div class="lbl">${esc(f.label)}</div><div class="val" style="font-size:22px">${esc(f.value)}</div><div class="sub">${ic('file', 'sm')} ${esc(f.source.split(' -> ')[0])}</div></div>`).join('')}</div>
    <div class="card mt">${aiBox(r.reply)}</div>`;
  });
  $('#gen').onclick = gen; gen();
};
VIEWS.agentsdash = async el => {
  const [st, cards, runs, m] = await Promise.all([GET('agents/v1/status'), GET('agents/v1/agents'), GET('agents/v1/runs'), GET('platform/metrics')]);
  const am = m.agents || { counters: [], histograms: [] };
  const by = (name, key) => { const o = {}; am.counters.filter(c => c.name === name).forEach(c => o[c.dims[key]] = (o[c.dims[key]] || 0) + c.value); return o; };
  const runsBy = by('sh.agent.runs', 'agent'), blocks = by('sh.agent.guardrail_blocks', 'rule'), tokens = by('sh.llm.tokens', 'agent'), appr = by('sh.agent.approvals', 'outcome');
  const lat = am.histograms.filter(h => h.name === 'sh.agent.duration_ms' || h.name === 'sh.llm.duration_ms');
  el.innerHTML = `<div class="grid g4">${kpi('Model', st.deployment || 'Rule-based', esc(st.llm), 'brain', 4)}${kpi('Knowledge base', st.kb_chunks + ' chunks', esc(st.rag_index), 'file', 1)}${kpi('Agent runs', Object.values(runsBy).reduce((a, b) => a + b, 0), 'since start', 'bot', 0)}${kpi('Guardrail blocks', Object.values(blocks).reduce((a, b) => a + b, 0), 'injection, diagnosis, red flags', 'shield', 8)}</div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('bot')} Runs by agent</h3></div>${barChart(Object.entries(runsBy).map(([k, v]) => ({ label: title(k), value: v })))}</div>
  <div class="card"><div class="card-head"><h3>${ic('shield')} Guardrail blocks by rule</h3></div>${barChart(Object.entries(blocks).map(([k, v]) => ({ label: title(k), value: v, color: C3[1] })))}</div>
  <div class="card"><div class="card-head"><h3>${ic('clip')} Human approvals</h3></div>${barChart(Object.entries(appr).map(([k, v]) => ({ label: title(k), value: v, color: C3[2] })))}</div>
  <div class="card"><div class="card-head"><h3>${ic('zap')} Tokens &amp; latency</h3></div>${Object.keys(tokens).length ? tbl(['Agent', 'Tokens'], Object.entries(tokens).map(([k, v]) => [title(k), v.toLocaleString()])) : '<p class="small muted">No model tokens used yet - agents are on the deterministic fallback until Azure OpenAI is configured.</p>'}${tbl(['Metric', 'Agent', 'Count', 'p50 ms', 'p95 ms'], lat.map(h => [h.name, title(h.dims.agent || '-'), h.count, h.p50, h.p95]), 'No latency samples yet')}</div></div>
  <div class="card mt"><div class="card-head"><h3>${ic('layers')} Agent registry (A2A cards)</h3></div><div class="grid g3">${cards.map(c => `<div class="svc-tile"><div class="row between"><b>${esc(c.name)}</b><span class="pill ai">${esc(c.autonomy.split(' ')[0])}</span></div><div class="small muted">${esc(c.autonomy)}</div><div class="meta mt">${c.skills.map(s => `<span class="chip">${esc(s)}</span>`).join('')}</div><div class="small muted mt">Roles: ${c.roles.map(title).join(', ')}</div></div>`).join('')}</div></div>
  <div class="card mt"><div class="card-head"><h3>${ic('clock')} Recent agent runs</h3><span class="small muted">No prompts or patient text are stored here</span></div>${tbl(['Run', 'Agent', 'Role', 'Status', 'Duration', 'Tools', 'Guardrail', 'When'], runs.slice(0, 30).map(r => [r.id, title(r.agent), title(r.user_role), statusPill(r.status === 'ok' ? 'completed' : r.status), r.duration_ms + ' ms', (r.tools || []).length, r.guardrail ? `<span class="pill bad">${esc(r.guardrail)}</span>` : '', ago(r.at)]))}</div>`;
};
VIEWS.security = async el => {
  const [audit, m] = await Promise.all([GET('platform/audit').catch(() => []), GET('platform/metrics')]);
  const fails = counters(m, 'sh.auth.failures'), logins = counters(m, 'sh.auth.logins'), forb = counters(m, 'sh.auth.forbidden');
  const sum = a => a.reduce((x, c) => x + c.value, 0);
  const denied = audit.filter(a => a.outcome === 'denied');
  el.innerHTML = `<div class="grid g4">${kpi('Sign-ins', sum(logins), 'successful', 'lock', 0)}${kpi('Auth failures', sum(fails), 'bad credentials / tokens', 'alert', 8)}${kpi('Access denied', sum(forb) + denied.length, 'role or patient scope', 'shield', 3)}${kpi('Audit events', audit.length, 'latest sample', 'clip', 1)}</div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('alert')} Failures by reason</h3></div>${barChart(Object.entries(fails.reduce((o, c) => (o[c.dims.reason] = (o[c.dims.reason] || 0) + c.value, o), {})).map(([k, v]) => ({ label: title(k), value: v, color: C3[1] })))}</div>
  <div class="card"><div class="card-head"><h3>${ic('users')} Sign-ins by role</h3></div>${barChart(Object.entries(logins.reduce((o, c) => (o[c.dims.role] = (o[c.dims.role] || 0) + c.value, o), {})).map(([k, v]) => ({ label: title(k), value: v })))}</div></div>
  <div class="card mt"><div class="card-head"><h3>${ic('clip')} Audit trail</h3><div class="row"><select class="input" id="af"><option value="">All outcomes</option><option value="denied">Denied only</option><option value="allowed">Allowed only</option></select></div></div><div id="at"></div></div>`;
  const draw = () => { const f = $('#af').value; $('#at').innerHTML = tbl(['When', 'Service', 'User', 'Role', 'Action', 'Resource', 'Patient ref', 'Outcome'], audit.filter(a => !f || a.outcome === f).slice(0, 150).map(a => [ago(a.ts), esc(a.service || '-'), esc(a.actor || a.user || '-'), title(a.role), `<code>${esc(a.action)}</code>`, esc(a.resource || ''), `<code>${esc(a.patient_ref || '')}</code>`, a.outcome === 'denied' ? '<span class="pill bad">Denied</span>' : '<span class="pill good">Allowed</span>'])); };
  $('#af').onchange = draw; draw();
};
VIEWS.users = async el => {
  const users = await GET('identity/v1/users');
  el.innerHTML = `<div class="card"><div class="card-head"><h3>${ic('users')} Users &amp; roles</h3><span class="small muted">Least privilege - one role per account</span></div>${tbl(['Username', 'Name', 'Role', 'Linked record', 'Status', ''], users.map(u => [`<b>${esc(u.username)}</b>`, esc(u.display_name), `<span class="pill info">${title(u.role)}</span>`, u.patient_id || u.doctor_id || '-', u.active ? '<span class="pill good">Active</span>' : '<span class="pill bad">Disabled</span>', u.active && u.username !== S.user.username ? `<button class="btn ghost sm" data-dis="${u.username}" style="color:var(--bad)">Disable</button>` : '']))}</div>`;
  $$('[data-dis]', el).forEach(b => b.onclick = async () => { if (confirm(`Disable ${b.dataset.dis}? They will not be able to sign in.`)) { await POST(`identity/v1/users/${b.dataset.dis}/disable`); VIEWS.users(el); } });
};

/* ================================================================== SRE */
VIEWS.platform = async el => {
  const [h, m, br] = await Promise.all([GET('platform/health'), GET('platform/metrics'), GET('broker/v1/stats')]);
  const up = h.filter(s => s.status === 'up').length;
  const req = counters(m, 'http.requests'); const total = req.reduce((a, c) => a + c.value, 0); const err5 = req.filter(c => +c.dims.status >= 500).reduce((a, c) => a + c.value, 0);
  const crit = counters(m, 'sh.lab.critical_alerts');
  const late = crit.filter(c => c.dims.status === 'late').reduce((a, c) => a + c.value, 0), sent = crit.filter(c => c.dims.status === 'sent').reduce((a, c) => a + c.value, 0);
  const backlog = Object.values(m).flatMap(x => x.gauges || []).filter(g => g.name === 'sh.outbox.backlog').reduce((a, g) => a + g.value, 0);
  el.innerHTML = `<div class="grid g4">${kpi('Services up', `${up}/${h.length}`, up === h.length ? 'all healthy' : 'degraded', 'server', up === h.length ? 5 : 8)}${kpi('Availability (5xx)', total ? (100 - err5 / total * 100).toFixed(2) + '%' : '100%', `SLO 99.5% &middot; ${err5} errors / ${total} req`, 'activity', 0)}${kpi('Critical-alert SLO', sent ? (100 - late / sent * 100).toFixed(0) + '%' : '-', `${late} late of ${sent} &middot; target ack &lt; 5 min`, 'alert', late ? 8 : 1)}${kpi('DLQ / outbox', `${br.subscriptions.reduce((a, s) => a + s.dlq, 0)} / ${backlog}`, 'dead-lettered / unpublished', 'layers', 3)}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('server')} Service health</h3><span class="small muted">Readiness checked through the gateway &middot; transport: ${esc(br.transport)}</span></div><div class="grid g4">${h.map(s => `<div class="svc-tile ${s.status}"><div class="row between"><b>${esc(s.service)}</b><span class="dot ${s.status}"></span></div><div class="small muted">${s.status === 'up' ? `ready &middot; ${s.latency_ms} ms` : 'not ready (' + s.http + ')'}</div></div>`).join('')}</div></div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('activity')} Requests per minute</h3></div>${lineChart([{ name: 'Gateway', points: sumSeries(m, 'http.requests', s => s === 'gateway') }, { name: 'Services', points: sumSeries(m, 'http.requests', s => s !== 'gateway') }])}</div>
  <div class="card"><div class="card-head"><h3>${ic('layers')} Events per minute</h3></div>${lineChart([{ name: 'Published', points: sumSeries(m, 'sh.events.published') }, { name: 'Consumed', points: sumSeries(m, 'sh.events.consumed') }, { name: 'Dead-lettered', points: sumSeries(m, 'sh.events.dead_lettered') }])}</div></div>`;
  S.timers.push(setInterval(() => S.view === 'platform' && VIEWS.platform(el), 15000));
};
VIEWS.api = async el => {
  const m = await GET('platform/metrics');
  const hs = Object.values(m).flatMap(x => x.histograms || []).filter(h => h.name === 'http.duration_ms').sort((a, b) => b.p95 - a.p95);
  const req = counters(m, 'http.requests');
  const byStatus = req.reduce((o, c) => (o[c.dims.status] = (o[c.dims.status] || 0) + c.value, o), {});
  const dep = counters(m, 'sh.dependency.failures'), circ = counters(m, 'sh.circuit.opened'), errs = counters(m, 'sh.errors');
  el.innerHTML = `<div class="grid g2"><div class="card"><div class="card-head"><h3>${ic('zap')} Slowest routes (p95 ms)</h3><span class="small muted">SLO p95 &lt; 800 ms</span></div>${barChart(hs.slice(0, 8).map(h => ({ label: h.dims.route.replace(/^(GET|POST|PUT|DELETE) \/v1\//, ''), value: h.p95, tip: `${h.dims.service} &middot; ${h.dims.route}<br>p50 ${h.p50} ms &middot; ${h.count} calls`, color: h.p95 > 800 ? '#dc2626' : C3[0] })), { unit: ' ms' })}</div>
  <div class="card"><div class="card-head"><h3>${ic('chart')} Responses by status</h3></div>${barChart(Object.entries(byStatus).sort().map(([k, v]) => ({ label: k, value: v, color: +k >= 500 ? '#dc2626' : +k >= 400 ? C3[1] : C3[0] })))}</div></div>
  <div class="card mt"><div class="card-head"><h3>${ic('activity')} Route latency</h3></div>${tbl(['Service', 'Route', 'Calls', 'Avg', 'p50', 'p95'], hs.slice(0, 40).map(h => [h.dims.service, `<code>${esc(h.dims.route)}</code>`, h.count, h.avg, h.p50, h.p95 > 800 ? `<b style="color:var(--bad)">${h.p95}</b>` : h.p95]))}</div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('alert')} Dependency failures &amp; circuit breakers</h3></div>${tbl(['From', 'Target', 'Code', 'Count'], [...dep.map(c => [c.svc, c.dims.target, c.dims.code, c.value]), ...circ.map(c => [c.svc, c.dims.target, 'CIRCUIT_OPEN', c.value])], 'No dependency failures')}</div>
  <div class="card"><div class="card-head"><h3>${ic('x')} Errors by code</h3></div>${tbl(['Service', 'Code', 'Count'], errs.map(c => [c.svc, `<code>${esc(c.dims.code)}</code>`, c.value]), 'No errors')}</div></div>`;
};
VIEWS.messaging = async el => {
  const [br, dlq, m] = await Promise.all([GET('broker/v1/stats'), GET('broker/v1/dlq'), GET('platform/metrics')]);
  const pubBy = counters(m, 'sh.events.published').reduce((o, c) => (o[c.dims.event_type] = (o[c.dims.event_type] || 0) + c.value, o), {});
  const dup = counters(m, 'sh.events.duplicates').reduce((a, c) => a + c.value, 0);
  const backlog = Object.entries(m).flatMap(([s, x]) => (x.gauges || []).filter(g => g.name === 'sh.outbox.backlog').map(g => [s, g.value]));
  el.innerHTML = `<div class="grid g4">${kpi('Published', br.published, 'events since start', 'send', 0)}${kpi('Delivered', br.subscriptions.reduce((a, s) => a + s.delivered, 0), 'to subscribers', 'check', 5)}${kpi('Dead-lettered', dlq.length, 'waiting for review', 'alert', dlq.length ? 8 : 1)}${kpi('Duplicates ignored', dup, 'idempotent consumers', 'shield', 4)}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('layers')} Subscriptions (${esc(br.transport)})</h3></div>${tbl(['Subscription', 'Consumer', 'Active', 'Critical', 'Oldest (s)', 'Delivered', 'Retries', 'DLQ', 'Last error'], br.subscriptions.map(s => [`<b>${s.subscription}</b>`, s.consumer_up ? '<span class="pill good">Up</span>' : '<span class="pill bad">Down</span>', s.active, s.critical_active ? `<span class="pill bad">${s.critical_active}</span>` : 0, s.oldest_age_s, s.delivered, s.retries, s.dlq ? `<span class="pill bad">${s.dlq}</span>` : 0, `<span class="small">${esc(s.last_error || '')}</span>`]))}</div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('send')} Events published by type</h3></div>${barChart(Object.entries(pubBy).map(([k, v]) => ({ label: k.replace(/([A-Z])/g, ' $1').trim(), value: v, tip: k })))}</div>
  <div class="card"><div class="card-head"><h3>${ic('clock')} Outbox backlog by service</h3></div>${tbl(['Service', 'Unpublished events'], backlog.map(([s, v]) => [s, v ? `<b style="color:var(--warn)">${v}</b>` : 0]))}</div></div>
  <div class="card mt"><div class="card-head"><h3>${ic('alert')} Dead-letter queue</h3><span class="small muted">Messages here were invalid or failed 5 deliveries</span></div>${tbl(['ID', 'Subscription', 'Event', 'Reason', 'Correlation', 'When', ''], dlq.map(d => [d.id, d.subscription, `<code>${esc(d.event_type || d.envelope?.event_type || '?')}</code>`, `<span class="small">${esc(d.reason)}</span>`, `<code class="small">${esc(d.correlation_id || d.envelope?.correlation_id || '')}</code>`, ago(d.at), `<div class="row"><button class="btn sm" data-rp="${d.id}">Replay</button><button class="btn ghost sm" data-del="${d.id}">Discard</button></div>`]), 'DLQ is empty')}</div>`;
  $$('[data-rp]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST(`broker/v1/dlq/${b.dataset.rp}/replay`); toast('Replayed to subscription', 'good'); VIEWS.messaging(el); }));
  $$('[data-del]', el).forEach(b => b.onclick = async () => { if (confirm('Discard this message? This is audited.')) { await api('DELETE', `broker/v1/dlq/${b.dataset.del}`); VIEWS.messaging(el); } });
};
VIEWS.logs = async el => {
  const logs = await GET('platform/logs');
  const svcs = [...new Set(logs.map(l => l.service))].sort();
  el.innerHTML = `<div class="card"><div class="row mb" style="flex-wrap:wrap"><input class="input grow" id="lq" placeholder="Search event, error code or correlation id"><select class="input" id="ls" style="width:200px"><option value="">All services</option>${svcs.map(s => `<option>${s}</option>`).join('')}</select><select class="input" id="ll" style="width:150px"><option value="">All levels</option><option>INFO</option><option>WARNING</option><option>ERROR</option><option>CRITICAL</option></select><button class="btn ghost" id="lr">${ic('refresh')} Refresh</button></div>
    <div class="small muted mb">Structured JSON logs. No names, contact details, clinical text or lab values are logged; patients appear only as hashed patient_ref.</div><div id="lo" class="logs"></div></div>`;
  const draw = () => { const q = $('#lq').value.toLowerCase(), s = $('#ls').value, lv = $('#ll').value;
    const rows = logs.filter(l => (!s || l.service === s) && (!lv || l.level === lv) && (!q || JSON.stringify(l).toLowerCase().includes(q))).slice(0, 300);
    $('#lo').innerHTML = rows.map(l => { const { ts, level, service, event, correlation_id, ...rest } = l; return `<div class="log-line ${level}"><span class="ts">${(ts || '').slice(11, 19)}</span><span class="lv">${level}</span><span class="sv">${esc(service)}</span><b>${esc(event)}</b> ${correlation_id ? `<a href="#" class="cid" data-cid="${esc(correlation_id)}">${esc(correlation_id)}</a>` : ''} <span class="muted">${esc(Object.entries(rest).filter(([, v]) => v != null && v !== '').map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' '))}</span></div>`; }).join('') || empty('No log lines match');
    $$('[data-cid]', el).forEach(a => a.onclick = e => { e.preventDefault(); $('#lq').value = a.dataset.cid; draw(); }); };
  ['lq', 'ls', 'll'].forEach(id => $('#' + id).oninput = draw);
  $('#lr').onclick = () => VIEWS.logs(el); draw();
};
VIEWS.drills = async el => {
  const br = await GET('broker/v1/stats');
  const fw = await Promise.all(['appointment', 'emr', 'lab', 'pharmacy', 'billing', 'bed_ward', 'notification', 'agents', 'doctor_staff'].map(s => GET(`${s}/v1/failed-work`, { quiet: true }).then(r => r.map(x => ({ ...x, svc: s }))).catch(() => [])));
  const failed = fw.flat();
  el.innerHTML = `<div class="grid g2"><div class="card"><div class="card-head"><h3>${ic('siren')} Drill 5: malformed event</h3></div><p class="small muted">Puts an invalid event on a subscription. The consumer rejects it, it goes to the DLQ, an alert fires, and you replay or discard it from Messaging. Patient data is never exposed.</p>
    <div class="row"><select class="input" id="sub">${br.subscriptions.map(s => `<option>${s.subscription}</option>`).join('')}</select><button class="btn warn" id="inj">${ic('zap')} Inject malformed event</button></div><div id="io" class="mt"></div></div>
  <div class="card"><div class="card-head"><h3>${ic('file')} Other drills (runbook)</h3></div><ol class="small" style="padding-left:18px;line-height:1.8">
    <li><b>Service down:</b> stop the Lab service. Health turns red, lab events queue up in the broker, and nothing is lost when it restarts.</li>
    <li><b>Slow dependency:</b> set <code>FAULT_DELAY_MS</code> on Pharmacy. Watch p95 and the circuit breaker in API &amp; dependencies.</li>
    <li><b>Notification provider failing:</b> set <code>MOCK_PROVIDER_FAILURE_RATE=0.6</code>. Retries, then failed work, then redrive below.</li>
    <li><b>Critical alert not acknowledged:</b> leave an alert open for 5 minutes. A late alert is logged as CRITICAL and the SLO tile changes.</li></ol></div></div>
  <div class="card mt"><div class="card-head"><h3>${ic('refresh')} Failed work (all services)</h3></div>${tbl(['ID', 'Service', 'Kind', 'Error', 'Attempts', 'When', ''], failed.map(f => [f.id, f.svc, `<code>${esc(f.kind)}</code>`, `<span class="small">${esc(f.error)}</span>`, f.attempts, ago(f.created_at), f.status !== 'done' ? `<button class="btn sm" data-rd="${f.svc}|${f.id}">Redrive</button>` : statusPill('completed')]), 'No failed work items')}</div>`;
  $('#inj').onclick = ev => busy(ev.currentTarget, async () => { const r = await POST('broker/v1/inject', { subscription: $('#sub').value, payload: { event_type: 'LabResultReady', bogus: true } }); $('#io').innerHTML = `<div class="alert-banner warn">${ic('alert')}<div>Injected <code>${esc(r.id || r.message_id || '')}</code>. Check <a href="#/portal/messaging">Messaging</a>: it should be in the DLQ within seconds.</div></div>`; });
  $$('[data-rd]', el).forEach(b => b.onclick = () => busy(b, async () => { const [s, id] = b.dataset.rd.split('|'); await POST(`${s}/v1/failed-work/${id}/redrive`); toast('Redriven', 'good'); VIEWS.drills(el); }));
};

render();
