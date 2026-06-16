"use strict";

const API = "";  // same origin
let token = localStorage.getItem("ragpipe_token") || null;
let authMode = "login";
let activeDoc = null;

const $ = (id) => document.getElementById(id);

/* ----------------------------- helpers ----------------------------- */
function headers(extra = {}) {
  const h = { ...extra };
  if (token) h["Authorization"] = `Bearer ${token}`;
  return h;
}

async function api(path, opts = {}) {
  const res = await fetch(API + path, opts);
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && token) { logout(); throw new Error("Session expired"); }
  if (!res.ok) {
    let detail = data.detail;
    if (Array.isArray(detail)) detail = detail.map((e) => e.msg || JSON.stringify(e)).join("; ");
    throw new Error(detail || `Error ${res.status}`);
  }
  return data;
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
// Highlight [S#] citations after escaping.
function renderAnswer(s) {
  return escapeHtml(s).replace(/\[S(\d+)\]/g, '<span class="answer-cite">[S$1]</span>');
}

/* ----------------------------- auth ----------------------------- */
document.querySelectorAll(".tab").forEach((t) =>
  t.addEventListener("click", () => {
    authMode = t.dataset.mode;
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    t.classList.add("active");
    $("auth-submit").textContent = authMode === "login" ? "Sign in" : "Create account";
    $("auth-error").textContent = "";
  })
);

$("auth-submit").addEventListener("click", async () => {
  const email = $("email").value.trim();
  const password = $("password").value;
  $("auth-error").textContent = "";
  try {
    let data;
    if (authMode === "register") {
      data = await api("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
    } else {
      const form = new URLSearchParams({ username: email, password });
      data = await api("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: form,
      });
    }
    token = data.access_token;
    localStorage.setItem("ragpipe_token", token);
    enterApp();
  } catch (e) {
    $("auth-error").textContent = e.message;
  }
});

function logout() {
  token = null;
  activeDoc = null;
  localStorage.removeItem("ragpipe_token");
  $("app").classList.add("hidden");
  showAuthCard();
}
$("logout").addEventListener("click", logout);

/* ----------------------------- forgot password ----------------------------- */
function showAuthCard() {
  $("auth").classList.remove("hidden");
  $("forgot-card").classList.add("hidden");
  // Show the auth card and reset forgot flow state
  document.querySelector(".auth-card").classList.remove("hidden");
}

function showForgotCard() {
  document.querySelector(".auth-card").classList.add("hidden");
  $("forgot-card").classList.remove("hidden");
  $("forgot-step1").classList.remove("hidden");
  $("forgot-step2").classList.add("hidden");
  $("forgot-error").textContent = "";
  $("forgot-success").textContent = "";
  $("reset-email").value = "";
  $("reset-token").value = "";
  $("reset-password").value = "";
}

$("forgot-link").addEventListener("click", showForgotCard);

$("forgot-back").addEventListener("click", () => {
  showAuthCard();
});

$("forgot-submit").addEventListener("click", async () => {
  const email = $("reset-email").value.trim();
  $("forgot-error").textContent = "";
  if (!email) { $("forgot-error").textContent = "Enter your email."; return; }
  try {
    const data = await api("/api/auth/forgot-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    });
    if (data.reset_token) {
      $("token-box").textContent = data.reset_token;
      $("reset-token").value = data.reset_token;
    }
    $("forgot-step1").classList.add("hidden");
    $("forgot-step2").classList.remove("hidden");
  } catch (e) {
    $("forgot-error").textContent = e.message;
  }
});

$("reset-submit").addEventListener("click", async () => {
  const token_val = $("reset-token").value.trim();
  const password = $("reset-password").value;
  $("forgot-error").textContent = "";
  $("forgot-success").textContent = "";
  try {
    const data = await api("/api/auth/reset-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: token_val, password }),
    });
    $("forgot-success").textContent = data.message;
    setTimeout(() => showAuthCard(), 2000);
  } catch (e) {
    $("forgot-error").textContent = e.message;
  }
});

/* ----------------------------- app boot ----------------------------- */
async function enterApp() {
  $("auth").classList.add("hidden");
  $("app").classList.remove("hidden");
  try {
    const h = await api("/api/health");
    $("provider-badge").textContent = `${h.provider} · ${h.model}`;
  } catch (_) {}
  renderEmptyChat();
  await loadDocs();
}

function renderEmptyChat() {
  $("chat").innerHTML =
    '<div class="empty">Select a document on the left, then ask a question.<br>' +
    "Answers are generated only from the document you choose.</div>";
}

/* ----------------------------- documents ----------------------------- */
async function loadDocs() {
  const docs = await api("/api/documents", { headers: headers() });
  const list = $("doc-list");
  list.innerHTML = "";
  if (!docs.length) {
    list.innerHTML = '<li class="empty" style="margin-top:1rem;font-size:.78rem">No documents yet.</li>';
  }
  docs.forEach((d) => {
    const li = document.createElement("li");
    li.className = "doc-item" + (activeDoc && activeDoc.doc_uid === d.doc_uid ? " active" : "");
    li.innerHTML = `
      <button class="doc-del" title="Delete">✕</button>
      <div class="doc-name">${escapeHtml(d.filename)}</div>
      <div class="doc-sub">
        <span class="dot ${d.status}"></span>${d.status}
        ${d.status === "ready" ? `· ${d.n_chunks} chunks` : ""}
        ${d.status === "failed" ? `· ${escapeHtml(d.error)}` : ""}
      </div>`;
    li.addEventListener("click", (e) => {
      if (e.target.classList.contains("doc-del")) return;
      if (d.status === "ready") selectDoc(d);
    });
    li.querySelector(".doc-del").addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm(`Delete "${d.filename}"?`)) return;
      await api(`/api/documents/${d.doc_uid}`, { method: "DELETE", headers: headers() });
      if (activeDoc && activeDoc.doc_uid === d.doc_uid) { activeDoc = null; deactivate(); }
      loadDocs();
    });
    list.appendChild(li);
  });
}

function deactivate() {
  $("active-title").textContent = "No document selected";
  $("active-meta").textContent = "Select or upload a document to begin.";
  $("question").disabled = true;
  $("ask").disabled = true;
  renderEmptyChat();
}

function selectDoc(d) {
  activeDoc = d;
  $("active-title").textContent = d.filename;
  $("active-meta").textContent = `${d.file_type} · ${d.n_chunks} chunks indexed · scoped retrieval`;
  $("question").disabled = false;
  $("ask").disabled = false;
  $("chat").innerHTML = "";
  loadDocs();
}

/* ----------------------------- upload ----------------------------- */
const zone = $("upload-zone");
const fileInput = $("file-input");
zone.addEventListener("click", () => fileInput.click());
["dragover", "dragenter"].forEach((ev) =>
  zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add("drag"); }));
["dragleave", "drop"].forEach((ev) =>
  zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove("drag"); }));
zone.addEventListener("drop", (e) => { if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });
fileInput.addEventListener("change", () => { if (fileInput.files[0]) upload(fileInput.files[0]); });

async function upload(file) {
  $("upload-status").textContent = `Uploading & indexing ${file.name}…`;
  const fd = new FormData();
  fd.append("file", file);
  try {
    const doc = await api("/api/documents", { method: "POST", headers: headers(), body: fd });
    if (doc.status === "ready") {
      $("upload-status").textContent = `✓ Indexed (${doc.n_chunks} chunks)`;
      await loadDocs();
      selectDoc(doc);
    } else {
      $("upload-status").textContent = `✗ ${doc.error || "Processing failed"}`;
      await loadDocs();
    }
  } catch (e) {
    $("upload-status").textContent = `✗ ${e.message}`;
  }
  fileInput.value = "";
  setTimeout(() => ($("upload-status").textContent = ""), 6000);
}

/* ----------------------------- ask ----------------------------- */
const qBox = $("question");
qBox.addEventListener("input", () => { qBox.style.height = "auto"; qBox.style.height = qBox.scrollHeight + "px"; });
qBox.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); }
});
$("ask").addEventListener("click", ask);

function addBubble(cls, html) {
  const div = document.createElement("div");
  div.className = `bubble ${cls}`;
  div.innerHTML = html;
  $("chat").appendChild(div);
  $("chat").scrollTop = $("chat").scrollHeight;
  return div;
}

async function ask() {
  const question = qBox.value.trim();
  if (!question || !activeDoc) return;
  qBox.value = ""; qBox.style.height = "auto";
  addBubble("user", escapeHtml(question));
  const thinking = addBubble("bot", '<div class="typing"><span></span><span></span><span></span></div>');

  try {
    const res = await api("/api/query", {
      method: "POST",
      headers: headers({ "Content-Type": "application/json" }),
      body: JSON.stringify({ doc_uid: activeDoc.doc_uid, question }),
    });
    let html = `<div>${renderAnswer(res.answer)}</div>`;
    if (res.sources && res.sources.length) {
      html += '<div class="sources"><h4>Context retrieved from this document</h4>';
      res.sources.forEach((s) => {
        html += `
          <div class="source">
            <div class="source-head">
              <span>${s.id} · ${escapeHtml(s.label)}</span>
              <span class="source-score">sim ${s.score}</span>
            </div>
            <div class="source-text">${escapeHtml(s.preview)}…</div>
          </div>`;
      });
      html += "</div>";
    }
    thinking.innerHTML = html;
  } catch (e) {
    const isRateLimit = e.message.includes("rate limit") || e.message.includes("Rate limit") || e.message.includes("429");
    const msg = isRateLimit
      ? "⏳ Rate limit reached. Please wait ~1 minute and try again. (Gemini free tier: 30 requests/minute)"
      : e.message;
    thinking.innerHTML = `<span style="color:var(--danger)">${escapeHtml(msg)}</span>`;
  }
  $("chat").scrollTop = $("chat").scrollHeight;
}

/* ----------------------------- start ----------------------------- */
if (token) {
  // Validate the stored token against a protected endpoint before entering the
  // app. A stale/invalid token (e.g. from a previous DB wipe) is cleared so
  // the user lands on the login screen rather than a broken app shell.
  api("/api/documents", { headers: headers() })
    .then(() => enterApp())
    .catch(() => { logout(); });
}
