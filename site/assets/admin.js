// Pawfamily owner dashboard. Talks to /api/admin/* with the session cookie + X-Requested-With header.
import { esc, $, $$, LABELS, money, ageText, fmtDate, fmtDateTime, LOGO, photo, toast, api, showFieldErrors, formError, busy, field, resizeImage, isPhone, THEME_BTN } from "./ui.js";

const A = (path, opts = {}) => api(path, { ...opts, admin: true });
let me = { signedIn: false, configured: true };
let settings = null;
const dlg = $("#dlg");

/* ---------------- auth ---------------- */
async function guarded(fn) {
  try { return await fn(); }
  catch (err) {
    if (err.status === 401) { me.signedIn = false; renderLogin("Your session has ended. Please sign in again."); return null; }
    throw err;
  }
}
function renderLogin(notice = "") {
  $("#topActions").innerHTML = `${THEME_BTN}<a class="btn light sm" href="/">View website</a>`; window.pfTheme?.paint();
  $("#root").innerHTML = `<div class="login form-card"><div class="eyebrow">Owner login</div><h1>Welcome back</h1>
    <p class="muted">Sign in to manage kittens, enquiries and your website.</p>
    ${!me.configured ? `<div class="setup-note mt-m"><b>Sign-in isn't set up yet.</b> In Netlify, add <code>ADMIN_EMAIL</code>, <code>ADMIN_PASSWORD_HASH</code> and <code>SESSION_SECRET</code>, then redeploy. See <code>docs/SETUP.md</code>.</div>` : ""}
    ${notice ? `<div class="form-error mt-m" role="alert">${esc(notice)}</div>` : ""}
    <form class="stack mt-m" id="login" novalidate>
      ${field("login", "email", "Email", `<input <CONTROL type="email" autocomplete="username" required>`)}
      ${field("login", "password", "Password", `<input <CONTROL type="password" autocomplete="current-password" required>`)}
      <button class="btn" type="submit">Sign in</button></form></div>`;
  const form = $("#login");
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(form));
    const errs = {}; if (!d.email.trim()) errs.email = "Enter your email."; if (!d.password) errs.password = "Enter your password.";
    formError(form, ""); if (showFieldErrors(form, errs)) return;
    const btn = $("button", form); busy(btn, true, "Signing in…");
    try { await api("/api/auth/login", { method: "POST", body: d }); me = await api("/api/auth/me"); location.hash = "#overview"; route(); }
    catch (err) { busy(btn, false); formError(form, err.message); form.password.value = ""; form.password.focus(); }
  });
  $("#login-email").focus();
}

/* ---------------- shell ---------------- */
const ICO = {
  overview: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
  pets: '<svg class="ico" viewBox="0 0 48 48" aria-hidden="true"><g fill="currentColor"><ellipse cx="24" cy="30" rx="9" ry="7.5"/><circle cx="12.5" cy="20" r="4"/><circle cx="19" cy="13" r="4"/><circle cx="29" cy="13" r="4"/><circle cx="35.5" cy="20" r="4"/></g></svg>',
  applications: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H6a1 1 0 00-1 1v16a1 1 0 001 1h12a1 1 0 001-1V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/></svg>',
  messages: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4h16v12H5.2L4 17.2z"/></svg>',
  more: '<svg class="ico" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>',
};
const NAV = [["overview", "Overview"], ["pets", "Kittens"], ["applications", "Enquiries"], ["messages", "Messages"], ["parents", "Parents", "desk"], ["litters", "Litters", "desk"], ["stories", "Happy tails", "desk"], ["waitlist", "Waiting list", "desk"], ["visitors", "Visitors", "desk"], ["settings", "Settings", "desk"], ["backup", "Backup", "desk"], ["more", "More", "phone"]];
const MORE_VIEWS = ["parents", "litters", "stories", "waitlist", "visitors", "settings", "backup", "more"];
let parentsCache = null;
const loadParents = async () => (parentsCache = (await A("/api/admin/parents")).parents);
let counts = { applications: 0, messages: 0, stories: 0, more: 0 };
let summary = null;
function shell(view, html) {
  // A slow load or save that finishes after the owner has moved to another page must not draw over that page.
  const showing = VIEWS[location.hash.slice(1)] ? location.hash.slice(1) : "overview";
  if (view !== showing) return;
  $("#topActions").innerHTML = `${THEME_BTN}<a class="btn light sm" href="/" target="_blank" rel="noopener">View website ↗</a><button class="btn sm" type="button" id="logout">Sign out</button>`; window.pfTheme?.paint();
  const current = id => id === view || (id === "more" && MORE_VIEWS.includes(view));
  // Phones: one floating "+ Add" button per page that adds things (the header button is hidden there, see .has-fab).
  const FAB = { overview: ["data-new-pet", "+ Add kitten"], pets: ["data-new-pet", "+ Add kitten"], parents: ['data-edit-parent="new"', "+ Add parent"],
    litters: ['data-edit-litter="new"', "+ Add litter"], stories: ['data-edit-story="new"', "+ Add story"] }[view];
  const fab = FAB ? `<button class="btn fab" type="button" ${FAB[0]}>${FAB[1]}</button>` : "";
  $("#root").innerHTML = `<div class="admin${FAB ? " has-fab" : ""}"><nav class="a-nav" aria-label="Dashboard">${NAV.map(([id, l, only]) => `<a href="#${id}" class="${only === "desk" ? "a-desk-only" : only === "phone" ? "a-more-only" : ""}" ${current(id) ? 'aria-current="page"' : ""}>${ICO[id] || ""}<span>${l}</span>${counts[id] ? `<span class="badge" aria-label="${counts[id]} new">${counts[id]}</span>` : ""}</a>`).join("")}</nav>
    <section id="view" class="view-in">${html}</section></div>${fab}`;
  window.pfTheme?.paint();
}
async function refreshCounts() {
  const s = await A("/api/admin/summary");
  summary = s;
  counts = { applications: s.applications.unread, messages: s.messages.unread, stories: s.stories.pending, more: s.stories.pending };
  return s;
}

/* ---------------- overview ---------------- */
async function vOverview() {
  const s = await refreshCounts();
  const greeting = new Date().getHours() < 12 ? "Good morning" : new Date().getHours() < 18 ? "Good afternoon" : "Good evening";
  shell("overview", `<div class="a-head"><div><h1>${greeting}</h1><p>Here's what's happening at ${esc(settings.rescueName)}.</p></div><button class="btn sm" type="button" data-new-pet>+ Add a kitten</button></div>
    <div class="stats">
      <a class="stat hl" href="#applications" data-go-unread="applications"><b>${s.applications.unread}</b><span>Unread enquiries</span></a>
      <a class="stat${s.messages.unread ? " hl" : ""}" href="#messages" data-go-unread="messages"><b>${s.messages.unread}</b><span>Unread messages</span></a>
      <a class="stat" href="#pets"><b>${s.animals.available}</b><span>Kittens available</span></a>
      <a class="stat" href="#applications"><b>${s.applications.reserved + s.applications.paid}</b><span>Reserved or paid, to deliver</span></a></div>
    ${me.source === "netlify" ? `<div class="setup-note"><b>You're signed in with the temporary password.</b> Set your own email and password in <a class="link" href="#settings">Settings → Security</a>. It takes a minute.</div><br>` : ""}
    ${s.stories.pending ? `<div class="setup-note"><b>${s.stories.pending} happy tail${s.stories.pending === 1 ? "" : "s"} waiting for your approval.</b> <a class="link" href="#stories">Review now</a></div><br>` : ""}
    ${!s.email.owner ? `<div class="setup-note"><b>Email alerts are off,</b> so you won't hear about new enquiries until you open this dashboard. <a class="link" href="#settings" data-goto-alerts>Turn on email alerts</a></div><br>` : ""}
    ${!settings.email || !settings.town ? `<div class="setup-note">Finish your setup: add your contact email and town in <a class="link" href="#settings">Settings</a> so families can find you.</div><br>` : ""}
    <div class="box"><h2>Latest enquiries <a class="link" href="#applications">View all</a></h2>
      ${s.recentApplications.length ? `<ul class="list">${s.recentApplications.map(a => `<li class="text${a.read ? " is-read" : " unread"}"><div>${readMark(a)}<b class="t">${esc(a.name)}</b> <span class="pill ${esc(a.status)}">${esc(LABELS.appStatus[a.status])}</span>
        <div class="s">${esc(LABELS.intent[a.intent === "buy" ? "adopt" : a.intent] || "Enquiry")} · ${esc(a.animalName)} · ${esc(fmtDateTime(a.createdAt))}</div></div><div class="ctrl"><a class="btn light sm" href="#applications">Open</a></div></li>`).join("")}</ul>`
        : `<div class="pad muted">No enquiries yet. They'll appear here as soon as someone sends one.</div>`}</div>
    <div class="box"><h2>Latest messages <a class="link" href="#messages">View all</a></h2>
      ${s.recentMessages.length ? `<ul class="list">${s.recentMessages.map(m => `<li class="text${m.read ? " is-read" : " unread"}"><div>${readMark(m)}<b class="t">${esc(m.name)}</b> <span class="pill ${esc(m.status)}">${esc(MSG_LABEL[m.status] || m.status)}</span>
        <div class="s">${esc(LABELS.topic[m.topic] || m.topic)} · ${esc(fmtDateTime(m.createdAt))}</div></div><div class="ctrl"><a class="btn light sm" href="#messages">Open</a></div></li>`).join("")}</ul>`
        : `<div class="pad muted">No messages yet.</div>`}</div>`);
}

/* ---------------- pets ---------------- */
let pets = [];
const petPayload = a => ({ name: a.name, species: a.species, breed: a.breed || "", sex: a.sex, ageGroup: a.ageGroup, birthDate: a.birthDate || "", status: a.status,
  fee: a.fee ?? "", reservationFee: a.reservationFee ?? "", mum: a.mum || "", dad: a.dad || "", summary: a.summary || "", story: a.story || "", photos: a.photos || [], traits: a.traits || [], health: a.health || [], healthNotes: a.healthNotes || "", featured: Boolean(a.featured) });
async function vPets() {
  await refreshCounts();
  pets = (await A("/api/admin/animals")).animals;
  const order = { available: 0, reserved: 1, hidden: 2, adopted: 3 };
  pets.sort((a, b) => order[a.status] - order[b.status] || a.name.localeCompare(b.name));
  shell("pets", `<div class="a-head"><div><h1>Kittens</h1><p>Change a status here and the website updates straight away. Hidden kittens and kittens that have gone home don't appear on the website.</p></div><button class="btn sm" type="button" data-new-pet>+ Add a kitten</button></div>
    <div class="box">${pets.length ? `<ul class="list">${pets.map(a => `<li>${photo(a.photos?.[0], a.name, { thumb: true })}
      <div><b class="t">${esc(a.name)}</b>${a.featured ? ' <span class="pill plain">Featured</span>' : ""}
        <div class="s">${esc(LABELS.species[a.species])} · ${esc(LABELS.sex[a.sex])} · ${esc(ageText(a))} · ${a.fee !== null && a.fee !== undefined ? esc(money(a.fee, settings.currency)) : settings.defaultFee !== null ? `${esc(money(settings.defaultFee, settings.currency))} (default)` : "Fee not set"} · ${(a.photos || []).length} photo${(a.photos || []).length === 1 ? "" : "s"}</div></div>
      <div class="ctrl"><label class="sr-only" for="st-${esc(a.id)}">Status for ${esc(a.name)}</label>
        <select id="st-${esc(a.id)}" data-pet-status="${esc(a.id)}">${Object.entries(LABELS.status).map(([v, l]) => `<option value="${v}" ${a.status === v ? "selected" : ""}>${l}</option>`).join("")}</select>
        ${a.status === "available" || a.status === "reserved" ? `<a class="btn light sm" href="/adopt/${esc(a.slug)}" target="_blank" rel="noopener">View</a><button class="btn light sm" type="button" data-share-pet="${esc(a.slug)}">Share link</button>` : ""}
        <button class="btn light sm" type="button" data-edit-pet="${esc(a.id)}">Edit</button>
        <button class="btn danger sm" type="button" data-delete-pet="${esc(a.id)}">Delete</button></div></li>`).join("")}</ul>`
      : `<div class="pad"><div class="empty"><h3>No kittens yet</h3><p>Add your first kitten with a few photos and a description. They'll appear on the website as soon as you save.</p><button class="btn sm" type="button" data-new-pet>+ Add a kitten</button></div></div>`}</div>`);
}

let editorUploads = new Set(); // photos uploaded in the open editor, cleaned up if cancelled
function openDialog(title, bodyHtml, footHtml, onClose) {
  dlg.innerHTML = `<div class="d-head"><h2 id="dlgTitle">${esc(title)}</h2><button class="x" type="button" data-close aria-label="Close">×</button></div><div class="d-body">${bodyHtml}</div><div class="d-foot">${footHtml}</div>`;
  dlg.onclose = onClose || null;
  dlg.showModal();
  $("input, select, textarea", dlg)?.focus();
}

async function petEditor(id) {
  const parents = parentsCache || await guarded(loadParents) || [];
  const existing = pets.find(p => p.id === id);
  const a = existing ? { ...existing } : { name: "", species: "cat", breed: "", sex: "female", ageGroup: "baby", birthDate: "", status: "available", fee: null, reservationFee: null, mum: "", dad: "", summary: "", story: "", photos: [], traits: [], health: ["vet-checked"], healthNotes: "", featured: false };
  const parentOpts = (role, v) => `<option value="">Not set</option>` + parents.filter(p => p.role === role).map(p => `<option value="${esc(p.id)}" ${v === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  const photos = [...(a.photos || [])];
  editorUploads = new Set();
  const f = "pet";
  const opts = (map, v) => Object.entries(map).map(([k, l]) => `<option value="${k}" ${v === k ? "selected" : ""}>${l}</option>`).join("");
  const boxes = (name, map, sel) => `<div class="checks">${Object.entries(map).map(([k, l]) => `<label class="checkline"><input type="checkbox" name="${name}" value="${k}" ${sel.includes(k) ? "checked" : ""}><span>${esc(l)}</span></label>`).join("")}</div>`;
  openDialog(existing ? `Edit ${a.name}` : "Add a kitten", `<form class="stack" id="${f}" novalidate>
    <fieldset><legend>Photos</legend><div class="photo-grid" id="photoGrid"></div>
      <div class="field"><label for="petFiles">Add photos <span class="opt">(up to 8, first is the main photo)</span></label><input id="petFiles" type="file" accept="image/*" multiple>
      <span class="hint">Bright, close-up photos work best. They're resized automatically.</span></div></fieldset>
    <fieldset><legend>About the kitten</legend>
      <div class="row2">${field(f, "name", "Name", `<input <CONTROL maxlength="60" value="${esc(a.name)}">`)}${field(f, "species", "Type", `<select <CONTROL>${opts(LABELS.species, a.species)}</select>`)}</div>
      <div class="row2">${field(f, "breed", "Breed", `<input <CONTROL maxlength="80" value="${esc(a.breed)}" placeholder="For example: Ragdoll, or Domestic shorthair">`, { optional: true })}${field(f, "sex", "Sex", `<select <CONTROL>${opts(LABELS.sex, a.sex)}</select>`)}</div>
      <div class="row2">${field(f, "ageGroup", "Age group", `<select <CONTROL>${Object.entries(LABELS.age).map(([k, l]) => `<option value="${k}" ${a.ageGroup === k ? "selected" : ""}>${l} (${LABELS.ageHelp[k]})</option>`).join("")}</select>`)}
        ${field(f, "birthDate", "Date of birth", `<input <CONTROL type="date" value="${esc(a.birthDate)}">`, { optional: true, hint: "Estimate if unknown. Used to show exact age." })}</div>
      ${field(f, "summary", "Short summary", `<input <CONTROL maxlength="180" value="${esc(a.summary)}" placeholder="One line shown at the top of their page">`, { optional: true })}
      ${field(f, "story", "Description", `<textarea <CONTROL class="tall" maxlength="5000" placeholder="Personality, training, what kind of home would suit them. Leave a blank line between paragraphs.">${esc(a.story)}</textarea>`, { optional: true })}
      <div class="row2">${field(f, "mum", "Mum", `<select <CONTROL>${parentOpts("mum", a.mum)}</select>`, { optional: true, hint: parents.length ? "" : "Add parents under Parents first." })}${field(f, "dad", "Dad", `<select <CONTROL>${parentOpts("dad", a.dad)}</select>`, { optional: true })}</div></fieldset>
    <fieldset><legend>Personality</legend>${boxes("traits", LABELS.traits, a.traits || [])}</fieldset>
    <fieldset><legend>Health</legend>${boxes("health", LABELS.health, a.health || [])}
      ${field(f, "healthNotes", "Health notes", `<textarea <CONTROL maxlength="600" placeholder="Any conditions, medication or diet new families should know about.">${esc(a.healthNotes)}</textarea>`, { optional: true })}</fieldset>
    <fieldset><legend>Listing</legend>
      <div class="row2">${field(f, "status", "Status", `<select <CONTROL>${opts(LABELS.status, a.status)}</select>`)}
        ${field(f, "fee", `Kitten fee (${settings.currency})`, `<input <CONTROL type="number" min="0" step="1" inputmode="decimal" value="${a.fee ?? ""}" placeholder="${settings.defaultFee ?? ""}">`, { optional: true, hint: settings.defaultFee !== null ? `Leave blank to use your default (${money(settings.defaultFee, settings.currency)}).` : "Leave blank to show 'Ask us'. Set a default in Settings." })}</div>
      ${field(f, "reservationFee", `Reservation fee (${settings.currency})`, `<input <CONTROL type="number" min="0" step="1" inputmode="decimal" value="${a.reservationFee ?? ""}" placeholder="${settings.defaultReservationFee ?? ""}">`, { optional: true, hint: "Refundable if you can't deliver. Leave blank to use your default." })}
      <label class="checkline"><input type="checkbox" name="featured" ${a.featured ? "checked" : ""}><span>Feature on the home page</span></label></fieldset>
  </form>`, `<button class="btn" type="submit" form="${f}">${existing ? "Save changes" : "Add kitten"}</button><button class="btn light" type="button" data-close>Cancel</button>`,
  async () => { // cleanup photos uploaded but never saved
    const orphans = [...editorUploads]; editorUploads = new Set();
    await Promise.all(orphans.map(pid => A(`/api/admin/images/${pid}`, { method: "DELETE" }).catch(() => {})));
  });

  const drawPhotos = () => {
    $("#photoGrid").innerHTML = photos.map((p, i) => p.startsWith("uploading")
      ? `<div class="ph uploading">Uploading…</div>`
      : `<div class="ph">${i === 0 ? '<span class="main-tag">Main</span>' : ""}<img src="/api/images/${esc(p)}/thumb" alt="Photo ${i + 1}" data-fallback>
        <div class="tools">${i > 0 ? `<button type="button" data-photo-main="${i}">Make main</button>` : "<span></span>"}<button type="button" data-photo-remove="${i}">Remove</button></div></div>`).join("")
      || `<p class="hint">No photos yet. Kittens with photos get far more enquiries.</p>`;
    $("#petFiles").disabled = photos.length >= 8;
  };
  drawPhotos();
  $("#petFiles").addEventListener("change", async e => {
    const files = [...e.target.files].slice(0, 8 - photos.length); e.target.value = "";
    for (const file of files) {
      const slot = `uploading-${Math.random()}`; photos.push(slot); drawPhotos();
      try {
        const [dataUrl, thumbDataUrl] = await Promise.all([resizeImage(file), resizeImage(file, 600, 0.78)]);
        const { id: pid } = await guarded(() => A("/api/admin/images", { method: "POST", body: { dataUrl, thumbDataUrl } }));
        photos[photos.indexOf(slot)] = pid; editorUploads.add(pid);
      } catch (err) { photos.splice(photos.indexOf(slot), 1); toast(err.message || "That photo couldn't be uploaded.", { error: true }); }
      drawPhotos();
    }
  });
  $("#photoGrid").addEventListener("click", async e => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.photoMain) { const [p] = photos.splice(Number(b.dataset.photoMain), 1); photos.unshift(p); }
    if (b.dataset.photoRemove) {
      const [p] = photos.splice(Number(b.dataset.photoRemove), 1);
      if (editorUploads.has(p)) { editorUploads.delete(p); A(`/api/admin/images/${p}`, { method: "DELETE" }).catch(() => {}); }
    }
    drawPhotos();
  });
  const form = $("#" + f);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    if (photos.some(p => p.startsWith("uploading"))) { toast("Please wait for photos to finish uploading."); return; }
    const fd = new FormData(form);
    const body = { ...Object.fromEntries(fd), traits: fd.getAll("traits"), health: fd.getAll("health"), featured: form.featured.checked, photos: [...photos] };
    if (!body.name.trim()) { showFieldErrors(form, { name: "Give the kitten a name." }); return; }
    const btn = $(`button[form="${f}"]`); busy(btn, true);
    try {
      const res = await guarded(() => A(existing ? `/api/admin/animals/${existing.id}` : "/api/admin/animals", { method: existing ? "PUT" : "POST", body }));
      editorUploads = new Set(); dlg.close();
      const alerted = res?.alerted ? `. ${res.alerted} ${res.alerted === 1 ? "person" : "people"} on the waiting list emailed` : "";
      toast((existing ? `${body.name} saved` : `${body.name} added to the website`) + alerted);
      if (location.hash === "#pets") vPets(); else location.hash = "#pets";
    } catch (err) { busy(btn, false); showFieldErrors(form, err.fields); formError(form, err.message); }
  });
}

/* ---------------- inbox: read / unread (enquiries and messages) ----------------
   Nothing disappears when it's read. Unread items are tinted blush with a dot; read ones go plain white with a tick.
   "Unread · Read · All" separates them, and search finds anyone by name, email, phone or kitten. */
const MSG_LABEL = { new: "Not replied", replied: "Replied" };
const inbox = { applications: [], messages: [] };
const readFilter = { applications: "all", messages: "all" };
const searchQ = { applications: "", messages: "" };
const readMark = x => (x.read ? `<span class="read-tick" title="Read" aria-label="Read">✓</span>` : `<span class="unread-dot" title="Unread" aria-label="Unread"></span>`);
const byRead = (kind, x) => readFilter[kind] === "all" || (readFilter[kind] === "unread") === !x.read;
function readChips(kind) {
  const list = inbox[kind], unread = list.filter(x => !x.read).length;
  const c = (v, l, n) => `<button type="button" class="chip" data-read-filter="${kind}:${v}" aria-pressed="${readFilter[kind] === v}">${v === "unread" ? `<i class="dot" aria-hidden="true"></i>` : v === "read" ? `<i class="tick" aria-hidden="true">✓</i>` : ""}${l}<span class="c">${n}</span></button>`;
  return c("all", "All", list.length) + c("unread", "Unread", unread) + c("read", "Read", list.length - unread);
}
const inboxTools = (kind, placeholder) => `<div class="inbox-bar"><div class="chips seg" id="readChips" role="group" aria-label="Show read or unread">${readChips(kind)}</div>
  <div class="search"><label class="sr-only" for="q-${kind}">Search</label><input id="q-${kind}" type="search" data-search="${kind}" placeholder="${placeholder}" value="${esc(searchQ[kind])}" autocomplete="off" enterkeyhint="search"></div></div>`;
const hay = x => esc([x.name, x.email, x.phone, x.animalName, x.message, x.deliveryArea, x.postcode, x.notes].filter(Boolean).join(" ").toLowerCase());
function applySearch(kind) {
  const q = searchQ[kind].trim().toLowerCase();
  let shown = 0;
  $$("[data-hay]").forEach(li => { const hit = !q || li.dataset.hay.includes(q); li.hidden = !hit; if (hit) shown++; });
  const none = $("#noHits"); if (none) { none.hidden = !q || shown > 0; none.textContent = `Nothing matches "${searchQ[kind].trim()}".`; }
}
const digits = p => String(p || "").replace(/[^\d+]/g, "");
function replyLinks(kind, x) {
  const subject = kind === "applications" ? `Your kitten enquiry${x.animalName ? ` about ${x.animalName}` : ""}` : `Re: your message to ${settings.rescueName || "Pawfamily"}`;
  const first = String(x.name || "").trim().split(/\s+/)[0] || "there";
  const mail = `mailto:${encodeURIComponent(x.email)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(`Hi ${first},\n\nThank you for getting in touch.\n\n`)}`;
  const tel = digits(x.phone), intl = /^(\+|00)\d{7,}$/.test(tel) ? tel.replace(/^\+|^00/, "") : "";
  const mark = `data-mark-read="${kind}:${esc(x.id)}"`;
  return `<a class="btn sm" href="${esc(mail)}" ${mark}>Reply by email</a>${tel ? `<a class="btn light sm" href="tel:${esc(tel)}" ${mark}>Call</a>` : ""}${intl ? `<a class="btn light sm" href="https://wa.me/${esc(intl)}" target="_blank" rel="noopener" ${mark}>WhatsApp</a>` : ""}`;
}
const readButton = (kind, x) => `<button class="btn light sm" type="button" data-read-toggle="${kind}:${esc(x.id)}" data-read="${x.read ? "0" : "1"}">${x.read ? "Mark as unread" : "Mark as read"}</button>`;
/* Mark one item read/unread. Quiet mode (opening it, replying) updates the row where it is, so nothing jumps;
   the buttons re-draw the page so the Unread/Read filter applies straight away. */
async function setRead(kind, id, read, { quiet = false } = {}) {
  const x = inbox[kind].find(r => r.id === id); if (!x || x.read === read) return;
  x.read = read;
  await A(`/api/admin/${kind}/${id}`, { method: "PATCH", body: { read } });
  counts[kind] = inbox[kind].filter(r => !r.read).length;
  if (!quiet) { toast(read ? "Marked as read" : "Marked as unread"); return (kind === "applications" ? vApplications : vMessages)(); }
  const li = $(`[data-row="${CSS.escape(kind + ":" + id)}"]`);
  if (li) {
    li.classList.toggle("unread", !read); li.classList.toggle("is-read", read);
    const m = $(".unread-dot, .read-tick", li); if (m) m.outerHTML = readMark(x);
    const b = $("[data-read-toggle]", li); if (b) b.outerHTML = readButton(kind, x);
  }
  const chips = $("#readChips"); if (chips) chips.innerHTML = readChips(kind);
  const badge = $(`.a-nav a[href="#${kind}"] .badge`);
  if (badge) { if (counts[kind]) { badge.textContent = counts[kind]; badge.setAttribute("aria-label", `${counts[kind]} unread`); } else badge.remove(); }
}
async function markAllRead(kind) {
  const { changed } = await A(`/api/admin/${kind}/read-all`, { method: "POST" });
  toast(changed ? `${changed} marked as read` : "Everything is already read");
  return (kind === "applications" ? vApplications : vMessages)();
}
const markAllButton = kind => (inbox[kind].some(x => !x.read) ? `<button class="btn light sm" type="button" data-read-all="${kind}">Mark all as read</button>` : "");

/* ---------------- enquiries ---------------- */
let appFilter = "all";
const OPEN_STAGES = a => !["delivered", "declined"].includes(a.status);
async function vApplications() {
  const list = inbox.applications = (await A("/api/admin/applications")).applications;
  await refreshCounts();
  const shown = list.filter(a => (appFilter === "all" || (appFilter === "open" ? OPEN_STAGES(a) : a.status === appFilter)) && byRead("applications", a));
  const chip = (v, l, n) => `<button type="button" class="chip" data-app-filter="${v}" aria-pressed="${appFilter === v}">${l}<span class="c">${n}</span></button>`;
  const cur = settings.currency;
  const balance = a => (a.agreedFee !== null && a.agreedFee !== undefined && a.agreedFee !== "" ? Math.max(0, Number(a.agreedFee) - (a.paidInFullDate ? Number(a.agreedFee) : Number(a.depositAmount || 0))) : null);
  const money2 = n => money(n, cur);
  const num = (id, name, label, v) => `<div class="field"><label for="${name}-${id}">${label}</label><input id="${name}-${id}" data-pay="${name}" type="number" min="0" step="1" inputmode="decimal" value="${v ?? ""}"></div>`;
  const date = (id, name, label, v) => `<div class="field"><label for="${name}-${id}">${label}</label><input id="${name}-${id}" data-pay="${name}" type="date" value="${esc(v || "")}"></div>`;
  shell("applications", `<div class="a-head"><div><h1>Enquiries</h1><p>Reservations and adoption enquiries. Unread ones are highlighted; nothing disappears once read. Families can't see any of this.</p></div>${markAllButton("applications")}</div>
    ${inboxTools("applications", "Search name, email, phone or kitten")}
    <div class="chips stage-chips mt-s" role="group" aria-label="Stage"><span class="hint">Stage:</span>${chip("all", "All stages", list.length)}${chip("open", "Open", list.filter(OPEN_STAGES).length)}${Object.entries(LABELS.appStatus).map(([v, l]) => chip(v, l, list.filter(a => a.status === v).length)).join("")}</div><br>
    <div class="box">${shown.length ? `<ul class="list">${shown.map(a => { const id = esc(a.id), bal = balance(a); return `<li class="text${a.read ? " is-read" : " unread"}" data-enquiry="${id}" data-row="applications:${id}" data-hay="${hay(a)}"><div>
      ${readMark(a)}<b class="t">${esc(a.name)}</b> <span class="pill ${esc(a.status)}">${esc(LABELS.appStatus[a.status] || a.status)}</span> ${a.intent ? `<span class="pill plain">${esc(LABELS.intent[a.intent === "buy" ? "adopt" : a.intent])}</span>` : ""}
      <div class="s">${esc(a.animalName)} · received ${esc(fmtDateTime(a.createdAt))}${bal !== null ? ` · ${bal === 0 ? "paid in full" : `balance ${esc(money2(bal))}`}` : ""}</div>
      <div class="reply-row">${replyLinks("applications", a)}${readButton("applications", a)}</div>
      <details class="app-more" data-open-read="applications:${id}" ${isPhone() ? "" : "open"}><summary>Show details, payments &amp; delivery</summary>
      <dl class="kv"><dt>Email</dt><dd>${esc(a.email)}</dd>${a.phone ? `<dt>Phone</dt><dd>${esc(a.phone)}</dd>` : ""}
        <dt>Delivery area</dt><dd>${esc(a.deliveryArea || a.postcode || "—")}</dd>
        <dt>Male or female</dt><dd>${esc(LABELS.sexPref[a.sexPreference] || "—")}</dd>
        <dt>Experience</dt><dd>${esc(a.experience === "yes" ? "Yes" : a.experience === "no" ? "No, first kitten" : "—")}${a.experienceDetails ? `: ${esc(a.experienceDetails)}` : ""}</dd>
        <dt>Children</dt><dd>${esc(a.children === "yes" ? `Yes${a.childrenAges ? ` (${a.childrenAges})` : ""}` : a.children === "no" ? "No" : "—")}</dd>
        ${a.otherPets ? `<dt>Other pets</dt><dd>${esc(a.otherPets)}</dd>` : ""}</dl>
      ${a.message ? `<div class="msg">${esc(a.message)}</div>` : ""}
      <div class="pay-grid">${num(id, "agreedFee", `Agreed kitten fee (${esc(cur)})`, a.agreedFee)}${num(id, "depositAmount", `Deposit / reservation paid (${esc(cur)})`, a.depositAmount)}
        ${date(id, "depositDate", "Deposit date", a.depositDate)}${date(id, "paidInFullDate", "Paid in full on", a.paidInFullDate)}${date(id, "deliveryDate", "Delivery date", a.deliveryDate)}</div>
      <fieldset class="docs"><legend class="hint">Documents handed over</legend><div class="checks">${Object.entries(LABELS.docs).map(([k, l]) => `<label class="checkline"><input type="checkbox" data-doc="${k}" ${(a.docs || []).includes(k) ? "checked" : ""}><span>${esc(l)}</span></label>`).join("")}</div></fieldset>
      <div class="notes"><label class="hint" for="n-${id}">Private notes</label><textarea id="n-${id}" data-notes="${id}" maxlength="3000" placeholder="Chat notes, delivery address, anything to remember…">${esc(a.notes || "")}</textarea></div></details></div>
      <div class="ctrl"><label class="sr-only" for="as-${id}">Stage</label><select id="as-${id}" data-app-status="${id}">${Object.entries(LABELS.appStatus).map(([v, l]) => `<option value="${v}" ${a.status === v ? "selected" : ""}>${l}</option>`).join("")}</select>
        <button class="btn sm" type="button" data-app-save="${id}">Save</button><button class="btn danger sm" type="button" data-app-delete="${id}">Delete</button></div></li>`; }).join("")}</ul>`
      : `<div class="pad muted">${list.length ? (readFilter.applications === "unread" ? "No unread enquiries. You're all caught up." : "No enquiries match this filter.") : "No enquiries yet. When someone sends one on the website, it appears here (and in your email if alerts are set up)."}</div>`}
      <div class="pad muted" id="noHits" hidden></div></div>`);
  applySearch("applications");
}

/* ---------------- parents & litters ---------------- */
let parents = [], litters = [];
async function vParents() {
  await refreshCounts();
  parents = await loadParents();
  shell("parents", `<div class="a-head"><div><h1>Parents</h1><p>Your mums and dads, shown on the "Meet the parents" page and on each kitten's page.</p></div><button class="btn sm" type="button" data-edit-parent="new">+ Add a parent</button></div>
    <div class="box">${parents.length ? `<ul class="list">${parents.map(p => `<li>${photo(p.photo, p.name, { thumb: true })}<div><b class="t">${esc(p.name)}</b> <span class="pill plain">${esc(LABELS.role[p.role])}</span>
      <div class="s">${[p.breed, p.colour, p.born ? `born ${p.born}` : ""].filter(Boolean).map(esc).join(" · ")}</div></div>
      <div class="ctrl"><button class="btn light sm" type="button" data-edit-parent="${esc(p.id)}">Edit</button><button class="btn danger sm" type="button" data-delete-parent="${esc(p.id)}">Delete</button></div></li>`).join("")}</ul>`
      : `<div class="pad muted">No parents yet. Add your mums and dads with a photo; families love meeting them.</div>`}</div>`);
}
function parentEditor(id) {
  const existing = parents.find(p => p.id === id);
  const p = existing ? { ...existing } : { name: "", role: "mum", breed: "", colour: "", born: "", about: "", healthNotes: "", photo: "" };
  let pic = p.photo; editorUploads = new Set();
  const f = "parent";
  openDialog(existing ? `Edit ${p.name}` : "Add a parent", `<form class="stack" id="${f}" novalidate>
    <div class="row2">${field(f, "name", "Name", `<input <CONTROL maxlength="60" value="${esc(p.name)}">`)}${field(f, "role", "Mum or dad", `<select <CONTROL><option value="mum" ${p.role === "mum" ? "selected" : ""}>Mum</option><option value="dad" ${p.role === "dad" ? "selected" : ""}>Dad</option></select>`)}</div>
    <div class="row2">${field(f, "breed", "Breed", `<input <CONTROL maxlength="80" value="${esc(p.breed)}">`, { optional: true })}${field(f, "colour", "Colour", `<input <CONTROL maxlength="80" value="${esc(p.colour)}">`, { optional: true })}</div>
    ${field(f, "born", "Born", `<input <CONTROL maxlength="20" value="${esc(p.born)}" placeholder="For example: 2022">`, { optional: true })}
    ${field(f, "about", "About", `<textarea <CONTROL maxlength="1500" placeholder="Temperament and personality.">${esc(p.about)}</textarea>`, { optional: true })}
    ${field(f, "healthNotes", "Health", `<textarea <CONTROL maxlength="600" placeholder="Health checks and tests.">${esc(p.healthNotes)}</textarea>`, { optional: true })}
    <div class="field"><span class="label">Photo <span class="opt">(optional)</span></span><div class="photo-grid" id="parentPic"></div><input id="parentFile" type="file" accept="image/*" aria-label="Upload a photo"></div></form>`,
    `<button class="btn" type="submit" form="${f}">${existing ? "Save changes" : "Add parent"}</button><button class="btn light" type="button" data-close>Cancel</button>`,
    async () => { const o = [...editorUploads]; editorUploads = new Set(); await Promise.all(o.map(x => A(`/api/admin/images/${x}`, { method: "DELETE" }).catch(() => {}))); });
  const draw = () => { $("#parentPic").innerHTML = pic ? `<div class="ph"><img src="/api/images/${esc(pic)}/thumb" alt="Photo" data-fallback><div class="tools"><span></span><button type="button" id="parentPicRemove">Remove</button></div></div>` : ""; };
  draw();
  $("#parentPic").addEventListener("click", e => { if (e.target.id === "parentPicRemove") { if (editorUploads.has(pic)) { editorUploads.delete(pic); A(`/api/admin/images/${pic}`, { method: "DELETE" }).catch(() => {}); } pic = ""; draw(); } });
  $("#parentFile").addEventListener("change", async e => {
    const file = e.target.files[0]; e.target.value = ""; if (!file) return;
    try { const [dataUrl, thumbDataUrl] = await Promise.all([resizeImage(file), resizeImage(file, 600, 0.78)]); const { id: pid } = await guarded(() => A("/api/admin/images", { method: "POST", body: { dataUrl, thumbDataUrl } })); if (editorUploads.has(pic)) A(`/api/admin/images/${pic}`, { method: "DELETE" }).catch(() => {}); pic = pid; editorUploads.add(pid); draw(); }
    catch (err) { toast(err.message || "Upload failed.", { error: true }); }
  });
  const form = $("#" + f);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const body = { ...Object.fromEntries(new FormData(form)), photo: pic || "" };
    if (!body.name.trim()) { showFieldErrors(form, { name: "Give them a name." }); return; }
    const btn = $(`button[form="${f}"]`); busy(btn, true);
    try { await guarded(() => A(existing ? `/api/admin/parents/${existing.id}` : "/api/admin/parents", { method: existing ? "PUT" : "POST", body })); editorUploads = new Set(); dlg.close(); toast("Saved"); vParents(); }
    catch (err) { busy(btn, false); showFieldErrors(form, err.fields); formError(form, err.message); }
  });
}
async function vLitters() {
  await refreshCounts();
  const [ps, ls] = await Promise.all([loadParents(), A("/api/admin/litters")]);
  parents = ps; litters = ls.litters;
  const nameOf = pid => parents.find(p => p.id === pid)?.name || "";
  shell("litters", `<div class="a-head"><div><h1>Litters</h1><p>Planned and new litters, shown on the "Upcoming litters" page when published.</p></div><button class="btn sm" type="button" data-edit-litter="new">+ Add a litter</button></div>
    <div class="box">${litters.length ? `<ul class="list">${litters.map(l => `<li class="text"><div><b class="t">${esc([nameOf(l.mum), nameOf(l.dad)].filter(Boolean).join(" × ") || "Litter")}</b> <span class="pill plain">${esc(LABELS.litterStatus[l.status])}</span> <span class="pill ${l.published ? "published" : "draft"}">${l.published ? "Published" : "Draft"}</span>
      <div class="s">${esc(l.when)}${l.details ? ` · ${esc(l.details)}` : ""}</div></div>
      <div class="ctrl"><button class="btn light sm" type="button" data-edit-litter="${esc(l.id)}">Edit</button><button class="btn danger sm" type="button" data-delete-litter="${esc(l.id)}">Delete</button></div></li>`).join("")}</ul>`
      : `<div class="pad muted">No litters yet. Add one so families can reserve early.</div>`}</div>`);
}
function litterEditor(id) {
  const existing = litters.find(l => l.id === id);
  const l = existing ? { ...existing } : { mum: "", dad: "", status: "expected", when: "", details: "", published: true };
  const f = "litter";
  const popts = (role, v) => `<option value="">Not set</option>` + parents.filter(p => p.role === role).map(p => `<option value="${esc(p.id)}" ${v === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  openDialog(existing ? "Edit litter" : "Add a litter", `<form class="stack" id="${f}" novalidate>
    <div class="row2">${field(f, "mum", "Mum", `<select <CONTROL>${popts("mum", l.mum)}</select>`)}${field(f, "dad", "Dad", `<select <CONTROL>${popts("dad", l.dad)}</select>`)}</div>
    <div class="row2">${field(f, "status", "Status", `<select <CONTROL>${Object.entries(LABELS.litterStatus).map(([v, t]) => `<option value="${v}" ${l.status === v ? "selected" : ""}>${t}</option>`).join("")}</select>`)}
      ${field(f, "when", "Expected or born", `<input <CONTROL maxlength="60" value="${esc(l.when)}" placeholder="For example: March 2027">`)}</div>
    ${field(f, "details", "Details", `<textarea <CONTROL maxlength="800" placeholder="Expected colours, how many kittens, anything families should know.">${esc(l.details)}</textarea>`, { optional: true })}
    <label class="checkline"><input type="checkbox" name="published" ${l.published ? "checked" : ""}><span>Show on the website</span></label></form>`,
    `<button class="btn" type="submit" form="${f}">${existing ? "Save changes" : "Add litter"}</button><button class="btn light" type="button" data-close>Cancel</button>`);
  const form = $("#" + f);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const body = { ...Object.fromEntries(new FormData(form)), published: form.published.checked };
    if (!body.when.trim()) { showFieldErrors(form, { when: "Add when the litter is expected or was born." }); return; }
    const btn = $(`button[form="${f}"]`); busy(btn, true);
    try { await guarded(() => A(existing ? `/api/admin/litters/${existing.id}` : "/api/admin/litters", { method: existing ? "PUT" : "POST", body })); dlg.close(); toast("Litter saved"); vLitters(); }
    catch (err) { busy(btn, false); showFieldErrors(form, err.fields); formError(form, err.message); }
  });
}

/* ---------------- messages ---------------- */
async function vMessages() {
  const list = inbox.messages = (await A("/api/admin/messages")).messages;
  await refreshCounts();
  const shown = list.filter(m => byRead("messages", m));
  shell("messages", `<div class="a-head"><div><h1>Messages</h1><p>From the contact form. Unread ones are highlighted. Reply, then mark as replied.</p></div>${markAllButton("messages")}</div>
    ${inboxTools("messages", "Search name, email, phone or message")}<br>
    <div class="box">${shown.length ? `<ul class="list">${shown.map(m => `<li class="text${m.read ? " is-read" : " unread"}" data-row="messages:${esc(m.id)}" data-hay="${hay(m)}"><div>${readMark(m)}<b class="t">${esc(m.name)}</b> <span class="pill ${esc(m.status)}">${esc(MSG_LABEL[m.status] || m.status)}</span>
      <div class="s">${esc(LABELS.topic[m.topic] || m.topic)} · ${esc(fmtDateTime(m.createdAt))}</div>
      <dl class="kv"><dt>Email</dt><dd>${esc(m.email)}</dd>${m.phone ? `<dt>Phone</dt><dd>${esc(m.phone)}</dd>` : ""}</dl><div class="msg">${esc(m.message)}</div>
      <div class="reply-row">${replyLinks("messages", m)}${readButton("messages", m)}</div></div>
      <div class="ctrl"><button class="btn ${m.status === "new" ? "" : "light"} sm" type="button" data-msg-toggle="${esc(m.id)}" data-next="${m.status === "new" ? "replied" : "new"}">${m.status === "new" ? "Mark replied" : "Mark not replied"}</button>
        <button class="btn danger sm" type="button" data-msg-delete="${esc(m.id)}">Delete</button></div></li>`).join("")}</ul>`
      : `<div class="pad muted">${list.length ? (readFilter.messages === "unread" ? "No unread messages. You're all caught up." : "No messages match this filter.") : "No messages yet."}</div>`}
      <div class="pad muted" id="noHits" hidden></div></div>`);
  applySearch("messages");
}

/* ---------------- stories ---------------- */
let stories = [];
async function vStories() {
  await refreshCounts();
  stories = (await A("/api/admin/stories")).stories;
  shell("stories", `<div class="a-head"><div><h1>Happy tails</h1><p>Stories and photos from your adopters. Published stories appear on the website and build trust with new families.</p></div><button class="btn sm" type="button" data-edit-story="new">+ Add a story</button></div>
    <div class="box">${stories.length ? `<ul class="list">${[...stories].sort((a, b) => (b.submitted && !b.published) - (a.submitted && !a.published)).map(s => `<li>${photo(s.photo, s.title, { thumb: true })}<div><b class="t">${esc(s.title)}</b> <span class="pill ${s.published ? "published" : s.submitted ? "new" : "draft"}">${s.published ? "Published" : s.submitted ? "Waiting for approval" : "Draft"}</span>
      <div class="s">${esc(s.animalName || "")}${s.animalName ? " · " : ""}${esc(fmtDate(s.createdAt))}${s.submittedBy ? ` · sent by ${esc(s.submittedBy.name)} (${esc(s.submittedBy.email)})` : ""}</div>
      ${s.submitted && !s.published ? `<div class="msg">${esc(s.body)}</div>` : ""}</div>
      <div class="ctrl">${s.submitted && !s.published ? `<button class="btn sm" type="button" data-approve-story="${esc(s.id)}">Approve &amp; publish</button>` : ""}<button class="btn light sm" type="button" data-edit-story="${esc(s.id)}">Edit</button><button class="btn danger sm" type="button" data-delete-story="${esc(s.id)}">Delete</button></div></li>`).join("")}</ul>`
      : `<div class="pad muted">No stories yet. When a kitten settles into their new home, ask the family for a photo and a few words.</div>`}</div>`);
}
function storyEditor(id) {
  const existing = stories.find(s => s.id === id);
  const s = existing ? { ...existing } : { title: "", animalName: "", body: "", photo: "", published: true };
  let pic = s.photo; editorUploads = new Set();
  const f = "story";
  openDialog(existing ? "Edit story" : "Add a story", `<form class="stack" id="${f}" novalidate>
    ${field(f, "title", "Title", `<input <CONTROL maxlength="120" value="${esc(s.title)}" placeholder="For example: Bluebell's first Christmas at home">`)}
    ${field(f, "animalName", "Pet's name", `<input <CONTROL maxlength="60" value="${esc(s.animalName)}">`, { optional: true })}
    ${field(f, "body", "Story", `<textarea <CONTROL class="tall" maxlength="5000">${esc(s.body)}</textarea>`)}
    <div class="field"><span class="label">Photo <span class="opt">(optional)</span></span><div class="photo-grid" id="storyPic"></div><input id="storyFile" type="file" accept="image/*" aria-label="Upload story photo"></div>
    <label class="checkline"><input type="checkbox" name="published" ${s.published ? "checked" : ""}><span>Published on the website</span></label></form>`,
    `<button class="btn" type="submit" form="${f}">Save story</button><button class="btn light" type="button" data-close>Cancel</button>`,
    async () => { const o = [...editorUploads]; editorUploads = new Set(); await Promise.all(o.map(p => A(`/api/admin/images/${p}`, { method: "DELETE" }).catch(() => {}))); });
  const draw = () => { $("#storyPic").innerHTML = pic ? `<div class="ph"><img src="/api/images/${esc(pic)}" alt="Story photo" data-fallback><div class="tools"><span></span><button type="button" id="storyPicRemove">Remove</button></div></div>` : ""; };
  draw();
  $("#storyPic").addEventListener("click", e => { if (e.target.id === "storyPicRemove") { if (editorUploads.has(pic)) { editorUploads.delete(pic); A(`/api/admin/images/${pic}`, { method: "DELETE" }).catch(() => {}); } pic = ""; draw(); } });
  $("#storyFile").addEventListener("change", async e => {
    const file = e.target.files[0]; e.target.value = ""; if (!file) return;
    try { const [dataUrl, thumbDataUrl] = await Promise.all([resizeImage(file), resizeImage(file, 600, 0.78)]); const { id: pid } = await guarded(() => A("/api/admin/images", { method: "POST", body: { dataUrl, thumbDataUrl } })); if (editorUploads.has(pic)) A(`/api/admin/images/${pic}`, { method: "DELETE" }).catch(() => {}); pic = pid; editorUploads.add(pid); draw(); }
    catch (err) { toast(err.message || "Upload failed.", { error: true }); }
  });
  const form = $("#" + f);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const body = { ...Object.fromEntries(new FormData(form)), published: form.published.checked, photo: pic || "" };
    const btn = $(`button[form="${f}"]`); busy(btn, true);
    try { await guarded(() => A(existing ? `/api/admin/stories/${existing.id}` : "/api/admin/stories", { method: existing ? "PUT" : "POST", body })); editorUploads = new Set(); dlg.close(); toast("Story saved"); vStories(); }
    catch (err) { busy(btn, false); showFieldErrors(form, err.fields); formError(form, err.message); }
  });
}

/* ---------------- settings ---------------- */
async function vSettings() {
  await refreshCounts();
  settings = (await A("/api/admin/settings")).settings;
  const f = "settings", s = settings;
  const inp = (name, label, opts = {}, attrs = "") => field(f, name, label, `<input <CONTROL ${attrs} value="${esc(s[name] ?? "")}">`, opts);
  shell("settings", `<div class="a-head"><div><h1>Settings</h1><p>These details appear across your whole website.</p></div></div>
    <div class="box"><h2>Appearance</h2><div class="pad"><div class="theme-pick" role="group" aria-label="Theme">
      <button type="button" data-theme-set="auto">Auto</button><button type="button" data-theme-set="light">Light</button><button type="button" data-theme-set="dark">Dark</button></div>
      <p class="hint mt-s">Auto follows your phone or computer (dark at night if it's set that way). Saved on this device only. Visitors pick their own with the sun/moon button.</p></div></div>
    <div class="box" id="alertsBox"><h2>Email alerts</h2><div class="pad" id="alertsPad"><div class="loading" role="status"><div class="spinner"></div></div></div></div>
    <div class="box"><div class="pad"><form class="stack" id="${f}" novalidate>
      <fieldset><legend>Your business</legend>
        <div class="row2">${inp("rescueName", "Business name", {}, 'maxlength="60"')}${inp("tagline", "Tagline", { optional: true }, 'maxlength="120"')}</div>
        <div class="row2">${inp("town", "Town", { optional: true }, 'maxlength="60"')}${inp("region", "County or region", { optional: true }, 'maxlength="60"')}</div>
        ${inp("licenceNumber", "Breeding licence number", { optional: true, hint: "Shown in the footer and About page if set." }, 'maxlength="60"')}
        ${field(f, "aboutText", "About you", `<textarea <CONTROL class="tall" maxlength="5000" placeholder="Your story: how you started, how you raise and train your kittens. Leave a blank line between paragraphs.">${esc(s.aboutText)}</textarea>`, { optional: true, hint: "Leave blank to use the standard text." })}</fieldset>
      <fieldset><legend>Contact &amp; social</legend>
        <div class="row2">${inp("email", "Public email", { optional: true }, 'type="email" maxlength="200"')}${inp("phone", "Public phone", { optional: true }, 'type="tel" maxlength="30"')}</div>
        <div class="row2">${inp("facebookUrl", "Facebook page link", { optional: true }, 'type="url" maxlength="300"')}${inp("instagramUrl", "Instagram link", { optional: true }, 'type="url" maxlength="300"')}</div></fieldset>
      <fieldset><legend>Fees, payment &amp; delivery</legend>
        <div class="row2">${currencyField(f, s.currency)}${field(f, "goHomeWeeks", "Kittens go home at (weeks)", `<input <CONTROL type="number" min="8" max="20" step="1" value="${s.goHomeWeeks ?? 13}">`, { hint: "Used to show each kitten's ready date." })}</div>
        <div class="row2">${field(f, "defaultFee", "Default kitten fee", `<input <CONTROL type="number" min="0" step="1" inputmode="decimal" value="${s.defaultFee ?? ""}">`, { optional: true, hint: "Used when a kitten has no fee of its own." })}
          ${field(f, "defaultReservationFee", "Default reservation fee", `<input <CONTROL type="number" min="0" step="1" inputmode="decimal" value="${s.defaultReservationFee ?? ""}">`, { optional: true, hint: "Refundable if you can't deliver the kitten." })}</div>
        ${field(f, "feeIncludes", "What the kitten fee includes", `<textarea <CONTROL maxlength="400">${esc(s.feeIncludes)}</textarea>`, { optional: true })}
        ${field(f, "paymentInfo", "Payment information", `<textarea <CONTROL maxlength="800">${esc(s.paymentInfo)}</textarea>`, { optional: true, hint: "Shown on How it works and in the FAQ." })}
        ${field(f, "deliveryInfo", "Delivery information", `<textarea <CONTROL maxlength="800">${esc(s.deliveryInfo)}</textarea>`, { optional: true, hint: "For example, areas you deliver to and any delivery charge." })}</fieldset>
      <fieldset><legend>Announcement bar</legend>
        ${inp("announcement", "Message at the top of every page", { optional: true, hint: "For example: 'New litter: 4 kittens available to reserve'. Leave blank to hide." }, 'maxlength="160"')}</fieldset>
      <div><button class="btn" type="submit">Save settings</button></div></form></div></div>
    <div class="box" id="securityBox"><h2>Security: sign-in email and password</h2><div class="pad" id="securityPad"><div class="loading" role="status"><div class="spinner"></div></div></div></div>`);
  renderSecurity();
  renderAlerts();
  wireCurrency(f);
  const form = $("#" + f);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const btn = $("button[type=submit]", form); busy(btn, true); formError(form, "");
    try { settings = (await guarded(() => A("/api/admin/settings", { method: "PUT", body: settingsBody(form) }))).settings; busy(btn, false); showFieldErrors(form, {}); toast("Settings saved"); renderBrand(); }
    catch (err) { busy(btn, false); showFieldErrors(form, err.fields); formError(form, err.message); }
  });
}

/* ---------------- email alerts ---------------- */
function alertState(st) {
  if (!st.key) return ["off", "Not connected yet", "Email needs a free Resend account and one key in Netlify. Follow the steps below once; it takes about 10 minutes."];
  if (!st.to) return ["warn", "Almost there", "Email is connected. Add the address alerts should go to, then save."];
  return ["on", "Alerts are on", `New enquiries and messages are emailed to ${st.to}.`];
}
let scrollToAlerts = false;
async function renderAlerts() {
  const pad = $("#alertsPad"); if (!pad) return;
  let d;
  try { d = await guarded(() => A("/api/admin/alerts")); } catch (err) { pad.innerHTML = `<div class="form-error" role="alert">${esc(err.message)}</div>`; return; }
  if (!d || !$("#alertsPad")) return;
  const { prefs, status: st, last } = d, f = "alerts";
  const [cls, title, text] = alertState(st);
  const chk = (name, label, hint = "", disabled = false) => `<label class="checkline"><input type="checkbox" name="${name}" ${prefs[name] ? "checked" : ""} ${disabled ? "disabled" : ""}><span>${label}${hint ? `<span class="hint d-block">${hint}</span>` : ""}</span></label>`;
  const lastLine = last ? `<p class="alert-last ${last.sent ? "ok" : "bad"}" id="alertLast">${last.sent ? "✓ Last email sent" : "✗ Last email failed"} ${esc(fmtDateTime(last.at))}: ${esc(last.subject)}${last.sent ? "" : `<br><b>Why:</b> ${esc(last.reason)}`}</p>` : `<p class="hint" id="alertLast">No alert emails sent yet.</p>`;
  pad.innerHTML = `<div class="alert-status ${cls}" role="status"><i aria-hidden="true"></i><div><b>${title}</b><span>${esc(text)}</span></div></div>
    <form class="stack mt-m" id="${f}" novalidate>
      ${field(f, "to", "Send alerts to", `<input <CONTROL type="text" inputmode="email" autocomplete="email" maxlength="600" value="${esc(prefs.to || st.to || "")}" placeholder="you@example.com">`, { hint: "Your own email. To alert more than one person, separate the addresses with commas." })}
      <fieldset><legend class="hint">Email me when…</legend><div class="stack-s">
        ${chk("enquiries", "A family sends an enquiry (reserve or adopt)")}
        ${chk("messages", "Someone sends a message from the Contact page")}
        ${chk("stories", "A family shares a happy tail for approval")}</div></fieldset>
      <fieldset><legend class="hint">Families</legend>
        ${chk("confirm", "Send families a short \"We've received your enquiry\" email", st.domain ? "Sent from " + esc(st.from) + ". Replies come to your public email." : "Starts working once pawfamilyrehoming.com is verified in Resend (step 4 below). Until then, nothing is sent to families.")}</fieldset>
      <div class="btn-row"><button class="btn" type="submit">Save alerts</button><button class="btn light" type="button" id="alertTest" ${st.key ? "" : "disabled"}>Send a test email</button></div>
      ${lastLine}
    </form>
    <details class="setup-steps mt-m" ${st.key ? "" : "open"}><summary>How to connect email${st.key ? " (done)" : " (one-time, about 10 minutes)"}</summary><ol>
      <li><b>Create a free account</b> at resend.com, using the email you want alerts sent to.</li>
      <li><b>In Resend, open API Keys → Create API key</b> (permission: Sending access). Copy it. Don't paste it in chat or anywhere else.</li>
      <li><b>In Netlify:</b> Site configuration → Environment variables → Add a variable. Key <code>RESEND_API_KEY</code>, value: the key, scope Production, mark it secret. Then Deploys → Trigger deploy. Come back here and press <b>Send a test email</b>.</li>
      <li><b>So emails can also go to families:</b> in Resend → Domains → Add domain → <code>pawfamilyrehoming.com</code>. Add the records it shows in Porkbun → DNS (keep the existing email-forwarding records). When it says Verified, add <code>MAIL_FROM</code> in Netlify with the value <code>Pawfamily &lt;hello@pawfamilyrehoming.com&gt;</code> and redeploy.</li>
    </ol><p class="hint">Until step 4 is done, Resend only delivers to the email you signed up with, so use that address above.</p></details>`;
  if (scrollToAlerts) { scrollToAlerts = false; $("#alertsBox").scrollIntoView({ block: "start" }); }
  const form = $("#" + f);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const btn = $("button[type=submit]", form); busy(btn, true); formError(form, "");
    const body = { to: form.to.value, enquiries: form.enquiries.checked, messages: form.messages.checked, stories: form.stories.checked, confirm: form.confirm.checked };
    try { await guarded(() => A("/api/admin/alerts", { method: "PUT", body })); toast("Alert settings saved"); refreshCounts().catch(() => {}); renderAlerts(); }
    catch (err) { busy(btn, false); showFieldErrors(form, err.fields); formError(form, err.message); }
  });
  $("#alertTest").addEventListener("click", async e => {
    const btn = e.currentTarget; busy(btn, true, "Sending…"); formError(form, "");
    try { const r = await guarded(() => A("/api/admin/alerts/test", { method: "POST" })); toast(`Test email sent to ${r.to}. Check your inbox (and spam).`); renderAlerts(); }
    catch (err) { busy(btn, false); formError(form, err.message); }
  });
}

/* ---------------- currency picker ---------------- */
const CURRENCIES = [["$", "US dollar"], ["£", "British pound"], ["€", "Euro"], ["CA$", "Canadian dollar"], ["A$", "Australian dollar"],
  ["₦", "Nigerian naira"], ["GH₵", "Ghanaian cedi"], ["R", "South African rand"], ["KSh", "Kenyan shilling"]];
function currencyField(f, current) {
  const known = CURRENCIES.some(([sym]) => sym === current);
  const opts = CURRENCIES.map(([sym, name]) => `<option value="${esc(sym)}" ${sym === current ? "selected" : ""}>${esc(name)} (${esc(sym)})</option>`).join("")
    + `<option value="other" ${known ? "" : "selected"}>Other…</option>`;
  return `<div>${field(f, "currency", "Currency", `<select <CONTROL>${opts}</select>`, { hint: `Prices will show like ${money(1500, current || "$")}.` })}
    <div class="field" id="currencyOtherWrap" ${known ? "hidden" : ""}><label for="${f}-currencyOther">Your currency symbol</label>
      <input id="${f}-currencyOther" name="currencyOther" maxlength="3" value="${known ? "" : esc(current || "")}" aria-describedby="hint-${f}-currencyOther err-${f}-currencyOther">
      <span class="hint" id="hint-${f}-currencyOther">Up to 3 characters, for example ¥ or CHF.</span><span class="err" id="err-${f}-currencyOther"></span></div></div>`;
}
function wireCurrency(f) {
  const sel = $(`#${f}-currency`), other = $(`#${f}-currencyOther`), wrap = $("#currencyOtherWrap"), hint = $(`#hint-${f}-currency`);
  const sym = () => (sel.value === "other" ? other.value.trim() : sel.value);
  const update = () => { wrap.hidden = sel.value !== "other"; hint.textContent = sym() ? `Prices will show like ${money(1500, sym())}.` : "Type your currency symbol below."; };
  sel.addEventListener("change", () => { update(); if (sel.value === "other") other.focus(); });
  other.addEventListener("input", update);
}
function settingsBody(form) {
  const body = Object.fromEntries(new FormData(form));
  if (body.currency === "other") body.currency = (body.currencyOther || "").trim();
  delete body.currencyOther;
  return body;
}

async function renderSecurity() {
  const sec = await guarded(() => A("/api/admin/security")); if (!sec) return;
  const f = "security";
  $("#securityPad").innerHTML = `
    ${sec.source === "netlify" ? `<div class="setup-note">You're using the <b>temporary</b> sign-in details. Choose your own below. Once you do, only you will know your password.</div><br>` : `<p class="muted">Last changed ${esc(fmtDateTime(sec.updatedAt))}.</p><br>`}
    <form class="stack" id="${f}" novalidate>
      ${field(f, "newEmail", "Sign-in email", `<input <CONTROL type="email" autocomplete="username" maxlength="200" value="${esc(sec.email)}">`, { hint: "The email you use to sign in here. It isn't shown on the website." })}
      <div class="row2">${field(f, "newPassword", "New password", `<input <CONTROL type="password" autocomplete="new-password" maxlength="200">`, { optional: true, hint: "At least 12 characters. A short sentence is easy to remember and hard to guess." })}
        ${field(f, "confirmPassword", "Repeat new password", `<input <CONTROL type="password" autocomplete="new-password" maxlength="200">`, { optional: true })}</div>
      ${field(f, "currentPassword", "Current password", `<input <CONTROL type="password" autocomplete="current-password" maxlength="200">`, { hint: "Needed to confirm it's you." })}
      <div><button class="btn" type="submit">Update sign-in details</button></div>
      <p class="hint">Changing your password signs out every other device. Forgotten it? Whoever manages your Netlify account can reset it (see docs/SETUP.md).</p></form>`;
  const form = $("#" + f);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(form)), errs = {};
    if (!d.currentPassword) errs.currentPassword = "Enter your current password.";
    if (d.newPassword && d.newPassword.length < 12) errs.newPassword = "Use at least 12 characters.";
    else if (d.newPassword && d.newPassword !== d.confirmPassword) errs.confirmPassword = "The two new passwords don't match.";
    formError(form, ""); if (showFieldErrors(form, errs)) return;
    const btn = $("button[type=submit]", form); busy(btn, true);
    try {
      const res = await guarded(() => A("/api/admin/security", { method: "PUT", body: d })); if (!res) return;
      me.source = "dashboard";
      toast(res.passwordChanged ? "Password changed. Other devices have been signed out." : "Sign-in email updated.");
      renderSecurity();
    } catch (err) { busy(btn, false); form.currentPassword.value = ""; showFieldErrors(form, err.fields); formError(form, err.message); }
  });
}

/* ---------------- waiting list ---------------- */
async function vWaitlist() {
  await refreshCounts();
  const { waitlist, emailReady } = await A("/api/admin/waitlist");
  const want = w => [w.sex === "any" ? "" : LABELS.sex[w.sex], w.ageGroup === "any" ? "" : LABELS.age[w.ageGroup].toLowerCase(), w.species === "any" ? "any kitten" : LABELS.species[w.species].toLowerCase()].filter(Boolean).join(" ");
  shell("waitlist", `<div class="a-head"><div><h1>Waiting list</h1><p>People who asked to be emailed when a matching kitten is available. When you list a kitten as Available, matching people are emailed automatically, once.</p></div></div>
    ${emailReady ? "" : `<div class="setup-note"><b>Alerts are switched off for now.</b> They start automatically once email is set up with your own domain (RESEND_API_KEY and MAIL_FROM in Netlify; see docs/SETUP.md). People can still join the list.</div><br>`}
    <div class="box">${waitlist.length ? `<ul class="list">${waitlist.map(w => `<li class="text"><div><b class="t">${esc(w.name)}</b> <span class="pill plain">Wants: ${esc(want(w))}</span>
      <div class="s">${esc(w.email)} · joined ${esc(fmtDate(w.createdAt))} · ${(w.notified || []).length} alert${(w.notified || []).length === 1 ? "" : "s"} sent</div></div>
      <div class="ctrl"><button class="btn danger sm" type="button" data-delete-wait="${esc(w.id)}">Remove</button></div></li>`).join("")}</ul>`
      : `<div class="pad muted">Nobody on the waiting list yet. Visitors can join at the bottom of the "Our kittens" page.</div>`}</div>`);
}

/* ---------------- visitors ---------------- */
let statsDays = 30;
const SOURCE_NAMES = { facebook: "Facebook", instagram: "Instagram", whatsapp: "WhatsApp", tiktok: "TikTok", x: "X (Twitter)", pinterest: "Pinterest",
  youtube: "YouTube", google: "Google search", bing: "Bing search", duckduckgo: "DuckDuckGo", yahoo: "Yahoo search", email: "Email", sms: "Text message",
  direct: "Direct (typed in, bookmark or an app)", other: "Other" };
const sourceName = k => SOURCE_NAMES[k] || (k.startsWith("site:") ? k.slice(5) : k.startsWith("link:") ? `Link tagged “${k.slice(5)}”` : k);
const regionNames = (() => { try { return new Intl.DisplayNames(["en"], { type: "region" }); } catch { return null; } })();
const countryName = code => (code === "??" ? "Unknown" : regionNames?.of(code) || code);
const flag = code => (/^[A-Z]{2}$/.test(code) ? String.fromCodePoint(...[...code].map(c => 0x1f1a5 + c.charCodeAt(0))) + " " : "");
const DEVICE_NAMES = { phone: "Phone", tablet: "Tablet", computer: "Computer" };
const meter = pct => `<svg class="meter" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><rect class="meter-track" width="100" height="6" rx="3" fill="#f3e3e1"/><rect class="meter-fill" width="${Math.max(1, Math.min(100, pct)).toFixed(1)}" height="6" rx="3" fill="#a4515a"/></svg>`;
async function vVisitors() {
  await refreshCounts();
  const st = await A(`/api/admin/stats?days=${statsDays}`);
  const max = Math.max(1, ...st.days.map(d => d.views));
  const W = 600, H = 140, bw = W / st.days.length;
  const bars = st.days.map((d, i) => { const h = Math.round((d.views / max) * (H - 20)); return `<rect x="${(i * bw + (bw > 6 ? 2 : 0.5)).toFixed(1)}" y="${H - h}" width="${Math.max(1, bw - (bw > 6 ? 4 : 1)).toFixed(1)}" height="${h}" rx="${bw > 6 ? 3 : 1}" class="${i === st.days.length - 1 ? "chart-now" : "chart-bar"}" fill="${i === st.days.length - 1 ? "#a4515a" : "#e9bcb9"}"><title>${esc(fmtDate(d.date))}: ${d.visits} visit${d.visits === 1 ? "" : "s"}, ${d.views} page view${d.views === 1 ? "" : "s"}</title></rect>`; }).join("");
  const pageName = k => ({ "/": "Home", "/adopt": "Our kittens", "/adopt/(pet)": "Kitten pages", "/parents": "Meet the parents", "/litters": "Upcoming litters", "/how-to-adopt": "How it works", "/happy-tails": "Happy tails", "/about": "About", "/faq": "FAQ", "/contact": "Contact", "/privacy": "Privacy" }[k] || k);
  const rows = (list, f = x => x, unit = "views") => list.length ? `<ul class="list">${list.map(r => `<li class="text count-row"><div><b class="t">${esc(f(r.key))}</b></div><div class="ctrl"><b>${r.views}</b>&nbsp;<span class="s">${r.views === 1 ? unit.replace(/s$/, "") : unit}</span></div></li>`).join("")}</ul>` : `<div class="pad muted">No visits counted yet.</div>`;
  const shareRows = (list, f) => { const tot = list.reduce((t, r) => t + r.views, 0); return list.length && tot ? `<ul class="list share-list">${list.map(r => { const pct = (r.views / tot) * 100; return `<li class="text"><div class="grow"><div class="share-top"><b class="t">${f(r.key)}</b><span class="s"><b>${Math.round(pct)}%</b> · ${r.views} visit${r.views === 1 ? "" : "s"}</span></div>${meter(pct)}</div></li>`; }).join("")}</ul>` : `<div class="pad muted">No visits counted yet. Visits from now on show here.</div>`; };
  const topSrc = st.sources[0];
  const seg = [7, 30, 90].map(n => `<button class="chip ${n === statsDays ? "on" : ""}" type="button" data-stats-days="${n}" aria-pressed="${n === statsDays}">${n} days</button>`).join("");
  shell("visitors", `<div class="a-head"><div><h1>Visitors</h1><p>Anonymous counts: no cookies, no personal data. Your own visits while signed in here aren't counted.</p></div><div class="chips" role="group" aria-label="Period">${seg}</div></div>
    <div class="stats"><div class="stat hl"><b>${st.visits}</b><span>Visits, last ${statsDays} days</span></div><div class="stat"><b>${st.total}</b><span>Page views, last ${statsDays} days</span></div>
      <div class="stat"><b>${st.days[st.days.length - 1].views}</b><span>Page views today</span></div><div class="stat"><b>${topSrc ? Math.round((topSrc.views / Math.max(1, st.visits)) * 100) + "%" : "–"}</b><span>${topSrc ? `Top source: ${esc(sourceName(topSrc.key))}` : "Top source"}</span></div></div>
    <div class="box"><h2>Last ${statsDays} days</h2><div class="pad"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Daily page views for the last ${statsDays} days">${bars}</svg></div></div>
    <div class="box"><h2>Where visitors come from</h2>${shareRows(st.sources, k => esc(sourceName(k)))}
      <p class="hint pad-x">WhatsApp and some apps hide where a visit came from, so it shows as “Direct”. Use <b>Share link</b> on a kitten (Kittens page) to see those visits by name.</p></div>
    <div class="stats-2"><div class="box"><h2>Countries</h2>${shareRows(st.countries, k => esc(flag(k) + countryName(k)))}</div>
      <div class="box"><h2>Phone or computer</h2>${shareRows(st.devices, k => esc(DEVICE_NAMES[k] || k))}</div></div>
    <div class="box"><h2>Most viewed kittens</h2>${rows(st.topPets)}</div>
    <div class="box"><h2>Most viewed pages</h2>${rows(st.topPages, pageName)}</div>`);
}

/* Share links: the same kitten page, tagged so its visits show under the right source in Visitors. */
function shareDialog(slug) {
  const a = pets.find(p => p.slug === slug); if (!a) return;
  const base = `${location.origin}/adopt/${a.slug}`;
  const link = src => `${base}?src=${src}`;
  const text = `Meet ${a.name}! ${link("whatsapp")}`;
  const row = (src, label) => `<div class="field"><label for="share-${src}">${label}</label><div class="copy-row"><input id="share-${src}" readonly value="${esc(link(src))}"><button class="btn light sm" type="button" data-copy="share-${src}">Copy</button></div></div>`;
  openDialog(`Share ${a.name}`, `<p class="muted">Use the matching link when you post, so you can see in <b>Visitors</b> how many people each one brings.</p>
    <div class="share-fields mt-s">${row("facebook", "For Facebook")}${row("whatsapp", "For WhatsApp")}${row("instagram", "For Instagram (bio or story link)")}${row("tiktok", "For TikTok")}</div>
    <div class="btn-row mt-m"><a class="btn sm" href="https://wa.me/?text=${encodeURIComponent(text)}" target="_blank" rel="noopener noreferrer">Send on WhatsApp</a><a class="btn light sm" href="https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(link("facebook"))}" target="_blank" rel="noopener noreferrer">Post on Facebook</a></div>`,
    `<button class="btn light" type="button" data-close>Done</button>`);
}
async function copyField(id, btn) {
  const input = $("#" + id); let done = false;
  try { await navigator.clipboard.writeText(input.value); done = true; } catch { input.select(); try { done = document.execCommand("copy"); } catch { /* manual copy */ } }
  btn.textContent = done ? "Copied ✓" : "Select and copy"; setTimeout(() => { if (btn.isConnected) btn.textContent = "Copy"; }, 2000);
}

/* ---------------- more (phones) ---------------- */
async function vMore() {
  await refreshCounts();
  const go = (h, l) => `<a href="#${h}">${l}<span aria-hidden="true">›</span></a>`;
  shell("more", `<div class="a-head"><div><h1>More</h1><p>Everything else for running your website.</p></div></div>
    <div class="box more-links">${go("parents", "Parents")}${go("litters", "Litters")}${go("stories", `Happy tails${counts.stories ? ` (${counts.stories} to approve)` : ""}`)}${go("waitlist", "Waiting list")}${go("visitors", "Visitors")}${go("settings", "Settings &amp; security")}${go("backup", "Backup")}
      <a href="/" target="_blank" rel="noopener">View website<span aria-hidden="true">↗</span></a>
      <button type="button" id="logoutMore">Sign out</button></div>`);
}

/* ---------------- backup ---------------- */
async function vBackup() {
  await refreshCounts();
  const { backups } = await A("/api/admin/backups");
  shell("backup", `<div class="a-head"><div><h1>Backup</h1><p>A full copy of kittens, enquiries (with payments and delivery), messages, parents, litters, stories, waiting list and settings.</p></div></div>
    <div class="box"><h2>Automatic monthly backups</h2><div class="pad"><p>A backup is saved automatically on the 1st of every month, and the last 12 are kept here.${summary?.email?.owner ? " You'll get an email each time." : ""} Photos stay on the website and aren't included.</p>
      <div class="btn-row mt-m"><button class="btn light" type="button" id="backupNow">Save a backup now</button></div></div>
      ${backups.length ? `<ul class="list">${backups.map(d => `<li class="text"><div><b class="t">${esc(fmtDate(d, true))}</b></div><div class="ctrl"><button class="btn light sm" type="button" data-backup-dl="${esc(d)}">Download</button></div></li>`).join("")}</ul>` : `<div class="pad muted">No automatic backups yet. The first one is saved on the 1st of next month, or press "Save a backup now".</div>`}</div>
    <div class="box"><h2>Download right now</h2><div class="pad"><p>Get a copy of everything as it is this minute.</p>
      <div class="btn-row mt-m"><button class="btn" type="button" id="downloadBackup">Download backup</button></div>
      <p class="hint mt-m">Backups contain adopters' personal details. Store them privately and delete old copies you no longer need.</p></div></div>`);
}
async function downloadBackup(btn, date) {
  busy(btn, true, "Preparing…");
  try {
    const data = await guarded(() => A(date ? `/api/admin/backups/${date}` : "/api/admin/export"));
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob), a = document.createElement("a");
    a.href = url; a.download = `pawfamily-backup-${date || new Date().toISOString().slice(0, 10)}.json`; document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000); toast("Backup downloaded");
  } catch (err) { toast(err.message, { error: true }); }
  busy(btn, false);
}

/* ---------------- events ---------------- */
function confirmStep(btn, run) {
  if (btn.dataset.armed) return run();
  const label = btn.textContent; btn.dataset.armed = "1"; btn.textContent = "Click again to confirm";
  setTimeout(() => { if (btn.isConnected) { delete btn.dataset.armed; btn.textContent = label; } }, 3500);
}
const act = fn => guarded(fn).catch(err => toast(err.message, { error: true }));
document.addEventListener("click", e => {
  // Replying (email, call, WhatsApp) counts as reading it. The link still opens normally.
  const r = e.target.closest("a[data-mark-read]");
  if (r) { const [kind, id] = r.dataset.markRead.split(":"); act(() => setRead(kind, id, true, { quiet: true })); return; }
  // Opening an enquiry's details (on a phone they start closed) counts as reading it. Only a real tap counts:
  // on a computer the details start open, and that alone must not mark everything as read.
  const sum = e.target.closest("details[data-open-read] > summary");
  if (sum && !sum.parentElement.open) { const [kind, id] = sum.parentElement.dataset.openRead.split(":"); act(() => setRead(kind, id, true, { quiet: true })); return; }
  if (e.target.closest("a[data-goto-alerts]")) scrollToAlerts = true;
  const go = e.target.closest("a[data-go-unread]");
  if (go) { readFilter[go.dataset.goUnread] = "unread"; if (go.dataset.goUnread === "applications") appFilter = "all"; return; }
  const b = e.target.closest("button"); if (!b) return;
  if (b.hasAttribute("data-close")) { dlg.close(); return; }
  if (b.id === "logout" || b.id === "logoutMore") { act(async () => { await api("/api/auth/logout", { method: "POST" }); me.signedIn = false; location.hash = ""; renderLogin(); toast("Signed out"); }); return; }
  if (b.hasAttribute("data-new-pet")) return petEditor(null);
  if (b.dataset.sharePet) return shareDialog(b.dataset.sharePet);
  if (b.dataset.copy) return copyField(b.dataset.copy, b);
  if (b.dataset.statsDays) { statsDays = Number(b.dataset.statsDays); act(vVisitors); return; }
  if (b.dataset.editPet) return petEditor(b.dataset.editPet);
  if (b.dataset.deletePet) return confirmStep(b, () => act(async () => { await A(`/api/admin/animals/${b.dataset.deletePet}`, { method: "DELETE" }); toast("Pet deleted"); vPets(); }));
  if (b.dataset.appFilter) { appFilter = b.dataset.appFilter; act(vApplications); return; }
  if (b.dataset.readFilter) { const [kind, v] = b.dataset.readFilter.split(":"); readFilter[kind] = v; act(kind === "applications" ? vApplications : vMessages); return; }
  if (b.dataset.readToggle) { const [kind, id] = b.dataset.readToggle.split(":"); return act(() => setRead(kind, id, b.dataset.read === "1")); }
  if (b.dataset.readAll) return act(() => { busy(b, true); return markAllRead(b.dataset.readAll); });
  if (b.dataset.appSave) {
    const id = b.dataset.appSave;
    const li = $(`[data-enquiry="${CSS.escape(id)}"]`);
    const body = { status: $(`[data-app-status="${CSS.escape(id)}"]`).value, notes: $(`[data-notes="${CSS.escape(id)}"]`).value, docs: $$("[data-doc]:checked", li).map(c => c.dataset.doc) };
    $$("[data-pay]", li).forEach(i => { body[i.dataset.pay] = i.value; });
    return act(async () => { busy(b, true); await A(`/api/admin/applications/${id}`, { method: "PUT", body }); toast("Enquiry updated"); vApplications(); });
  }
  if (b.dataset.appDelete) return confirmStep(b, () => act(async () => { await A(`/api/admin/applications/${b.dataset.appDelete}`, { method: "DELETE" }); toast("Enquiry deleted"); vApplications(); }));
  if (b.dataset.msgToggle) return act(async () => { await A(`/api/admin/messages/${b.dataset.msgToggle}`, { method: "PUT", body: { status: b.dataset.next } }); vMessages(); });
  if (b.dataset.msgDelete) return confirmStep(b, () => act(async () => { await A(`/api/admin/messages/${b.dataset.msgDelete}`, { method: "DELETE" }); toast("Message deleted"); vMessages(); }));
  if (b.dataset.editStory) return storyEditor(b.dataset.editStory === "new" ? null : b.dataset.editStory);
  if (b.dataset.deleteStory) return confirmStep(b, () => act(async () => { await A(`/api/admin/stories/${b.dataset.deleteStory}`, { method: "DELETE" }); toast("Story deleted"); vStories(); }));
  if (b.id === "downloadBackup") return downloadBackup(b);
  if (b.dataset.editParent) return parentEditor(b.dataset.editParent === "new" ? null : b.dataset.editParent);
  if (b.dataset.deleteParent) return confirmStep(b, () => act(async () => { await A(`/api/admin/parents/${b.dataset.deleteParent}`, { method: "DELETE" }); parentsCache = null; toast("Parent deleted"); vParents(); }));
  if (b.dataset.editLitter) return litterEditor(b.dataset.editLitter === "new" ? null : b.dataset.editLitter);
  if (b.dataset.deleteLitter) return confirmStep(b, () => act(async () => { await A(`/api/admin/litters/${b.dataset.deleteLitter}`, { method: "DELETE" }); toast("Litter deleted"); vLitters(); }));
  if (b.dataset.backupDl) return downloadBackup(b, b.dataset.backupDl);
  if (b.id === "backupNow") return act(async () => { busy(b, true, "Saving…"); await A("/api/admin/backups", { method: "POST" }); toast("Backup saved"); vBackup(); });
  if (b.dataset.approveStory) {
    const st = stories.find(x => x.id === b.dataset.approveStory);
    return act(async () => { await A(`/api/admin/stories/${st.id}`, { method: "PUT", body: { title: st.title, animalName: st.animalName || "", body: st.body, photo: st.photo || "", published: true } }); toast("Story published"); vStories(); });
  }
  if (b.dataset.deleteWait) return confirmStep(b, () => act(async () => { await A(`/api/admin/waitlist/${b.dataset.deleteWait}`, { method: "DELETE" }); toast("Removed from the waiting list"); vWaitlist(); }));
});
document.addEventListener("change", e => {
  const t = e.target;
  if (t.dataset.petStatus) {
    const a = pets.find(p => p.id === t.dataset.petStatus);
    act(async () => { await A(`/api/admin/animals/${a.id}`, { method: "PUT", body: { ...petPayload(a), status: t.value } }); toast(`${a.name} is now ${LABELS.status[t.value].toLowerCase()}`); vPets(); });
  }
});
document.addEventListener("input", e => {
  const t = e.target; if (!t.dataset.search) return;
  searchQ[t.dataset.search] = t.value; applySearch(t.dataset.search);
});
dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });
window.addEventListener("hashchange", route);

/* ---------------- router & boot ---------------- */
const VIEWS = { overview: vOverview, pets: vPets, applications: vApplications, parents: vParents, litters: vLitters, messages: vMessages, stories: vStories, waitlist: vWaitlist, visitors: vVisitors, settings: vSettings, backup: vBackup, more: vMore };
function renderBrand() { $("#adminBrand").innerHTML = `${LOGO}<span><b>${esc(settings?.rescueName || "Pawfamily")}</b><small>Owner dashboard</small></span>`; }
async function route() {
  if (!me.signedIn) return renderLogin();
  const view = VIEWS[location.hash.slice(1)] ? location.hash.slice(1) : "overview";
  try {
    if (!settings) settings = (await A("/api/admin/settings")).settings;
    renderBrand();
    await guarded(VIEWS[view]);
    $("#main").focus({ preventScroll: true }); window.scrollTo(0, 0);
  } catch (err) { $("#root").innerHTML = `<div class="form-error" role="alert">${esc(err.message)}</div>`; }
}
(async function boot() {
  renderBrand();
  try { me = await api("/api/auth/me"); } catch { me = { signedIn: false, configured: true }; }
  route();
})();
