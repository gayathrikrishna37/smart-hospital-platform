/* CityCare Smart Hospital - web front end (vanilla JS SPA, no build step). Synthetic data only. */
'use strict';
const S = { token: localStorage.getItem('sh_token'), user: JSON.parse(localStorage.getItem('sh_user') || 'null'),
  chat: { open: false, session: null, msgs: [], busy: false }, depts: [], doctors: [], view: null, timers: [] };
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtDT = s => s ? new Date(s.length === 16 ? s : s).toLocaleString('en-IN', { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '-';
const fmtD = s => s ? new Date(s).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '-';
const ago = s => { if (!s) return '-'; const d = (Date.now() - new Date(s.endsWith('Z') ? s : s + 'Z')) / 1000; return d < 60 ? `${Math.max(0, d | 0)}s ago` : d < 3600 ? `${d / 60 | 0}m ago` : d < 86400 ? `${d / 3600 | 0}h ago` : `${d / 86400 | 0}d ago`; };
const inr = n => 'INR ' + Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const today = (o = 0) => { const d = new Date(); d.setDate(d.getDate() + o); return d.toISOString().slice(0, 10); };
const title = s => ({ sre: 'SRE', opd: 'OPD', ipd: 'IPD' }[s] || String(s || '').replace(/[_-]/g, ' ').replace(/\b\w/g, c => c.toUpperCase()));

const ICONS = {
  heart: '<path d="M19 14c1.5-1.5 3-3.2 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.8 0-3 .5-4.5 2-1.5-1.5-2.7-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4 3 5.5l7 7Z"/>',
  stethoscope: '<path d="M4.8 2.3A.3.3 0 1 0 5 2H4a2 2 0 0 0-2 2v5a6 6 0 0 0 6 6 6 6 0 0 0 6-6V4a2 2 0 0 0-2-2h-1a.2.2 0 1 0 .3.3"/><path d="M8 15v1a6 6 0 0 0 6 6 6 6 0 0 0 6-6v-4"/><circle cx="20" cy="10" r="2"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  users: '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M16 4a4 4 0 0 1 0 8M22 21a7 7 0 0 0-4-6.3"/>',
  flask: '<path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3M7 15h10"/>',
  pill: '<path d="m10.5 20.5 10-10a4.95 4.95 0 1 0-7-7l-10 10a4.95 4.95 0 1 0 7 7ZM8.5 8.5l7 7"/>',
  receipt: '<path d="M4 2v20l3-2 3 2 3-2 3 2 3-2 1 .7V2l-3 2-3-2-3 2-3-2-3 2Z"/><path d="M8 8h8M8 12h8M8 16h5"/>',
  bed: '<path d="M2 4v16M2 8h18a2 2 0 0 1 2 2v10M2 17h20M6 8v9"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  sparkle: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2Z"/><path d="M19 3v4M17 5h4"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>', search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>', pin: '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
  phone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2Z"/>',
  check: '<path d="M20 6 9 17l-5-5"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>', chev: '<path d="m9 18 6-6-6-6"/>',
  alert: '<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3ZM12 9v4M12 17h.01"/>',
  brain: '<path d="M9.5 2A2.5 2.5 0 0 0 7 4.5v.1A3 3 0 0 0 4 8a3 3 0 0 0 .5 4A3 3 0 0 0 7 17v.5A2.5 2.5 0 0 0 12 19V4.5A2.5 2.5 0 0 0 9.5 2ZM14.5 2A2.5 2.5 0 0 1 17 4.5v.1A3 3 0 0 1 20 8a3 3 0 0 1-.5 4 3 3 0 0 1-2.5 5v.5a2.5 2.5 0 0 1-5 1.5"/>',
  bone: '<path d="M17 10c.7-.7 1.7-.6 2.5-.5a2.5 2.5 0 1 0-1.9-4 2.5 2.5 0 1 0-4.1 1.9c.1.8.2 1.8-.5 2.5l-3 3c-.7.7-1.7.6-2.5.5a2.5 2.5 0 1 0 1.9 4 2.5 2.5 0 1 0 4.1-1.9c-.1-.8-.2-1.8.5-2.5Z"/>',
  baby: '<circle cx="12" cy="8" r="5"/><path d="M10 8h.01M14 8h.01M10 10.5c.5.5 1.2.7 2 .7s1.5-.2 2-.7M6 21v-2a6 6 0 0 1 12 0v2"/>',
  ear: '<path d="M6 8.5a6.5 6.5 0 1 1 13 0c0 6-6 6-6 10a3.5 3.5 0 1 1-7 0"/><path d="M15 8.5a2.5 2.5 0 0 0-5 0v1a2 2 0 1 1 0 4"/>',
  flower: '<circle cx="12" cy="12" r="3"/><path d="M12 9a3 3 0 1 1 3-3M15 12a3 3 0 1 1 3 3M12 15a3 3 0 1 1-3 3M9 12a3 3 0 1 1-3-3"/>',
  siren: '<path d="M7 18v-6a5 5 0 1 1 10 0v6M5 21a1 1 0 0 1-1-1v-1a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v1a1 1 0 0 1-1 1ZM21 12h1M2 12h1M12 2v1M4.9 4.9l.7.7M19.1 4.9l-.7.7"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6M8 13h8M8 17h6"/>',
  chart: '<path d="M3 3v18h18M7 16v-4M12 16V8M17 16v-7"/>', server: '<rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><path d="M6 7h.01M6 17h.01"/>',
  msg: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z"/>', plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M21 12a9 9 0 0 1-15 6.7L3 16M3 21v-5h5"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>', send: '<path d="m22 2-7 20-4-9-9-4ZM22 2 11 13"/>',
  home: '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/><path d="M9 22V12h6v10"/>',
  zap: '<path d="M13 2 3 14h9l-1 8 10-12h-9z"/>', layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  bot: '<rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4M8 16h.01M16 16h.01"/>',
  star: '<path d="m12 2 3.1 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.8 21l1.2-6.8-5-4.9 6.9-1Z"/>',
  card: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/>', clip: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2M9 14l2 2 4-4"/>',
  sparkles: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2Z"/>',
};
const ic = (n, cls = '') => `<svg class="svg ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ICONS.sparkles}</svg>`;
const DEPT_ICON = { stethoscope: 'stethoscope', heart: 'heart', sparkle: 'sparkle', bone: 'bone', baby: 'baby', brain: 'brain', ear: 'ear', flower: 'flower', siren: 'siren' };
const TONES = [['#E6F0F3', '#164E63'], ['#F6E9ED', '#96586C'], ['#E6F0EC', '#4F7A6E'], ['#F5EDE5', '#8A5A3C'], ['#EEF5F7', '#1D6380'], ['#FAF2F4', '#A0607A'], ['#F2F8F6', '#3F6B5F'], ['#FBF4EC', '#7A5B2E'], ['#FBE6E8', '#B23A48']]; // ocean, rose, sage, ivory tones; last = emergency
const AV = ['linear-gradient(135deg,#0F3B4B,#1D6380)', 'linear-gradient(135deg,#96586C,#C08497)', 'linear-gradient(135deg,#3F6B5F,#7FA79B)', 'linear-gradient(135deg,#164E63,#5E93A6)', 'linear-gradient(135deg,#7A4A5C,#B07A8C)', 'linear-gradient(135deg,#2F5E58,#5E8A7E)'];
const initials = n => String(n || '?').replace(/^Dr\.\s*/, '').replace(/\(.*?\)/g, '').replace(/[^A-Za-z\s]/g, '').trim().split(/\s+/).map(x => x[0]).slice(0, 2).join('').toUpperCase() || '?';
const hash = s => [...String(s)].reduce((a, c) => a + c.charCodeAt(0), 0);

/* ---------------- API ---------------- */
async function api(method, path, body, opts = {}) {
  const headers = { 'content-type': 'application/json' };
  if (S.token) headers.authorization = 'Bearer ' + S.token;
  let r;
  try { r = await fetch('/api/' + path, { method, headers, body: body ? JSON.stringify(body) : undefined }); }
  catch (e) { toast('Network error - is the platform running?', 'bad'); throw e; }
  if (opts.raw) return r;
  const data = r.headers.get('content-type')?.includes('json') ? await r.json() : null;
  if (!r.ok) {
    const e = data?.error || { message: 'Request failed', code: r.status };
    if (r.status === 401 && S.token && !path.includes('auth/login')) { toast('Your session has expired. Please sign in again.', 'bad'); logout(); }
    else if (!opts.quiet) toast(`${e.message}`, 'bad', e.correlation_id);
    const err = new Error(e.message); err.code = e.code; err.status = r.status; throw err;
  }
  return data;
}
const GET = (p, o) => api('GET', p, null, o), POST = (p, b, o) => api('POST', p, b || {}, o), PUT = (p, b, o) => api('PUT', p, b, o);

function toast(msg, kind = '', cid = '') {
  const t = document.createElement('div');
  t.className = 'toast ' + kind;
  t.innerHTML = `${ic(kind === 'bad' ? 'alert' : 'check')}<div>${esc(msg)}${cid ? `<span class="cid">correlation id: ${esc(cid)}</span>` : ''}</div>`;
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), kind === 'bad' ? 6500 : 3500);
}
function modal(titleTxt, body, { wide = false, split = false, onMount } = {}) {
  const root = $('#modal-root');
  const inner = `<div class="modal-head"><h3>${titleTxt}</h3><button class="x" data-close aria-label="Close">${ic('x')}</button></div><div class="modal-body">${body}</div>`;
  root.innerHTML = `<div class="overlay"><div class="modal ${wide ? 'wide' : ''} ${split ? 'split' : ''}" role="dialog" aria-modal="true">${split ? `<div class="modal-media" aria-hidden="true"><span class="logo-mark">${ic('plus')}</span></div><div class="modal-main">${inner}</div>` : inner}</div></div>`;
  const close = () => (root.innerHTML = '');
  $('.overlay', root).addEventListener('click', e => { if (e.target.classList.contains('overlay') || e.target.closest('[data-close]')) close(); });
  onMount && onMount($('.modal', root), close);
  return close;
}
async function busy(btn, fn) {
  const html = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin ${btn.classList.contains('ghost') ? 'dark' : ''}"></span>`;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = html; }
}
const form = el => Object.fromEntries([...new FormData(el)].map(([k, v]) => [k, typeof v === 'string' ? v.trim() : v]));
const empty = (msg, icon = 'inbox') => `<div class="empty">${ic(icon)}<div>${esc(msg)}</div></div>`;
const statusPill = s => { const m = { booked: 'info', checked_in: 'warn', in_consultation: 'ai', completed: 'good', cancelled: '', no_show: 'bad', open: 'info', closed: 'good', ordered: 'warn', sample_collected: 'info', resulted: 'good', pending: 'warn', verified: 'info', dispensed: 'good', rejected: 'bad', unpaid: 'bad', partial: 'warn', paid: 'good', sent: 'bad', acknowledged: 'good', late: 'bad', approved: 'good', expired: 'bad', admitted: 'info', discharged: 'good', contraindicated: 'bad', warnings: 'warn', clear: 'good', unchecked: '', ready: 'good', needs_attention: 'warn', submitted: 'info', none: '', emergency: 'bad', urgent: 'warn', 'semi-urgent': 'info', routine: 'good', up: 'good', down: 'bad', normal: 'good', high: 'warn', low: 'warn', critical_high: 'bad', critical_low: 'bad', failed: 'bad', retrying: 'warn', scheduled: 'info' }[s]; return `<span class="pill ${m ?? ''}">${esc(title(s))}</span>`; };

/* tooltip for any [data-tip] element (charts, bars, beds) */
document.addEventListener('mousemove', e => {
  const t = e.target.closest?.('[data-tip]'); const tt = $('#tooltip');
  if (!t) { tt.style.opacity = 0; return; }
  tt.innerHTML = t.dataset.tip; tt.style.opacity = 1;
  tt.style.left = Math.min(e.clientX + 14, innerWidth - 270) + 'px'; tt.style.top = (e.clientY + 14) + 'px';
});

/* ---------------- auth ---------------- */
function setSession(res) {
  S.token = res.access_token; S.user = res.user;
  localStorage.setItem('sh_token', S.token); localStorage.setItem('sh_user', JSON.stringify(S.user));
  S.chat = { open: false, session: null, msgs: [], busy: false };
}
function logout() { S.token = null; S.user = null; localStorage.removeItem('sh_token'); localStorage.removeItem('sh_user'); S.chat = { open: false, session: null, msgs: [] }; location.hash = '#/'; render(); }
const DEMO = [['patient', 'Patient', 'Aarav'], ['reception', 'Receptionist', 'Front desk'], ['doctor', 'Doctor', 'Dr. Nisha'], ['nurse', 'Nurse', 'Priya'], ['lab', 'Lab technician', 'Imran'],
  ['pharmacist', 'Pharmacist', 'Asha'], ['billing', 'Billing officer', 'Ravi'], ['admin', 'Administrator', 'Ops'], ['sre', 'SRE / on-call', 'Platform']];
function loginModal(after) {
  modal('Sign in to CityCare', `
    <p class="muted" style="margin-top:0">Use a demo account (password <b>Pass@123</b>) or your own patient login.</p>
    <div class="login-grid mb">${DEMO.map(([u, r, n]) => `<button class="demo-user" data-u="${u}"><b>${r}</b>${n}</button>`).join('')}</div>
    <form id="lf" class="grid"><div><label class="f">Username</label><input class="input" name="username" required autocomplete="username"></div>
    <div><label class="f">Password</label><input class="input" name="password" type="password" required autocomplete="current-password"></div>
    <button class="btn lg" style="justify-content:center">${ic('lock')} Sign in</button></form>
    <p class="small muted" style="text-align:center;margin-bottom:0">New patient? <a href="#" id="to-signup">Create an account</a></p>`, {
    split: true, onMount: (m, close) => {
      $$('.demo-user', m).forEach(b => b.onclick = () => { $('[name=username]', m).value = b.dataset.u; $('[name=password]', m).value = 'Pass@123'; });
      $('#to-signup', m).onclick = e => { e.preventDefault(); signupModal(); };
      $('#lf', m).onsubmit = async e => {
        e.preventDefault(); const btn = $('button.btn', e.target);
        await busy(btn, async () => { const res = await POST('identity/v1/auth/login', form(e.target)); setSession(res); close(); toast(`Welcome, ${res.user.name}`, 'good'); (after || (() => { location.hash = '#/portal'; }))(); render(); });
      };
    }
  });
}
function signupModal() {
  modal('Create your patient account', `<form id="sf" class="grid g2">
    <div><label class="f">First name</label><input class="input" name="first_name" required></div><div><label class="f">Last name</label><input class="input" name="last_name" required></div>
    <div><label class="f">Date of birth</label><input class="input" type="date" name="dob" required></div><div><label class="f">Gender</label><select class="input" name="gender"><option>female</option><option>male</option><option>other</option></select></div>
    <div><label class="f">Mobile</label><input class="input" name="phone" required placeholder="+91-..."></div><div><label class="f">Email</label><input class="input" name="email" type="email"></div>
    <div><label class="f">Username</label><input class="input" name="username" required minlength="3"></div><div><label class="f">Password</label><input class="input" type="password" name="password" required minlength="6"></div>
    <label class="small" style="grid-column:1/-1;display:flex;gap:8px"><input type="checkbox" required checked> I consent to treatment and to processing of my data as described in the privacy policy (synthetic demo).</label>
    <button class="btn lg" style="grid-column:1/-1;justify-content:center">Create account</button></form>`, {
    onMount: (m, close) => $('#sf', m).onsubmit = async e => {
      e.preventDefault(); await busy($('button.btn', e.target), async () => {
        const res = await POST('identity/v1/auth/signup', form(e.target)); setSession(res); close(); toast(`Welcome! Your patient ID is ${res.user.patient_id}`, 'good'); location.hash = '#/portal'; render();
      });
    }
  });
}

/* subtle reveal-on-scroll for public-site blocks (purely visual) */
function revealOnScroll() {
  const els = $$('.section-head, .dept-card, .doc-card, .pkg, .quote, .band, .info-strip h4');
  if (!('IntersectionObserver' in window)) return;
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { rootMargin: '0px 0px -40px 0px' });
  els.forEach((el, i) => { el.classList.add('reveal'); el.style.transitionDelay = (i % 4) * 70 + 'ms'; io.observe(el); });
}

/* ---------------- router ---------------- */
window.addEventListener('hashchange', render);
async function render() {
  S.timers.forEach(clearInterval); S.timers = [];
  const h = location.hash || '#/';
  if (h.startsWith('#/portal')) {
    if (!S.user) { location.hash = '#/'; return loginModal(); }
    return renderPortal(h.split('/')[2]);
  }
  return renderPublic();
}

/* ================================================================== PUBLIC SITE */
async function loadDirectory() {
  if (!S.depts.length) { try { [S.depts, S.doctors] = await Promise.all([GET('doctor_staff/v1/departments', { quiet: true }), GET('doctor_staff/v1/doctors', { quiet: true })]); } catch { } }
}
function navBar() {
  return `<nav class="nav"><div class="nav-in">
    <a class="logo" href="#/"><span class="logo-mark">${ic('plus')}</span><span>CityCare<small>MULTI-SPECIALTY HOSPITAL</small></span></a>
    <div class="nav-links"><a href="#departments">Departments</a><a href="#doctors">Find a doctor</a><a href="#packages">Health checks</a><a href="#visit">Plan your visit</a><a href="#insurance">Insurance</a></div>
    <span class="emergency-chip"><span class="dot"></span>Emergency 24x7 &middot; 1066</span>
    ${S.user ? `<a class="btn" href="#/portal">${ic('home')} My portal</a>` : `<button class="btn ghost" id="nav-login">Sign in</button><button class="btn" id="nav-book">${ic('calendar')} Book appointment</button>`}
  </div></nav>`;
}
async function renderPublic() {
  await loadDirectory();
  const deptOpts = S.depts.filter(d => d.id !== 'emergency').map(d => `<option value="${d.id}">${esc(d.name)}</option>`).join('');
  $('#app').innerHTML = `${navBar()}
  <header class="hero"><div class="hero-in">
    <div><span class="eyebrow">${ic('sparkle')} AI-assisted care, clinician-approved</span>
      <h1>Exceptional care,<br><em>without the wait.</em></h1>
      <p class="lead">Book in seconds, get reminders, see your reports and bills online, and chat with our assistant any time. 300 beds, 9 specialties, one connected hospital.</p>
      <div class="row mt2"><button class="btn lg light" id="hero-book">${ic('calendar')} Book an appointment</button><button class="btn lg ghost" style="color:#fff;border-color:rgba(255,255,255,.3)" id="hero-chat">${ic('msg')} Ask our assistant</button></div>
      <div class="hero-stats"><div><b>2,000+</b><span>outpatients a day</span></div><div><b>${S.doctors.length || 12}</b><span>specialist doctors</span></div><div><b>4.8/5</b><span>patient rating</span></div><div><b>24x7</b><span>emergency &amp; pharmacy</span></div></div>
    </div>
    <div class="hero-visual"><div class="hero-photo"><img src="https://images.unsplash.com/photo-1631217868264-e5b90bb7e133?w=1100&q=75&auto=format&fit=crop" alt="Doctor in conversation with a patient" loading="eager"></div>
    <div class="book-card"><h3>Find an appointment</h3><p class="muted small" style="margin:4px 0 16px">Live availability across all departments</p>
      <form id="qb" class="grid"><div><label class="f">Department</label><select class="input" name="department">${deptOpts}</select></div>
      <div class="grid g2"><div><label class="f">Date</label><input class="input" type="date" name="date" value="${today(1)}" min="${today()}"></div>
      <div><label class="f">Time of day</label><select class="input" name="part"><option value="">Any time</option><option value="morning">Morning</option><option value="afternoon">Afternoon</option></select></div></div>
      <button class="btn lg" style="justify-content:center">${ic('search')} Check availability</button></form>
      <div id="qb-out" class="mt"></div></div></div>
  </div></header>
  <div class="quick"><div class="grid">
    ${[['calendar', 'Book appointment', 'Online in under a minute', 'book', 0], ['file', 'Reports & records', 'Doctor-released results', 'records', 1], ['receipt', 'Pay your bill', 'Itemised invoices, UPI & card', 'bills', 3], ['siren', 'Emergency', 'Ground floor, Gate 1 - 24x7', 'emergency', 8]]
      .map(([i, t, s, go, tone]) => `<div class="quick-card" data-go="${go}"><div class="qi" style="background:${TONES[tone][0]};color:${TONES[tone][1]}">${ic(i)}</div><div><b>${t}</b><div class="small muted">${s}</div></div></div>`).join('')}
  </div></div>
  <section class="section" id="departments"><div class="section-head"><div><div class="kicker">Centres of excellence</div><h2>Our departments</h2></div><p class="muted" style="max-width:420px">Specialist teams supported by an in-house laboratory, 24x7 pharmacy and critical care.</p></div>
    <div class="grid g3">${S.depts.map((d, i) => `<div class="dept-card" data-dept="${d.id}"><div class="qi" style="background:${TONES[i % 9][0]};color:${TONES[i % 9][1]}">${ic(DEPT_ICON[d.icon] || 'stethoscope')}</div>
      <h4>${esc(d.name)}</h4><p>${esc(d.description)}</p><div class="row between small"><span class="muted">${ic('pin', 'sm')} ${esc(d.location)}</span><b style="color:var(--brand)">${d.doctors} doctor${d.doctors === 1 ? '' : 's'} ${ic('chev')}</b></div></div>`).join('')}</div></section>
  <section class="section" id="doctors" style="padding-top:0"><div class="section-head"><div><div class="kicker">Find a doctor</div><h2>Meet our specialists</h2></div>
    <div class="row"><input class="input" id="doc-q" placeholder="Search by name or specialty" style="width:260px"></div></div>
    <div class="grid g4" id="doc-grid"></div></section>
  <section class="section" id="packages" style="padding-top:0"><div class="section-head"><div><div class="kicker">Preventive care</div><h2>Health check packages</h2></div></div>
    <div class="grid g3">${[['Basic Health Check', '1,499', ['Complete blood count', 'Fasting sugar & lipid profile', 'Physician consultation'], 0], ['Executive Health Check', '4,999', ['Everything in Basic', 'ECG, chest X-ray', 'Liver, kidney & thyroid panels', 'Diet consultation'], 1], ['Cardiac Screening', '3,499', ['ECG & echo', 'Lipid profile & HbA1c', 'Cardiologist consultation'], 0]]
      .map(([n, p, items, f]) => `<div class="pkg ${f ? 'featured' : ''}">${f ? '<span class="tag-top">Most popular</span>' : ''}<h3>${n}</h3><div class="price">INR ${p}</div><ul>${items.map(x => `<li>${ic('check')}${x}</li>`).join('')}</ul><button class="btn ${f ? '' : 'ghost'}" data-pkg="${n}">Book package</button></div>`).join('')}</div>
    <div class="band mt2"><div class="qi" style="background:#fff;color:var(--accent);width:60px;height:60px">${ic('siren')}</div><div class="grow"><h3 style="font-size:20px">In an emergency, don't book - come straight in.</h3><p class="muted" style="margin:4px 0 0">Emergency &amp; Trauma is open 24x7 at Ground Floor, Gate 1. Call 1066 (fictional) for an ambulance.</p></div><a class="btn warn lg" href="tel:1066">${ic('phone')} Call 1066</a></div>
  </section>
  <section class="section" style="padding-top:0"><div class="section-head"><div><div class="kicker">Patient stories</div><h2>Why families choose CityCare</h2></div></div>
    <div class="grid g3">${[['Booked a dermatologist at 11 pm through the chat assistant and got a reminder the next morning. Zero queues.', 'Meera, patient (synthetic)'], ['My lab report showed up with a simple explanation my doctor had approved. I finally understood my results.', 'Rohan, patient (synthetic)'], ['Discharge took 20 minutes - the bill was ready and the insurance pre-check was already done.', 'Kavya, patient (synthetic)']]
      .map(([q, a]) => `<div class="quote"><span class="stars">${'&#9733;'.repeat(5)}</span><p>"${q}"</p><div class="row"><span class="avatar sm" style="background:${AV[hash(a) % 6]}">${initials(a)}</span><b class="small">${a}</b></div></div>`).join('')}</div></section>
  <div class="info-strip" id="visit"><div class="section grid g4">
    <div><h4>${ic('clock')} OPD timings</h4><p>Mon-Sat 09:00-13:00 &amp; 14:00-17:00<br>Sunday: emergency only</p></div>
    <div><h4>${ic('users')} Visiting hours</h4><p>Wards 10:00-12:00 &amp; 16:00-19:00<br>ICU 11:00-11:30 &amp; 17:00-17:30</p></div>
    <div id="insurance"><h4>${ic('shield')} Cashless insurance</h4><p>CareShield, MediSure, HealthFirst (fictional).<br>Pre-authorization needed for admission.</p></div>
    <div><h4>${ic('pin')} Find us</h4><p>CityCare Hospital, Demo City<br>Parking at Gate 2 &middot; Reception 1800-000-111</p></div>
  </div></div>
  <footer class="site"><div class="section"><div><b style="color:#fff">CityCare Multi-Specialty Hospital</b> (fictional) &middot; Smart Hospital Platform, Milestone 3 training build</div><div>Synthetic data only &middot; AI is decision support &middot; <a href="#" id="pp" style="color:#A7C4BC">Privacy policy</a></div></div></footer>
  ${chatWidget()}`;
  bindChat();
  const docs = q => S.doctors.filter(d => !q || (d.name + d.department).toLowerCase().includes(q.toLowerCase()));
  const drawDocs = q => $('#doc-grid').innerHTML = docs(q).map(d => `<div class="doc-card"><div class="doc-top" style="background:${TONES[hash(d.department_id) % 9][0]}"><span class="avatar" style="background:${AV[hash(d.id) % 6]}">${initials(d.name)}</span></div>
    <div class="doc-body"><h4>${esc(d.name)}</h4><div class="small muted">${esc(d.department)} &middot; ${d.experience_years} yrs</div><div class="small muted">${esc(d.qualification)}</div>
    <div class="row between mt"><span class="stars">&#9733; ${d.rating}</span><span class="small"><b>INR ${d.fee}</b> / visit</span></div>
    <button class="btn sm mt" style="width:100%;justify-content:center" data-bookdoc="${d.department_id}">Book with ${esc(d.name.split(' ')[1])}</button></div></div>`).join('') || empty('No doctors match');
  drawDocs('');
  revealOnScroll();
  $('#doc-q').oninput = e => drawDocs(e.target.value);
  const goBook = dept => S.user ? (location.hash = '#/portal/book' + (dept ? '?' + dept : '')) : loginModal(() => (location.hash = '#/portal/book' + (dept ? '?' + dept : '')));
  $('#nav-login') && ($('#nav-login').onclick = () => loginModal());
  $('#nav-book') && ($('#nav-book').onclick = () => goBook());
  $('#hero-book').onclick = () => goBook();
  $('#hero-chat').onclick = () => { S.chat.open = true; drawChat(); };
  $('#pp').onclick = e => { e.preventDefault(); S.chat.open = true; drawChat(); sendChat('How is my data protected and who can see it?'); };
  $$('[data-dept]').forEach(el => el.onclick = () => { $('#doc-q').value = el.querySelector('h4').textContent; drawDocs($('#doc-q').value); location.hash = '#doctors'; });
  document.addEventListener('click', e => { const b = e.target.closest('[data-bookdoc]'); if (b) goBook(b.dataset.bookdoc); const p = e.target.closest('[data-pkg]'); if (p) { S.chat.open = true; drawChat(); sendChat(`Tell me about the ${p.dataset.pkg} package`); } }, { once: false });
  $$('.quick-card').forEach(c => c.onclick = () => c.dataset.go === 'emergency' ? (S.chat.open = true, drawChat(), sendChat('Where is the emergency department?')) : S.user ? (location.hash = '#/portal/' + c.dataset.go) : loginModal(() => (location.hash = '#/portal/' + c.dataset.go)));
  $('#qb').onsubmit = async e => {
    e.preventDefault(); const f = form(e.target); const out = $('#qb-out');
    out.innerHTML = '<div class="skeleton"></div>';
    try {
      const slots = (await GET(`doctor_staff/v1/slots?department=${f.department}&date=${f.date}&status=free`)).filter(s => !f.part || (f.part === 'morning' ? s.start.slice(11, 13) < '12' : s.start.slice(11, 13) >= '12')).filter(s => s.start > new Date().toISOString().slice(0, 16));
      out.innerHTML = slots.length ? `<div class="small muted mb">${slots.length} open slots. Sign in to confirm.</div><div class="slot-grid">${slots.slice(0, 6).map(s => `<button class="slot" data-s="${s.id}"><b>${s.start.slice(11)}</b><span>${esc(s.doctor_name)}</span></button>`).join('')}</div>`
        : `<div class="alert-banner warn">${ic('clock')} No free slots then. Try another date.</div>`;
      $$('.slot', out).forEach(b => b.onclick = () => goBook(f.department));
    } catch { out.innerHTML = ''; }
  };
}

/* ---------------- chat widget (public FAQ or role assistant) ---------------- */
function chatWidget() { return `<button class="fab" id="fab" aria-label="Open assistant">${ic('msg')}</button><div id="chat-host"></div>`; }
function bindChat() { $('#fab').onclick = () => { S.chat.open = !S.chat.open; drawChat(); }; drawChat(); }
const CHAT_CHIPS = { guest: ['Visiting hours?', 'Which insurance do you accept?', 'Where is cardiology?', 'Health check packages'],
  patient: ['I need a skin doctor tomorrow morning', 'Show my appointments', 'Reschedule my appointment to Friday', 'What documents should I bring?'],
  doctor: ['Draft a summary for E-SEED01', 'Explain lab order LO-...'], pharmacist: ['Check prescription RX-...'], billing_officer: ['Pre-check claim for INV-...'],
  admin: ['Give me the daily operations brief'], nurse: ['Fever and cough since yesterday', 'Sudden weakness on one side and slurred speech'], receptionist: ['What are the OPD timings?'] };
function drawChat() {
  const host = $('#chat-host'); if (!host) return;
  if (!S.chat.open) { host.innerHTML = ''; return; }
  const role = S.user?.role || 'guest';
  if (!S.chat.msgs.length) S.chat.msgs.push({ who: 'bot', text: role === 'guest' ? 'Hi! I\'m the CityCare assistant. Ask me about timings, departments, insurance or visiting. Sign in to book appointments by chat.' : `Hi ${esc(S.user.name.split(' ')[0])}! I'm your CityCare assistant. How can I help?` });
  host.innerHTML = `<div class="chat-panel"><div class="chat-head"><div class="ai-av">${ic('sparkle')}</div><div class="grow"><b>CityCare Assistant</b><div class="small" style="opacity:.75">${role === 'guest' ? 'Hospital information' : 'Signed in as ' + title(role)} &middot; AI-generated</div></div><button class="x" id="chat-x" style="background:rgba(255,255,255,.12);color:#fff">${ic('x')}</button></div>
    <div class="chat-body" id="chat-body">${S.chat.msgs.map(m => `<div class="msg ${m.who} ${m.status || ''}">${esc(m.text)}${m.sources?.length ? `<div class="meta">${m.sources.slice(0, 3).map(s => `<span class="src">${ic('file')} ${esc(s.source || s)}</span>`).join('')}</div>` : ''}${m.options ? `<div class="meta">${m.options.map((o, i) => `<button class="chip" data-say="${i + 1}">${i + 1}. ${esc(fmtDT(o.start))}</button>`).join('')}</div>` : ''}</div>`).join('')}
    ${S.chat.busy ? '<div class="msg bot typing"><span></span><span></span><span></span></div>' : ''}</div>
    <div class="chips">${(CHAT_CHIPS[role] || CHAT_CHIPS.guest).map(c => `<button class="chip" data-say="${esc(c)}">${esc(c)}</button>`).join('')}</div>
    <form class="chat-input" id="chat-f"><input class="input" name="m" placeholder="Type your message..." autocomplete="off" maxlength="1000"><button class="btn" aria-label="Send">${ic('send')}</button></form></div>`;
  const body = $('#chat-body'); body.scrollTop = body.scrollHeight;
  $('#chat-x').onclick = () => { S.chat.open = false; drawChat(); };
  $$('[data-say]', host).forEach(b => b.onclick = () => sendChat(b.dataset.say));
  $('#chat-f').onsubmit = e => { e.preventDefault(); const v = e.target.m.value.trim(); if (v) sendChat(v); };
  $('#chat-f input').focus();
}
async function sendChat(text) {
  if (S.chat.busy) return;
  S.chat.msgs.push({ who: 'user', text }); S.chat.busy = true; drawChat();
  try {
    const r = S.user ? await POST('agents/v1/chat', { message: text, session_id: S.chat.session }) : await POST('agents/v1/public/ask', { message: text });
    S.chat.session = r.session_id || S.chat.session;
    S.chat.msgs.push({ who: 'bot', text: r.reply, status: r.status, sources: r.sources, options: r.data?.awaiting_confirmation ? r.data.options : null });
    if (r.data?.appointment) { toast('Appointment ' + r.data.appointment.id + ' confirmed', 'good'); if (S.view === 'home' || S.view === 'appointments') renderPortal(S.view); }
  } catch (e) { S.chat.msgs.push({ who: 'bot', text: 'Sorry, something went wrong. Please try again.', status: 'blocked' }); }
  S.chat.busy = false; drawChat();
}

/* ================================================================== PORTAL SHELL */
const NAV = {
  patient: [['home', 'Overview', 'home'], ['book', 'Book appointment', 'calendar'], ['appointments', 'My appointments', 'clock'], ['records', 'Reports & records', 'file'], ['bills', 'Bills & payments', 'receipt'], ['profile', 'Profile & privacy', 'user']],
  receptionist: [['frontdesk', 'Front desk', 'home'], ['register', 'Register patient', 'plus'], ['patients', 'Patient search', 'search'], ['bookfor', 'Book for a patient', 'calendar'], ['beds', 'Bed board', 'bed']],
  nurse: [['triage', 'Triage & vitals', 'activity'], ['beds', 'Wards & beds', 'bed'], ['patients', 'Patient search', 'search']],
  doctor: [['queue', 'My patients', 'users'], ['encounter', 'Encounter workspace', 'stethoscope'], ['critical', 'Critical alerts', 'alert'], ['approvals', 'AI drafts to approve', 'clip'], ['beds', 'In-patients', 'bed']],
  lab_technician: [['worklist', 'Lab worklist', 'flask'], ['critical', 'Critical alerts', 'alert']],
  pharmacist: [['rxqueue', 'Prescription queue', 'pill'], ['stock', 'Inventory', 'layers']],
  billing_officer: [['billing', 'Billing desk', 'receipt'], ['invoices', 'Invoices & claims', 'file'], ['approvals', 'Claim approvals', 'clip']],
  admin: [['ops', 'Clinical operations', 'chart'], ['brief', 'AI operations brief', 'sparkle'], ['agentsdash', 'Agents & LLM', 'bot'], ['security', 'Security & audit', 'shield'], ['platform', 'Platform health', 'server'], ['beds', 'Bed board', 'bed'], ['users', 'Users & roles', 'users']],
  sre: [['platform', 'Platform health', 'server'], ['api', 'API & dependencies', 'zap'], ['messaging', 'Messaging & workflow', 'layers'], ['agentsdash', 'Agents & LLM', 'bot'], ['logs', 'Logs explorer', 'file'], ['drills', 'Incident drills', 'siren']],
};
const VIEWS = {};
async function renderPortal(view) {
  const nav = NAV[S.user.role] || [];
  const [v, arg] = (view || nav[0]?.[0] || '').split('?');
  S.view = v || nav[0][0];
  const label = (nav.find(n => n[0] === S.view) || [, 'Workspace'])[1];
  $('#app').innerHTML = `<div class="shell"><aside class="side">
    <a class="logo" href="#/"><span class="logo-mark">${ic('plus')}</span><span>CityCare<small>${esc(title(S.user.role))} portal</small></span></a>
    <div class="side-sec">Workspace</div>${nav.map(([k, l, i]) => `<a href="#/portal/${k}" class="${k === S.view ? 'on' : ''}" data-nav="${k}">${ic(i)}<span>${l}</span></a>`).join('')}
    <div class="side-sec">Help</div><a href="#" id="side-chat">${ic('sparkle')}<span>AI assistant</span></a><a href="#/">${ic('home')}<span>Public website</span></a>
    <div class="me"><span class="avatar sm" style="background:${AV[hash(S.user.username) % 6]}">${initials(S.user.name)}</span><div class="grow" style="min-width:0"><div style="color:#fff;font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(S.user.name)}</div><div class="small" style="color:#8FB0BA">${esc(S.user.patient_id || S.user.doctor_id || title(S.user.role))}</div></div><button class="x" id="logout" title="Sign out" style="background:rgba(255,255,255,.08);color:#C9DCE2">${ic('logout')}</button></div>
  </aside><main class="main"><div class="topbar"><div class="grow"><div class="crumb">CityCare &rsaquo; ${esc(title(S.user.role))}</div><h2>${esc(label)}</h2></div>
    <div style="position:relative"><button class="iconbtn" id="bell" aria-label="Notifications">${ic('bell')}<span class="n" id="bell-n" hidden></span></button><div id="bell-drop"></div></div>
  </div><div class="content" id="view"><div class="skeleton" style="width:40%"></div></div></main></div>${chatWidget()}`;
  $('#logout').onclick = logout;
  $('#side-chat').onclick = e => { e.preventDefault(); S.chat.open = true; drawChat(); };
  bindChat(); bell();
  const fn = VIEWS[S.view];
  try { fn ? await fn($('#view'), arg) : ($('#view').innerHTML = empty('Coming soon')); }
  catch (e) { console.error(e); $('#view').innerHTML = `<div class="alert-banner bad">${ic('alert')} <div><b>Could not load this view.</b><div class="small">${esc(e.message)}</div></div></div>`; }
}
async function bell() {
  const load = async () => {
    try {
      const items = await GET('notification/v1/inbox', { quiet: true }); const unread = items.filter(n => !n.read).length;
      const n = $('#bell-n'); if (!n) return; n.hidden = !unread; n.textContent = unread;
      $('#bell').onclick = () => {
        const d = $('#bell-drop');
        if (d.innerHTML) { d.innerHTML = ''; return; }
        d.innerHTML = `<div class="drop"><div class="row between" style="padding:12px 14px;border-bottom:1px solid var(--line)"><b>Notifications</b><a href="#" id="mark-read" class="small">Mark all read</a></div>${items.length ? items.map(x => `<div class="notif ${x.priority}"><div>${esc(x.body)}</div><div class="small muted">${esc(x.channel.toUpperCase())} &middot; ${ago(x.sent_at)}</div></div>`).join('') : empty('You are all caught up', 'bell')}</div>`;
        $('#mark-read').onclick = async e => { e.preventDefault(); await POST('notification/v1/inbox/read'); d.innerHTML = ''; load(); };
      };
    } catch { }
  };
  load(); S.timers.push(setInterval(load, 10000));
}
const kpi = (lbl, val, sub, icon, tone = 0) => `<div class="kpi"><div class="ic" style="background:${TONES[tone][0]};color:${TONES[tone][1]}">${ic(icon)}</div><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub || '&nbsp;'}</div></div>`;
const tbl = (cols, rows, emptyMsg = 'Nothing here yet') => rows.length ? `<div class="table-wrap"><table class="t"><thead><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c ?? ''}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : empty(emptyMsg);
const deptName = id => S.depts.find(d => d.id === id)?.name || title(id);
const aiBox = (text, extra = '') => `<div class="ai-box"><div class="ai-label">${ic('sparkle')} AI-generated - staff review required</div>${esc(text)}${extra}</div>`;
const srcList = src => src?.length ? `<div class="meta mt">${src.map(s => `<span class="src" data-tip="${esc(s.excerpt || s.source)}">${ic('file')} ${esc(s.source || s)}</span>`).join('')}</div>` : '';

/* ================================================================== PATIENT */
VIEWS.home = async el => {
  await loadDirectory();
  const pid = S.user.patient_id;
  const [appts, invs, res] = await Promise.all([GET('appointment/v1/appointments?status=booked,checked_in'), GET('billing/v1/invoices'), GET(`lab/v1/lab/results?patient_id=${pid}`)]);
  const due = invs.filter(i => i.status !== 'paid').reduce((a, i) => a + i.total - i.paid, 0);
  el.innerHTML = `<div class="welcome"><div><h2>Hello, ${esc(S.user.name.split(' ')[0])}</h2><p>Patient ID ${esc(pid)} &middot; ${appts.length ? `Next visit ${fmtDT(appts[0].slot_start)}` : 'No upcoming visits'}</p></div><div class="row"><a class="btn light" href="#/portal/book">${ic('calendar')} Book appointment</a><button class="btn ai" id="ask">${ic('sparkle')} Ask assistant</button></div></div>
  <div class="grid g4 mt">${kpi('Upcoming visits', appts.length, 'booked or checked-in', 'calendar', 0)}${kpi('Released reports', res.length, 'doctor-reviewed results', 'file', 1)}${kpi('Balance due', inr(due), `${invs.length} invoice(s)`, 'receipt', 3)}${kpi('Reminders', 'SMS', '24h and 2h before visits', 'bell', 4)}</div>
  <div class="grid g2 mt"><div class="card"><div class="card-head"><h3>${ic('clock')} Upcoming appointments</h3><a href="#/portal/appointments" class="small">Manage</a></div>
    ${appts.length ? appts.slice(0, 4).map(a => `<div class="row" style="padding:10px 0;border-bottom:1px solid var(--line-2)"><span class="avatar sm" style="background:${AV[hash(a.doctor_id) % 6]}">${initials(a.doctor_name)}</span><div class="grow"><b>${esc(a.doctor_name || deptName(a.department_id))}</b><div class="small muted">${deptName(a.department_id)} &middot; ${fmtDT(a.slot_start)}</div></div>${statusPill(a.status)}</div>`).join('') : empty('No upcoming appointments', 'calendar')}</div>
  <div class="card"><div class="card-head"><h3>${ic('file')} Latest reports</h3><a href="#/portal/records" class="small">All records</a></div>
    ${res.length ? res.slice(0, 5).map(r => `<div class="row between" style="padding:9px 0;border-bottom:1px solid var(--line-2)"><div><b>${esc(r.test_name)}</b><div class="small muted">${fmtD(r.entered_at)}</div></div><div class="row"><b>${r.value} ${esc(r.unit)}</b>${statusPill(r.flag)}</div></div>`).join('') : empty('Reports appear here after your doctor releases them', 'file')}</div></div>`;
  $('#ask').onclick = () => { S.chat.open = true; drawChat(); };
};
VIEWS.book = async (el, preDept) => bookingFlow(el, preDept, null);
VIEWS.bookfor = async el => {
  el.innerHTML = `<div class="card"><div class="card-head"><h3>${ic('search')} Choose a patient</h3></div><div class="row"><input class="input grow" id="pq" placeholder="Search by name, phone or patient ID"><button class="btn" id="pgo">Search</button></div><div id="pres" class="mt"></div></div><div id="bf" class="mt"></div>`;
  const go = async () => { const r = await GET(`patient/v1/patients?q=${encodeURIComponent($('#pq').value)}&size=8`); $('#pres').innerHTML = tbl(['ID', 'Name', 'DOB', 'Phone', ''], r.items.map(p => [p.id, esc(p.name), p.dob, esc(p.phone || ''), `<button class="btn sm" data-p="${p.id}" data-n="${esc(p.name)}">Select</button>`])); $$('[data-p]', el).forEach(b => b.onclick = () => bookingFlow($('#bf'), null, { id: b.dataset.p, name: b.dataset.n })); };
  $('#pgo').onclick = go; $('#pq').onkeydown = e => e.key === 'Enter' && go(); go();
};
async function bookingFlow(el, preDept, patient) {
  await loadDirectory();
  const st = { dept: preDept || '', date: today(1), slot: null };
  const draw = async () => {
    const step = !st.dept ? 1 : !st.slot ? 2 : 3;
    el.innerHTML = `${patient ? `<div class="alert-banner info mb">${ic('user')} Booking for <b>${esc(patient.name)}</b> (${patient.id})</div>` : ''}
    <div class="steps"><div class="step ${step === 1 ? 'on' : 'done'}">1. Department</div><div class="step ${step === 2 ? 'on' : step > 2 ? 'done' : ''}">2. Date &amp; time</div><div class="step ${step === 3 ? 'on' : ''}">3. Confirm</div></div>
    <div class="card" id="bstep"></div>`;
    const b = $('#bstep');
    if (step === 1) {
      b.innerHTML = `<div class="card-head"><h3>Which department do you need?</h3><span class="small muted">Not sure? Ask the assistant to suggest one.</span></div><div class="grid g3">${S.depts.filter(d => d.id !== 'emergency').map((d, i) => `<div class="dept-card" data-d="${d.id}" style="padding:16px"><div class="row"><div class="qi" style="background:${TONES[i % 9][0]};color:${TONES[i % 9][1]};width:40px;height:40px">${ic(DEPT_ICON[d.icon] || 'stethoscope')}</div><div><b>${esc(d.name)}</b><div class="small muted">${d.doctors} doctors &middot; ${esc(d.location)}</div></div></div></div>`).join('')}</div>`;
      $$('[data-d]', b).forEach(x => x.onclick = () => { st.dept = x.dataset.d; draw(); });
    } else if (step === 2) {
      const days = [...Array(7)].map((_, i) => today(i));
      b.innerHTML = `<div class="card-head"><h3>${esc(deptName(st.dept))} - pick a time</h3><button class="btn ghost sm" id="chg">Change department</button></div>
        <div class="row mb">${days.map(d => `<button class="btn sm ${d === st.date ? '' : 'ghost'}" data-day="${d}">${new Date(d).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })}</button>`).join('')}</div><div id="slots"><div class="skeleton"></div></div>`;
      $('#chg').onclick = () => { st.dept = ''; draw(); };
      $$('[data-day]', b).forEach(x => x.onclick = () => { st.date = x.dataset.day; draw(); });
      const slots = await GET(`appointment/v1/appointments/search?department=${st.dept}&date=${st.date}`);
      const byDoc = {}; slots.forEach(s => (byDoc[s.doctor_name] ||= []).push(s));
      $('#slots').innerHTML = slots.length ? Object.entries(byDoc).map(([doc, ss]) => `<div class="mb"><div class="row mb"><span class="avatar sm" style="background:${AV[hash(ss[0].doctor_id) % 6]}">${initials(doc)}</span><b>${esc(doc)}</b><span class="small muted">Fee INR ${ss[0].fee}</span></div><div class="slot-grid">${ss.map(s => `<button class="slot" data-s="${s.id}"><b>${s.start.slice(11)}</b><span>${s.start.slice(11, 13) < '12' ? 'Morning' : 'Afternoon'}</span></button>`).join('')}</div></div>`).join('')
        : `<div class="alert-banner warn">${ic('clock')}<div>No free slots on this day. Pick another date or <a href="#" id="wl">join the waiting list</a>.</div></div>`;
      $$('[data-s]', b).forEach(x => x.onclick = () => { st.slot = slots.find(s => s.id === x.dataset.s); draw(); });
      $('#wl') && ($('#wl').onclick = async e => { e.preventDefault(); await POST('appointment/v1/waitlist', { department_id: st.dept, date: st.date, patient_id: patient?.id }); toast('Added to the waiting list - we will notify you if a slot opens', 'good'); });
    } else {
      b.innerHTML = `<div class="grid g2"><div><h3 style="margin-bottom:14px">Confirm your appointment</h3><dl class="kv"><dt>Department</dt><dd>${esc(deptName(st.dept))}</dd><dt>Doctor</dt><dd>${esc(st.slot.doctor_name)}</dd><dt>When</dt><dd>${fmtDT(st.slot.start)}</dd><dt>Consultation fee</dt><dd>INR ${st.slot.fee}</dd>${patient ? `<dt>Patient</dt><dd>${esc(patient.name)}</dd>` : ''}</dl>
        <label class="f mt">Reason for visit (optional)</label><input class="input" id="reason" maxlength="200" placeholder="e.g. skin rash for a week"></div>
        <div class="alert-banner info" style="align-self:start">${ic('bell')}<div><b>What happens next</b><div class="small">You'll get an SMS confirmation now and reminders 24 hours and 2 hours before. Please arrive 15 minutes early with a photo ID. You can reschedule or cancel free up to 2 hours before.</div></div></div></div>
        <div class="row mt2"><button class="btn ghost" id="back">Back</button><button class="btn lg" id="confirm">${ic('check')} Confirm booking</button></div>`;
      $('#back').onclick = () => { st.slot = null; draw(); };
      $('#confirm').onclick = e => busy(e.currentTarget, async () => {
        try {
          const a = await POST('appointment/v1/appointments', { slot_id: st.slot.id, reason: $('#reason').value || null, patient_id: patient?.id, channel: patient ? 'reception' : 'portal' }, { quiet: true });
          b.innerHTML = `<div style="text-align:center;padding:30px"><div class="qi" style="margin:0 auto;background:var(--good-bg);color:var(--good);width:64px;height:64px">${ic('check')}</div><h2 style="margin:14px 0 6px;color:var(--navy)">You're booked!</h2><p class="muted">Appointment <b>${a.id}</b> with ${esc(a.doctor_name)} on ${fmtDT(a.slot_start)}.</p><a class="btn" href="#/portal/${patient ? 'frontdesk' : 'appointments'}">View appointments</a></div>`;
        } catch (err) { if (err.status === 409) { toast('That slot was just taken - please pick another.', 'bad'); st.slot = null; draw(); } else toast(err.message, 'bad'); }
      });
    }
  };
  draw();
}
VIEWS.appointments = async el => {
  const appts = await GET('appointment/v1/appointments');
  const up = appts.filter(a => ['booked', 'checked_in'].includes(a.status)), past = appts.filter(a => !['booked', 'checked_in'].includes(a.status));
  el.innerHTML = `<div class="card"><div class="card-head"><h3>${ic('calendar')} Upcoming</h3><a class="btn sm" href="#/portal/book">${ic('plus')} New booking</a></div>
    ${tbl(['ID', 'Department', 'Doctor', 'When', 'Status', ''], up.map(a => [a.id, deptName(a.department_id), esc(a.doctor_name), fmtDT(a.slot_start), statusPill(a.status), a.status === 'booked' ? `<div class="row"><button class="btn ghost sm" data-rs="${a.id}" data-d="${a.department_id}">Reschedule</button><button class="btn ghost sm" data-c="${a.id}" style="color:var(--bad)">Cancel</button></div>` : '']), 'No upcoming appointments')}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('clock')} History</h3></div>${tbl(['ID', 'Department', 'Doctor', 'When', 'Status'], past.map(a => [a.id, deptName(a.department_id), esc(a.doctor_name), fmtDT(a.slot_start), statusPill(a.status)]), 'No past visits')}</div>`;
  $$('[data-c]', el).forEach(b => b.onclick = () => modal('Cancel appointment?', `<p>Appointment <b>${b.dataset.c}</b> will be cancelled and the slot offered to patients on the waiting list.</p><div class="row"><button class="btn ghost" data-close>Keep it</button><button class="btn danger" id="yes">Cancel appointment</button></div>`, { onMount: (m, close) => $('#yes', m).onclick = async () => { await POST(`appointment/v1/appointments/${b.dataset.c}/cancel`); close(); toast('Appointment cancelled', 'good'); VIEWS.appointments(el); } }));
  $$('[data-rs]', el).forEach(b => b.onclick = () => modal('Reschedule appointment', `<label class="f">New date</label><input class="input mb" type="date" id="rd" value="${today(1)}" min="${today()}"><div id="rslots"></div>`, {
    onMount: (m, close) => {
      const load = async () => { const s = await GET(`appointment/v1/appointments/search?department=${b.dataset.d}&date=${$('#rd', m).value}`); $('#rslots', m).innerHTML = s.length ? `<div class="slot-grid">${s.map(x => `<button class="slot" data-ns="${x.id}"><b>${x.start.slice(11)}</b><span>${esc(x.doctor_name)}</span></button>`).join('')}</div>` : empty('No free slots that day'); $$('[data-ns]', m).forEach(x => x.onclick = async () => { await PUT(`appointment/v1/appointments/${b.dataset.rs}`, { slot_id: x.dataset.ns }); close(); toast('Appointment rescheduled', 'good'); VIEWS.appointments(el); }); };
      $('#rd', m).onchange = load; load();
    }
  }));
};
VIEWS.records = async el => {
  const pid = S.user.patient_id;
  const [res, hist] = await Promise.all([GET(`lab/v1/lab/results?patient_id=${pid}`), GET(`emr/v1/patients/${pid}/history`)]);
  const byOrder = {}; res.forEach(r => (byOrder[r.order_id] ||= []).push(r));
  el.innerHTML = `${hist.allergies.length ? `<div class="alert-banner bad mb">${ic('alert')}<div><b>Recorded allergies:</b> ${hist.allergies.map(a => esc(a.substance)).join(', ')}</div></div>` : ''}
  <div class="grid g2"><div class="card"><div class="card-head"><h3>${ic('flask')} Lab reports</h3><span class="pill">Released by your doctor</span></div>
    ${Object.keys(byOrder).length ? Object.entries(byOrder).map(([o, rs]) => `<div class="mb"><div class="row between mb"><b>Order ${o}</b><span class="small muted">${fmtD(rs[0].entered_at)}</span></div>${tbl(['Test', 'Result', 'Typical range', ''], rs.map(r => [esc(r.test_name), `<b>${r.value}</b> ${esc(r.unit)}`, esc(r.ref_range), statusPill(r.flag)]))}${rs.find(r => r.explanation) ? `<div class="mt">${aiBox(rs.find(r => r.explanation).explanation).replace('staff review required', 'approved by your doctor')}</div>` : ''}</div>`).join('') : empty('No released reports yet', 'flask')}</div>
  <div class="card"><div class="card-head"><h3>${ic('file')} Visit summaries</h3></div>${hist.summaries.length ? hist.summaries.map(s => `<div class="mb"><div class="row between"><b>${title(s.kind)} summary</b><span class="small muted">${fmtD(s.created_at)}</span></div><div class="ai-box mt" style="font-size:13px">${esc(s.text)}</div><div class="small muted mt">Approved by ${esc(s.approved_by)}</div></div>`).join('') : empty('No summaries yet')}
    <div class="card-head mt2"><h3>${ic('pill')} Prescriptions</h3></div>${hist.prescriptions.length ? hist.prescriptions.map(p => `<div class="mb"><div class="row between"><b>${p.id}</b>${statusPill(p.status)}</div><ul class="small" style="margin:6px 0">${p.items.map(i => `<li>${esc(i.name)} - ${esc(i.dose)}, ${esc(i.frequency)} for ${i.days} days</li>`).join('')}</ul></div>`).join('') : empty('No prescriptions')}</div></div>`;
};
VIEWS.bills = async el => {
  const invs = await GET('billing/v1/invoices');
  el.innerHTML = `<div class="card"><div class="card-head"><h3>${ic('receipt')} Your invoices</h3></div>${tbl(['Invoice', 'Date', 'Type', 'Total', 'Paid', 'Status', ''], invs.map(i => [i.id, fmtD(i.created_at), i.type.toUpperCase(), inr(i.total), inr(i.paid), statusPill(i.status), `<div class="row"><button class="btn ai sm" data-ex="${i.id}">${ic('sparkle')} Explain</button><button class="btn ghost sm" data-pdf="${i.id}">${ic('download')} PDF</button>${i.status !== 'paid' ? `<button class="btn sm" data-pay="${i.id}" data-due="${(i.total - i.paid).toFixed(2)}">Pay</button>` : ''}</div>`]), 'No invoices yet')}</div><div id="bx" class="mt"></div>`;
  invoiceActions(el, () => VIEWS.bills(el));
};
function invoiceActions(el, refresh) {
  $$('[data-ex]', el).forEach(b => b.onclick = () => busy(b, async () => { const r = await POST('agents/v1/billing/explain', { invoice_id: b.dataset.ex }); $('#bx', el).innerHTML = `<div class="card"><div class="card-head"><h3>${ic('sparkle')} Bill explanation - ${b.dataset.ex}</h3><span class="pill good">${ic('check')} Verified against invoice</span></div>${aiBox(r.reply)}</div>`; }));
  $$('[data-pdf]', el).forEach(b => b.onclick = async () => { const r = await api('GET', `billing/v1/invoices/${b.dataset.pdf}/pdf`, null, { raw: true }); if (r.ok) window.open(URL.createObjectURL(await r.blob())); });
  $$('[data-pay]', el).forEach(b => b.onclick = () => modal('Pay invoice ' + b.dataset.pay, `<p class="muted">Mock payment - no real money moves.</p><label class="f">Amount</label><input class="input mb" id="amt" value="${b.dataset.due}"><label class="f">Method</label><select class="input mb" id="mth"><option value="upi">UPI</option><option value="card">Card</option><option value="cash">Cash</option><option value="insurance">Insurance</option></select><button class="btn lg" id="pp" style="width:100%;justify-content:center">${ic('card')} Pay now</button>`, { onMount: (m, close) => $('#pp', m).onclick = e => busy(e.currentTarget, async () => { await POST(`billing/v1/invoices/${b.dataset.pay}/payments`, { amount: +$('#amt', m).value, method: $('#mth', m).value }); close(); toast('Payment received - thank you', 'good'); refresh(); }) }));
}
VIEWS.profile = async el => {
  const [p, pref] = await Promise.all([GET(`patient/v1/patients/${S.user.patient_id}`), GET('agents/v1/preferences')]);
  el.innerHTML = `<div class="grid g2"><div class="card"><div class="card-head"><h3>${ic('user')} Contact details</h3><span class="small muted">Every change is audited</span></div>
    <dl class="kv mb"><dt>Patient ID</dt><dd>${p.id}</dd><dt>Name</dt><dd>${esc(p.name)}</dd><dt>Date of birth</dt><dd>${p.dob}</dd><dt>Blood group</dt><dd>${esc(p.blood_group || '-')}</dd></dl>
    <form id="pf" class="grid g2"><div><label class="f">Mobile</label><input class="input" name="phone" value="${esc(p.phone)}"></div><div><label class="f">Email</label><input class="input" name="email" value="${esc(p.email || '')}"></div>
    <div style="grid-column:1/-1"><label class="f">Address</label><input class="input" name="address" value="${esc(p.address || '')}"></div><div><label class="f">Insurance provider</label><input class="input" name="insurance_provider" value="${esc(p.insurance_provider || '')}"></div><div><label class="f">Policy number</label><input class="input" name="insurance_id" value="${esc(p.insurance_id || '')}"></div>
    <div style="grid-column:1/-1"><button class="btn">${ic('check')} Save changes</button></div></form></div>
  <div class="card"><div class="card-head"><h3>${ic('shield')} Privacy &amp; assistant memory</h3></div><p class="small muted">The assistant only remembers non-clinical preferences, and only with your consent. Clinical information is never stored in assistant memory.</p>
    <form id="mf" class="grid"><label class="row small"><input type="checkbox" name="consent" ${pref.consent ? 'checked' : ''}> Allow the assistant to remember my preferences</label>
    <div class="grid g2"><div><label class="f">Language</label><select class="input" name="language">${['English', 'Hindi', 'Tamil', 'Malayalam', 'Kannada'].map(l => `<option ${pref.language === l ? 'selected' : ''}>${l}</option>`).join('')}</select></div><div><label class="f">Reminder channel</label><select class="input" name="reminder_channel"><option value="sms">SMS</option><option value="email" ${pref.reminder_channel === 'email' ? 'selected' : ''}>Email</option></select></div></div>
    <button class="btn ghost">Save preferences</button></form>
    <div class="alert-banner info mt">${ic('lock')}<div class="small">Consent recorded ${fmtD(p.consent_at)} for treatment${p.consent_data ? ' and data processing' : ''}. Only staff involved in your care can see your records, and every access is logged.</div></div></div></div>`;
  $('#pf').onsubmit = async e => { e.preventDefault(); await PUT(`patient/v1/patients/${p.id}`, form(e.target)); toast('Details updated', 'good'); };
  $('#mf').onsubmit = async e => { e.preventDefault(); const f = form(e.target); await PUT('agents/v1/preferences', { ...f, consent: !!f.consent }); toast('Preferences saved', 'good'); };
};

/* ================================================================== RECEPTION */
VIEWS.frontdesk = async el => {
  await loadDirectory();
  const [appts, st] = await Promise.all([GET(`appointment/v1/appointments?date=${today()}`), GET('appointment/v1/stats')]);
  el.innerHTML = `<div class="grid g4">${kpi('Appointments today', st.total, `${st.by_status.booked || 0} still to arrive`, 'calendar', 0)}${kpi('Waiting now', st.waiting_now, 'checked in', 'users', 3)}${kpi('Avg OPD wait', st.avg_wait_min + ' min', 'check-in to consultation', 'clock', 1)}${kpi('Waiting list', st.waitlist, 'patients wanting a slot', 'inbox', 4)}</div>
  <div class="card mt"><div class="card-head"><h3>${ic('calendar')} Today's appointments</h3><div class="row"><button class="btn ghost sm" id="walk">${ic('plus')} Walk-in</button><a class="btn sm" href="#/portal/register">${ic('user')} Register patient</a></div></div>
  ${tbl(['Time', 'ID', 'Patient', 'Department', 'Doctor', 'Channel', 'Status', ''], appts.map(a => [`<b>${a.slot_start.slice(11)}</b>`, a.id, a.patient_id, deptName(a.department_id), esc(a.doctor_name || '-'), `<span class="pill">${a.channel}</span>`, statusPill(a.status),
    a.status === 'booked' ? `<div class="row"><button class="btn sm" data-ci="${a.id}">Check in</button><button class="btn ghost sm" data-ns="${a.id}">No-show</button></div>` : '']), 'No appointments today')}</div>`;
  $$('[data-ci]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST(`appointment/v1/appointments/${b.dataset.ci}/checkin`); toast('Checked in - encounter opened for the doctor', 'good'); VIEWS.frontdesk(el); }));
  $$('[data-ns]', el).forEach(b => b.onclick = () => busy(b, async () => { await POST(`appointment/v1/appointments/${b.dataset.ns}/noshow`); VIEWS.frontdesk(el); }));
  $('#walk').onclick = () => modal('Walk-in patient', `<form id="wf" class="grid"><div><label class="f">Patient ID</label><input class="input" name="patient_id" required placeholder="P-1001"></div><div><label class="f">Department</label><select class="input" name="department_id">${S.depts.map(d => `<option value="${d.id}">${esc(d.name)}</option>`).join('')}</select></div><div><label class="f">Reason</label><input class="input" name="reason"></div><button class="btn">Check in walk-in</button></form>`, { onMount: (m, close) => $('#wf', m).onsubmit = async e => { e.preventDefault(); const a = await POST('appointment/v1/appointments/walkin', form(e.target)); close(); toast(`Walk-in ${a.id} checked in`, 'good'); VIEWS.frontdesk(el); } });
};
VIEWS.register = async el => {
  el.innerHTML = `<div class="card" style="max-width:860px"><div class="card-head"><h3>${ic('user')} Register a new patient</h3><span class="small muted">Duplicate check on name + date of birth + phone</span></div>
  <form id="rf" class="grid g3"><div><label class="f">First name *</label><input class="input" name="first_name" required></div><div><label class="f">Last name *</label><input class="input" name="last_name" required></div><div><label class="f">Date of birth *</label><input class="input" type="date" name="dob" required></div>
  <div><label class="f">Gender</label><select class="input" name="gender"><option>female</option><option>male</option><option>other</option></select></div><div><label class="f">Mobile *</label><input class="input" name="phone" required></div><div><label class="f">Email</label><input class="input" type="email" name="email"></div>
  <div style="grid-column:span 2"><label class="f">Address</label><input class="input" name="address"></div><div><label class="f">Blood group</label><select class="input" name="blood_group"><option></option>${['A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-'].map(b => `<option>${b}</option>`).join('')}</select></div>
  <div><label class="f">Insurance provider</label><select class="input" name="insurance_provider"><option value="">None / self-pay</option><option>CareShield (mock)</option><option>MediSure (mock)</option><option>HealthFirst (mock)</option></select></div><div><label class="f">Policy number</label><input class="input" name="insurance_id"></div><div><label class="f">Emergency contact</label><input class="input" name="emergency_contact"></div>
  <label class="small row" style="grid-column:1/-1"><input type="checkbox" name="consent_treatment" checked> Consent to treatment</label><label class="small row" style="grid-column:1/-1;margin-top:-10px"><input type="checkbox" name="consent_data" checked> Consent to data processing (privacy policy explained)</label>
  <div style="grid-column:1/-1"><button class="btn lg">${ic('check')} Register patient</button></div></form><div id="rout" class="mt"></div></div>`;
  $('#rf').onsubmit = async e => {
    e.preventDefault(); const f = form(e.target); f.consent_treatment = !!f.consent_treatment; f.consent_data = !!f.consent_data; Object.keys(f).forEach(k => f[k] === '' && delete f[k]);
    try { const p = await POST('patient/v1/patients', f, { quiet: true }); $('#rout').innerHTML = `<div class="alert-banner good">${ic('check')}<div><b>Registered ${esc(p.name)} as ${p.id}.</b> A welcome SMS has been queued. <a href="#/portal/bookfor">Book an appointment</a></div></div>`; e.target.reset(); }
    catch (err) { $('#rout').innerHTML = `<div class="alert-banner warn">${ic('alert')}<div>${esc(err.message)}</div></div>`; }
  };
};
VIEWS.patients = async el => {
  el.innerHTML = `<div class="card"><div class="row mb"><input class="input grow" id="q" placeholder="Search patients by name, phone or ID"><button class="btn" id="go">${ic('search')} Search</button></div><div id="res"></div></div>`;
  const go = async () => { const r = await GET(`patient/v1/patients?q=${encodeURIComponent($('#q').value)}&size=25`); $('#res').innerHTML = `<div class="small muted mb">${r.total} patient(s) &middot; search is audited</div>` + tbl(['ID', 'Name', 'DOB', 'Gender', 'Phone', 'Insurance'], r.items.map(p => [p.id, `<b>${esc(p.name)}</b>`, p.dob, p.gender, esc(p.phone || '-'), esc(p.insurance_provider || 'Self-pay')])); };
  $('#go').onclick = go; $('#q').onkeydown = e => e.key === 'Enter' && go(); go();
};
