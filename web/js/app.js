/* INSAF web app — vanilla JS, no build step.
   Every status, number and event rendered here comes from the API (no fabricated data).

   The UI follows ONE journey of six numbered steps (see journeyStep()):
     1 Describe the problem (or pick a sample case)   2 Upload documents (optional)
     3 The agent works (plan + live progress)          4 Answer the agent's questions
     5 Review and APPROVE (human approval required)    6 Download the PDF report
   The case page always shows the stepper, then ONE "step card" with the single main action for the
   current step, then the case details (tabs) and, collapsed, the technical agent plan + event log.

   Section map (search for the "// ----" headers):
     API ............ api()/post()/put(): fetch wrapper; errors carry the server's bilingual detail.{en,ar}
     chrome ......... applyLang() (AR = RTL), renderSys() (engine status from /api/health)
     router ......... route(): #/new (start) | #/dashboard | #/case/<id> | #/try/<scenario>
     journey ........ journeyStep(), stepper(): the 6 user steps and which one is current
     start page ..... viewNew(): steps 1–2, narrative + file upload -> POST /api/cases; "Try sample case S01"
     my cases ....... viewDashboard(): /api/cases, sample scenarios, /api/stats
     case workspace . viewCase(): polls GET /api/cases/<id> every 900 ms; re-renders only when the
                      signature (status|events|running|updated_at) changes
     step cards ..... stepCard(): the main card for the current step (agent running / questions /
                      approval / report)
     clarification .. renderQuestions()/wireQuestions(): POST /answers (provided | not_available)
     approval ....... approvalStep(): draft editor + 3 confirmations; Approve sends {content_hash:
                      c.current_hash, confirm:true}. The SERVER decides (haqak/approval.py) — the
                      disabled button is only a convenience, never the security control.
     details tabs ... tabEvidence()/tabChecklist()/tabTimeline()/tabRefs()/tabDraft()
   Shared state lives in S (current case, poll timer, selected tab/document/fact, open panels). */
(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let lang = localStorage.getItem("haqak_lang") || "ar";
const t = (k) => k.split(".").reduce((o, p) => (o || {})[p], I18N[lang]) ?? k;
const S = { health: null, case: null, poll: null, tab: "evidence", docSel: null, factSel: null, files: [], lastSig: "",
            techOpen: false, optsOpen: false };

// ------------------------------------------------------------------ API
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const ct = res.headers.get("content-type") || "";
  const body = ct.includes("json") ? await res.json() : await res.text();
  if (!res.ok) {
    const d = body && body.detail;
    const msg = d && (d[lang] || d.en) ? (d[lang] || d.en) : (Array.isArray(d) ? d.map(x => x.msg).join("; ") : `${res.status}`);
    throw Object.assign(new Error(msg), { status: res.status });
  }
  return body;
}
const post = (p, data) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });
const put = (p, data) => api(p, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });

function toast(msg, kind = "info") {
  const el = $("#toast");
  el.innerHTML = `<div class="toast alert alert-${kind === "error" ? "error" : kind === "warn" ? "warn" : "info"}" role="status">${esc(msg)}</div>`;
  clearTimeout(toast._t); toast._t = setTimeout(() => (el.innerHTML = ""), 5200);
}

// ------------------------------------------------------------------ chrome
function applyLang() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  $("#langBtn").textContent = t("lang");
  $("#nav").innerHTML = `<a href="#/new" data-r="new">${t("nav_new")}</a><a href="#/scan" data-r="scan">${t("nav_scan")}</a><a href="#/ask" data-r="ask">${t("nav_ask")}</a><a href="#/dashboard" data-r="dashboard">${t("nav_dash")}</a>`;
  renderSys();
}
function renderSys() {
  const h = S.health; if (!h) return;
  const ai = h.llm.mode && h.llm.mode !== "offline";
  $("#sys").innerHTML = `<span class="dot ${ai ? "ok" : ""}"></span>${ai ? esc(t("sys_ai") + " · " + h.llm.mode + " · " + h.llm.model) : t("sys_offline")}`;
  $("#sys").title = `${h.llm.reason || ""} · OCR ${h.ocr ? "✓" : "×"} · ${h.kb_chunks} ${t("sys_kb")}`;
}
$("#langBtn").onclick = () => { lang = lang === "ar" ? "en" : "ar"; localStorage.setItem("haqak_lang", lang); applyLang(); S.lastSig = ""; route(); };

// ------------------------------------------------------------------ router
function stopPoll() { if (S.poll) { clearInterval(S.poll); S.poll = null; } }
async function route() {
  stopPoll();
  const tok = (S.routeTok = (S.routeTok || 0) + 1);  // a slower, older view must never overwrite a newer one
  const h = location.hash || "#/new";
  $$("#nav a").forEach(a => a.classList.toggle("on", h.startsWith("#/" + a.dataset.r)));
  const m = h.match(/^#\/case\/([\w-]+)/), tr = h.match(/^#\/try\/(S\d+)/);
  try {
    if (tr) return await trySample(tr[1]);
    if (m) return await viewCase(m[1], tok);
    if (h.startsWith("#/dashboard")) return await viewDashboard(tok);
    if (h.startsWith("#/scan")) return viewScan();
    if (h.startsWith("#/ask")) return viewAsk();
    return viewNew();
  } catch (e) { $("#view").innerHTML = `<div class="alert alert-error">${esc(e.message)}</div>`; }
}
window.addEventListener("hashchange", () => { S.lastSig = ""; route(); });

// Load a fictional sample scenario and open it (used by "Try sample case S01").
async function startSample(sid, btn) {
  if (btn) { btn.disabled = true; btn.dataset.label = btn.innerHTML; btn.textContent = t("starting"); }
  try { const c = await post(`/api/demo/scenarios/${sid}`); location.hash = `#/case/${c.id}`; }
  catch (e) { toast(e.message, "error"); if (btn) { btn.disabled = false; btn.innerHTML = btn.dataset.label; } }
}
async function trySample(sid) {  // #/try/S01 — replace the URL so a reload never creates a second case
  $("#view").innerHTML = `<p class="muted">${t("starting")}</p>`;
  const c = await post(`/api/demo/scenarios/${sid}`);
  location.replace(`#/case/${c.id}`);
}

// ------------------------------------------------------------------ journey (the 6 user steps)
const pill = (st) => `<span class="pill st-${esc(st)}">${esc(t("status." + st))}</span>`;
/** Which of the 6 steps the user is on for this case (1-based), and whether it is finished. */
function journeyStep(c) {
  if (!c) return { cur: 1, done: false };
  switch (c.status) {
    case "needs_input": return { cur: 4, done: false };
    case "awaiting_approval": case "returned_for_edit": return { cur: 5, done: false };
    case "approved": return { cur: 6, done: false };
    case "report_ready": return { cur: 6, done: true };
    default: return { cur: 3, done: false };  // draft / running / failed
  }
}
function stepper(cur, allDone = false, notes = {}) {
  return `<ol class="journey" aria-label="${esc(t("journey_aria"))}">${t("journey").map((s, i) => {
    const n = i + 1, st = allDone || n < cur ? "done" : n === cur ? "current" : "todo";
    return `<li class="jstep ${st} ${n === 5 ? "gate" : ""}" ${st === "current" ? 'aria-current="step"' : ""}>
      <span class="b">${st === "done" ? "✓" : n}</span>
      <span class="jt">${esc(s.t)}</span>
      <span class="jh">${esc(notes[n] || (st === "current" ? t("you_are_here") : s.h))}</span></li>`;
  }).join("")}</ol>`;
}

// ------------------------------------------------------------------ start page (steps 1–2)
function viewNew() {
  S.files = [];
  const j = t("journey");
  $("#view").innerHTML = `
  <div class="page-head"><div class="grow"><h1>${t("new_title")}</h1><div class="muted">${t("new_sub")}</div></div></div>
  ${stepper(1)}
  <div class="judge-box">
    <div class="grow"><b>${t("judge_title")}</b><div class="small">${t("judge_text")}</div></div>
    <button class="btn btn-gold btn-lg" id="tryS01" type="button">▶ ${t("try_s01")}</button>
  </div>
  <div class="card card-pad start-card">
    <div class="step-h"><span class="num-badge">1</span><div><h2>${esc(j[0].t)}</h2><div class="muted small">${t("s1_help")}</div></div></div>
    <label class="sr-only" for="nar">${esc(j[0].t)}</label>
    <textarea id="nar" class="big" dir="auto" maxlength="6000" placeholder="${esc(t("ph"))}"></textarea>
    <div class="step-h" style="margin-top:22px"><span class="num-badge">2</span><div><h2>${esc(j[1].t)} <span class="opt">${t("optional")}</span></h2><div class="muted small">${t("s2_help")}</div></div></div>
    <div id="drop" class="drop" tabindex="0" role="button">
      <div style="font-weight:600">${t("drop")}</div><div class="muted small">${t("drop_hint")}</div>
      <input id="fileIn" type="file" accept=".pdf,.png,.jpg,.jpeg" multiple hidden>
    </div>
    <div id="chips" style="margin-top:8px"></div>
    <div id="err"></div>
    <div class="main-action">
      <button id="go" class="btn btn-primary btn-lg" type="button">${t("start")} →</button>
      <span class="muted small">${t("start_help")}</span>
    </div>
    <p class="muted tiny" style="margin:14px 0 0">🔒 ${t("privacy_note")}</p>
  </div>`;
  $("#tryS01").onclick = (e) => startSample("S01", e.currentTarget);
  const drop = $("#drop"), fin = $("#fileIn");
  const chips = () => $("#chips").innerHTML = S.files.map((f, i) => `<span class="file-chip"><span class="ltr">${esc(f.name)}</span> <span class="muted tiny">${Math.ceil(f.size / 1024)} KB</span><button data-rm="${i}" aria-label="remove">×</button></span>`).join("");
  const add = (list) => { for (const f of list) if (S.files.length < 8) S.files.push(f); chips(); };
  drop.onclick = () => fin.click();
  drop.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") fin.click(); };
  fin.onchange = () => add(fin.files);
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); add(e.dataTransfer.files); };
  $("#chips").onclick = (e) => { if (e.target.dataset.rm) { S.files.splice(+e.target.dataset.rm, 1); chips(); } };
  $("#go").onclick = async () => {
    const nar = $("#nar").value.trim();
    $("#err").innerHTML = "";
    const fd = new FormData(); fd.append("narrative", nar); S.files.forEach(f => fd.append("files", f));
    $("#go").disabled = true; $("#go").textContent = t("starting");
    try { const c = await api("/api/cases", { method: "POST", body: fd }); location.hash = `#/case/${c.id}`; }
    catch (e) { $("#err").innerHTML = `<div class="alert alert-error" style="margin-top:12px">${esc(e.message)}</div>`; $("#go").disabled = false; $("#go").textContent = t("start") + " →"; }
  };
}

// ------------------------------------------------------------------ my cases
async function viewDashboard(tok) {
  $("#view").innerHTML = `<p class="muted">${t("loading")}</p>`;
  const [stats, cases, scen] = await Promise.all([api("/api/stats"), api("/api/cases"), api("/api/demo/scenarios")]);
  if (tok !== S.routeTok) return;
  const fmt = (d) => d ? new Date(d).toLocaleString(lang === "ar" ? "ar-JO" : "en-GB", { dateStyle: "medium", timeStyle: "short" }) : "";
  const next = (c) => { const j = journeyStep(c); return `${t("step_word")} ${j.cur}/6 · ${esc(t("journey")[j.cur - 1].t)}`; };
  $("#view").innerHTML = `
  <div class="page-head"><div class="grow"><h1>${t("dash_title")}</h1><div class="muted small">${t("dash_sub")}</div></div>
    <button class="btn btn-gold" id="tryS01" type="button">▶ ${t("try_s01")}</button>
    <a class="btn btn-primary" href="#/new">＋ ${t("new_case")}</a></div>
  ${trackerBlock(cases)}
  <div class="card">
    ${cases.length ? cases.map(c => `<a class="case-row" href="#/case/${esc(c.id)}">
        <span class="id ltr">${esc(c.id)}${c.demo_data ? ` <span class="chip pv-user_provided">${t("sample")}</span>` : ""}</span>
        <span class="nar" dir="auto">${esc(c.title || c.narrative)}${c.owed && +c.owed > 0 ? `<span class="mini owed num">${esc(c.owed)} JOD</span>` : ""}${c.strength != null ? `<span class="mini num">${c.strength}%</span>` : ""}</span>
        <span>${pill(c.status)}<div class="tiny muted">${next(c)}</div></span><span class="muted tiny">${esc(fmt(c.updated_at))}</span></a>`).join("")
      : `<div class="empty">${t("no_cases")}</div>`}
  </div>
  <details class="card fold" style="margin-top:18px" ${cases.length ? "" : "open"}>
    <summary><b>${t("demo_title")}</b> <span class="muted small">· ${t("demo_note")}</span></summary>
    <div class="scen-list">${scen.map(s => `<div class="scenario">
      <span class="chip pv-document_extracted ltr">${esc(s.id)}</span>
      <span class="t" dir="auto">${esc(lang === "ar" ? s.title_ar : s.title_en)}</span>
      <span class="tiny muted">${s.language.toUpperCase()} · ${s.documents.length} 📄</span>
      <button class="btn btn-ghost btn-sm" data-scen="${esc(s.id)}" type="button">${t("load")}</button></div>`).join("")}</div>
  </details>
  <div class="stat-strip" aria-label="${esc(t("activity"))}"><span class="muted small">${t("activity")}:</span>
    ${[["st_cases", stats.cases], ["st_docs", stats.documents], ["st_tools", stats.tool_calls], ["st_gaps", stats.gaps_found], ["st_reports", stats.reports]]
      .map(([k, v]) => `<span class="stat"><b class="v num">${v}</b> <span class="l">${t(k)}</span></span>`).join("")}
  </div>`;
  $("#tryS01").onclick = (e) => startSample("S01", e.currentTarget);
  $$("[data-scen]").forEach(b => b.onclick = () => startSample(b.dataset.scen, b));
}

function trackerBlock(cases) {
  const fu = cases.filter(c => c.followup);
  if (!fu.length) return "";
  const fmt = (d) => d ? d.split("-").reverse().join("/") : "";
  return `<section class="tracker"><div class="rcard-h">${icon("followup")} ${t("tr_title")} <span class="muted small" style="font-weight:400">· ${t("tr_sub")}</span></div>
    <div class="tr-list">${fu.map(c => { const f = c.followup;
      const st = f.escalation ? ["esc", t("tr_esc")] : f.submitted_to === "cbj" ? ["cbj", t("tr_cbj")] : f.deadline_passed ? ["over", t("tr_over")] : ["wait", `<b class="num">${f.days_left}</b> ${t("tr_days")}`];
      const pct = f.deadline ? Math.max(0, Math.min(100, Math.round(100 * f.days_since / 30))) : 0;
      return `<a class="tr-item s-${st[0]}" href="#/case/${esc(c.id)}"><div class="row"><span class="ltr small">${esc(f.reference || c.id)}</span><span class="grow"></span><span class="tr-st">${st[1]}</span></div>
        <div class="nar small" dir="auto">${esc(c.title || c.narrative)}</div>${f.deadline ? `<div class="fu-bar"><i style="width:${pct}%"></i></div><div class="tiny muted num">${fmt(f.submitted_on)} → ${fmt(f.deadline)}</div>` : ""}</a>`; }).join("")}</div></section>`;
}

// ------------------------------------------------------------------ scan a statement (no case)
function viewScan() {
  S.scanFiles = [];
  $("#view").innerHTML = `<div class="tool-hero"><span class="mi">${icon("auditor")}</span><div><h1>${t("sc_title")}</h1><p class="muted">${t("sc_sub")}</p></div></div>
    <div class="card card-pad"><div id="sdrop" class="drop" tabindex="0" role="button"><div style="font-weight:600">${t("drop")}</div><div class="muted small">${t("drop_hint")}</div>
      <input id="sfile" type="file" accept=".pdf,.png,.jpg,.jpeg" multiple hidden></div><div id="schips" style="margin-top:8px"></div>
      <div class="main-action"><button class="btn btn-primary btn-lg" id="sgo" type="button">${t("sc_go")}</button><button class="btn btn-ghost" id="ssample" type="button">${t("sc_sample")}</button></div></div>
    <div id="sres"></div>`;
  const drop = $("#sdrop"), fin = $("#sfile");
  const chips = () => $("#schips").innerHTML = S.scanFiles.map((f, i) => `<span class="file-chip"><span class="ltr">${esc(f.name)}</span><button data-rm="${i}" aria-label="remove">×</button></span>`).join("");
  const add = (l) => { for (const f of l) if (S.scanFiles.length < 4) S.scanFiles.push(f); chips(); };
  drop.onclick = () => fin.click(); fin.onchange = () => add(fin.files);
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); }; drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); add(e.dataTransfer.files); };
  $("#schips").onclick = (e) => { if (e.target.dataset.rm) { S.scanFiles.splice(+e.target.dataset.rm, 1); chips(); } };
  const run = async (sample) => {
    $("#sres").innerHTML = `<div class="card card-pad muted" style="margin-top:16px">${t("sc_running")}</div>`;
    try {
      let r;
      if (sample) { r = await post("/api/scan/sample"); }
      else { const fd = new FormData(); S.scanFiles.forEach(f => fd.append("files", f)); r = await api("/api/scan", { method: "POST", body: fd }); }
      S.scanSample = !!sample; S.scan = r; renderScan(r);
    } catch (e) { $("#sres").innerHTML = `<div class="alert alert-error" style="margin-top:16px">${esc(e.message)}</div>`; }
  };
  $("#sgo").onclick = () => run(false); $("#ssample").onclick = () => run(true);
}
function renderScan(r) {
  const L = lang === "ar" ? "ar" : "en", a = r.audit;
  $("#sres").innerHTML = `<div class="scan-res">
    <div class="card rcard owed">${a.items.length ? `<div class="rcard-h">${icon("coins")} ${t("sc_found")}</div><div class="big-num num">${esc(a.total_owed)} <span>${esc(a.currency)}</span></div>
      <div class="owed-items">${a.items.map(i => `<div class="owed-it"><div class="row"><b class="grow">${esc(i["title_" + L])}</b><span class="owed-v num">${esc(i.owed)} ${esc(i.currency)}</span></div>
        <div class="tiny muted num" dir="auto">${esc(i["calculation_" + L])}</div>${i.proof.map(p => `<div class="tiny ltr row-proof">${esc(p.snippet)}</div>`).join("")}</div>`).join("")}</div>
      <div class="main-action"><button class="btn btn-primary btn-lg" id="sstart" type="button">${t("sc_start")}</button></div>`
      : `<div class="rcard-h">${icon("check")} ${t("sc_none")}</div>`}
      <p class="tiny muted" style="margin:10px 0 0">${icon("privacy")} ${t("sc_not_stored")}</p></div>
    <div class="card card-pad"><div class="rcard-h">${t("sc_docs")}</div>${r.documents.map(d => `<div class="small"><span class="ltr">${esc(d.filename)}</span> · <span class="chip pv-document_extracted">${esc(d.doc_type)}</span> ${d.methods.includes("ocr") ? `<span class="chip ev-uncertain">OCR</span>` : ""}</div>`).join("")}
      <div class="rcard-h" style="margin-top:14px">${t("sc_fees")} <span class="muted small">· ${r.fees_found.length}</span></div>
      ${r.fees_found.map(f => `<div class="fee-row"><span class="ltr small grow">${esc(f.row || f.value)}</span><b class="num">${esc(f.amount)}</b></div>`).join("") || `<div class="muted">—</div>`}
    </div></div>`;
  $("#sstart") && ($("#sstart").onclick = async (e) => {
    const b = e.currentTarget; b.disabled = true; b.textContent = t("starting");
    try {
      const fd = new FormData(); fd.append("narrative", r.suggested_narrative[L] || r.suggested_narrative.en);
      if (S.scanSample) { for (const n of ["01_card_statement_fictional.pdf", "02_card_terms_fictional.pdf"]) { const blob = await (await fetch(`/api/demo/sample-docs/${n}`)).blob(); fd.append("files", new File([blob], n, { type: "application/pdf" })); } }
      else S.scanFiles.forEach(f => fd.append("files", f));
      const c = await api("/api/cases", { method: "POST", body: fd }); location.hash = `#/case/${c.id}`;
    } catch (er) { toast(er.message, "error"); b.disabled = false; b.textContent = t("sc_start"); }
  });
}

// ------------------------------------------------------------------ ask about your rights
function viewAsk() {
  S.askLog = S.askLog || [];
  $("#view").innerHTML = `<div class="tool-hero"><span class="mi">${icon("regulations")}</span><div><h1>${t("ask_title")}</h1><p class="muted">${t("ask_sub")}</p></div></div>
    <div class="card card-pad"><div class="ask-row"><input class="field" id="askq" dir="auto" maxlength="600" placeholder="${esc(t("ask_ph"))}"><button class="btn btn-primary" id="askgo" type="button">${t("ask_go")}</button></div>
      <div class="ask-sugg">${t("ask_q").map(q => `<button class="chip-btn" type="button" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div></div>
    <div id="asklog"></div>`;
  const draw = () => $("#asklog").innerHTML = S.askLog.slice().reverse().map(x => `<div class="card ask-a ${x.r.answered ? "" : "no"}">
      <div class="ask-q" dir="auto">${esc(x.q)}</div>
      <div class="ask-ans" dir="auto">${x.r.answered ? "" : `<span class="chip ev-missing">${t("ask_no")}</span> `}${esc(x.r.answer)}</div>
      ${x.r.quote ? `<blockquote class="ltr">${esc(x.r.quote)}…</blockquote>` : ""}
      ${(x.r.sources || []).length ? `<div class="ask-src"><b class="small">${t("ask_src")}</b>${x.r.sources.map(s => `<div class="src ${(x.r.citations || []).includes(s.id) ? "cited" : ""}">${icon("source")}<span class="grow small">${esc(s.title)} · <span class="ltr">${esc(s.locator)}</span></span><a class="small" href="${esc(s.url)}" target="_blank" rel="noopener">${t("ask_open")}</a></div>`).join("")}</div>` : ""}
      <div class="tiny muted">${t("ask_engine")}: ${esc(x.r.engine)}</div></div>`).join("");
  const go = async (q) => {
    q = (q || $("#askq").value).trim(); if (!q) return;
    $("#askgo").disabled = true;
    try { const r = await post("/api/ask", { question: q }); S.askLog.push({ q, r }); $("#askq").value = ""; draw(); }
    catch (e) { toast(e.message, "error"); } finally { $("#askgo").disabled = false; }
  };
  $("#askgo").onclick = () => go(); $("#askq").onkeydown = (e) => { if (e.key === "Enter") go(); };
  $$("[data-q]").forEach(b => b.onclick = () => go(b.dataset.q));
  draw();
}

// ------------------------------------------------------------------ case workspace
async function viewCase(id, tok) {
  if (!S.agents) { try { S.agents = await api("/api/agents"); } catch (e) { S.agents = []; } }
  const c = await api(`/api/cases/${id}`);
  if (tok !== S.routeTok) return;
  if (!S.case || S.case.id !== id) { S.tab = "debate"; S.factSel = null; S.page = 1; }
  S.case = c;
  if (!S.docSel || !c.documents.find(d => d.id === S.docSel)) S.docSel = c.documents[0]?.id || null;
  renderCase(true);
  S.poll = setInterval(async () => {
    if (!S.case || S.case.id !== id) return stopPoll();
    try {
      const n = await api(`/api/cases/${id}`);
      const sig = `${n.status}|${n.events.length}|${n.running}|${n.updated_at}`;
      if (sig !== S.lastSig) { S.case = n; renderCase(false); }
    } catch (e) { /* transient: keep polling */ }
  }, 900);
}

function renderCase(first) {
  const c = S.case; S.lastSig = `${c.status}|${c.events.length}|${c.running}|${c.updated_at}`;
  const editing = document.activeElement && ["TEXTAREA", "INPUT"].includes(document.activeElement.tagName) && $("#main")?.contains(document.activeElement);
  const j = journeyStep(c);
  const notes = { 2: c.documents.length ? `${c.documents.length} ${t("docs_word")}` : t("no_docs_short") };
  if (j.cur > 4 && !(c.answers && Object.keys(c.answers).length)) notes[4] = t("no_questions");
  const canOpts = !c.running && c.status !== "report_ready";
  const head = `
  <div class="ws-head">
    <a href="#/dashboard" class="btn btn-ghost btn-sm" aria-label="${esc(t("nav_dash"))}">${lang === "ar" ? "→" : "←"}</a>
    <h1 class="ltr">${esc(c.id)}</h1>${pill(c.status)}${c.demo_data ? `<span class="chip pv-user_provided">${t("sample")} · ${t("fictional")}</span>` : ""}
    <span class="grow"></span>
    ${!c.running ? `<details class="opts" id="opts" ${S.optsOpen ? "open" : ""}><summary class="btn btn-ghost btn-sm">⋯ ${t("options")}</summary>
      <div class="opts-menu">
        ${canOpts ? `<label class="opt-item">＋ ${t("add_docs")}<input type="file" id="addDocs" accept=".pdf,.png,.jpg,.jpeg" multiple hidden></label>` : ""}
        ${canOpts && !["draft", "failed"].includes(c.status) ? `<button class="opt-item" id="rerun" type="button">↻ ${t("rerun")}</button>` : ""}
        <button class="opt-item danger" id="del" type="button">🗑 ${t("del")}</button>
      </div></details>` : ""}
  </div>
  ${stepper(j.cur, j.done, notes)}`;
  if (first || !$("#ws") || !editing) {
    $("#view").innerHTML = `${head}<div id="ws"><div id="main"></div>
      <details class="card tech" id="tech" ${S.techOpen ? "open" : ""}>
        <summary><span class="section-title" style="margin:0">⚙ ${t("tech_title")}</span><span class="muted small">${t("tech_sub")}</span></summary>
        <div class="exec" id="exec">${renderExec(c)}</div></details></div>`;
    renderMain();
    wireHead();
  } else {
    $("#exec").innerHTML = renderExec(c); // never wipe a field the user is typing in
  }
}

function wireHead() {
  const c = S.case;
  $("#opts") && $("#opts").addEventListener("toggle", (e) => { S.optsOpen = e.target.open; });
  $("#tech").addEventListener("toggle", (e) => { S.techOpen = e.target.open; });
  $("#del") && ($("#del").onclick = async () => { if (!confirm(t("confirm_del"))) return; try { await api(`/api/cases/${c.id}`, { method: "DELETE" }); S.optsOpen = false; location.hash = "#/dashboard"; } catch (e) { toast(e.message, "error"); } });
  $("#addDocs") && ($("#addDocs").onchange = async (e) => {
    const fd = new FormData(); [...e.target.files].forEach(f => fd.append("files", f));
    try { S.case = await api(`/api/cases/${c.id}/documents`, { method: "POST", body: fd }); S.optsOpen = false; toast(t("added_rerun")); renderCase(true); } catch (er) { toast(er.message, "error"); }
  });
  $$("#rerun").forEach(b => b.onclick = async () => { try { b.disabled = true; await post(`/api/cases/${c.id}/run`); S.optsOpen = false; S.lastSig = ""; toast("↻ " + t("rerun")); } catch (e) { b.disabled = false; toast(e.message, "error"); } });
}

// Technical panel (collapsed by default): the real plan with tool names, and the full event log.
function renderExec(c) {
  const icon = { done: "✓", running: "…", waiting: "!", failed: "×", pending: "", skipped: "–" };
  const plan = (c.plan || []).map(s => `<div class="plan-step ${esc(s.status)}"><span class="ic">${icon[s.status] ?? ""}</span>
    <div><div><span class="tool">${esc(s.tool)}</span>${s.origin !== "planner" ? `<span class="origin">${esc(s.origin)}</span>` : ""}</div>
    <div class="why">${esc(lang === "ar" ? (s.reason_ar || s.reason) : s.reason)}</div>
    ${s.query ? `<div class="tiny ltr muted">“${esc(s.query)}”</div>` : ""}</div></div>`).join("");
  const log = c.events.map(e => `<div class="log-item ${esc(e.status)}"><span class="d"></span>
    <details><summary>${esc(lang === "ar" ? e.title_ar : e.title_en)}</summary><pre>${esc(JSON.stringify(e.detail, null, 1))}</pre></details>
    <span class="ms num">${e.duration_ms != null ? e.duration_ms + "ms" : ""}</span></div>`).join("");
  return `<div class="exec-cols"><div><div class="small" style="font-weight:700;color:var(--navy);margin:4px 0">${t("plan")} · <span class="num">${(c.plan || []).length}</span></div>${plan || `<div class="muted small">—</div>`}</div>
    <div class="log"><div class="small" style="font-weight:700;color:var(--navy)">${t("log")} · <span class="num">${c.events.length}</span></div>${log}</div></div>`;
}

// ------------------------------------------------------------------ agents board (step 3)
// Drawn only from the real event log: each event carries the agent that wrote it, and
// agent_message events are the hand-overs / objections / rebuttals / verdicts between agents.
const AG = (id) => (S.agents || []).find(a => a.id === id) || { id, en: id, ar: id, icon: "•", role_en: "", role_ar: "" };
const agName = (id) => { const a = AG(id); return lang === "ar" ? a.ar : a.en; };
function msgBubble(e) {
  const d = e.detail || {}, a = AG(d.from || e.agent);
  return `<div class="msg k-${esc(d.kind || "info")} st-${esc(e.status)}"><div class="msg-who"><span class="msg-av">${icon(a.id)}</span>
    <b>${esc(agName(a.id))}</b>${d.to ? ` <span class="msg-to">→ ${esc(agName(d.to))}</span>` : ""}</div>
    <div class="msg-t" dir="auto">${esc(lang === "ar" ? e.title_ar : e.title_en)}</div></div>`;
}
function renderLive(c) {
  const evs = c.events, last = evs[evs.length - 1];
  const plan = c.plan || [];
  const recent = new Set(evs.slice(-4).map(e => e.agent));
  const used = new Set(evs.map(e => e.agent));
  const lastMsg = [...evs].reverse().find(e => e.type === "agent_message");
  const talking = lastMsg ? new Set([lastMsg.detail.from, lastMsg.detail.to]) : new Set();
  const done = plan.filter(s => s.status === "done").length;
  const msgs = evs.filter(e => e.type === "agent_message").slice(-6);
  return `<div class="live board"><div class="row wrap"><div class="grow"><div class="board-h">${t("team_title")}</div>
      <div class="now">${esc(last ? (lang === "ar" ? last.title_ar : last.title_en) : t("live_wait"))}</div></div>
      ${plan.length ? `<span class="live-count"><span class="num">${done}/${plan.length}</span> ${t("steps_done")}</span>` : ""}</div>
    <div class="agents">${(S.agents || []).map(a => `<div class="ag ${talking.has(a.id) || (last && last.agent === a.id) ? "on" : recent.has(a.id) ? "warm" : used.has(a.id) ? "used" : ""}"
        title="${esc(lang === "ar" ? a.role_ar : a.role_en)}"><div class="ag-av">${icon(a.id)}</div><div class="ag-n">${esc(lang === "ar" ? a.ar : a.en)}</div></div>`).join("")}</div>
    <div class="talk"><div class="talk-h">${t("team_talk")}</div>${msgs.length ? msgs.map(msgBubble).join("") : `<div class="muted small">${t("team_idle")}</div>`}</div></div>
    ${plan.length ? `<ol class="prog">${plan.map(s => `<li class="prog-step ${esc(s.status)}"><span class="pi">${{ done: "✓", running: "…", waiting: "!", failed: "×" }[s.status] || ""}</span>
      <span>${esc(t("tools." + s.tool))}${s.origin === "replan" ? ` <span class="origin">${t("replan")}</span>` : ""}</span></li>`).join("")}</ol>` : ""}`;
}

// ------------------------------------------------------------------ results: amount owed + strength
function gauge(score, level) {
  const r = 52, C = 2 * Math.PI * r, off = C * (1 - score / 100);
  return `<svg class="gauge lv-${esc(level)}" viewBox="0 0 130 130" role="img" aria-label="${score}%">
    <circle class="g-bg" cx="65" cy="65" r="${r}"/><circle class="g-fg" cx="65" cy="65" r="${r}" stroke-dasharray="${C.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"/>
    <text x="65" y="74" class="g-txt">${score}%</text></svg>`;
}
function resultsHero(c) {
  const a = c.audit, d = c.debate;
  if (!a && !d) return "";
  const L = lang === "ar" ? "ar" : "en";
  const owed = a ? `<div class="card rcard owed"><div class="rcard-h">${icon("coins")} ${t("owed_title")}</div>
      ${a.items.length ? `<div class="big-num num">${esc(a.total_owed)} <span>${esc(a.currency)}</span></div><div class="muted small">${t("owed_sub")}</div>
      <div class="owed-items">${a.items.map(i => `<div class="owed-it"><div class="row wrap"><b class="grow">${esc(i["title_" + L])}</b><span class="num owed-v">${esc(i.owed)} ${esc(i.currency)}</span></div>
        <div class="tiny muted num" dir="auto">${esc(i["calculation_" + L])}</div>
        <div class="row wrap" style="gap:6px;margin-top:4px">${i.proof.filter(p => p.doc_id).map(p => `<button class="btn btn-ghost btn-sm" data-proof="${esc(p.fact_id)}" type="button">${icon("clip")} ${t("proof")} · <span class="ltr">${esc((p.snippet.match(/\d{1,2}\/\d{1,2}\/\d{4}/) || [""])[0] || p.source)}${p.page ? " · p." + p.page : ""}</span></button>`).join("")}</div></div>`).join("")}</div>`
      : `<div class="muted">${t("owed_none")}</div>`}</div>` : "";
  const prev = d && d.previous_score != null && d.previous_score !== d.score ? d.previous_score : null;
  const strength = d ? `<div class="card rcard strength"><div class="rcard-h">${icon("defender")} ${t("strength_title")}</div>
      <div class="row" style="gap:16px;align-items:center">${gauge(d.score, d.level)}<div><div class="lvl lv-${esc(d.level)}">${esc(d["label_" + L])}</div>
        ${prev != null ? `<div class="trend num">${t("was")} ${prev}% → ${d.score}%</div>` : ""}<div class="muted small">${t("strength_sub")}</div>
        <button class="btn btn-ghost btn-sm" data-goto="debate" type="button" style="margin-top:8px">${t("see_debate")}</button></div></div></div>` : "";
  return `<div class="results">${owed}${strength}</div>`;
}
function wireProof(c) {
  $$("[data-proof]").forEach(b => b.onclick = () => {
    const f = c.facts.find(x => x.id === b.dataset.proof); if (!f) return;
    S.tab = "evidence"; S.docSel = f.doc_id || S.docSel; S.page = f.page || 1; S.factSel = f.id;
    renderMain(); $("#details")?.scrollIntoView({ behavior: "smooth" });
  });
}

// ------------------------------------------------------------------ debate tab
function tabDebate(c) {
  const d = c.debate, L = lang === "ar" ? "ar" : "en";
  const vmark = { rebutted: "✓", fixed: "✓", partial: "!", conceded: "✕" };
  $("#tabBody").innerHTML = `<p class="muted small" style="margin-top:0">${t("debate_intro")}</p>
    <div class="debate">${d.rounds.map(r => `<div class="round">
      <div class="bubble bank"><div class="msg-who"><span class="msg-av">${icon("bank_advocate")}</span><b>${esc(agName("bank_advocate"))}</b>
        <span class="ltr tiny muted">${esc(r.id)}</span>${r.origin === "ai" ? ` <span class="chip pv-ai_interpretation">${t("ai_origin")}</span>` : ""}</div>
        <div dir="auto">${esc(r["objection_" + L])}</div></div>
      ${r["rebuttal_" + L] ? `<div class="bubble def"><div class="msg-who"><span class="msg-av">${icon("defender")}</span><b>${esc(agName("defender"))}</b></div>
        <div dir="auto">${esc(r["rebuttal_" + L])}</div>
        ${r.cited.length ? `<div class="cites"><span class="tiny muted">${t("cited")}:</span> ${r.cited.map(x => `<button type="button" class="chip pv-${x.provenance === "ai_recalculation" ? "ai_interpretation" : esc(x.provenance)} ${c.facts.find(f => f.id === x.id && f.doc_id) ? "clickable" : ""}" ${c.facts.find(f => f.id === x.id && f.doc_id) ? `data-proof="${esc(x.id)}"` : ""} title="${esc(x.label)}"><span class="ltr">${esc(x.id)}</span></button>`).join(" ")}</div>` : ""}
        ${r.rejected_citations && r.rejected_citations.length ? `<div class="tiny" style="color:var(--red)">✗ <span class="ltr">${esc(r.rejected_citations.join(", "))}</span></div>` : ""}</div>` : ""}
      <div class="verdict v-${esc(r.verdict)}"><span class="msg-av">${icon("judge")}</span> <b>${esc(agName("judge"))}:</b> <span class="vm">${vmark[r.verdict]}</span> ${t("v_" + r.verdict)}
        ${["partial", "conceded"].includes(r.verdict) && r["fix_" + L] ? `<span class="fix"> — <b>${t("fix")}:</b> ${esc(r["fix_" + L])}</span>` : ""}</div>
    </div>`).join("")}</div>`;
  wireProof(c);
}

// ------------------------------------------------------------------ step cards
function stepCard(c) {
  const j = journeyStep(c), js = t("journey")[j.cur - 1];
  const wrap = (cls, title, help, body) => `<section class="card step-card ${cls}" id="stepCard">
    <div class="step-card-h"><span class="num-badge">${j.cur}</span><div class="grow"><div class="eyebrow">${t("step_word")} ${j.cur} ${t("of6")}</div>
      <h2>${title}</h2><div class="muted small">${help}</div></div></div>${body}</section>`;
  if (c.status === "failed")
    return wrap("is-error", t("failed_title"), t("failed_note"), `<div class="main-action"><button class="btn btn-primary btn-lg" id="rerun" type="button">↻ ${t("rerun")}</button></div>`);
  if (c.status === "draft" && !c.running)
    return wrap("", t("ready_title"), t("ready_help"), `<div class="main-action"><button class="btn btn-primary btn-lg" id="rerun" type="button">▶ ${t("run_agent")}</button></div>`);
  if (j.cur === 3) return wrap("", esc(js.t), t("s3_help"), renderLive(c));
  if (j.cur === 4) return wrap("is-wait", t("q_title"), t("q_sub"), renderQuestions(c));
  if (j.cur === 5) return approvalStep(c);
  return reportStep(c);
}

function renderMain() {
  const c = S.case, el = $("#main");
  const u = c.understanding;
  const summary = u ? `<div class="understood">
    <div class="row wrap"><span class="eyebrow">${t("understood")}</span><span class="chip pv-document_extracted">${esc(t("issue." + u.issue_type) || u.issue_type)}</span>
      ${u.institution_type && u.institution_type !== "unknown" ? `<span class="chip pv-document_extracted">${esc(u.institution_type)}</span>` : ""}<span class="chip pv-ai_interpretation" title="engine">${esc(u.engine)}</span></div>
    <p dir="auto" style="margin:8px 0 0">${esc(c.narrative)}</p>
    ${c.route ? `<div class="alert alert-info small" style="margin-top:10px"><b>${t("route")}:</b> ${esc(lang === "ar" ? c.route.ar : c.route.en)}
      ${c.route.basis ? ` <span class="chip pv-official_source">${esc(c.route.basis.locator)}</span>` : ""}</div>` : ""}</div>` : "";
  const tabs = c.evidence ? (c.debate ? ["debate"] : []).concat(["evidence", "checklist", "timeline", "refs"]).concat(c.draft ? ["draft"] : []) : [];
  if (!tabs.includes(S.tab)) S.tab = tabs[0] || "evidence";
  const counts = { checklist: c.evidence ? c.evidence.counts.missing + c.evidence.counts.uncertain : 0, refs: c.references.length, timeline: c.timeline.length,
                   evidence: c.facts.length, debate: c.debate ? c.debate.rounds.length : 0 };
  const details = (summary || tabs.length) ? `<section class="details" id="details">
    <h3 class="details-h">${t("details_title")} <span class="muted small">· ${t("details_sub")}</span></h3>
    ${summary}
    ${tabs.length ? `<div class="tabs" role="tablist">${tabs.map(k => `<button class="tab ${S.tab === k ? "on" : ""}" data-tab="${k}" role="tab" type="button">${t("tabs." + k)}${counts[k] ? `<span class="cnt num">${counts[k]}</span>` : ""}</button>`).join("")}</div><div id="tabBody"></div>` : ""}
  </section>` : "";
  const showHero = !c.running && ["needs_input", "awaiting_approval", "returned_for_edit", "approved", "report_ready"].includes(c.status);
  const hero = showHero ? resultsHero(c) : "";
  el.innerHTML = (c.status === "needs_input" ? stepCard(c) + hero : hero + stepCard(c)) + details;
  wireProof(c);
  $$("[data-tab]").forEach(b => b.onclick = () => { S.tab = b.dataset.tab; renderMain(); });
  $$("#stepCard #rerun").forEach(b => b.onclick = async () => { try { b.disabled = true; await post(`/api/cases/${c.id}/run`); S.lastSig = ""; } catch (e) { b.disabled = false; toast(e.message, "error"); } });
  if (c.status === "needs_input") wireQuestions(c);
  if (["awaiting_approval", "returned_for_edit"].includes(c.status)) wireApproval(c);
  if (["approved", "report_ready"].includes(c.status)) { wireReport(c); wireFollowup(c); }
  $$("[data-goto]").forEach(a => a.onclick = (e) => { e.preventDefault(); S.tab = a.dataset.goto; renderMain(); $("#details")?.scrollIntoView({ behavior: "smooth" }); });
  if (!tabs.length) return;
  ({ debate: tabDebate, evidence: tabEvidence, checklist: tabChecklist, timeline: tabTimeline, refs: tabRefs, draft: tabDraft })[S.tab](c);
}

// ------------------------------------------------------------------ clarification (step 4)
function renderQuestions(c) {
  const d = c.debate, L = lang === "ar" ? "ar" : "en";
  const boost = d && d.weak_points.length ? `<div class="boost"><div class="row" style="gap:12px;align-items:center">${gauge(d.score, d.level)}
    <div class="grow"><b>${t("boost_note")}</b><ul>${d.weak_points.map(w => `<li dir="auto">${esc(w["fix_" + L])}</li>`).join("")}</ul></div></div></div>` : "";
  return boost + `${c.questions.map(q => `<div class="q" data-q="${esc(q.id)}"><div class="lbl">${esc(q.id === "scope" ? t("scope_label") : q.label)}
      <span class="chip ev-${esc(q.status)}">${esc(t("ev." + q.status))}</span></div>
      <div class="small" style="margin:4px 0 8px">${esc(lang === "ar" ? q.question_ar : q.question_en)}</div>
      <textarea class="field" rows="2" dir="auto" placeholder="${esc(t("answer_ph"))}"></textarea>
      ${q.id !== "scope" ? `<div class="q-actions"><label><input type="checkbox" class="na"> ${t("na")}</label></div>` : ""}</div>`).join("")}
    <div class="main-action"><button class="btn btn-primary btn-lg" id="sendAns" type="button">${t("cont")} →</button><span class="muted small">${t("cont_help")}</span></div>`;
}
function wireQuestions(c) {
  $("#sendAns").onclick = async () => {
    const answers = {};
    $$("[data-q]").forEach(q => {
      const v = $("textarea", q).value.trim(), na = $(".na", q)?.checked;
      answers[q.dataset.q] = { status: v && !na ? "provided" : "not_available", value: na ? "" : v };
    });
    $("#sendAns").disabled = true;
    try { await post(`/api/cases/${c.id}/answers`, { answers }); S.lastSig = ""; } catch (e) { toast(e.message, "error"); $("#sendAns").disabled = false; }
  };
}

// ------------------------------------------------------------------ human approval (step 5)
const EDITABLE = ["awaiting_approval", "returned_for_edit"];
function approvalStep(c) {
  const d = c.draft || { subject: "", body: "" };
  const ev = c.evidence.counts;
  const returned = c.status === "returned_for_edit";
  return `<section class="card step-card gate-card" id="stepCard">
    <div class="gate-banner" role="alert"><span class="gate-ic">⚖</span><div class="grow"><div class="gate-k">${t("step_word")} 5 ${t("of6")}</div>
      <h2>${t("gate_title")}</h2><div>${t("gate_sub")}</div></div></div>
    ${returned ? `<div class="alert alert-warn" style="margin:16px 22px 0">${t("returned_note")}</div>` : ""}
    <div class="review">
      <div class="draft-editor"><div class="section-title">① ${t("review_draft")} <span class="chip pv-ai_interpretation">${esc(d.engine || "")}</span></div>
        <div class="muted small" style="margin:-6px 0 10px">${t("review_draft_help")} <a href="#" data-goto="checklist">${t("see_gaps")}</a> · <a href="#" data-goto="refs">${t("see_refs")}</a> · <a href="#" data-goto="evidence">${t("see_evidence")}</a></div>
        <label class="small muted" for="dSub">${t("subject")}</label><input id="dSub" class="field" dir="auto" value="${esc(d.subject)}">
        <label class="small muted" for="dBody" style="display:block;margin-top:10px">${t("body")}</label>
        <textarea id="dBody" class="field" dir="auto">${esc(d.body)}</textarea>
        ${(d.grounding_warnings || []).length ? `<div class="alert alert-warn small" style="margin-top:10px">${t("grounding")} <span class="ltr">${d.grounding_warnings.map(esc).join(", ")}</span></div>` : ""}
        <div class="row" style="margin-top:10px"><button class="btn btn-ghost" id="saveEd" type="button">${t("save_edits")}</button><span class="muted tiny">${t("save_help")}</span></div>
      </div>
      <div class="approve-box">
        <div class="section-title">② ${t("approve_title")}</div>
        <div class="counts">${["present", "missing", "uncertain"].map(k => `<div class="count ev-${k}"><b class="num">${ev[k]}</b><span class="small">${t("counts_" + k)}</span></div>`).join("")}</div>
        ${c.observations.length ? `<div class="small" style="margin:8px 0"><a href="#" data-goto="evidence">${t("observations")}: <span class="num">${c.observations.length}</span></a></div>` : ""}
        <label class="check"><input type="checkbox" class="ack"> <span>${t("ck1")}</span></label>
        <label class="check"><input type="checkbox" class="ack"> <span>${t("ck2")}</span></label>
        <label class="check"><input type="checkbox" class="ack"> <span>${t("ck3")}</span></label>
        <button class="btn btn-gate btn-lg" id="approve" type="button" disabled ${c.status !== "awaiting_approval" ? "data-blocked=1" : ""}>✓ ${t("approve")}</button>
        <div class="muted tiny" id="approveHint" style="margin-top:6px">${returned ? t("save_first") : t("tick_all")}</div>
        ${c.status === "awaiting_approval" ? `<button class="btn btn-ghost btn-sm" id="ret" type="button" style="margin-top:12px">${t("ret")}</button>` : ""}
        <div class="tiny muted ltr" style="margin-top:10px" title="${esc(t("fingerprint"))}">hash ${esc((c.current_hash || "").slice(0, 16))}…</div>
      </div>
    </div></section>`;
}
function wireApproval(c) {
  const d = c.draft || { subject: "", body: "" };
  $("#saveEd").onclick = () => saveReview(c, { subject: $("#dSub").value, body: $("#dBody").value });
  const acks = $$(".ack");
  acks.forEach(a => a.onchange = () => {
    const b = $("#approve"); if (!b || b.dataset.blocked) return;
    b.disabled = !acks.every(x => x.checked);
    $("#approveHint").textContent = b.disabled ? t("tick_all") : t("ready_approve");
  });
  $("#ret") && ($("#ret").onclick = async () => { try { S.case = await post(`/api/cases/${c.id}/return`, { reason: "" }); S.lastSig = ""; renderCase(true); } catch (e) { toast(e.message, "error"); } });
  $("#approve").onclick = async () => {
    // unsaved edits must be saved (and re-reviewed) first
    if ($("#dBody").value !== d.body || $("#dSub").value !== d.subject) { await saveReview(c, { subject: $("#dSub").value, body: $("#dBody").value }); return; }
    try { S.case = await post(`/api/cases/${c.id}/approve`, { content_hash: c.current_hash, confirm: true }); S.lastSig = ""; renderCase(true); toast(t("approved_toast")); }
    catch (e) { toast(e.message, "error"); }
  };
}

// ------------------------------------------------------------------ report (step 6)
function reportStep(c) {
  const r = c.report;
  return `<section class="card step-card ${r ? "is-done" : ""}" id="stepCard">
    <div class="step-card-h"><span class="num-badge">${r ? "✓" : 6}</span><div class="grow"><div class="eyebrow">${t("step_word")} 6 ${t("of6")}</div>
      <h2>${r ? t("report_done_title") : t("report_title")}</h2><div class="muted small">${r ? t("report_done_help") : t("report_help")}</div></div></div>
    <div class="report-grid">
      <div>${r ? `<a class="btn btn-gold btn-lg" href="/api/cases/${esc(c.id)}/report.pdf" target="_blank" rel="noopener">⬇ ${t("download")}</a>
          <div class="alert alert-info small" style="margin-top:14px">✓ ${t("verified")}: <span class="num">${r.verification.pages}</span> ${t("pages")} · <span class="ltr">${esc(r.filename)}</span><br>
          <span class="ltr tiny">sha256 ${esc(r.sha256)}</span></div>
          <p class="small muted" style="margin:12px 0 0">${t("next_after")}</p>`
        : `<button class="btn btn-gold btn-lg" id="genRep" type="button">⎙ ${t("gen_report")}</button>
           <div><button class="btn btn-ghost btn-sm" id="ret" type="button" style="margin-top:12px">${t("ret")}</button></div>`}</div>
      <div>${approvedBlock(c)}</div>
    </div></section>${r ? followupBlock(c) : ""}`;
}
// ------------------------------------------------------------------ follow-up agent (after the report)
function followupBlock(c) {
  const f = c.followup, L = lang === "ar" ? "ar" : "en";
  const fmt = (d) => d ? d.split("-").reverse().join("/") : "";
  const today = new Date(); const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  const head = `<div class="rcard-h">${icon("followup")} ${t("fu_title")}</div>`;
  if (!f) return `<section class="card fu" id="fu">${head}<p class="muted">${t("fu_intro")}</p>
    <div class="fu-form"><label>${t("fu_date")}<input class="field" type="date" id="fuDate" value="${iso}" max="${iso}"></label>
      <label>${t("fu_ref")}<input class="field ltr" id="fuRef" placeholder="CMP-2026-…"></label>
      <button class="btn btn-primary" id="fuStart" type="button">${t("fu_start")}</button></div></section>`;
  let body;
  if (f.submitted_to === "provider") {
    const pct = Math.max(0, Math.min(100, Math.round(100 * f.days_since / 30)));
    body = `<div class="fu-top"><div class="fu-big ${f.deadline_passed ? "late" : ""}">${f.deadline_passed ? `<b>${t("fu_overdue")}</b>` : `<b class="num">${f.days_left}</b><span>${t("fu_days_left")}</span>`}</div>
      <div class="fu-line"><div class="fu-bar"><i style="width:${pct}%"></i></div>
        <div class="row wrap small"><span>${t("fu_submitted")}: <b class="num">${fmt(f.submitted_on)}</b></span><span class="grow"></span><span>${t("fu_deadline")}: <b class="num">${fmt(f.deadline)}</b></span></div>
        <div class="tiny muted">${t("fu_basis")}${f.basis ? ` <span class="chip pv-official_source">${esc(f.basis.locator)}</span>` : ""}</div></div></div>
      ${f.escalation ? "" : `<div class="fu-acts"><textarea class="field" id="fuReply" rows="2" dir="auto" placeholder="${esc(t("fu_reply_ph"))}"></textarea>
        <div class="row wrap" style="gap:8px"><button class="btn btn-ghost" data-esc="not_convinced" type="button">${t("fu_not_conv")}</button>
        <button class="btn btn-ghost" data-esc="no_response" type="button">${t("fu_no_resp")}</button></div></div>`}`;
  } else {
    body = `<p class="small">${t("fu_cbj")}</p><div class="small">${t("fu_submitted")}: <b class="num">${fmt(f.submitted_on)}</b> · ${t("fu_reminder")}: <b class="num">${fmt(f.reminder)}</b></div>`;
  }
  const letter = f.escalation ? `<div class="fu-letter"><div class="row"><b class="grow">${t("fu_letter")}</b><button class="btn btn-ghost btn-sm" id="fuCopy" type="button">${t("fu_copy")}</button></div>
      <div class="fu-subj" dir="auto">${esc(f.escalation.subject)}</div><pre dir="auto">${esc(f.escalation.body)}</pre></div>` : "";
  return `<section class="card fu" id="fu">${head}${body}
    <a class="btn btn-ghost btn-sm" href="/api/cases/${esc(c.id)}/followup.ics" style="margin-top:10px">${icon("followup")} ${t("fu_ics")}</a>${letter}</section>`;
}
function wireFollowup(c) {
  $("#fuStart") && ($("#fuStart").onclick = async () => {
    try { S.case = await post(`/api/cases/${c.id}/followup`, { submitted_on: $("#fuDate").value, reference: $("#fuRef").value }); S.lastSig = ""; renderCase(true); $("#fu")?.scrollIntoView({ behavior: "smooth" }); }
    catch (e) { toast(e.message, "error"); }
  });
  $$("[data-esc]").forEach(b => b.onclick = async () => {
    try { S.case = await post(`/api/cases/${c.id}/followup/escalate`, { reason: b.dataset.esc, provider_reply: $("#fuReply")?.value || "" }); S.lastSig = ""; renderCase(true); $("#fu")?.scrollIntoView({ behavior: "smooth" }); }
    catch (e) { toast(e.message, "error"); S.lastSig = ""; }
  });
  $("#fuCopy") && ($("#fuCopy").onclick = async () => {
    const f = c.followup.escalation;
    try { await navigator.clipboard.writeText(f.subject + "\n\n" + f.body); toast(t("fu_copied")); } catch (e) { /* clipboard blocked */ }
  });
}
function approvedBlock(c) {
  const a = c.approval || {};
  return `<div class="seal"><img src="/assets/logo.svg" width="44" height="44" alt=""><div><div style="font-weight:700">✓ ${t("approved_at")} <span class="num">${esc((a.approved_at || "").replace("T", " "))}</span></div>
    <div class="tiny" style="color:#AFBBD0">${t("fingerprint")}</div><div class="h">${esc(a.content_hash || "")}</div></div></div>`;
}
function wireReport(c) {
  $("#ret") && ($("#ret").onclick = async () => { try { S.case = await post(`/api/cases/${c.id}/return`, { reason: "" }); S.lastSig = ""; renderCase(true); } catch (e) { toast(e.message, "error"); } });
  $("#genRep") && ($("#genRep").onclick = async () => {
    $("#genRep").disabled = true; $("#genRep").textContent = t("gen_running");
    try { S.case = await post(`/api/cases/${c.id}/report`); S.lastSig = ""; renderCase(true); }
    catch (e) { toast(e.message, "error"); $("#genRep").disabled = false; $("#genRep").textContent = t("gen_report"); }
  });
}

// ------------------------------------------------------------------ evidence intelligence
function tabEvidence(c) {
  const body = $("#tabBody");
  const doc = c.documents.find(d => d.id === S.docSel);
  const facts = c.facts.filter(f => f.kind !== "answer");
  const order = ["fee", "amount", "date", "reference", "institution", "clause", "rate"];
  const groups = order.map(k => [k, facts.filter(f => f.kind === k)]).filter(g => g[1].length);
  const canEdit = EDITABLE.includes(c.status);
  const pageOf = (d) => d && d.extraction ? d.extraction.pages : [];
  body.innerHTML = `<p class="muted small" style="margin-top:0">${t("evidence_help")}</p><div class="ei">
    <div class="card card-pad">
      ${c.documents.length ? `<div class="doc-tabs">${c.documents.map(d => `<button class="doc-tab ${d.id === S.docSel ? "on" : ""}" data-doc="${esc(d.id)}" title="${esc(d.filename)}" type="button">${esc(d.filename)}</button>`).join("")}</div>
      <div class="viewer" id="viewer">${doc ? `<div class="page-wrap" id="pw"><img id="pimg" alt="${esc(doc.filename)}" src="/api/cases/${c.id}/documents/${doc.id}/page/${S.page || 1}.png"></div>` : ""}</div>
      <div class="viewer-meta">${doc && doc.extraction ? `<span class="chip pv-document_extracted">${esc(doc.extraction.doc_type)}</span>
        ${doc.extraction.methods.map(m => `<span class="chip ${m === "ocr" ? "ev-uncertain" : "pv-official_source"}">${m === "ocr" ? t("ocr_badge") : t("text_badge")}</span>`).join("")}
        ${pageOf(doc).map(p => `<button class="btn btn-ghost btn-sm" data-page="${p.page}" type="button">${t("page")} ${p.page}</button>`).join("")}
        ${doc.extraction.warnings.map(w => `<span class="chip ev-missing ltr">${esc(w)}</span>`).join("")}
        <span class="num">${doc.extraction.elapsed_ms} ms</span>` : ""}</div>
      <div id="locNote" class="tiny muted" style="margin-top:6px"></div>` : `<div class="empty">${t("no_docs")}</div>`}
    </div>
    <div>
      <div class="card card-pad" style="margin-bottom:14px"><div class="section-title">✦ ${t("observations")}</div>
        ${c.observations.length ? c.observations.map(o => `<div class="obs ${o.severity}" dir="auto"><span class="chip pv-ai_interpretation">${t("pv.ai_interpretation")}</span> ${esc(lang === "ar" ? o.ar : o.en)}</div>`).join("") : `<div class="muted small">${t("no_obs")}</div>`}
      </div>
      <div class="card card-pad facts">${groups.map(([k, fs]) => `<div class="fact-group"><h4>${t("kinds." + k)} · <span class="num">${fs.length}</span></h4>
        ${fs.map(f => `<div class="fact ${f.included === false ? "excluded" : ""} ${S.factSel === f.id ? "sel" : ""}" data-fact="${esc(f.id)}">
          <div class="val" dir="auto">${esc(f.value)}${f.normalized && !["fee", "clause", "institution"].includes(f.kind) && f.normalized !== f.value ? ` <span class="muted small num">→ ${esc(f.normalized)}</span>` : ""}${f.kind === "fee" ? ` <span class="num" style="color:var(--teal)">${esc(f.normalized)}</span>` : ""}</div>
          ${canEdit ? `<div class="acts"><button data-edit="${esc(f.id)}" type="button">${t("edit")}</button><button data-toggle="${esc(f.id)}" type="button">${f.included === false ? t("include") : t("exclude")}</button></div>` : "<span></span>"}
          <div class="meta"><span class="chip pv-${esc(f.provenance)}">${esc(t("pv." + f.provenance))}</span>
            <span class="ltr">${esc(f.source)}${f.page ? ` · p.${f.page}` : ""}</span><span>${esc(t("conf." + f.confidence))}</span>
            ${f.edited ? `<span class="chip pv-user_provided">${lang === "ar" ? "معدّل" : "edited"}</span>` : ""}
            ${(f.flags || []).filter(x => !x.startsWith("answers:")).map(x => `<span class="chip ev-uncertain ltr">${esc(x)}</span>`).join("")}</div>
        </div>`).join("")}</div>`).join("") || `<div class="muted">—</div>`}</div>
    </div></div>`;
  $$("[data-doc]").forEach(b => b.onclick = () => { S.docSel = b.dataset.doc; S.page = 1; S.factSel = null; tabEvidence(c); });
  $$("[data-page]").forEach(b => b.onclick = () => { S.page = +b.dataset.page; tabEvidence(c); });
  $$("[data-fact]").forEach(el => el.onclick = (e) => { if (e.target.closest("button")) return; locateFact(c, c.facts.find(f => f.id === el.dataset.fact)); });
  $$("[data-edit]").forEach(b => b.onclick = () => editFact(c, b.dataset.edit));
  $$("[data-toggle]").forEach(b => b.onclick = async () => {
    const f = c.facts.find(x => x.id === b.dataset.toggle);
    await saveReview(c, { facts: [{ id: f.id, included: f.included === false }] });
  });
  if (S.factSel) { const f = c.facts.find(x => x.id === S.factSel); if (f && f.doc_id === S.docSel) highlight(c, f); }
}

async function locateFact(c, f) {
  S.factSel = f.id;
  if (f.doc_id && f.doc_id !== S.docSel || (f.page && f.page !== (S.page || 1))) { S.docSel = f.doc_id || S.docSel; S.page = f.page || 1; tabEvidence(c); return; }
  $$(".fact").forEach(x => x.classList.toggle("sel", x.dataset.fact === f.id));
  highlight(c, f);
}
async function highlight(c, f) {
  const note = $("#locNote"); if (!f.doc_id) { if (note) note.textContent = ""; return; }
  const img = $("#pimg"); if (!img) return;
  const run = async () => {
    $$(".hl").forEach(x => x.remove());
    const r = await api(`/api/cases/${c.id}/documents/${f.doc_id}/page/${f.page || 1}/find?q=${encodeURIComponent(f.value)}`);
    if (!r.rects.length) { note.textContent = t("not_located"); return; }
    note.textContent = "";
    const sx = img.clientWidth / r.width, sy = img.clientHeight / r.height;
    r.rects.forEach(([x0, y0, x1, y1]) => {
      const d = document.createElement("div"); d.className = "hl";
      Object.assign(d.style, { left: (x0 * sx - 3) + "px", top: (y0 * sy - 2) + "px", width: ((x1 - x0) * sx + 6) + "px", height: ((y1 - y0) * sy + 4) + "px" });
      $("#pw").appendChild(d);
    });
    $(".hl")?.scrollIntoView({ block: "center", behavior: "smooth" });
  };
  img.complete ? run() : (img.onload = run);
}
function editFact(c, id) {
  const f = c.facts.find(x => x.id === id), el = $(`[data-fact="${id}"] .val`);
  el.innerHTML = `<input class="field" dir="auto" value="${esc(f.value)}"><div class="row" style="margin-top:6px"><button class="btn btn-primary btn-sm" type="button">${t("save")}</button><button class="btn btn-ghost btn-sm" type="button">${t("cancel")}</button></div>`;
  const [ok, no] = $$("button", el); $("input", el).focus();
  no.onclick = (e) => { e.stopPropagation(); tabEvidence(c); };
  ok.onclick = async (e) => { e.stopPropagation(); await saveReview(c, { facts: [{ id, value: $("input", el).value }] }); };
}
async function saveReview(c, data) {
  try { S.case = await put(`/api/cases/${c.id}/review`, data); S.lastSig = ""; renderCase(true); toast(t("saved")); }
  catch (e) { toast(e.message, "error"); }
}

// ------------------------------------------------------------------ checklist / timeline / refs / draft
function tabChecklist(c) {
  const ev = c.evidence;
  $("#tabBody").innerHTML = `<div class="card card-pad">
    <div class="counts" style="margin-bottom:14px">${["present", "missing", "uncertain"].map(k => `<div class="count ev-${k}"><b class="num">${ev.counts[k]}</b>${t("counts_" + k)}</div>`).join("")}</div>
    ${ev.items.map(i => `<div class="ck"><div class="st ev-${esc(i.status)}">${esc(t("ev." + i.status))}</div><div>
      <div class="lbl">${esc(lang === "ar" ? i.label_ar : i.label_en)}</div>
      ${i.evidence.length ? `<div class="small muted" dir="auto">${i.evidence.map(esc).join(" · ")}</div>` : ""}
      ${(lang === "ar" ? i.note_ar : i.note_en) ? `<div class="small" style="color:var(--amber)">${esc(lang === "ar" ? i.note_ar : i.note_en)}</div>` : ""}
      <div class="basis">${i.basis ? `<span class="chip pv-official_source">${t("basis_official")}: ${esc(i.basis.locator)}</span> <a class="tiny" href="${esc(i.basis.url)}" target="_blank" rel="noopener">${t("open_src")} ↗</a>` : `<span class="chip pv-ai_interpretation">${t("basis_practice")}</span>`}</div>
    </div></div>`).join("")}</div>`;
}
function tabTimeline(c) {
  $("#tabBody").innerHTML = `<div class="card card-pad">${c.timeline.length ? `<div class="tl">${c.timeline.map(e => `<div class="tl-item">
    <div class="dt num">${esc(e.date)}</div><div dir="auto">${esc(e.description)}</div>
    <div class="tiny muted"><span class="chip pv-${esc(e.provenance)}">${esc(t("pv." + e.provenance))}</span> <span class="ltr">${esc(e.source)}${e.page ? " · p." + e.page : ""}</span>
    ${(e.flags || []).includes("assumed_day_month_order") ? ` <span class="chip ev-uncertain">DD/MM</span>` : ""}</div></div>`).join("")}</div>` : `<div class="muted">${t("empty_tl")}</div>`}</div>`;
}
function tabRefs(c) {
  $("#tabBody").innerHTML = `<p class="muted small">${t("refs_note")}</p>${c.references.map(r => `<div class="ref">
    <div class="row wrap"><span class="t">${esc(lang === "ar" && r.title_ar ? r.title_ar : r.title)}</span><span class="chip pv-official_source">${esc(r.locator)}</span>
      <span class="tiny muted">${t("score")} <span class="num">${r.score}</span></span><span class="grow"></span><a class="small" href="${esc(r.url)}" target="_blank" rel="noopener">${t("open_src")} ↗</a></div>
    <blockquote>${esc(r.text)}</blockquote><div class="tiny muted ltr">${t("query")}: “${esc(r.query)}”</div></div>`).join("")}`;
}
function tabDraft(c) {  // read-only copy; the draft is edited in step 5
  const d = c.draft;
  $("#tabBody").innerHTML = `<div class="card card-pad"><div class="muted small" style="margin-bottom:8px">${EDITABLE.includes(c.status) ? t("draft_edit_above") : t("draft_locked")}</div>
    <div style="font-weight:700;color:var(--navy)" dir="auto">${esc(d.subject)}</div><pre class="draft-view" dir="auto">${esc(d.body)}</pre></div>`;
}

// ------------------------------------------------------------------ boot
(async () => {
  applyLang();
  try { S.health = await api("/api/health"); renderSys(); } catch (e) { /* shown on first API error */ }
  route();
})();
})();
