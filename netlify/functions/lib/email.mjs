// Email via Resend. Optional: if RESEND_API_KEY is missing, nothing is sent and nothing fails.
// Note: until a domain is verified in Resend, it only delivers to the Resend account's own address.
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export const emailConfigured = () => Boolean(process.env.RESEND_API_KEY);
export const ownerEmailConfigured = () => Boolean(process.env.RESEND_API_KEY && process.env.NOTIFY_EMAIL);

/** Resend's own words for a refusal, made plain for the owner. */
export function explainResendError(status, body) {
  let msg = ""; try { msg = JSON.parse(body)?.message || ""; } catch { msg = String(body || "").slice(0, 200); }
  if (status === 401 || (status === 403 && /api key/i.test(msg))) return "The Resend key isn't valid. Create a new API key in Resend and replace RESEND_API_KEY in Netlify.";
  if (/testing emails|own email address|verify a domain/i.test(msg)) return "Resend will only send to your Resend account's own email until pawfamilyrehoming.com is verified in Resend (Domains). Send alerts to that email, or finish verifying the domain.";
  if (/domain is not verified|not verified/i.test(msg)) return "The sending address in MAIL_FROM uses a domain that isn't verified in Resend yet. Check Resend → Domains.";
  if (status === 429) return "Resend's sending limit was reached. Try again in a minute.";
  return msg ? `Resend said: ${msg}` : `Resend refused the email (error ${status}).`;
}

export async function sendEmail({ to, subject, html, text, replyTo }) {
  const key = process.env.RESEND_API_KEY;
  const recipients = (Array.isArray(to) ? to : String(to || "").split(",")).map(s => s.trim()).filter(Boolean);
  if (!key) return { sent: false, reason: "Email isn't connected yet: RESEND_API_KEY is missing in Netlify." };
  if (!recipients.length) return { sent: false, reason: "There's no email address to send alerts to." };
  const from = process.env.MAIL_FROM || "Pawfamily <onboarding@resend.dev>";
  try {
    const res = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { authorization: `Bearer ${key}`, "content-type": "application/json" },
      body: JSON.stringify({ from, to: recipients, subject, html, text, ...(replyTo ? { reply_to: replyTo } : {}) }),
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) return { sent: true };
    const body = await res.text().catch(() => "");
    console.error("Resend error", res.status, body);
    return { sent: false, reason: explainResendError(res.status, body) };
  } catch (e) {
    console.error("Resend request failed", e?.message);
    return { sent: false, reason: "Couldn't reach Resend (network or timeout). The enquiry itself is saved; check the dashboard." };
  }
}

const wrap = inner => `<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#1e1d20;max-width:560px">${inner}</div>`;

const button = (href, label) => `<a href="${esc(href)}" style="display:inline-block;background:#1e1d20;color:#fff;padding:12px 22px;border-radius:999px;text-decoration:none;font-weight:600">${esc(label)}</a>`;

/** Owner alert: a headline, the details as a table, a button to the dashboard, and Reply goes straight to the family. */
export function ownerAlertEmail({ to, subject, intro, rows, replyTo, replyName, link, linkLabel = "Open in your dashboard" }) {
  const html = wrap(`<h2 style="font-weight:600;margin:0 0 6px">${esc(subject)}</h2>
    ${intro ? `<p style="margin:0 0 14px;color:#39373c">${esc(intro)}</p>` : ""}
    <table cellpadding="6" style="border-collapse:collapse;margin-bottom:18px">${rows.filter(([, v]) => v !== undefined).map(([k, v]) =>
      `<tr><td style="color:#66626a;vertical-align:top;white-space:nowrap">${esc(k)}</td><td style="white-space:pre-wrap">${esc(v || "—")}</td></tr>`).join("")}</table>
    ${link ? `<p>${button(link, linkLabel)}</p>` : ""}
    ${replyTo ? `<p style="color:#66626a;font-size:13px">Press <b>Reply</b> to answer ${esc(replyName || replyTo)} directly at ${esc(replyTo)}.</p>` : ""}`);
  const text = `${subject}\n${intro ? intro + "\n" : ""}\n${rows.map(([k, v]) => `${k}: ${v || "—"}`).join("\n")}${link ? `\n\n${linkLabel}: ${link}` : ""}`;
  return sendEmail({ to, subject, html, text, replyTo });
}

/** "We've got it" email to the family. Only sent from a verified domain (MAIL_FROM), so it lands in their inbox. */
export function familyConfirmEmail({ to, name, businessName, what, replyTo, siteUrl }) {
  const first = String(name || "").trim().split(/\s+/)[0] || "there";
  const subject = `We've received your ${what} · ${businessName}`;
  const html = wrap(`<p>Hi ${esc(first)},</p>
    <p>Thank you for your ${esc(what)}. We've received it and will reply by email as soon as we can, usually within a day.</p>
    <p>If you think of anything else, just reply to this email.</p>
    <p>Warm wishes,<br>${esc(businessName)}</p>
    ${siteUrl ? `<p style="color:#66626a;font-size:13px"><a href="${esc(siteUrl)}" style="color:#a4515a">${esc(siteUrl.replace(/^https?:\/\//, ""))}</a></p>` : ""}`);
  const text = `Hi ${first},\n\nThank you for your ${what}. We've received it and will reply by email as soon as we can, usually within a day.\n\nIf you think of anything else, just reply to this email.\n\nWarm wishes,\n${businessName}`;
  return sendEmail({ to, subject, html, text, replyTo });
}

/** Older simple alert (kept for callers that pass a plain table). */
export function notifyOwner(subject, rows, replyTo, to = process.env.NOTIFY_EMAIL) {
  if (!to) return Promise.resolve({ sent: false, reason: "There's no email address to send alerts to." });
  return ownerAlertEmail({ to, subject, rows, replyTo });
}

/** Waiting-list alert to a member of the public. */
export function sendPetAlert({ to, name, rescueName, pet, petLine, fee, petUrl, unsubscribeUrl, replyTo }) {
  const subject = `${pet} is looking for a home at ${rescueName}`;
  const html = wrap(`<p>Hi ${esc(name)},</p>
    <p>You asked us to let you know when a kitten matching your wishes is available. Meet <b>${esc(pet)}</b>: ${esc(petLine)}${fee ? `, kitten fee ${esc(fee)}` : ""}.</p>
    <p><a href="${esc(petUrl)}" style="display:inline-block;background:#1e1d20;color:#fff;padding:12px 20px;border-radius:999px;text-decoration:none;font-weight:600">Meet ${esc(pet)}</a></p>
    <p style="color:#66626a;font-size:13px">You're receiving this because you joined the ${esc(rescueName)} waiting list. <a href="${esc(unsubscribeUrl)}">Stop these emails</a>.</p>`);
  const text = `Hi ${name},\n\nMeet ${pet}: ${petLine}${fee ? `, kitten fee ${fee}` : ""}.\n${petUrl}\n\nStop these emails: ${unsubscribeUrl}`;
  return sendEmail({ to, subject, html, text, replyTo });
}
