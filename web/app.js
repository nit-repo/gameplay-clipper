/* TheAIcut front end. Talks only to the existing PC backend API; no pipeline logic lives here. */
(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ls = { get(k, d) { try { return JSON.parse(localStorage.getItem("tac." + k)) ?? d } catch { return d } }, set(k, v) { localStorage.setItem("tac." + k, JSON.stringify(v)) } };
const niceDate = run => { const d = new Date(run.slice(0, 10) + "T00:00:00"); return isNaN(d) ? run.slice(0, 10) : new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(d) };
const fmt = s => { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0") };
const parseT = t => { const p = t.split(":").map(Number); if (p.some(isNaN) || p.length > 3) return NaN; return p.reduce((a, v) => a * 60 + v, 0) };
const S = { api: ls.get("api", ""), tok: ls.get("tok", ""), cfg: { ai: {}, gemini_left_today: 0 }, ok: false, runs: [], run: ls.get("run", null), report: null,
  jobId: ls.get("job", null), job: null, jobAi: false, jobTop: 5, hints: ls.get("hints", []), mode: "hint", layout: ls.get("layout", "tv"), fav: new Set(ls.get("fav", [])), hidden: new Set(ls.get("hidden", [])), filter: "", favOnly: false, view: [] };
const save = () => { ls.set("hints", S.hints); ls.set("fav", [...S.fav]); ls.set("hidden", [...S.hidden]) };
const base = () => S.api.replace(/\/+$/, "");
const url = (run, name) => `${base()}/files/${encodeURIComponent(run)}/${encodeURIComponent(name)}?token=${encodeURIComponent(S.tok)}`;
const H = () => ({ Authorization: "Bearer " + S.tok, "Content-Type": "application/json", "ngrok-skip-browser-warning": "1" });
async function call(p, o = {}) { const r = await fetch(base() + p, { ...o, headers: H() }); if (!r.ok) throw new Error(r.status + " " + (await r.text()).slice(0, 140)); return r.json() }
let tt; const toast = m => { $("#srLive").textContent = m; const t = $("#toast"); t.textContent = m; t.classList.add("show"); clearTimeout(tt); tt = setTimeout(() => t.classList.remove("show"), 2600) };

/* ---------- navigation + gliding pill ---------- */
function movePill() { $$(".nav").forEach(n => { if (!n.offsetParent) return; const b = $("button.on", n), p = $(".pill", n); if (!b) return; p.style.width = b.offsetWidth + "px"; p.style.height = b.offsetHeight + "px"; p.style.transform = `translate(${b.offsetLeft}px,${b.offsetTop}px)` }) }
$(".skip").addEventListener("click", e => { e.preventDefault(); $("#main").focus() });   // no URL change, so Back keeps working
const TABS = ["new", "job", "clips", "time", "more"]; let cur = "new";
function go(tab, fromHistory) {
  cur = tab; if (!fromHistory && location.hash !== "#" + tab) history.pushState(null, "", "#" + tab);
  $$(".nav button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab)); $$(".screen").forEach(s => s.classList.toggle("on", s.id === "s-" + tab));
  movePill(); scrollTo({ top: 0 });
  if (tab === "clips") loadRun().then(renderClips); if (tab === "time") loadRun().then(renderTimeline); if (tab === "more") renderMore(); if (tab === "job") renderJob();
}
$$(".nav button").forEach(b => b.addEventListener("click", () => go(b.dataset.tab))); $$("[data-go]").forEach(b => b.addEventListener("click", () => go(b.dataset.go)));
addEventListener("resize", () => { movePill(); drawStrip() });
addEventListener("popstate", () => { const t = location.hash.slice(1) || "new"; if (TABS.includes(t) && t !== cur) go(t, true) });

/* ---------- toggles (squash on change) ---------- */
$$(".tg input").forEach(i => i.addEventListener("change", () => { const sw = i.nextElementSibling; sw.classList.remove("squash"); void sw.offsetWidth; sw.classList.add("squash"); if (i.id === "tgTv") { S.layout = i.checked ? "tv" : (ls.get("alt", "blur")); ls.set("layout", S.layout); paintLayouts() } }));

/* ---------- connection ---------- */
function setConn(ok, txt) { S.ok = ok; $("#dot").classList.toggle("ok", ok); $("#dot2").classList.toggle("ok", ok); $("#connTxt").textContent = txt; $("#banner").hidden = ok }
async function connect() {
  if (!S.api || !S.tok) { setConn(false, "Not connected"); return false }
  try {
    const h = await fetch(base() + "/api/health", { headers: { "ngrok-skip-browser-warning": "1" } }); if (!h.ok) throw 0;
    S.cfg = await call("/api/config"); setConn(true, "Connected to your PC");
    const g = S.cfg.ai.gemini && S.cfg.gemini_left_today > 0; const ai = $("#tgAi"); ai.disabled = !g; if (g && !ai.dataset.t) ai.checked = true;
    $("#aiSub").textContent = S.cfg.ai.gemini ? `Gemini · ${S.cfg.gemini_left_today} requests left today` : "No Gemini key on your PC";
    await refreshRuns(); return true
  } catch (e) { setConn(false, "PC unreachable or bad token"); return false }
}
$("#tgAi").addEventListener("change", e => e.target.dataset.t = 1);
["#api", "#tok"].forEach(id => $(id).addEventListener("keydown", e => { if (e.key === "Enter") $("#save").click() }));
$("#save").addEventListener("click", async () => { S.api = $("#api").value.trim(); S.tok = $("#tok").value.trim(); ls.set("api", S.api); ls.set("tok", S.tok); $("#connNote").textContent = "Testing…"; const ok = await connect(); $("#connNote").textContent = ok ? "Connected." : "Could not reach your PC. Check the tunnel, the address and the token."; if (ok) renderMore() });

/* ---------- hints ---------- */
function parseHint(t) {
  t = t.trim(); let m;
  if ((m = t.match(/^skip\s+(\d[\d:]*)\s*[-–]\s*(\d[\d:]*)$/i))) { const a = parseT(m[1]), b = parseT(m[2]); if (!isNaN(a) && !isNaN(b) && b > a) return { type: "skip", from: a, to: b } }
  if ((m = t.match(/^(\d[\d:]*)\s*[-–]\s*(\d[\d:]*)\s*(.*)$/))) { const a = parseT(m[1]), b = parseT(m[2]); if (!isNaN(a) && !isNaN(b) && b > a) return { type: "hint", from: a, to: b, label: m[3].trim() } }
  if ((m = t.match(/^(\d[\d:]*)\s*(.*)$/))) { const a = parseT(m[1]); if (!isNaN(a)) return { type: "hint", at: a, label: m[2].trim() } }
  return null
}
const hintText = h => h.type === "skip" ? `skip ${fmt(h.from)}-${fmt(h.to)}` : (h.at != null ? fmt(h.at) : `${fmt(h.from)}–${fmt(h.to)}`) + (h.label ? " " + h.label : "");
function renderChips() {
  const c = $("#chips"); c.innerHTML = "";
  S.hints.forEach((h, i) => { const e = document.createElement("span"); e.className = "chip " + (h.type === "skip" ? "skip" : ""); e.innerHTML = `<span>${esc(hintText(h))}</span><button aria-label="Remove hint"><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-x"/></svg></button>`; $("button", e).onclick = () => { S.hints.splice(i, 1); save(); renderChips(); renderHList() }; c.append(e) })
}
function addHint() { const v = $("#hintIn").value; if (!v.trim()) return; const h = parseHint(v); if (!h) { $("#newErr").textContent = "Hint format: 9:00 label, 9:00-10:30 label, or skip 0:00-5:00"; return } $("#newErr").textContent = ""; S.hints.push(h); save(); $("#hintIn").value = ""; renderChips(); renderHList() }
$("#url").addEventListener("keydown", e => { if (e.key === "Enter") $("#run").click() });
$("#hintAdd").onclick = addHint; $("#hintIn").addEventListener("keydown", e => { if (e.key === "Enter") addHint() });
$$("[data-ex]").forEach(b => b.onclick = () => { $("#hintIn").value = b.dataset.ex; $("#hintIn").focus() });

/* Only hints and Only skips exclude each other */
$("#tgOnly").addEventListener("change", e => { if (e.target.checked) $("#tgSkips").checked = false });
$("#tgSkips").addEventListener("change", e => { if (e.target.checked) $("#tgOnly").checked = false });
/* ---------- new job + progress ---------- */
const STAGES = [["download", "Download", "Fetching the 720p scoring copy"], ["score", "Score", "Finding the action moments"], ["ai", "AI rank", "Gemini rates the best candidates"], ["render", "Render", "Cutting vertical clips"]];
function stageState(job, ai) {
  const lines = [...(job.log || []), job.stage || ""].join("\n"), st = STAGES.map(() => ({ s: "pending", p: 0, t: "" }));
  const seen = { dl: /\[fetch\]/.test(lines), sc: /\[analyze\]/.test(lines), ai: /AI ranking/.test(lines) || /\[rank\]/.test(lines), rn: /\[render\]/.test(lines), done: /\[done\]/.test(lines) || job.status === "done" };
  const last = (re) => { let m, r = null; const g = new RegExp(re.source, "g"); while ((m = g.exec(lines))) r = m; return r };
  if (seen.dl) st[0].s = "active"; if (seen.sc || seen.ai || seen.rn || seen.done) st[0].s = "done";
  if (seen.sc) st[1].s = "active"; if (seen.ai || seen.rn || seen.done) st[1].s = "done";
  let m = last(/chunk (\d+)\/(\d+)/); if (m) { st[1].p = +m[1] / +m[2]; st[1].t = `chunk ${m[1]}/${m[2]}` }
  if (!ai && !seen.ai) st[2].s = "skip"; else { if (seen.ai) st[2].s = "active"; if (seen.rn || seen.done) st[2].s = "done" }
  m = last(/AI ranking (\d+)\/(\d+)/); if (m) { st[2].p = +m[1] / +m[2]; st[2].t = `clip ${m[1]}/${m[2]}` }
  m = last(/\[rank\] (\d+)\/(\d+) clips scored/); if (m) st[2].t = `${m[1]}/${m[2]} scored by AI`;
  if (seen.rn) st[3].s = "active"; if (seen.done) st[3].s = "done";
  m = last(/\[render\] (\d+)\/(\d+)/); if (m) { st[3].p = +m[1] / +m[2]; st[3].t = `clip ${m[1]}/${m[2]}` }
  if (job.status === "failed") { const i = st.findIndex(x => x.s === "active"); st[i < 0 ? 0 : i].s = "fail" }
  st.forEach(x => { if (x.s === "done") x.p = 1 }); return st
}
function overall(st) { const w = [.15, .45, .1, .3]; let t = 0, tot = 0; st.forEach((x, i) => { if (x.s === "skip") return; tot += w[i]; t += w[i] * (x.s === "done" ? 1 : x.s === "active" ? Math.min(.95, Math.max(.08, x.p)) : 0) }); return tot ? t / tot : 0 }
function paintRunbar() {
  const j = S.job, rb = $("#runbar"), b = $("#run"); rb.classList.remove("running", "done");
  if (!j) { $(".rb-label", b).textContent = "Run"; $(".rb-fill", b).style.width = "0"; return }
  if (j.status === "done") { rb.classList.add("done"); $(".rb-label", b).textContent = "Done — view clips"; $(".rb-fill", b).style.width = "100%"; return }
  rb.classList.add("running"); const st = stageState(j, S.jobAi), p = j.status === "failed" ? 0 : overall(st);
  $(".rb-fill", b).style.width = (p * 100).toFixed(0) + "%"; const cur = st.findIndex(x => x.s === "active" || x.s === "fail");
  $(".rb-txt", b).textContent = j.status === "failed" ? "Failed — tap to retry" : `${STAGES[cur < 0 ? 0 : cur][1]}… ${(p * 100).toFixed(0)}%`
}
$("#run").addEventListener("click", async () => {
  const j = S.job; if (j && j.status === "done") { go("clips"); return } if (j && j.status !== "failed") { go("job"); return }
  $("#newErr").textContent = ""; const u = $("#url").value.trim(); if (!/^https?:\/\//i.test(u)) { $("#newErr").textContent = "Paste a full video link starting with https://"; $("#url").focus(); return }
  if (!S.ok && !(await connect())) { $("#newErr").textContent = "Not connected to your PC. Open History → Connection."; return }
  const ai = $("#tgAi").checked && !$("#tgAi").disabled, layout = $("#tgTv").checked ? "tv" : (ls.get("alt", "blur"));
  await startJob({ url: u, top: 5, min_len: 15, max_len: 45, layout, ai_rank: ai ? "gemini" : "", hints: S.hints, only_hints: $("#tgOnly").checked, only_skips: $("#tgSkips").checked, require_1080p: $("#tgReq").checked, captions: $("#tgCap").checked }, ai)
});
async function startJob(body, ai) {
  try { const j = await call("/api/jobs", { method: "POST", body: JSON.stringify(body) }); S.jobId = j.id; ls.set("job", j.id); S.job = j; S.jobAi = !!ai; S.jobTop = body.top; ls.set("jobAi", S.jobAi); paintRunbar(); poll(); go("job") }
  catch (e) { $("#newErr").textContent = "Could not start: " + e.message; toast("Could not start the job") }
}
let pt; function poll() { clearTimeout(pt); pt = setTimeout(tick, 100) }
async function tick() {
  if (!S.jobId || !S.ok) return;
  try { const j = await call("/api/jobs/" + S.jobId); const prev = S.job && S.job.status; S.job = j; paintRunbar(); if ($("#s-job").classList.contains("on")) renderJob();
    if (j.status === "done") { if (prev !== "done") { await refreshRuns(); S.run = j.run; ls.set("run", S.run); S.report = null; await loadRun(); renderJob(); toast("Clips are ready") } return }
    if (j.status === "failed") return; pt = setTimeout(tick, 2500) } catch { pt = setTimeout(tick, 5000) }
}
function renderJob() {
  const j = S.job; $("#jobTitle").textContent = j ? (j.status === "done" ? "Done" : j.status === "failed" ? "Failed" : "Working…") : "No job yet";
  $("#jobSub").textContent = j ? j.url : "Start one from New job."; const st = j ? stageState(j, S.jobAi) : STAGES.map(() => ({ s: "pending", p: 0, t: "" }));
  const ico = { done: "i-check", fail: "i-x", active: "i-job", pending: "i-more", skip: "i-more" };
  $("#stages").innerHTML = STAGES.map((s, i) => `<li class="stage ${st[i].s === "skip" ? "skip" : st[i].s}"><span class="st"><svg aria-hidden="true" focusable="false" class="ic"><use href="#${ico[st[i].s]}"/></svg></span><div><b>${s[1]}</b><small>${esc(st[i].t || (st[i].s === "skip" ? "Off for this job" : s[2]))}</small></div><small>${st[i].s === "done" ? "done" : st[i].s === "active" ? Math.round(st[i].p * 100) + "%" : ""}</small><div class="bar2"><i style="width:${Math.round(st[i].p * 100)}%"></i></div></li>`).join("");
  $("#logPre").textContent = j ? (j.log || []).join("\n") : "";
  const g = $("#jobGrid"); g.innerHTML = "";
  if (j && j.status === "done" && j.run) { const r = S.runs.find(x => x.run === j.run); (r ? r.clips : []).forEach(c => g.append(clipCard(c, j.run))) }
  else if (j && j.status !== "failed") for (let i = 0; i < S.jobTop; i++) g.append(skeleton())
}
function skeleton() { const e = document.createElement("div"); e.className = "tv"; e.innerHTML = `<div class="bezel"><div class="screen9"><div class="shim"></div></div></div><div class="meta"><div class="note2">&nbsp;</div></div>`; return e }

/* ---------- runs / report ---------- */
async function refreshRuns() { try { S.runs = await call("/api/runs"); if (!S.run || !S.runs.find(r => r.run === S.run)) S.run = S.runs[0]?.run || null; fillSelects() } catch { } }
function fillSelects() { ["#runSel", "#runSel2"].forEach(id => { const s = $(id); s.innerHTML = S.runs.map(r => `<option value="${esc(r.run)}" ${r.run === S.run ? "selected" : ""}>${esc(r.title)}</option>`).join("") || "<option>No runs yet</option>" }) }
["#runSel", "#runSel2"].forEach(id => $(id).addEventListener("change", async e => { S.run = e.target.value; ls.set("run", S.run); S.report = null; fillSelects(); await loadRun(); renderClips(); renderTimeline() }));
async function loadRun() { if (!S.ok || !S.run || (S.report && S.report._run === S.run)) return; try { const r = await fetch(url(S.run, "report.json"), { headers: { "ngrok-skip-browser-warning": "1" } }); S.report = r.ok ? await r.json() : null; if (S.report) S.report._run = S.run } catch { S.report = null } }

/* ---------- clip cards ---------- */
const key = (run, c) => run + "/" + c.file;
const low = c => c.source_height && c.source_height < 1000;
const qBadge = c => c.source_height ? `<span class="qb ${low(c) ? "lo" : ""}" title="Source resolution">${low(c) ? c.source_height + "p" : "1080p"}</span>` : "";
function clipCard(c, run) {
  const e = document.createElement("div"); e.className = "tv"; const fav = S.fav.has(key(run, c));
  e.innerHTML = `<div class="bezel"><div class="screen9"><video aria-hidden="true" tabindex="-1" muted playsinline preload="metadata" src="${esc(url(run, c.file))}#t=0.4"></video><div class="shim"></div><button class="playb" aria-label="Play clip ${Math.round(c.score * 100)}${c.description ? ": " + esc(c.description) : ""}"></button>
  <span class="score">${Math.round(c.score * 100)}</span>${qBadge(c)}<button class="heartb" aria-label="Favourite" aria-pressed="${fav}"><svg aria-hidden="true" focusable="false" class="ic heart"><use href="#i-heart"/></svg></button><button class="dotsb" aria-label="More actions"><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-dots"/></svg></button></div></div>
  <div class="meta"><div class="note2">${c.ai_score != null ? `<span class="ai">AI ${esc(c.ai_score)}/10</span> · ` : ""}${esc(c.description || "No AI note")}</div><small>${fmt(c.start)}–${fmt(c.end)} · ${Math.round(c.end - c.start)}s</small></div>`;
  const sc = $(".screen9", e), v = $("video", e), ready = () => sc.classList.add("ready"); v.addEventListener("loadeddata", ready, { once: true }); setTimeout(() => v.readyState >= 2 && ready(), 400);
  $(".playb", e).addEventListener("click", () => { openPlayer(e._list || [c], (e._list || [c]).indexOf(c), run) });
  sc.addEventListener("pointerenter", () => { if (matchMedia("(hover:hover)").matches) v.play().catch(() => { }) }); sc.addEventListener("pointerleave", () => { v.pause(); v.currentTime = .4 });
  const hb = $(".heartb", e); hb.onclick = () => toggleFav(run, c, hb);
  $(".dotsb", e).onclick = ev => { ev.stopPropagation(); openMenu(ev.currentTarget, c, run) }; return e
}
function toggleFav(run, c, btn) { const k = key(run, c); S.fav.has(k) ? S.fav.delete(k) : S.fav.add(k); save(); if (btn) { btn.setAttribute("aria-pressed", S.fav.has(k)); btn.classList.remove("pop"); void btn.offsetWidth; btn.classList.add("pop") } }
function renderClips() {
  const g = $("#clipGrid"); g.innerHTML = ""; const r = S.runs.find(x => x.run === S.run); const f = S.filter.toLowerCase();
  S.view = (r ? r.clips : []).filter(c => !S.hidden.has(key(r.run, c)) && (!S.favOnly || S.fav.has(key(r.run, c))) && (!f || (c.description || "").toLowerCase().includes(f)));
  S.view.forEach(c => { const e = clipCard(c, S.run); e._list = S.view; g.append(e) });
  const em = $("#clipEmpty"); em.hidden = S.view.length > 0; em.textContent = !S.ok ? "Connect to your PC in History → Connection." : r ? (S.favOnly ? "No favourites yet." : f ? "Nothing matches that filter." : "No clips in this run.") : "No runs yet. Start a job."
}
const sb = $("#search"); $("#searchBtn").onclick = () => { sb.classList.toggle("open"); if (sb.classList.contains("open")) $("#searchIn").focus(); else { $("#searchIn").value = ""; S.filter = ""; renderClips() } };
$("#searchIn").addEventListener("input", e => { S.filter = e.target.value; renderClips() }); $("#searchIn").addEventListener("keydown", e => { if (e.key === "Escape") $("#searchBtn").click() });
$("#favOnly").onclick = e => { S.favOnly = !S.favOnly; e.currentTarget.setAttribute("aria-pressed", S.favOnly); renderClips() };

/* ---------- "..." menu (grows from the button) ---------- */
const menu = $("#menu"); let menuCtx = null, holdRaf = 0;
function openMenu(btn, c, run) {
  closeMenu(); menuTrigger = btn; menuCtx = { c, run }; const url0 = S.report && S.report.meta && S.report.meta.url;
  menu.innerHTML = `<button data-a="trim" role="menuitem"><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-trim"/></svg>Trim</button>
  <button data-a="re" role="menuitem" ${url0 ? "" : "disabled"} title="${url0 ? "" : "Only for jobs started from a link"}"><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-redo"/></svg>Re-render</button>
  ${low(c) ? `<button data-a="up" role="menuitem" ${url0 ? "" : "disabled"}><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-down"/></svg>Upgrade to 1080p</button>` : ""}
  <button data-a="exp" role="menuitem"><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-down"/></svg>Export</button>
  <button data-a="del" class="hold" role="menuitem" aria-label="Hold to delete"><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-trash"/></svg><span>Delete</span><small>hold</small></button>`;
  menu.hidden = false; const r = btn.getBoundingClientRect(), w = 200, hgt = menu.offsetHeight || 190;
  const left = Math.min(innerWidth - w - 10, Math.max(10, r.right - w)), top = Math.min(innerHeight - hgt - 10, r.bottom + 6);
  menu.style.left = left + "px"; menu.style.top = top + "px"; menu.style.transformOrigin = `${r.left + r.width / 2 - left}px ${r.top + r.height / 2 - top}px`; void menu.offsetWidth; menu.classList.add("open");
  $$("button", menu).forEach(b => { if (b.dataset.a === "del") bindHold(b); else b.onclick = () => menuAction(b.dataset.a) });
  const first = $("button:not([disabled])", menu); if (first) first.focus({ preventScroll: true })
}
let menuTrigger = null;
function closeMenu(restore) { cancelAnimationFrame(holdRaf); menu.classList.remove("open"); menu.hidden = true; menuCtx = null; if (restore && menuTrigger) menuTrigger.focus(); menuTrigger = null }
menu.addEventListener("keydown", e => { const items = $$("button:not([disabled])", menu), i = items.indexOf(document.activeElement); if (e.key === "Escape") { e.preventDefault(); closeMenu(true) } else if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus() } else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus() } });
addEventListener("pointerdown", e => { if (!menu.hidden && !e.target.closest("#menu") && !e.target.closest(".dotsb")) closeMenu() }); addEventListener("scroll", () => { if (!menu.hidden) closeMenu() }, { passive: true });
function bindHold(b) {
  let t0 = 0; const run = () => { const p = Math.min(1, (performance.now() - t0) / 1100); b.style.setProperty("--p", p); if (p >= 1) { const { c, run: r } = menuCtx; S.hidden.add(key(r, c)); save(); closeMenu(); renderClips(); renderJob(); toast("Removed from view. The file stays in your clips folder."); return } holdRaf = requestAnimationFrame(run) };
  const start = e => { e.preventDefault(); t0 = performance.now(); cancelAnimationFrame(holdRaf); holdRaf = requestAnimationFrame(run) }, stop = () => { cancelAnimationFrame(holdRaf); b.style.setProperty("--p", 0) };
  b.addEventListener("pointerdown", start); ["pointerup", "pointerleave", "pointercancel"].forEach(ev => b.addEventListener(ev, stop));
  b.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && !e.repeat) start(e) }); b.addEventListener("keyup", stop)
}
async function menuAction(a) {
  const { c, run } = menuCtx; closeMenu();
  if (a === "exp") exportClip(run, c);
  if (a === "trim") { $("#trimBody").innerHTML = `<p class="note">Clip length ${Math.round(c.end - c.start)}s (${fmt(c.start)}–${fmt(c.end)}). Trimming a rendered clip needs a backend update.</p><label class="lbl">In</label><input type="range" min="0" max="${Math.round(c.end - c.start)}" value="0" disabled><label class="lbl">Out</label><input type="range" min="0" max="${Math.round(c.end - c.start)}" value="${Math.round(c.end - c.start)}" disabled>`; $("#sheet").hidden = false }
  if (a === "up") { const u = S.report.meta.url; toast("Fetching 1080p for this clip…"); await startJob({ url: u, top: 1, min_len: 5, max_len: 90, layout: S.layout, ai_rank: "", hints: [{ type: "hint", from: c.start, to: c.end, label: c.description || "" }], only_hints: true, require_1080p: true, captions: ls.get("capStyle", "white") !== "off" }, false) }
  if (a === "re") { const u = S.report.meta.url; toast("Starting a new render…"); await startJob({ url: u, top: 5, min_len: 15, max_len: 45, layout: S.layout, ai_rank: "", hints: [], only_hints: false }, false) }
}
$("#trimClose").onclick = () => $("#sheet").hidden = true; $("#sheet").addEventListener("click", e => { if (e.target.id === "sheet") $("#sheet").hidden = true });
async function exportClip(run, c) { try { toast("Preparing download…"); const r = await fetch(url(run, c.file), { headers: { "ngrok-skip-browser-warning": "1" } }); if (!r.ok) throw 0; const b = await r.blob(), a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = c.file; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000) } catch { toast("Export failed") } }

/* ---------- full-screen vertical player ---------- */
const P = { list: [], i: 0, run: "" }, pv = $("#pvVid");
function openPlayer(list, i, run) { P.list = list; P.i = Math.max(0, i); P.run = run; $("#player").hidden = false; document.body.style.overflow = "hidden"; showP(0) }
function showP(dir) { const c = P.list[P.i]; if (!c) return; const box = $(".pv"); box.style.opacity = 0; box.style.transform = `translateY(${dir * 40}px)`; setTimeout(() => { pv.src = url(P.run, c.file); pv.play().catch(() => { }); $("#pCount").textContent = `${P.i + 1} / ${P.list.length}`; $("#pCap").textContent = c.description || ""; $("#pFav").setAttribute("aria-pressed", S.fav.has(key(P.run, c))); box.style.transition = "none"; box.style.transform = `translateY(${-dir * 40}px)`; void box.offsetWidth; box.style.transition = ""; box.style.opacity = 1; box.style.transform = "" }, dir ? 160 : 0) }
const step = d => { const n = P.i + d; if (n >= 0 && n < P.list.length) { P.i = n; showP(d) } };
function closeP() { $("#player").hidden = true; pv.pause(); pv.removeAttribute("src"); document.body.style.overflow = "" }
$("#pClose").onclick = closeP; $("#pPrev").onclick = () => step(-1); $("#pNext").onclick = () => step(1); $("#pFav").onclick = e => { toggleFav(P.run, P.list[P.i]); e.currentTarget.setAttribute("aria-pressed", S.fav.has(key(P.run, P.list[P.i]))); renderClips() }; $("#pExp").onclick = () => exportClip(P.run, P.list[P.i]);
addEventListener("keydown", e => { if ($("#player").hidden) return; if (e.key === "Escape") closeP(); if (e.key === "ArrowDown") step(1); if (e.key === " " && e.target === document.body) { e.preventDefault(); pv.paused ? pv.play() : pv.pause() } if (e.key === "ArrowUp") step(-1) });
let ty = null; $("#player").addEventListener("touchstart", e => ty = e.touches[0].clientY, { passive: true }); $("#player").addEventListener("touchend", e => { if (ty == null) return; const d = e.changedTouches[0].clientY - ty; ty = null; if (Math.abs(d) > 60) step(d < 0 ? 1 : -1) }); pv.addEventListener("click", () => pv.paused ? pv.play() : pv.pause());

/* ---------- timeline ---------- */
const PX_MIN = 110; let drag = null;
function dur() { return S.report?.meta?.duration || Math.max(60, ...(S.report?.clips || []).map(c => c.end || 0)) * 1.05 }
function renderTimeline() { fillSelects(); drawStrip(); renderHList(); moveSeg() }
function drawStrip() {
  const st = $("#strip"), inn = $("#stripIn"); if (!inn || !$("#s-time").classList.contains("on")) return; inn.innerHTML = "";
  const d = dur(), w = Math.max(st.clientWidth, d / 60 * PX_MIN); inn.style.width = w + "px"; const X = t => (t / d * 100) + "%";
  const steps = [10, 30, 60, 120, 300, 600, 1800, 3600], ti = steps.find(s => s / d * w >= 76) || 3600;
  for (let t = 0; t < d; t += ti) { const e = document.createElement("div"); e.className = "tick"; e.style.left = X(t); e.textContent = fmt(t); inn.append(e) }
  (S.report?.clips || []).forEach((c, i) => { const b = document.createElement("div"); b.className = "band"; b.style.left = X(c.start); b.style.width = ((c.end - c.start) / d * 100) + "%"; inn.append(b);
    const sp = document.createElement("div"); sp.className = "spike"; sp.style.left = X(c.peak_time ?? (c.start + c.end) / 2); sp.style.height = Math.round(30 + (c.peak_score || .5) * 110) + "px"; sp.style.animationDelay = i * 70 + "ms"; sp.title = `${fmt(c.peak_time ?? c.start)} · score ${Math.round((c.signal_score ?? c.peak_score) * 100)}`; inn.append(sp) });
  S.hints.forEach(h => { const m = document.createElement("div"); if (h.type === "skip") { m.className = "mk skip"; m.style.left = X(h.from); m.style.width = ((h.to - h.from) / d * 100) + "%" } else if (h.at != null) { m.className = "mk hint"; m.style.left = X(h.at) } else { m.className = "mk range"; m.style.left = X(h.from); m.style.width = ((h.to - h.from) / d * 100) + "%" } inn.append(m) });
  if (!S.report) { const n = document.createElement("div"); n.className = "tick"; n.style.cssText = "left:12px;top:80px;font-size:13px;border:0"; n.textContent = S.ok ? "Run a job to see its action peaks here." : "Connect to your PC first."; inn.append(n) }
}
const tAt = ev => { const r = $("#stripIn").getBoundingClientRect(); return Math.max(0, Math.min(dur(), (ev.clientX - r.left) / r.width * dur())) };
$("#stripIn").addEventListener("pointerdown", e => { if (!S.report) return; if (matchMedia("(pointer:coarse)").matches && !$("#markTg").checked) return; e.currentTarget.setPointerCapture(e.pointerId); drag = { x: e.clientX, a: tAt(e), b: tAt(e), el: null } });
$("#stripIn").addEventListener("pointermove", e => { if (!drag) return; drag.b = tAt(e); if (Math.abs(e.clientX - drag.x) > 6) { if (!drag.el) { drag.el = document.createElement("div"); $("#stripIn").append(drag.el) } const a = Math.min(drag.a, drag.b), b = Math.max(drag.a, drag.b); drag.el.className = "mk " + (S.mode === "skip" ? "skip" : "range"); drag.el.style.left = (a / dur() * 100) + "%"; drag.el.style.width = ((b - a) / dur() * 100) + "%" } });
$("#stripIn").addEventListener("pointerup", e => { if (!drag) return; const moved = Math.abs(e.clientX - drag.x) > 6, a = Math.min(drag.a, drag.b), b = Math.max(drag.a, drag.b); drag = null;
  if (!moved) { if (S.mode === "skip") { toast("Drag to mark a skip zone"); drawStrip(); return } S.hints.push({ type: "hint", at: Math.round(a), label: "" }); toast(`Hint added at ${fmt(a)}`) }
  else S.hints.push(S.mode === "skip" ? { type: "skip", from: Math.round(a), to: Math.round(b) } : { type: "hint", from: Math.round(a), to: Math.round(b), label: "" });
  save(); renderChips(); drawStrip(); renderHList() });
$("#stripIn").addEventListener("pointercancel", () => { drag = null; drawStrip() });
function renderHList() {
  const l = $("#hlist"); l.innerHTML = S.hints.length ? "" : `<p class="note">No hints yet. They carry over to your next job.</p>`;
  S.hints.forEach((h, i) => { const r = document.createElement("div"); r.className = "hrow " + (h.type === "skip" ? "skip" : ""); r.innerHTML = `<b>${esc(h.type === "skip" ? "skip " + fmt(h.from) + "–" + fmt(h.to) : h.at != null ? fmt(h.at) : fmt(h.from) + "–" + fmt(h.to))}</b>${h.type === "skip" ? '<span class="note">skip zone</span>' : `<input value="${esc(h.label || "")}" placeholder="Label (optional)" aria-label="Hint label">`}<button class="icb" aria-label="Remove"><svg aria-hidden="true" focusable="false" class="ic"><use href="#i-x"/></svg></button>`;
    const inp = $("input", r); if (inp) inp.onchange = () => { h.label = inp.value; save(); renderChips() }; $("button", r).onclick = () => { S.hints.splice(i, 1); save(); renderChips(); drawStrip(); renderHList() }; l.append(r) })
}
function addTyped() { const v = $("#tlIn").value; if (!v.trim()) return; const h = parseHint(v); if (!h) { toast("Use 9:00 label, 9:00-9:40, or skip 0:00-5:00"); return } S.hints.push(h); save(); $("#tlIn").value = ""; renderChips(); drawStrip(); renderHList() }
$("#tlAdd").onclick = addTyped; $("#tlIn").addEventListener("keydown", e => { if (e.key === "Enter") addTyped() });
function moveSeg() { const s = $("#mode"), b = $("button.on", s), p = $(".segpill", s); p.style.width = b.offsetWidth + "px"; p.style.transform = `translateX(${b.offsetLeft - 4}px)` }
$$("#mode button").forEach(b => b.onclick = () => { S.mode = b.dataset.m; $$("#mode button").forEach(x => x.classList.toggle("on", x === b)); moveSeg() });
$("#markTg").addEventListener("change", e => $("#strip").classList.toggle("marking", e.target.checked)); if (!matchMedia("(pointer:coarse)").matches) $("#markWrap").style.display = "none";

/* ---------- history + settings ---------- */
function renderMore() {
  $("#api").value = S.api; $("#tok").value = S.tok;
  $("#hist").innerHTML = S.runs.length ? "" : `<p class="note">${S.ok ? "No runs yet." : "Connect to see your runs."}</p>`;
  S.runs.forEach(r => { const b = document.createElement("button"); b.className = "hi"; b.innerHTML = `<span><b>${esc(r.title)}</b><small>${esc(niceDate(r.run))} · ${r.clips.length} clips</small></span><span class="tag">Open</span>`; b.onclick = async () => { S.run = r.run; ls.set("run", r.run); S.report = null; fillSelects(); go("clips") }; $("#hist").append(b) });
  call("/api/jobs").then(js => { $("#jobs").innerHTML = js.length ? "" : `<p class="note">No jobs since the server started.</p>`; js.slice(0, 8).forEach(j => { const b = document.createElement("button"); b.className = "hi"; b.innerHTML = `<span><b>${esc(j.url.replace(/^https?:\/\//, "").slice(0, 46))}</b><small>${esc(j.stage || "")}</small></span><span class="tag ${esc(j.status)}">${esc(j.status)}</span>`; b.onclick = () => { S.jobId = j.id; S.job = j; S.jobAi = false; go("job"); if (j.status !== "done" && j.status !== "failed") poll() }; $("#jobs").append(b) }) }).catch(() => $("#jobs").innerHTML = "")
}
function paintLayouts() { $$("#layouts button").forEach(b => b.classList.toggle("on", b.dataset.l === S.layout)); $("#tgTv").checked = S.layout === "tv" }
$$("#layouts button").forEach(b => b.onclick = () => { S.layout = b.dataset.l; ls.set("layout", S.layout); if (S.layout !== "tv") ls.set("alt", S.layout); paintLayouts() });
function paintCap() { const c = ls.get("capStyle", "white"); $$("#capColor button").forEach(x => x.classList.toggle("on", x.dataset.c === c)); $("#capDemo").className = "cap " + (c === "white" || c === "off" ? "" : c); $("#capDemo").style.opacity = c === "off" ? .25 : 1; $("#capDemo").style.textDecoration = c === "off" ? "line-through" : ""; $("#tgCap").checked = c !== "off" }
$$("#capColor button").forEach(b => b.onclick = () => { ls.set("capStyle", b.dataset.c); paintCap() });
$("#tgCap").addEventListener("change", e => { const on = e.target.checked, c = ls.get("capStyle", "white"); ls.set("capStyle", on ? (c === "off" ? "white" : c) : "off"); paintCap() });

/* ---------- boot ---------- */
$("#api").value = S.api; $("#tok").value = S.tok; paintLayouts(); paintCap(); renderChips(); renderHList();
if (S.layout !== "tv" && !ls.get("alt")) ls.set("alt", S.layout);
const ro = new ResizeObserver(() => { movePill(); moveSeg() }); $$(".nav").forEach(n => ro.observe(n)); document.fonts?.ready.then(() => { movePill(); moveSeg() });
connect().then(async ok => { renderMore(); if (ok) { if (cur === "clips") loadRun().then(renderClips); else if (cur === "time") loadRun().then(renderTimeline); else if (cur === "job") renderJob() } if (ok && S.jobId) { S.jobAi = ls.get("jobAi", false); try { S.job = await call("/api/jobs/" + S.jobId); paintRunbar(); if (S.job.status !== "done" && S.job.status !== "failed") poll() } catch { } } });
{ const t = location.hash.slice(1); if (TABS.includes(t) && t !== "new") go(t) }
movePill(); moveSeg();
})();
