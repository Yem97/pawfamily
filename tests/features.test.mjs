// Tests for: waiting list + alerts, happy-tail submissions, visit stats, backups, share previews, sitemap/robots.
import { test, before } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

process.env.PAWFAMILY_DATA_DIR = mkdtempSync(path.join(tmpdir(), "pawfamily-features-"));
process.env.ADMIN_EMAIL = "owner@example.com";
process.env.SESSION_SECRET = "f".repeat(40);
process.env.RESEND_API_KEY = "re_test_dummy";
process.env.NOTIFY_EMAIL = "owner@example.com";
process.env.MAIL_FROM = "Pawfamily <alerts@pawfamilyrehoming.com>";

// Capture outgoing emails instead of calling Resend.
const sent = [];
let resendRefuses = null; // set to [status, body] to make Resend refuse
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, opts) => {
  if (String(url).startsWith("https://api.resend.com/")) {
    if (resendRefuses) return new Response(resendRefuses[1], { status: resendRefuses[0] });
    sent.push(JSON.parse(opts.body)); return new Response("{}", { status: 200 });
  }
  if (String(url).endsWith("/index.html")) return new Response(`<!doctype html><html><head><title>Pawfamily</title><meta name="description" content="x"><meta property="og:title" content="x"><meta property="og:image" content="/assets/og-image.jpg"></head><body></body></html>`, { status: 200 });
  return realFetch(url, opts);
};

const { hashPassword } = await import("../netlify/functions/lib/auth.mjs");
const { default: api } = await import("../netlify/functions/api.mjs");
const { default: share } = await import("../netlify/functions/share.mjs");
const { default: seo } = await import("../netlify/functions/seo.mjs");
const { default: monthlyBackup } = await import("../netlify/functions/backup.mjs");
const BASE = "https://pawfamily.test";
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
let cookie = "", n = 0;
const call = (method, p, body, { auth = false, headers = {}, ip } = {}) => {
  const h = { ...headers };
  if (body !== undefined) h["content-type"] = "application/json";
  if (auth) { h.cookie = cookie; h["x-requested-with"] = "pawfamily"; }
  return api(new Request(BASE + p, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) }), { ip: ip || `10.1.0.${++n}` })
    .then(async r => ({ status: r.status, headers: r.headers, text: await r.clone().text(), body: r.headers.get("content-type")?.includes("json") ? await r.json() : null }));
};
const pet = (o = {}) => ({ name: "Bluebell", species: "cat", breed: "Ragdoll", sex: "female", ageGroup: "baby", birthDate: "", status: "available", fee: 150, summary: "Loves a lap.", story: "", photos: [], traits: [], health: [], healthNotes: "", featured: false, ...o });

before(async () => {
  process.env.ADMIN_PASSWORD_HASH = await hashPassword("features-password");
  cookie = (await call("POST", "/api/auth/login", { email: "owner@example.com", password: "features-password" })).headers.get("set-cookie").split(";")[0];
});

test("waiting list: validation, consent, duplicates ignored, token never exposed", async () => {
  const bad = await call("POST", "/api/public/waitlist", { name: "", email: "nope", consent: true });
  assert.equal(bad.status, 422); assert.ok(bad.body.fields.name && bad.body.fields.email);
  assert.equal((await call("POST", "/api/public/waitlist", { name: "Ann", email: "ann@example.com", consent: false })).status, 422);
  const join = { name: "Ann", email: "ann@example.com", species: "cat", sex: "female", ageGroup: "any", consent: true };
  assert.equal((await call("POST", "/api/public/waitlist", join)).status, 200);
  assert.equal((await call("POST", "/api/public/waitlist", join)).body.already, true, "duplicate ignored");
  await call("POST", "/api/public/waitlist", { name: "Dan", email: "dan@example.com", species: "dog", sex: "any", ageGroup: "any", consent: true });
  const list = await call("GET", "/api/admin/waitlist", undefined, { auth: true });
  assert.equal(list.body.waitlist.length, 2);
  assert.ok(!JSON.stringify(list.body).includes('"token"'), "unsubscribe tokens are never sent to the dashboard");
});

let bluebell;
test("alerts: a matching pet emails only matching people, once; unsubscribe works", async () => {
  sent.length = 0;
  const created = await call("POST", "/api/admin/animals", pet(), { auth: true });
  bluebell = created.body.animal;
  assert.equal(created.body.alerted, 1, "Ann (female cat) alerted, Dan (dog) not");
  const mail = sent.find(m => m.to.includes("ann@example.com"));
  assert.ok(mail && mail.subject.includes("Bluebell"));
  assert.ok(mail.html.includes(`/adopt/${bluebell.slug}`) && mail.html.includes("unsubscribe"));
  assert.ok(!sent.some(m => m.to.includes("dan@example.com")));

  await call("PUT", `/api/admin/animals/${bluebell.id}`, pet({ status: "reserved" }), { auth: true });
  const again = await call("PUT", `/api/admin/animals/${bluebell.id}`, pet(), { auth: true });
  assert.equal(again.body.alerted, 0, "never alerted twice about the same pet");

  const unsub = mail.html.match(/href="([^"]*unsubscribe[^"]*)"/)[1].replaceAll("&amp;", "&");
  const page = await call("GET", new URL(unsub).pathname + new URL(unsub).search);
  assert.equal(page.status, 200); assert.match(page.text, /unsubscribed/);
  assert.match((await call("GET", new URL(unsub).pathname + new URL(unsub).search)).text, /already been used/);
  const tampered = await call("GET", "/api/public/waitlist/unsubscribe?id=000000000000000000000000&t=" + "a".repeat(32));
  assert.match(tampered.text, /isn't valid/);
  assert.equal((await call("GET", "/api/admin/waitlist", undefined, { auth: true })).body.waitlist.length, 1);
});

test("happy tails: public submissions wait for approval, then publish", async () => {
  sent.length = 0;
  const bad = await call("POST", "/api/public/stories", { name: "Sue", email: "sue@example.com", animalName: "Tom", title: "Tom at home", body: "short", consent: true });
  assert.equal(bad.status, 422); assert.ok(bad.body.fields.body);
  const fake = await call("POST", "/api/public/stories", { name: "Sue", email: "sue@example.com", animalName: "Tom", title: "Tom at home", body: "Tom has settled in beautifully with us.", consent: true, dataUrl: "data:image/png;base64," + Buffer.from("<svg/>").toString("base64") });
  assert.equal(fake.status, 422, "non-image upload rejected");
  const ok1 = await call("POST", "/api/public/stories", { name: "Sue", email: "sue@example.com", animalName: "Tom", title: "Tom at home", body: "Tom has settled in beautifully with us.", consent: true, dataUrl: PNG, thumbDataUrl: PNG });
  assert.equal(ok1.status, 200);
  assert.ok(sent.some(m => m.subject.includes("happy tail")), "owner told");
  assert.equal((await call("GET", "/api/public/site")).body.stories.length, 0, "not public until approved");
  const stories = (await call("GET", "/api/admin/stories", undefined, { auth: true })).body.stories;
  const st = stories[0];
  assert.equal(st.submitted, true); assert.equal(st.published, false); assert.equal(st.submittedBy.name, "Sue");
  assert.equal((await call("GET", "/api/admin/summary", undefined, { auth: true })).body.stories.pending, 1);
  await call("PUT", `/api/admin/stories/${st.id}`, { title: st.title, animalName: st.animalName, body: st.body, photo: st.photo, published: true }, { auth: true });
  assert.equal((await call("GET", "/api/public/site")).body.stories.length, 1, "published after approval");
  const ip = "172.20.0.9";
  for (let i = 0; i < 3; i++) await call("POST", "/api/public/stories", { name: "Spam", email: "s@example.com", animalName: "X", title: "Spam", body: "spam spam spam spam spam", consent: true }, { ip });
  assert.equal((await call("POST", "/api/public/stories", { name: "Spam", email: "s@example.com", animalName: "X", title: "Spam", body: "spam spam spam spam spam", consent: true }, { ip })).status, 429);
});

test("stats: exact anonymous counts, sources, countries, devices; bots, junk and the owner ignored", async () => {
  const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148";
  const hit = (body, { ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", country = "", cookie: ck = "" } = {}) =>
    api(new Request(BASE + "/api/public/hit", { method: "POST", headers: { "content-type": "application/json", "user-agent": ua, ...(ck ? { cookie: ck } : {}) }, body: JSON.stringify(body) }),
      country ? { geo: { country: { code: country } } } : {});
  // Three visits: from Facebook (US phone), from a WhatsApp share link (GB), typed in directly (US computer)
  assert.equal((await hit({ path: "/", visit: true, ref: "https://l.facebook.com/l.php?u=x" }, { ua: IPHONE, country: "US" })).status, 204);
  await hit({ path: "/adopt" }, { ua: IPHONE, country: "US" });
  await hit({ path: `/adopt/${bluebell.slug}`, visit: true, src: "whatsapp", ref: "" }, { ua: IPHONE, country: "GB" });
  await hit({ path: `/adopt/${bluebell.slug}`, visit: true, ref: "" }, { country: "US" });
  // Ignored: robots, junk paths, the owner's own browsing while signed in
  await hit({ path: "/", visit: true }, { ua: "facebookexternalhit/1.1" }); await hit({ path: "/<script>" }); await hit({ path: "https://evil.example/" });
  await hit({ path: "/", visit: true, ref: "https://www.google.com/" }, { cookie });
  // Simultaneous visits are all counted (no lost updates)
  await Promise.all(Array.from({ length: 20 }, () => hit({ path: "/faq" })));
  const st = (await call("GET", "/api/admin/stats?days=7", undefined, { auth: true })).body;
  assert.equal(st.total, 24, "4 pages + 20 simultaneous FAQ views");
  assert.equal(st.visits, 3);
  assert.equal(st.days.length, 7);
  assert.deepEqual(st.topPets[0], { key: "Bluebell", views: 2 });
  assert.equal(st.topPages.find(p => p.key === "/faq").views, 20);
  const by = list => Object.fromEntries(list.map(r => [r.key, r.views]));
  assert.deepEqual(by(st.sources), { facebook: 1, whatsapp: 1, direct: 1 });
  assert.deepEqual(by(st.countries), { US: 2, GB: 1 });
  assert.deepEqual(by(st.devices), { phone: 2, computer: 1 });
  assert.equal((await call("GET", "/api/admin/stats")).status, 403, "stats are private");
});

test("stats: finished days are rolled up once (older page-only totals kept) and their hit records removed", async () => {
  const { getStores } = await import("../netlify/functions/lib/store.mjs");
  const { data } = await getStores();
  const day = new Date(Date.now() - 2 * 864e5).toISOString().slice(0, 10);
  await data.setJSON(`stats/${day}`, { date: day, total: 5, pages: { "/": 5 }, pets: {} });          // a day counted the old way
  await data.setJSON(`hits/${day}/a1`, { p: "/", pet: "", v: 1, s: "instagram", c: "CA", d: "tablet" });
  await data.setJSON(`hits/${day}/a2`, { p: "/about", pet: "" });
  const st = (await call("GET", "/api/admin/stats?days=7", undefined, { auth: true })).body;
  const d = st.days.find(x => x.date === day);
  assert.deepEqual(d, { date: day, views: 7, visits: 1 });
  assert.ok(st.sources.some(r => r.key === "instagram"));
  const saved = await data.getJSON(`stats/${day}`);
  assert.equal(saved.final, true); assert.equal(saved.total, 7); assert.equal(saved.pages["/"], 6);
  assert.deepEqual(await data.listKeys(`hits/${day}/`), [], "rolled-up hit records are removed");
  assert.equal((await call("GET", "/api/admin/stats?days=7", undefined, { auth: true })).body.days.find(x => x.date === day).views, 7, "reading again doesn't double count");
});

test("stats: where a visit came from", async () => {
  const { sourceOf, deviceOf } = await import("../netlify/functions/api.mjs");
  const own = "pawfamilyrehoming.com";
  const cases = [
    [{ ref: "https://m.facebook.com/" }, "facebook"], [{ ref: "https://lm.facebook.com/l.php" }, "facebook"], [{ ref: "https://l.instagram.com/?u=x" }, "instagram"],
    [{ ref: "https://www.google.co.uk/" }, "google"], [{ ref: "https://t.co/abc" }, "x"], [{ ref: "https://www.tiktok.com/@x" }, "tiktok"],
    [{ ref: "" }, "direct"], [{ ref: "https://pawfamilyrehoming.com/adopt" }, "direct"], [{ ref: "https://pawfamilyfreehome.netlify.app/" }, "direct"],
    [{ ref: "https://catforum.example.org/thread" }, "site:catforum.example.org"], [{ ref: "not a url" }, "direct"],
    [{ src: "WhatsApp", ref: "https://www.google.com/" }, "whatsapp"], [{ src: "flyer" }, "link:flyer"], [{ src: "<script>" }, "direct"],
  ];
  for (const [input, want] of cases) assert.equal(sourceOf(input, own), want, JSON.stringify(input));
  assert.equal(deviceOf("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Mobile"), "phone");
  assert.equal(deviceOf("Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile Safari"), "phone");
  assert.equal(deviceOf("Mozilla/5.0 (Linux; Android 14; SM-X710) Safari"), "tablet");
  assert.equal(deviceOf("Mozilla/5.0 (iPad; CPU OS 18_0)"), "tablet");
  assert.equal(deviceOf("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)"), "computer");
});

test("backups: saved on demand and by the monthly schedule, listed, downloadable, without secrets", async () => {
  sent.length = 0;
  const made = await call("POST", "/api/admin/backups", undefined, { auth: true });
  assert.equal(made.status, 200); assert.equal(made.body.counts.pets, 1);
  const sched = await monthlyBackup(); assert.equal(sched.status, 200);
  assert.ok(sent.some(m => m.subject.includes("monthly")), "owner told about the monthly backup");
  const list = (await call("GET", "/api/admin/backups", undefined, { auth: true })).body.backups;
  assert.equal(list.length, 1, "same-day backups replace each other");
  const dl = await call("GET", `/api/admin/backups/${list[0]}`, undefined, { auth: true });
  assert.match(dl.headers.get("content-disposition"), /pawfamily-backup-/);
  assert.ok(!dl.text.includes("scrypt$") && !dl.text.includes('"token"'), "no password hashes or unsubscribe tokens in backups");
  assert.equal((await call("GET", `/api/admin/backups/${list[0]}`)).status, 403);
});

test("share previews: pet pages carry the pet's title, description, photo and canonical URL", async () => {
  const withPhoto = await call("POST", "/api/admin/images", { dataUrl: PNG }, { auth: true });
  await call("PUT", `/api/admin/animals/${bluebell.id}`, pet({ photos: [withPhoto.body.id], name: "Bluebell <b>" }), { auth: true });
  const slug = (await call("GET", "/api/public/site")).body.animals[0].slug;
  const res = await share(new Request(`${BASE}/adopt/${slug}`), { params: { slug } });
  const html = await res.text();
  assert.match(html, /<title>Bluebell &lt;b&gt; · Pawfamily<\/title>/, "title set and escaped");
  assert.match(html, new RegExp(`<meta property="og:image" content="${BASE}/api/images/${withPhoto.body.id}">`), "absolute photo URL");
  assert.match(html, /<meta property="og:title" content="Meet Bluebell &lt;b&gt;: female baby Ragdoll looking for a home">/);
  assert.match(html, /Kitten fee £150/);
  assert.match(html, new RegExp(`<link rel="canonical" href="${BASE}/adopt/${slug}">`));
  const missing = await (await share(new Request(`${BASE}/adopt/nobody-12345`), { params: { slug: "nobody-12345" } })).text();
  assert.match(missing, /<title>Pawfamily<\/title>/, "unknown pets get the normal page");
});

test("sitemap and robots", async () => {
  const sm = await (await seo(new Request(`${BASE}/sitemap.xml`))).text();
  assert.match(sm, /<loc>https:\/\/pawfamily\.test\/<\/loc>/);
  assert.match(sm, /\/adopt\/bluebell-b-[a-f0-9]{5}<\/loc>/);
  assert.match(sm, /\/happy-tails<\/loc>/, "listed once a story is published");
  const rb = await (await seo(new Request(`${BASE}/robots.txt`))).text();
  assert.match(rb, /Disallow: \/admin\//); assert.match(rb, /Sitemap: https:\/\/pawfamily\.test\/sitemap\.xml/);
});

test("official address: production hosts use pawfamilyrehoming.com, local hosts keep their own", async () => {
  const { publicOrigin } = await import("../netlify/functions/lib/site.mjs");
  assert.equal(publicOrigin(new Request("https://pawfamilyfreehome.netlify.app/sitemap.xml")), "https://pawfamilyrehoming.com");
  assert.equal(publicOrigin(new Request("https://www.pawfamilyrehoming.com/adopt/x")), "https://pawfamilyrehoming.com");
  assert.equal(publicOrigin(new Request("https://deploy-preview-3--pawfamilyfreehome.netlify.app/")), "https://pawfamilyrehoming.com");
  assert.equal(publicOrigin(new Request("http://localhost:8888/sitemap.xml")), "http://localhost:8888");
  assert.equal(publicOrigin(new Request("https://evilpawfamilyrehoming.com.attacker.net/")), "https://evilpawfamilyrehoming.com.attacker.net");
  process.env.SITE_URL = "https://example.org/"; assert.equal(publicOrigin(new Request("http://localhost/")), "https://example.org");
  process.env.SITE_URL = "javascript:alert(1)"; assert.equal(publicOrigin(new Request("http://localhost/")), "http://localhost");
  delete process.env.SITE_URL;
});

test("storage: a fresh Blobs store for every operation, one retry when a token is rejected", async () => {
  const { blobAdapter } = await import("../netlify/functions/lib/store.mjs");
  let created = 0, failNext = 0;
  const data = new Map([["k", { a: 1 }]]);
  const fakeGetStore = ({ name, consistency }) => {
    assert.equal(name, "pawfamily"); assert.equal(consistency, "strong");
    const token = ++created;
    const guard = () => { if (failNext > 0) { failNext--; throw new Error(`Netlify Blobs has generated an internal error (Failed to decode token: Token expired) [store ${token}]`); } };
    return {
      get: async key => { guard(); return data.get(key) ?? null; },
      setJSON: async (key, v) => { guard(); data.set(key, v); },
      delete: async key => { guard(); data.delete(key); },
      list: async ({ prefix }) => { guard(); return { blobs: [...data.keys()].filter(k => k.startsWith(prefix)).map(key => ({ key })) }; },
    };
  };
  const store = blobAdapter("pawfamily", fakeGetStore);
  assert.deepEqual(await store.getJSON("k"), { a: 1 });
  assert.deepEqual(await store.getJSON("k"), { a: 1 });
  assert.equal(created, 2, "each operation must get its own store (and so a current token)");
  failNext = 1;                                   // the exact production failure: expired token
  assert.deepEqual(await store.listKeys(""), ["k"]);
  assert.equal(created, 4, "an expired token is retried once with a new store");
  failNext = 2;                                   // still failing after the retry: report it, don't loop
  await assert.rejects(store.getJSON("k"), /Token expired/);
  const boom = blobAdapter("pawfamily", () => ({ get: async () => { throw new Error("disk on fire"); } }));
  await assert.rejects(boom.getJSON("k"), /disk on fire/);  // other errors are not retried
});

test("prices: symbols sit next to the number, letter codes get a space", async () => {
  const { money } = await import("../netlify/functions/lib/site.mjs");
  assert.equal(money(1500, "$"), "$1,500");
  assert.equal(money(1500, "£"), "£1,500");
  assert.equal(money(1500, "CA$"), "CA$1,500");
  assert.equal(money(15000, "KSh"), "KSh 15,000");
  assert.equal(money(1500, "R"), "R 1,500");
  assert.equal(money(null, "$"), "");
});

test("email alerts: the owner chooses who and what; families get a confirmation; failures are explained; nothing leaks", async () => {
  const enquiry = { animalId: "any", intent: "reserve", sexPreference: "female", name: "Sam Lee", email: "sam@example.com", phone: "", deliveryArea: "LS1",
    experience: "no", children: "no", consent: true };
  // Status before anything is chosen: the Netlify NOTIFY_EMAIL is used, the domain sender is ready.
  let a = await call("GET", "/api/admin/alerts", undefined, { auth: true });
  assert.equal(a.status, 200);
  assert.deepEqual([a.body.status.key, a.body.status.to, a.body.status.domain, a.body.status.ready], [true, "owner@example.com", true, true]);
  assert.equal(a.body.prefs.enquiries, true);
  assert.equal((await call("GET", "/api/admin/alerts")).status, 403, "dashboard only");

  // Bad addresses are refused, good ones cleaned up.
  const bad = await call("PUT", "/api/admin/alerts", { to: "me@example.com, not-an-email", enquiries: true }, { auth: true });
  assert.equal(bad.status, 422); assert.match(bad.body.fields.to, /not-an-email/);
  const good = await call("PUT", "/api/admin/alerts", { to: " Breeder@Example.com; helper@example.com ", enquiries: true, messages: true, stories: true, confirm: true }, { auth: true });
  assert.equal(good.status, 200); assert.equal(good.body.prefs.to, "breeder@example.com, helper@example.com");

  // An enquiry: one alert to both owner addresses (Reply goes to the family, button opens the dashboard), one confirmation to the family.
  sent.length = 0;
  assert.equal((await call("POST", "/api/public/applications", enquiry)).status, 200);
  const alert = sent.find(m => m.to.includes("breeder@example.com"));
  assert.ok(alert, "owner alerted");
  assert.deepEqual(alert.to, ["breeder@example.com", "helper@example.com"]);
  assert.equal(alert.subject, "New enquiry: Sam Lee wants to reserve a kitten");
  assert.equal(alert.reply_to, "sam@example.com");
  assert.match(alert.html, /https:\/\/pawfamily\.test\/admin\/#applications/);
  assert.match(alert.html, /No, first kitten/); assert.match(alert.text, /Male or female: Female/);
  const confirm = sent.find(m => m.to.includes("sam@example.com"));
  assert.ok(confirm, "family gets a confirmation");
  assert.match(confirm.subject, /We've received your kitten enquiry/); assert.match(confirm.text, /Hi Sam,/);
  assert.equal(sent.length, 2);
  let last = (await call("GET", "/api/admin/alerts", undefined, { auth: true })).body.last;
  assert.equal(last.sent, true); assert.equal(last.kind, "enquiries");

  // A message
  sent.length = 0;
  await call("POST", "/api/public/messages", { name: "Ava", email: "ava@example.com", topic: "delivery", message: "Do you deliver to York?" });
  assert.equal(sent.find(m => m.to.includes("breeder@example.com")).subject, "New message from Ava");
  assert.match(sent.find(m => m.to.includes("breeder@example.com")).text, /Topic: Delivery/);

  // Switched off: no owner alert for enquiries; no family confirmation.
  await call("PUT", "/api/admin/alerts", { to: "breeder@example.com", enquiries: false, messages: true, stories: true, confirm: false }, { auth: true });
  sent.length = 0;
  assert.equal((await call("POST", "/api/public/applications", { ...enquiry, name: "Kai", email: "kai@example.com" })).status, 200);
  assert.equal(sent.length, 0, "nothing sent when both are switched off");

  // Test email, then a Resend refusal explained in plain words; the enquiry itself still saves.
  await call("PUT", "/api/admin/alerts", { to: "breeder@example.com", enquiries: true, messages: true, stories: true, confirm: false }, { auth: true });
  sent.length = 0;
  const t = await call("POST", "/api/admin/alerts/test", undefined, { auth: true });
  assert.equal(t.status, 200); assert.equal(sent[0].subject, "Test alert from your Pawfamily dashboard");
  resendRefuses = [403, JSON.stringify({ message: "You can only send testing emails to your own email address (x@y.com)." })];
  const refused = await call("POST", "/api/admin/alerts/test", undefined, { auth: true });
  assert.equal(refused.status, 502); assert.match(refused.body.error || refused.text, /only send to your Resend account's own email/);
  assert.equal((await call("POST", "/api/public/applications", { ...enquiry, name: "Lee", email: "lee@example.com" })).status, 200, "a failed email never fails the enquiry");
  last = (await call("GET", "/api/admin/alerts", undefined, { auth: true })).body.last;
  assert.equal(last.sent, false); assert.match(last.reason, /Resend/);
  resendRefuses = [401, JSON.stringify({ message: "API key is invalid" })];
  assert.match((await call("POST", "/api/admin/alerts/test", undefined, { auth: true })).text, /key isn't valid/);
  resendRefuses = null;

  // Alert addresses never reach the website or the share pages.
  const pub = await call("GET", "/api/public/site");
  assert.ok(!pub.text.includes("breeder@example.com") && !pub.text.includes("helper@example.com"));
  assert.equal((await call("PUT", "/api/admin/alerts", { to: "a@b.co" })).status, 403);
});
