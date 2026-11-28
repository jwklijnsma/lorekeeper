// lorekeeper web UI - no build step, no dependencies.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const state = { mode: "ask", history: [], sources: new Set(), tags: new Set(), busy: false, info: null };

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-Lorekeeper": "1" },
  };
  const r = await fetch(path, opt);
  if (r.status === 401) { location.reload(); throw new Error("unauthorized"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

// ---------------------------------------------------------------- markdown (escaped first)
function inline(s) {
  return s
    .replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, (_, ns) =>
      ns.split(/\s*,\s*/).map((n) => `<button class="cite" data-n="${n}">${n}</button>`).join(""));
}

function markdown(src) {
  const lines = esc(src).split("\n");
  let html = "", list = null, para = [];
  const flush = () => {
    if (para.length) { html += `<p>${inline(para.join(" "))}</p>`; para = []; }
    if (list) { html += `</${list}>`; list = null; }
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = line.match(/^\s*```(\S*)/);
    if (fence) {
      flush();
      const code = [];
      while (++i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i]);
      html += `<pre><button class="copy" type="button">copy</button><code data-lang="${fence[1]}">${code.join("\n")}</code></pre>`;
      continue;
    }
    const h = line.match(/^(#{1,4})\s+(.*)/);
    if (h) { flush(); html += `<h${h[1].length + 1}>${inline(h[2])}</h${h[1].length + 1}>`; continue; }
    const li = line.match(/^\s*([-*]|\d+[.)])\s+(.*)/);
    if (li) {
      if (para.length) { html += `<p>${inline(para.join(" "))}</p>`; para = []; }
      const want = /\d/.test(li[1]) ? "ol" : "ul";
      if (list !== want) { if (list) html += `</${list}>`; html += `<${want}>`; list = want; }
      html += `<li>${inline(li[2])}</li>`;
      continue;
    }
    if (!line.trim()) { flush(); continue; }
    if (list) { html += `</${list}>`; list = null; }
    para.push(line);
  }
  flush();
  return html;
}

// ---------------------------------------------------------------- sidebar
async function loadInfo() {
  const info = state.info = await api("/api/info");
  $("#ver").textContent = "v" + info.version;
  const o = info.ollama;
  $("#health").innerHTML = o.ok
    ? `${esc(info.chat_model)} · ${esc(info.embed_model)}` +
      (!o.chat ? ` <span class="bad">· chat model missing</span>` : "") +
      (!o.embed ? ` <span class="bad">· embed model missing</span>` : "")
    : `<span class="bad">Ollama unreachable: ${esc(o.error)}</span>`;
  const st = info.stats;
  $("#stats").textContent = `${st.docs.toLocaleString()} documents · ${st.chunks.toLocaleString()} passages · ` +
    `${(st.db_bytes / 1e6).toFixed(1)} MB`;
  $("#tags").innerHTML = info.tags.map((t) =>
    `<button class="chip ${state.tags.has(t) ? "on" : ""}" data-tag="${esc(t)}">${esc(t)}</button>`).join("");
  $("#sources").innerHTML = info.sources.map((s) => {
    const when = s.indexed ? new Date(s.indexed * 1000).toLocaleString() : "not indexed yet";
    return `<label><input type="checkbox" data-src="${esc(s.name)}" ${state.sources.has(s.name) ? "checked" : ""}>
      <span><span class="name">${esc(s.name)}</span> <span class="sub">${esc(s.type)} · ${s.docs} docs</span>
      <div class="sub">${esc(s.location)}</div><div class="sub">${esc(when)}</div></span></label>`;
  }).join("") || `<div class="muted">No sources. Add them to lorekeeper.yml.</div>`;
  showJob(info.job);
}

function showJob(job) {
  const running = job && job.state === "running";
  $("#reindex").disabled = running;
  $("#reindex").textContent = running ? "Indexing…" : "Update index";
  $("#cancel").hidden = !running;
  if (job) {
    $("#joblog").hidden = false;
    $("#joblog").textContent = job.log.join("\n") + (running ? "" : `\n— ${job.state}`);
    $("#joblog").scrollTop = 1e9;
  }
  if (running) setTimeout(pollJob, 2000);
}

async function pollJob() {
  const job = await api("/api/job").catch(() => null);
  if (job && job.state !== "running") return loadInfo();
  showJob(job);
}

document.addEventListener("click", (e) => {
  const tag = e.target.closest("[data-tag]");
  if (tag) {
    const t = tag.dataset.tag;
    state.tags.has(t) ? state.tags.delete(t) : state.tags.add(t);
    tag.classList.toggle("on");
  }
  const cite = e.target.closest(".cite");
  if (cite) {
    const card = cite.closest(".msg").querySelector(`.card[data-n="${cite.dataset.n}"]`);
    if (card) { card.scrollIntoView({ block: "nearest", behavior: "smooth" });
      card.classList.add("flash"); setTimeout(() => card.classList.remove("flash"), 1200); }
  }
  const card = e.target.closest(".card,[data-doc]");
  if (card && !e.target.closest("a")) openDoc(+card.dataset.doc, +card.dataset.chunk);
  const copy = e.target.closest(".copy");
  if (copy) { navigator.clipboard.writeText(copy.nextElementSibling.textContent);
    copy.textContent = "copied"; setTimeout(() => (copy.textContent = "copy"), 1200); }
  const ex = e.target.closest(".examples button");
  if (ex) { $("#q").value = ex.textContent; send(); }
  const mode = e.target.closest("[data-mode]");
  if (mode) { state.mode = mode.dataset.mode;
    document.querySelectorAll("[data-mode]").forEach((b) => b.classList.toggle("on", b === mode));
    $("#send").textContent = state.mode === "ask" ? "Ask" : "Search"; }
});

document.addEventListener("change", (e) => {
  const s = e.target.dataset?.src;
  if (s) e.target.checked ? state.sources.add(s) : state.sources.delete(s);
});

$("#reindex").onclick = async () => {
  try { showJob(await api("/api/index", {})); } catch (err) { alert(err.message); }
};
$("#cancel").onclick = () => api("/api/job/cancel", {}).then(showJob);
$("#new").onclick = () => { state.history = []; $("#thread").innerHTML = ""; $("#thread").append(emptyEl); };

// ---------------------------------------------------------------- documents
async function openDoc(id, chunkId) {
  if (!id) return;
  const d = await api(`/api/docs/${id}`);
  $("#doctitle").textContent = d.title || d.path;
  $("#docmeta").innerHTML = `${esc(d.source)} · ${esc(d.path)} · ${esc(d.kind)}` +
    (d.url ? ` · <a href="${esc(d.url)}" target="_blank" rel="noopener">open original</a>` : "");
  $("#docbody").innerHTML = d.chunks.map((c) =>
    `<div class="chunk ${c.id === chunkId ? "hl" : ""}" id="c${c.id}">${c.heading ? `<h4>${esc(c.heading)}</h4>` : ""}${esc(c.text)}</div>`).join("");
  $("#docview").showModal();
  const hl = $(`#c${chunkId}`);
  if (hl) hl.scrollIntoView({ block: "center" });
}

// ---------------------------------------------------------------- ask / search
const emptyEl = $("#empty");

function filters() {
  return { sources: [...state.sources], tags: [...state.tags], kinds: $("#kind").value ? [$("#kind").value] : [] };
}

function cards(list) {
  return `<div class="cards">${list.map((s) => `
    <div class="card" data-n="${s.n}" data-doc="${s.doc_id}" data-chunk="${s.chunk_id}" title="${esc(s.snippet)}">
      <div><span class="n">[${s.n}]</span><span class="src">${esc(s.source)}</span></div>
      <div class="path">${esc(s.path)}</div>
      ${s.heading ? `<div class="src">${esc(s.heading)}</div>` : ""}
      ${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">open</a>` : ""}
    </div>`).join("")}</div>`;
}

function add(cls, html) {
  emptyEl.remove();
  const el = document.createElement("div");
  el.className = "msg " + cls;
  el.innerHTML = html;
  $("#thread").append(el);
  el.scrollIntoView({ block: "end" });
  return el;
}

async function search(q) {
  const el = add("bot", `<div class="muted">Searching…</div>`);
  try {
    const hits = await api("/api/search", { query: q, ...filters() });
    el.innerHTML = hits.length ? hits.map((h) => `
      <div class="hit" data-doc="${h.doc_id}" data-chunk="${h.chunk_id}">
        <b>[${h.n}] ${esc(h.source)}: ${esc(h.path)}</b> <span class="muted">${esc(h.heading)} · ${esc(h.kind)} · score ${h.score}</span>
        <pre>${esc(h.text)}</pre></div>`).join("")
      : `<div class="muted">Nothing found.</div>`;
    el.scrollIntoView({ block: "start", behavior: "smooth" });
  } catch (err) { el.innerHTML = `<div class="err">${esc(err.message)}</div>`; }
}

async function ask(q) {
  const el = add("bot", `<div class="answer typing"></div><div class="srcs"></div><div class="meta"></div>`);
  const out = $(".answer", el);
  let text = "", sources = [];
  const render = () => { out.innerHTML = markdown(text); };
  try {
    const r = await fetch("/api/ask", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Lorekeeper": "1" },
      body: JSON.stringify({ question: q, history: state.history, ...filters() }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "", pending = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, i); buf = buf.slice(i + 2);
        const ev = (block.match(/^event: (.*)$/m) || [])[1];
        const data = JSON.parse((block.match(/^data: (.*)$/m) || [, "null"])[1]);
        if (ev === "sources") { sources = data; $(".srcs", el).innerHTML = sources.length ? cards(sources) : ""; }
        else if (ev === "token") { text += data; if (!pending) { pending = true;
          requestAnimationFrame(() => { pending = false; const t = $("#thread");
            const stick = t.scrollHeight - t.scrollTop - t.clientHeight < 80; render();
            if (stick) t.scrollTop = t.scrollHeight; }); } }
        else if (ev === "done") {
          const tps = data.eval_count && data.eval_duration ? ` · ${(data.eval_count / (data.eval_duration / 1e9)).toFixed(0)} tok/s` : "";
          $(".meta", el).textContent = `${sources.length} passages · ${data.seconds}s${tps}`;
        } else if (ev === "error") throw new Error(data.error);
      }
    }
    render();
    // Passages the answer never cites fade back, cited ones stay in front.
    const cited = new Set([...text.matchAll(/\[(\d+(?:\s*,\s*\d+)*)\]/g)].flatMap((m) => m[1].split(/\s*,\s*/)));
    if (cited.size) el.querySelectorAll(".card").forEach((c) => c.classList.toggle("unused", !cited.has(c.dataset.n)));
    state.history.push({ role: "user", content: q }, { role: "assistant", content: text });
  } catch (err) {
    out.insertAdjacentHTML("beforeend", `<div class="err">${esc(err.message)}</div>`);
  } finally { out.classList.remove("typing"); }
}

async function send() {
  const q = $("#q").value.trim();
  if (!q || state.busy) return;
  state.busy = true; $("#send").disabled = true;
  $("#q").value = ""; resize();
  add("user", esc(q));
  try { await (state.mode === "ask" ? ask(q) : search(q)); }
  finally { state.busy = false; $("#send").disabled = false; $("#q").focus(); }
}

function resize() { const t = $("#q"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 200) + "px"; }
$("#q").addEventListener("input", resize);
$("#q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
$("#ask").addEventListener("submit", (e) => { e.preventDefault(); send(); });

loadInfo().catch((err) => { $("#health").innerHTML = `<span class="bad">${esc(err.message)}</span>`; });
