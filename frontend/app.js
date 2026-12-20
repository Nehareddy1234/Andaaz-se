// Andaaz Se frontend. No build step: plain JS, deploy the folder to Amplify Hosting.
//   ./                      upload a video + the family recipe book (needs ANDAAZ_API in config.js)
//   ?id=<recipeId>          follow progress / show a recipe from the API
//   ?demo                   sample recipe (no backend needed)
//   ?file=path/result.json  output of the local CLI (serve the repo root with any static server)

const API = (window.ANDAAZ_API || "").replace(/\/$/, "");
const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const state = { id: null, result: null, base: "", scale: 1, videoSrc: null, editable: false, history: [],
  lang: "en", recipes: { en: null, hi: null } };

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) el.append(c.nodeType ? c : String(c));
  return el;
}
const isHindi = (s) => /[\u0900-\u097F]/.test(s || "");
const fmt = (sec) => {
  sec = Math.max(0, Math.round(sec || 0));
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
};
const asset = (url, key) => url || (key && state.base ? state.base + key : null);
function show(view) {
  for (const v of ["upload-view", "progress-view", "recipe-view"]) $(v).classList.toggle("hidden", v !== view);
  window.scrollTo(0, 0);
}

// ---------- amounts ----------
const FRACTIONS = [[1 / 4, "1/4"], [1 / 3, "1/3"], [1 / 2, "1/2"], [2 / 3, "2/3"], [3 / 4, "3/4"]];
function parseNum(s) {
  s = s.trim();
  let m;
  if ((m = s.match(/^(\d+)\s+(\d+)\/(\d+)$/))) return +m[1] + m[2] / m[3];
  if ((m = s.match(/^(\d+)\/(\d+)$/))) return m[1] / m[2];
  return parseFloat(s);
}
function niceNum(x) {
  const whole = Math.floor(x + 1e-9), frac = x - whole;
  if (frac < 0.06) return String(whole);
  if (frac > 0.94) return String(whole + 1);
  for (const [v, label] of FRACTIONS) if (Math.abs(frac - v) < 0.06) return whole ? `${whole} ${label}` : label;
  return String(Math.round(x * 10) / 10);
}
function scaleAmount(amount, f) {
  if (!amount || f === 1) return amount || "";
  return String(amount).replace(/\d+\s+\d+\/\d+|\d+\/\d+|\d+(?:\.\d+)?/g, (n) => niceNum(parseNum(n) * f));
}
const amountText = (it) => [scaleAmount(it.amount, state.scale), it.unit].filter(Boolean).join(" ");

// ---------- home: upload + recipe book ----------
function initHome() {
  show("upload-view");
  if (!API) $("api-hint").textContent = "Backend not configured yet: set ANDAAZ_API in config.js. The sample recipe below works without it.";
  const file = $("file"), drop = $("drop");
  file.addEventListener("change", () => { $("file-name").textContent = file.files[0]?.name || ""; });
  ["dragover", "dragenter"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((e) => drop.addEventListener(e, () => drop.classList.remove("over")));
  drop.addEventListener("drop", (ev) => {
    ev.preventDefault();
    if (ev.dataTransfer.files[0]) { file.files = ev.dataTransfer.files; file.dispatchEvent(new Event("change")); }
  });
  $("upload-form").addEventListener("submit", upload);
  loadBook();
}

async function loadBook() {
  const sample = h("a", { class: "book-card", href: "?demo" },
    h("div", { class: "ph" }, "🥕"), h("span", {}, "Dadi's Gajar ka Halwa"), h("small", {}, "Sample recipe"));
  $("book").replaceChildren(sample);
  if (!API) return;
  try {
    const list = await (await fetch(`${API}/recipes`)).json();
    const cards = list.map((r) => h("a", { class: "book-card", href: `?id=${encodeURIComponent(r.id)}` },
      r.coverUrl ? h("img", { src: r.coverUrl, alt: "", loading: "lazy" }) : h("div", { class: "ph" }, "🍲"),
      h("span", {}, r.title),
      h("small", {}, r.created_at ? new Date(r.created_at * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "")));
    $("book").replaceChildren(...cards, sample);
  } catch { /* the book is optional */ }
}

async function upload(ev) {
  ev.preventDefault();
  if (!API) return alert("Set ANDAAZ_API in config.js first.");
  const f = $("file").files[0];
  if (!f) return;
  $("go").disabled = true;
  try {
    const res = await fetch(`${API}/recipes`, {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ filename: f.name, contentType: f.type || "video/mp4", title: $("title").value }),
    });
    const made = await res.json();
    if (!res.ok) throw new Error(made.error || "Couldn't start upload");
    state.id = made.id;
    history.replaceState(null, "", `?id=${made.id}`);
    show("progress-view");
    setStage("uploading");
    await putWithProgress(made.uploadUrl, f, made.contentType);
    setStage("transcribing", "Video uploaded. Starting to listen…");
    poll();
  } catch (e) {
    alert(e.message);
    $("go").disabled = false;
  }
}

function putWithProgress(url, file, contentType) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.setRequestHeader("Content-Type", contentType);
    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable) return;
      const pct = Math.round((e.loaded / e.total) * 100);
      $("bar-fill").style.width = `${pct * 0.25}%`;
      $("progress-msg").textContent = `Uploading… ${pct}%`;
    };
    xhr.onload = () => (xhr.status < 300 ? resolve() : reject(new Error(`Upload failed (${xhr.status})`)));
    xhr.onerror = () => reject(new Error("Upload failed (network/CORS)"));
    xhr.send(file);
  });
}

// ---------- progress ----------
const STAGES = ["uploading", "transcribing", "cooking", "ready"];
const TITLES = { uploading: "Uploading…", transcribing: "Listening to dadi…", cooking: "Watching her hands…", ready: "Ready!" };
function setStage(stage, msg) {
  const idx = STAGES.indexOf(stage);
  document.querySelectorAll(".stages li").forEach((li) => {
    const i = STAGES.indexOf(li.dataset.stage);
    li.classList.toggle("done", i < idx);
    li.classList.toggle("active", i === idx);
  });
  $("progress-title").textContent = TITLES[stage] || stage;
  if (stage !== "uploading") $("bar-fill").style.width = `${25 + idx * 25}%`;
  if (msg) $("progress-msg").textContent = msg;
}
function renderFeed(log = []) {
  if (!log.length) return;
  const t0 = log[0].t;
  const feed = $("feed");
  for (let i = feed.children.length; i < log.length; i++) {
    feed.append(h("li", {}, h("time", {}, fmt(log[i].t - t0)), log[i].msg));
  }
  feed.scrollTop = feed.scrollHeight;
}

async function poll() {
  try {
    const res = await fetch(`${API}/recipes/${state.id}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Not found");
    if (data.status === "ready" && data.result) return renderRecipe(data.result, data.videoUrl, true);
    show("progress-view");
    renderFeed(data.log);
    if (data.status === "failed") {
      $("progress-title").textContent = "Something went wrong";
      // The AI services (Transcribe, Bedrock) can be switched off on an AWS account (e.g. the Free plan):
      // say so plainly and point at the finished sample instead of showing a raw AWS error.
      const blocked = /Subscription|not allowed|being verified|AccessDenied/i.test(data.error || "");
      $("progress-msg").replaceChildren(
        h("span", { class: "error" }, blocked
          ? "Your video uploaded fine, but this AWS account can't run Amazon Transcribe / Bedrock right now, so the agent couldn't start."
          : (data.error || "Unknown error")),
        h("br"), h("a", { href: "?demo", class: "demo-link" }, "See the finished sample recipe →"));
      return;
    }
    setStage(data.status, data.progress);
  } catch (e) {
    $("progress-msg").textContent = e.message;
  }
  setTimeout(poll, 2500);
}

// ---------- recipe ----------
function frameFor(step) {
  const ev = (state.result.evidence || []).filter((e) => asset(e.frameUrl, e.frame));
  const at = step.frame_seconds ?? null;
  let best = null, bestD = 1e9;
  for (const e of ev) {
    const d = at != null ? Math.abs(e.seconds - at)
      : (e.seconds >= step.start_seconds && e.seconds <= (step.end_seconds ?? step.start_seconds + 10) ? 0 : 1e9);
    if (d < bestD) { best = e; bestD = d; }
  }
  return best && bestD <= 4 ? best : null;
}

function renderRecipe(result, videoUrl, editable) {
  state.result = result;
  state.editable = editable;
  state.videoSrc = videoUrl || null;
  const r = result.recipe;
  show("recipe-view");
  document.title = `${r.title} · Andaaz Se`;

  const video = $("video");
  if (videoUrl) { if (video.src !== videoUrl) video.src = videoUrl; video.classList.remove("hidden"); $("no-video").classList.add("hidden"); }
  else { video.removeAttribute("src"); video.classList.add("hidden"); $("no-video").classList.remove("hidden"); }

  const cover = asset(result.coverUrl, result.cover);
  $("cover").classList.toggle("hidden", !cover);
  if (cover) $("cover").src = cover;

  state.recipes = { en: r, hi: result.recipe_hi || null };
  state.lang = "en";
  $("lang").classList.toggle("hidden", !(state.recipes.hi || (API && state.id)));
  document.querySelectorAll("#lang button").forEach((x) => x.classList.toggle("on", x.dataset.lang === "en"));
  renderBody();

  const evs = result.evidence || [];
  $("evidence").replaceChildren(...(evs.length ? evs.map((e) => {
    const src = asset(e.frameUrl, e.frame);
    return h("li", { onclick: () => seek(e.seconds), title: "Jump to this moment" },
      src ? h("img", { src, alt: `Frame at ${fmt(e.seconds)}` }) : h("span", { class: "thumb" }, fmt(e.seconds)),
      h("div", {}, h("div", { class: "q" }, `${fmt(e.seconds)} · ${e.question}`), h("div", { class: "a" }, e.answer)));
  }) : [h("li", {}, h("span", { class: "thumb" }, "–"), h("div", { class: "a" }, "The agent didn't need to look at any frames."))]));

  initAsk(r);
  renderTimeline();
  timelineAt(0);
  video.ontimeupdate = () => { highlight(video.currentTime); timelineAt(video.currentTime); };
}

// Everything that depends on the recipe's language (re-run by the English / हिंदी toggle).
function renderBody() {
  const r = state.result.recipe;
  document.documentElement.lang = state.lang;
  $("recipe-view").classList.toggle("lang-hi", state.lang === "hi");

  $("r-local").textContent = r.title_local || "";
  $("r-local").classList.toggle("hi", isHindi(r.title_local));
  $("r-title").textContent = r.title;
  $("r-desc").textContent = r.description || "";
  $("r-meta").textContent = [r.servings && `Serves ${state.scale === 1 ? r.servings : `${r.servings} × ${niceNum(state.scale)}`}`, r.total_time].filter(Boolean).join(" · ");
  renderIngredients();

  $("steps").replaceChildren(...r.steps.map((s) => {
    const ev = frameFor(s);
    return h("li", { "data-start": s.start_seconds },
      h("div", { class: "step-head" },
        h("button", { class: "time", type: "button", onclick: () => seek(s.start_seconds), title: "Watch this step" }, `▶ ${fmt(s.start_seconds)}`),
        s.timer_minutes && h("span", { class: "timer-chip" }, `⏱ ${niceNum(s.timer_minutes)} min`),
        s.estimated && h("span", { class: "badge estimated" }, "estimated"),
        s.confidence && s.confidence !== "high" && h("span", { class: "badge seen" }, `${s.confidence} confidence`)),
      h("div", { class: "step-body" },
        h("div", {},
          h("p", { class: "instruction" }, s.instruction),
          s.visual_cue && h("p", { class: "cue" }, h("b", {}, "Look for: "), s.visual_cue),
          s.dadi_says && h("p", { class: `quote ${isHindi(s.dadi_says) ? "hi" : ""}` }, `Dadi: "${s.dadi_says}"`)),
        ev && h("img", { class: "step-frame", src: asset(ev.frameUrl, ev.frame), alt: ev.answer, title: ev.answer, onclick: () => seek(ev.seconds) })));
  }));

  $("done-box").classList.toggle("hidden", !r.done_looks_like);
  $("done-text").textContent = r.done_looks_like || "";
  $("tips").replaceChildren(...(r.tips || []).map((t) => h("li", {}, t)));
  $("tips-h").classList.toggle("hidden", !(r.tips || []).length);
  $("save").classList.toggle("hidden", !(state.editable && state.lang === "en"));
  renderDecoder();
  highlight($("video").currentTime || 0);
}

// ---------- the andaaz decoder: her words -> a measurement -> the frame that proves it ----------
const VAGUE = /थोड़|अंदाज़|अंदाज|इतना|इतनी|मुट्ठी|चुटकी|जितन|जरा|ज़रा|thoda|itna|andaaz|jitna|mutthi|chutki|handful|pinch/i;
function evidenceFor(i) {
  const en = state.recipes.en.ingredients[i];
  const words = en.name.toLowerCase().split(/[^a-z]+/).filter((w) => w.length > 3 && !["with", "fresh", "chopped", "grated", "crushed", "finish", "roasting"].includes(w));
  return (state.result.evidence || []).find((e) => {
    const text = `${e.question} ${e.answer}`.toLowerCase();
    return words.some((w) => text.includes(w));
  }) || null;
}
function decodedIngredients() {
  return state.recipes.en.ingredients
    .map((it, i) => ({ i, it }))
    .filter(({ it }) => it.said_as && (it.source !== "said" || VAGUE.test(it.said_as)));
}
function renderDecoder() {
  const items = decodedIngredients();
  $("decoder").classList.toggle("hidden", !items.length);
  if (!items.length) return;
  const r = state.result.recipe, looks = (state.result.evidence || []).length;
  $("decoder-stats").textContent = `${items.length} vague ${items.length === 1 ? "phrase" : "phrases"} turned into measurements` +
    (looks ? ` · the agent looked at the video ${looks} ${looks === 1 ? "time" : "times"}` : "");
  $("decoder-grid").replaceChildren(...items.slice(0, 6).map(({ i, it }) => {
    const shown = r.ingredients[i] || it, ev = evidenceFor(i), src = ev && asset(ev.frameUrl, ev.frame);
    return h("button", { type: "button", class: `decode ${it.source}`, onclick: ev ? () => seek(ev.seconds) : null,
      title: ev ? `Watch ${fmt(ev.seconds)}` : null },
      h("span", { class: "d-said hi" }, `“${it.said_as}”`),
      h("span", { class: "d-arrow", "aria-hidden": "true" }, "→"),
      h("span", { class: "d-got" }, h("b", {}, amountText(shown)), " ", shown.name.split(/[,(]/)[0].trim()),
      h("span", { class: "d-proof" },
        src && h("img", { src, alt: "" }),
        h("span", {}, ev ? `👀 ${fmt(ev.seconds)} · ${ev.answer}` : (shown.note || (it.source === "said" ? "From what she said" : "Best guess, adjust to taste")))),
      h("span", { class: `badge ${it.source}` }, it.source));
  }));
}

// ---------- timeline: what she said (top) lined up with where the agent looked (bottom) ----------
// Same phrases the backend's find_vague_moments uses (backend/andaaz/transcript.py).
const VAGUE_WORDS = new RegExp([
  "थोड़[ाीे]", "ज़रा", "जरा", "इतना", "इतनी", "इतने", "अंदाज\u093C?", "हल्का", "हल्की", "जब तक", "स्वाद (अनुसार|के हिसाब)",
  "ऐसे", "ये वाला", "मुट्ठी", "चुटकी", "देखो", "रंग", "\\b(thoda|thodi|zara|itna|itni|andaa?z\\w*|jab tak|halka|swaad|aise|mutthi|chutki|pinch|handful|a little|this much|until|colou?r|just like this)\\b",
].map((p) => p.normalize("NFC")).join("|"), "gi");
const vagueIn = (text) => [...new Set(((text || "").normalize("NFC").match(VAGUE_WORDS) || []))];
const tl = { segs: [], looks: [], dur: 0 };

function renderTimeline() {
  const res = state.result, segs = res.transcript || [];
  const looks = res.evidence || [];
  const dur = res.duration || Math.max(0, ...segs.map((x) => x.end || 0), ...looks.map((e) => e.seconds + 5));
  $("align").classList.toggle("hidden", !segs.length || !dur);
  if (!segs.length || !dur) return;
  const pct = (t) => `${Math.min(100, Math.max(0, (t / dur) * 100))}%`;
  tl.dur = dur;
  tl.segs = segs.map((sg, i) => ({ ...sg, i, vague: vagueIn(sg.text) }));
  // Each look belongs to the vague thing she said just before (or while) the agent looked.
  tl.looks = looks.map((e, i) => {
    const near = tl.segs.filter((sg) => sg.vague.length && sg.start - 3 <= e.seconds && e.seconds <= sg.end + 10);
    const seg = near.sort((a, b) => Math.abs(a.start - e.seconds) - Math.abs(b.start - e.seconds))[0] || null;
    return { ...e, i, seg };
  });

  $("tl-said").replaceChildren(...tl.segs.map((sg) => h("button", {
    type: "button", class: `tl-seg ${sg.vague.length ? "vague" : ""}`, style: `left:${pct(sg.start)};width:${pct(Math.max(sg.end - sg.start, dur / 120))}`,
    title: `${fmt(sg.start)} · ${sg.text}`, "data-i": sg.i, onclick: () => pickSeg(sg, true) })));
  $("tl-steps").replaceChildren(...state.recipes.en.steps.map((st) => h("button", {
    type: "button", class: "tl-step", style: `left:${pct(st.start_seconds)};width:${pct((st.end_seconds ?? st.start_seconds + 10) - st.start_seconds)}`,
    title: `Step ${st.number}: ${st.instruction}`, onclick: () => { seek(st.start_seconds); } }, st.number)));
  $("tl-look").replaceChildren(...tl.looks.map((e) => h("button", {
    type: "button", class: "tl-eye", style: `left:${pct(e.seconds)}`, title: `${fmt(e.seconds)} · ${e.question}`,
    "data-i": e.i, onclick: () => pickLook(e, true) }, "👀")));
  // Connectors from "thoda sa" to the moment the agent looked (SVG in 0-100 space, stretched to the box).
  const x = (t) => Math.min(100, Math.max(0, (t / dur) * 100));
  $("tl-links").innerHTML = tl.looks.filter((e) => e.seg).map((e) => {
    const x1 = x((e.seg.start + e.seg.end) / 2), x2 = x(e.seconds);
    return `<path data-i="${e.i}" d="M${x1} 30 C ${x1} 55, ${x2} 50, ${x2} 74" />`;
  }).join("");
  const ticks = [];
  const step = dur > 600 ? 120 : dur > 240 ? 60 : dur > 90 ? 30 : 15;
  for (let t = 0; t <= dur; t += step) ticks.push(h("span", { style: `left:${pct(t)}` }, fmt(t)));
  $("tl-axis").replaceChildren(...ticks);
  $("tl").onclick = (ev) => {
    if (ev.target.closest("button")) return;
    const box = $("tl").getBoundingClientRect();
    seek(((ev.clientX - box.left) / box.width) * dur);
  };
  const first = tl.looks.find((e) => e.seg) || tl.looks[0];
  if (first) pickLook(first, false);
  else $("tl-detail").replaceChildren(h("p", { class: "tl-hint" }, "Tap a bar to see what she said there."));
}

function markVague(text) {
  const out = [];
  let last = 0;
  const norm = (text || "").normalize("NFC");
  for (const m of norm.matchAll(VAGUE_WORDS)) {
    out.push(norm.slice(last, m.index), h("mark", {}, m[0]));
    last = m.index + m[0].length;
  }
  out.push(norm.slice(last));
  return out;
}
function setActive(segI, lookI) {
  document.querySelectorAll("#tl-said .tl-seg").forEach((b) => b.classList.toggle("on", +b.dataset.i === segI));
  document.querySelectorAll("#tl-look .tl-eye").forEach((b) => b.classList.toggle("on", +b.dataset.i === lookI));
  document.querySelectorAll("#tl-links path").forEach((p) => p.classList.toggle("on", +p.dataset.i === lookI));
}
function detailCard(seg, look) {
  const src = look && asset(look.frameUrl, look.frame);
  return [
    seg && h("div", { class: "tl-d said" },
      h("span", { class: "tl-k" }, `🗣 She said · ${fmt(seg.start)}`),
      h("p", { class: isHindi(seg.text) ? "hi" : "" }, ...markVague(seg.text))),
    look && h("div", { class: "tl-d look" },
      h("span", { class: "tl-k" }, `👀 Agent looked · ${fmt(look.seconds)}`),
      h("div", { class: "tl-look-body" },
        src && h("img", { src, alt: "" }),
        h("div", {}, h("p", { class: "q" }, look.question), h("p", {}, look.answer)))),
    seg && !look && seg.vague.length > 0 && h("p", { class: "tl-hint" }, "Vague, but the agent could work this one out from her words alone."),
  ].filter(Boolean);
}
function pickSeg(sg, jump) {
  const look = tl.looks.find((e) => e.seg && e.seg.i === sg.i) || null;
  setActive(sg.i, look ? look.i : -1);
  $("tl-detail").replaceChildren(...detailCard(sg, look));
  if (jump) seek(sg.start);
}
function pickLook(e, jump) {
  setActive(e.seg ? e.seg.i : -1, e.i);
  $("tl-detail").replaceChildren(...detailCard(e.seg, e));
  if (jump) seek(e.seconds);
}
function timelineAt(t) {
  if (!tl.dur) return;
  $("tl-head").style.left = `${Math.min(100, (t / tl.dur) * 100)}%`;
  $("tl-head").classList.toggle("hidden", !t);
}

// ---------- English / हिंदी ----------
document.querySelectorAll("#lang button").forEach((b) => b.addEventListener("click", async () => {
  const lang = b.dataset.lang;
  if (lang === state.lang) return;
  if (lang === "hi" && !state.recipes.hi) {
    b.disabled = true;
    const was = b.textContent;
    b.textContent = "अनुवाद हो रहा है…";
    try {
      const res = await fetch(`${API}/recipes/${state.id}/translate`, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ lang: "hi" }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Couldn't translate");
      state.recipes.hi = data.recipe;
    } catch (e) {
      alert(e.message);
      return;
    } finally {
      b.disabled = false;
      b.textContent = was;
    }
  }
  state.lang = lang;
  state.result.recipe = state.recipes[lang];
  document.querySelectorAll("#lang button").forEach((x) => x.classList.toggle("on", x === b));
  renderBody();
}));

function renderIngredients() {
  const r = state.result.recipe;
  const canEdit = state.scale === 1 && state.lang === "en" && state.editable;
  $("edit-hint").classList.toggle("hidden", !canEdit);
  $("ingredients").replaceChildren(...r.ingredients.map((it, i) => {
    const li = h("li", {},
      h("input", { type: "checkbox", "aria-label": `Got ${it.name}`, onchange: (e) => li.classList.toggle("got", e.target.checked) }),
      h("span", { class: "qty", contenteditable: canEdit ? "true" : null, "data-i": i, title: canEdit ? "Click to correct" : null }, amountText(it)),
      h("span", { class: "ing-name" }, it.name,
        (it.said_as || it.note) && h("small", {},
          it.said_as && h("span", { class: isHindi(it.said_as) ? "hi" : "" }, `"${it.said_as}"`),
          it.said_as && it.note ? " · " : "", it.note || "")),
      h("span", { class: `badge ${it.source}` }, it.source));
    return li;
  }));
}

document.querySelectorAll(".scale button[data-scale]").forEach((b) => b.addEventListener("click", () => {
  state.scale = Number(b.dataset.scale);
  document.querySelectorAll(".scale button[data-scale]").forEach((x) => x.classList.toggle("on", x === b));
  const r = state.result.recipe;
  $("r-meta").textContent = [r.servings && `Serves ${state.scale === 1 ? r.servings : `${r.servings} × ${niceNum(state.scale)}`}`, r.total_time].filter(Boolean).join(" · ");
  renderIngredients();
}));

function seek(t) {
  const v = $("video");
  if (!state.videoSrc) return;
  v.currentTime = Math.max(0, t - 0.5);
  v.play().catch(() => {});
  if (window.innerWidth < 860) v.scrollIntoView({ behavior: "smooth", block: "center" });
}

function highlight(t) {
  const items = [...document.querySelectorAll("#steps li")];
  let cur = null;
  for (const li of items) if (Number(li.dataset.start) <= t + 0.2) cur = li;
  items.forEach((li) => li.classList.toggle("current", li === cur));
  $("now").textContent = cur ? `Now: ${cur.querySelector(".instruction").textContent}` : "";
}

$("save").addEventListener("click", async () => {
  const recipe = structuredClone(state.recipes.en);
  document.querySelectorAll(".qty").forEach((el) => {
    const it = recipe.ingredients[Number(el.dataset.i)];
    const text = el.textContent.trim();
    if (text && text !== [it.amount, it.unit].filter(Boolean).join(" ")) {
      const [amount, ...unit] = text.split(" ");
      Object.assign(it, { amount, unit: unit.join(" ") || null, source: "said", note: "Corrected by family" });
    }
  });
  const res = await fetch(`${API}/recipes/${state.id}`, {
    method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ recipe }),
  });
  $("save-msg").textContent = res.ok ? "Saved ✓" : "Couldn't save";
  if (res.ok) { state.result.recipe = state.recipes.en = recipe; state.recipes.hi = null; renderBody(); }
});
$("print").addEventListener("click", () => window.print());

// ---------- share ----------
function recipeText() {
  const r = state.result.recipe;
  const lines = [`*${r.title}*${r.title_local ? ` (${r.title_local})` : ""}`, r.description || "", ""];
  lines.push(`*Ingredients*${state.scale !== 1 ? ` (${niceNum(state.scale)}× recipe)` : ""}`);
  r.ingredients.forEach((it) => lines.push(`• ${amountText(it)} ${it.name}`.replace(/\s+/g, " ")));
  lines.push("", "*Method*");
  r.steps.forEach((s) => lines.push(`${s.number}. ${s.instruction}${s.visual_cue ? ` (Look for: ${s.visual_cue})` : ""}`));
  if (r.done_looks_like) lines.push("", `When it's done: ${r.done_looks_like}`);
  if (state.id) lines.push("", `Watch dadi make it: ${location.origin}${location.pathname}?id=${state.id}`);
  lines.push("", "Written down with Andaaz Se 🥕");
  return lines.join("\n");
}
$("share").addEventListener("click", () => {
  window.open(`https://wa.me/?text=${encodeURIComponent(recipeText())}`, "_blank", "noopener");
});

// ---------- recipe card image (for WhatsApp status / the family group) ----------
function loadImg(src) {
  return new Promise((resolve) => {
    if (!src) return resolve(null);
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = src;
  });
}
function wrapLines(ctx, text, maxW, maxLines) {
  const words = String(text).split(/\s+/), lines = [];
  let line = "";
  for (const w of words) {
    const t = line ? `${line} ${w}` : w;
    if (ctx.measureText(t).width > maxW && line) { lines.push(line); line = w; } else line = t;
  }
  if (line) lines.push(line);
  if (lines.length > maxLines) { lines.length = maxLines; lines[maxLines - 1] = lines[maxLines - 1].replace(/\s*\S*$/, " …"); }
  return lines;
}
async function drawCard() {
  const r = state.result.recipe, W = 1080, H = 1350, P = 72;
  const c = document.createElement("canvas");
  c.width = W; c.height = H;
  const ctx = c.getContext("2d");
  await document.fonts?.ready;
  const serif = 'Fraunces, Georgia, serif', sans = 'Inter, system-ui, sans-serif', deva = '"Tiro Devanagari Hindi", serif';
  const font = (size, fam, weight = "") => `${weight} ${size}px ${state.lang === "hi" && fam !== deva ? `${deva}, ${fam}` : fam}`.trim();
  ctx.fillStyle = "#fbf6ec"; ctx.fillRect(0, 0, W, H);

  let y = 0;
  const cover = await loadImg(asset(state.result.coverUrl, state.result.cover));
  if (cover) {
    const ch = 470, ratio = Math.max(W / cover.width, ch / cover.height);
    const sw = W / ratio, sh = ch / ratio;
    ctx.drawImage(cover, (cover.width - sw) / 2, (cover.height - sh) / 2, sw, sh, 0, 0, W, ch);
    y = ch + 64;
  } else {
    ctx.fillStyle = "#d9531e"; ctx.fillRect(0, 0, W, 18);
    y = 120;
  }
  if (r.title_local && state.lang === "en") {
    ctx.fillStyle = "#d9531e"; ctx.font = font(38, deva); ctx.fillText(r.title_local, P, y); y += 70;
  }
  ctx.fillStyle = "#2b1d16"; ctx.font = font(68, serif, "700");
  for (const l of wrapLines(ctx, r.title, W - 2 * P, 2)) { ctx.fillText(l, P, y); y += 78; }
  const meta = [r.servings, r.total_time].filter(Boolean).join("  ·  ");
  if (meta) { ctx.fillStyle = "#7a685c"; ctx.font = font(30, sans); ctx.fillText(meta, P, y); y += 64; }

  // The hook: her words, decoded.
  const decoded = decodedIngredients().slice(0, 3);
  if (decoded.length) {
    const boxH = 40 + decoded.length * 62;
    ctx.fillStyle = "#fbf0d0"; ctx.beginPath(); ctx.roundRect(P - 24, y - 10, W - 2 * P + 48, boxH, 24); ctx.fill();
    y += 40;
    for (const { i, it } of decoded) {
      const shown = r.ingredients[i] || it;
      ctx.font = font(34, deva); ctx.fillStyle = "#7a2131";
      const said = `“${wrapLines(ctx, it.said_as, 400, 1)[0]}”`;
      ctx.fillText(said, P, y);
      ctx.font = font(34, sans, "600"); ctx.fillStyle = "#d9531e";
      ctx.fillText(wrapLines(ctx, `→  ${amountText(shown)} ${shown.name.split(/[,(]/)[0].trim()}`, W - 2 * P - 430, 1)[0], P + 430, y);
      y += 62;
    }
    y += 40;
  }

  ctx.fillStyle = "#2b1d16"; ctx.font = font(40, serif, "700");
  ctx.fillText(state.lang === "hi" ? "सामग्री" : "Ingredients", P, y); y += 54;
  ctx.font = font(30, sans);
  const left = r.ingredients.slice(0, 10), colW = (W - 2 * P) / 2;
  const rows = Math.ceil(left.length / 2);
  left.forEach((it, k) => {
    const col = k < rows ? 0 : 1, row = k < rows ? k : k - rows;
    if (y + row * 46 > H - 140) return;
    ctx.fillStyle = "#2b1d16";
    ctx.fillText(wrapLines(ctx, `• ${amountText(it)} ${it.name.split(",")[0]}`, colW - 24, 1)[0], P + col * colW, y + row * 46);
  });
  y += rows * 46 + 20;
  const stepsTop = y + 20;
  if (y < H - 330) {
    y += 20;
    ctx.fillStyle = "#2b1d16"; ctx.font = font(40, serif, "700");
    ctx.fillText(state.lang === "hi" ? "विधि" : "Method", P, y); y += 54;
    ctx.font = font(29, sans);
    for (const st of r.steps) {
      const lines = wrapLines(ctx, st.instruction, W - 2 * P - 56, 2);
      if (y + lines.length * 40 > H - 190) {
        ctx.fillStyle = "#7a685c"; ctx.fillText(state.lang === "hi" ? "…पूरी विधि ऐप में" : "…full method in the app", P + 56, y); y += 50;
        break;
      }
      ctx.fillStyle = "#d9531e"; ctx.font = font(29, sans, "700"); ctx.fillText(`${st.number}`, P, y);
      ctx.fillStyle = "#2b1d16"; ctx.font = font(29, sans);
      for (const l of lines) { ctx.fillText(l, P + 56, y); y += 40; }
      y += 8;
    }
  }
  if (r.done_looks_like && y < H - 230 && y > stepsTop) {
    ctx.fillStyle = "#5f7a4a"; ctx.font = font(28, sans, "italic");
    for (const l of wrapLines(ctx, r.done_looks_like, W - 2 * P, 2)) { ctx.fillText(l, P, y); y += 40; }
  }

  ctx.fillStyle = "#2b1d16"; ctx.fillRect(0, H - 110, W, 110);
  ctx.fillStyle = "#fbf6ec"; ctx.font = font(40, serif, "700"); ctx.fillText("Andaaz Se", P, H - 42);
  ctx.fillStyle = "#e9b949"; ctx.font = font(26, sans);
  const tag = `${r.steps.length} steps · ${state.result.evidence?.length || 0} moments checked in dadi's video`;
  ctx.fillText(tag, W - P - ctx.measureText(tag).width, H - 46);
  return new Promise((resolve) => c.toBlob(resolve, "image/png"));
}
$("card-btn").addEventListener("click", async () => {
  const btn = $("card-btn");
  btn.disabled = true;
  try {
    const blob = await drawCard();
    const name = `${state.result.recipe.title.replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || "recipe"}.png`;
    const file = new File([blob], name, { type: "image/png" });
    if (navigator.canShare?.({ files: [file] })) {
      await navigator.share({ files: [file], title: state.result.recipe.title, text: "Dadi's recipe, written down with Andaaz Se 🥕" });
    } else {
      const a = h("a", { href: URL.createObjectURL(blob), download: name });
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    }
  } catch (e) {
    if (e.name !== "AbortError") alert(`Couldn't make the card: ${e.message}`);
  } finally {
    btn.disabled = false;
  }
});

// ---------- Ask Dadi ----------
const askOn = () => Boolean(API && state.id && state.editable);
function initAsk(r) {
  const on = askOn();
  $("cm-ask").classList.toggle("hidden", !on);
  $("ask").classList.toggle("hidden", !on);
  if (!on) return;
  state.history = [];
  $("chat").replaceChildren();
  const guess = r.ingredients.find((i) => i.source === "estimated");
  const ideas = [
    guess && `Is ${amountText(guess)} of ${guess.name.split(",")[0]} right?`,
    "How do I know when it's done?",
    "Can I make it with less ghee?",
    "What can I do ahead of time?",
  ].filter(Boolean);
  $("ask-chips").replaceChildren(...ideas.map((q) => h("button", { type: "button", onclick: () => askDadi(q) }, q)));
}

function withTimeLinks(text, jump = seek) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(/\[(\d{1,2}):(\d{2})\]/g)) {
    out.push(text.slice(last, m.index));
    const sec = +m[1] * 60 + +m[2];
    out.push(h("button", { class: "time", type: "button", onclick: () => jump(sec) }, `▶ ${m[1]}:${m[2]}`));
    last = m.index + m[0].length;
  }
  out.push(text.slice(last));
  return out;
}

// One place that talks to POST /recipes/{id}/ask, shared by the chat and cook mode's voice questions.
async function fetchAnswer(q) {
  const res = await fetch(`${API}/recipes/${state.id}/ask`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ question: q, history: state.history }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Couldn't get an answer");
  state.history.push({ q, a: data.answer });
  return data.answer;
}

async function askDadi(q) {
  q = q.trim();
  if (!q) return;
  $("ask-input").value = "";
  $("chat").append(h("div", { class: "msg q" }, q));
  const pending = h("div", { class: "msg a thinking" }, "Dadi is thinking…");
  $("chat").append(pending);
  try {
    const answer = await fetchAnswer(q);
    pending.className = "msg a";
    pending.replaceChildren(...withTimeLinks(answer));
  } catch (e) {
    pending.className = "msg a";
    pending.replaceChildren(h("span", { class: "error" }, e.message));
  }
}
$("ask-form").addEventListener("submit", (e) => { e.preventDefault(); askDadi($("ask-input").value); });

// ---------- timers ----------
const timers = [];
let timerTick = null;
function startTimer(label, minutes) {
  timers.push({ id: Date.now(), label, endsAt: Date.now() + minutes * 60000, done: false });
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
  if (!timerTick) timerTick = setInterval(renderTimers, 1000);
  renderTimers();
}
function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.35, 0.7].forEach((t) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = 880; o.connect(g); g.connect(ctx.destination);
      g.gain.setValueAtTime(0.25, ctx.currentTime + t); g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + t + 0.3);
      o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + 0.3);
    });
  } catch { /* no audio */ }
  navigator.vibrate?.([300, 150, 300]);
}
function renderTimers() {
  const now = Date.now();
  for (const t of timers) {
    if (!t.done && now >= t.endsAt) {
      t.done = true;
      beep();
      if ("Notification" in window && Notification.permission === "granted") new Notification("Andaaz Se", { body: `${t.label}: time's up!` });
    }
  }
  $("cm-timers").replaceChildren(...timers.map((t) => h("span", { class: `t ${t.done ? "ring" : ""}` },
    `⏱ ${t.label} · ${t.done ? "done!" : fmt((t.endsAt - now) / 1000)}`,
    h("button", { type: "button", "aria-label": "Dismiss timer", onclick: () => { timers.splice(timers.indexOf(t), 1); renderTimers(); } }, "✕"))));
  if (!timers.length) { clearInterval(timerTick); timerTick = null; }
}

// ---------- cook mode ----------
const cm = { i: 0, wake: null, rec: null, listening: false, asking: false, awaitQ: false };
const cmVideo = $("cm-video");

function openCook() {
  cm.i = 0;
  $("cookmode").classList.remove("hidden");
  document.body.style.overflow = "hidden";
  $("video").pause();
  if (state.videoSrc && cmVideo.src !== state.videoSrc) cmVideo.src = state.videoSrc;
  navigator.wakeLock?.request("screen").then((w) => { cm.wake = w; }).catch(() => {});
  renderTimers();
  cookStep();
}
function closeCook() {
  $("cookmode").classList.add("hidden");
  document.body.style.overflow = "";
  cmVideo.pause();
  speechSynthesis?.cancel();
  cm.asking = cm.awaitQ = false;
  stopListening();
  cm.wake?.release().catch(() => {});
  cm.wake = null;
}
function cookStep() {
  const steps = state.result.recipe.steps;
  const r = state.result.recipe;
  $("cm-answer").classList.add("hidden");
  cm.i = Math.max(0, Math.min(cm.i, steps.length));
  const finished = cm.i === steps.length;
  $("cm-count").textContent = finished ? "Done!" : `Step ${cm.i + 1} of ${steps.length}`;
  $("cm-dots").replaceChildren(...steps.map((_, k) => h("i", { class: k <= cm.i ? "on" : "" })));
  $("cm-prev").disabled = cm.i === 0;
  $("cm-next").textContent = finished ? "Close" : cm.i === steps.length - 1 ? "Finish ✓" : "Next ▶";
  $("cookmode").classList.toggle("no-clip", !state.videoSrc || finished);

  const text = document.querySelector(".cm-text");
  if (finished) {
    cmVideo.pause();
    const cover = asset(state.result.coverUrl, state.result.cover);
    text.classList.add("cm-finish");
    $("cm-instruction").textContent = "That's it. Dadi would be proud. 🥕";
    $("cm-cue").replaceChildren(h("b", {}, "It should look like: "), r.done_looks_like || "Taste, adjust, and serve warm.");
    $("cm-cue").classList.remove("hidden");
    $("cm-quote").textContent = "";
    $("cm-timer-btn").classList.add("hidden");
    text.querySelector("img")?.remove();
    if (cover) text.prepend(h("img", { src: cover, alt: "The finished dish" }));
    return;
  }
  text.classList.remove("cm-finish");
  text.querySelector("img")?.remove();
  const s = steps[cm.i];
  $("cm-instruction").textContent = s.instruction;
  $("cm-cue").classList.toggle("hidden", !s.visual_cue);
  $("cm-cue").replaceChildren(h("b", {}, "Look for: "), s.visual_cue || "");
  $("cm-quote").textContent = s.dadi_says ? `Dadi: "${s.dadi_says}"` : "";
  $("cm-quote").className = `quote ${isHindi(s.dadi_says) ? "hi" : ""}`;
  const tb = $("cm-timer-btn");
  tb.classList.toggle("hidden", !s.timer_minutes);
  tb.textContent = s.timer_minutes ? `⏱ Start ${niceNum(s.timer_minutes)}-minute timer` : "";
  tb.onclick = () => startTimer(`Step ${s.number}`, s.timer_minutes);

  if (state.videoSrc) {
    cmVideo.dataset.start = s.start_seconds;
    cmVideo.dataset.end = s.end_seconds ?? s.start_seconds + 15;
    cmVideo.currentTime = s.start_seconds;
    cmVideo.play().catch(() => {});
  }
}
cmVideo.addEventListener("timeupdate", () => {
  const start = +cmVideo.dataset.start, end = +cmVideo.dataset.end;
  if (end && cmVideo.currentTime >= end - 0.05) cmVideo.currentTime = start;  // loop this step's clip
});
cmVideo.muted = true;
$("cm-sound").addEventListener("click", () => {
  cmVideo.muted = !cmVideo.muted;
  $("cm-sound").textContent = cmVideo.muted ? "🔇 Dadi's voice off" : "🔊 Dadi's voice on";
});

function readStep() {
  if (!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const steps = state.result.recipe.steps;
  const s = steps[cm.i];
  const hi = state.lang === "hi";
  const text = s ? `${s.instruction}${s.visual_cue ? `${hi ? "। ध्यान दें: " : ". Look for: "}${s.visual_cue}` : ""}` : (hi ? "हो गया!" : "All done!");
  const u = new SpeechSynthesisUtterance(text);
  const voices = speechSynthesis.getVoices();
  const voice = hi ? (voices.find((v) => v.lang === "hi-IN") || voices.find((v) => v.lang.startsWith("hi")))
    : (voices.find((v) => v.lang === "en-IN") || voices.find((v) => v.lang.startsWith("en")));
  u.lang = hi ? "hi-IN" : "en-IN";
  if (voice) u.voice = voice;
  u.rate = 0.95;
  speechSynthesis.speak(u);
}
function go(delta) {
  const n = state.result.recipe.steps.length;
  if (cm.i === n && delta > 0) return closeCook();
  cm.i += delta;
  cookStep();
  if (cm.listening) readStep();
}

// ---------- Ask Dadi, out loud, from cook mode ----------
// Say "Dadi, can I use jaggery?" (or tap 🙋). The answer is shown and read aloud; a [mm:ss] in it
// plays that moment of her video in the clip on the left.
const WAKE = /^(.*?)\b(dadi|daadi|nani|naani)\b[\s,!.?]*|^(.*?)(दादी|नानी)[\s,!.?।]*/i;
function speak(text, onend) {
  if (!("speechSynthesis" in window)) return onend?.();
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/\[(\d{1,2}):(\d{2})\]/g, ""));
  const hi = isHindi(text) || state.lang === "hi";
  const voices = speechSynthesis.getVoices();
  u.lang = hi ? "hi-IN" : "en-IN";
  u.voice = voices.find((v) => v.lang === u.lang) || voices.find((v) => v.lang.startsWith(hi ? "hi" : "en")) || null;
  u.rate = 0.95;
  u.onend = u.onerror = () => onend?.();
  speechSynthesis.speak(u);
}
function playMoment(sec) {
  if (!state.videoSrc) return;
  cmVideo.dataset.start = Math.max(0, sec - 1);
  cmVideo.dataset.end = sec + 8;
  cmVideo.currentTime = Math.max(0, sec - 1);
  cmVideo.play().catch(() => {});
}
async function cookAsk(q) {
  q = (q || "").trim();
  if (!q || cm.asking) return;
  cm.asking = true;
  const box = $("cm-answer");
  box.classList.remove("hidden");
  box.replaceChildren(h("p", { class: "cm-q" }, `🙋 ${q}`), h("p", { class: "cm-a thinking" }, "Dadi is thinking…"));
  try {
    const answer = await fetchAnswer(q);
    box.lastChild.className = "cm-a";
    box.lastChild.replaceChildren(...withTimeLinks(answer, playMoment));
    const first = answer.match(/\[(\d{1,2}):(\d{2})\]/);
    if (first) playMoment(+first[1] * 60 + +first[2]);
    speak(answer, () => { cm.asking = false; });
  } catch (e) {
    box.lastChild.className = "cm-a error";
    box.lastChild.textContent = e.message;
    cm.asking = false;
  }
}
// The 🙋 button: listen for one question (or type it where the browser can't listen).
function askByVoice() {
  if (!Recognition) return cookAsk(prompt("Ask Dadi:") || "");
  if (cm.listening) { cm.awaitQ = true; return showListeningForQ(); }
  const rec = new Recognition();
  rec.lang = state.lang === "hi" ? "hi-IN" : "en-IN";
  rec.onresult = (e) => cookAsk(e.results[0][0].transcript);
  rec.onend = () => $("cm-ask").classList.remove("on");
  $("cm-ask").classList.add("on");
  showListeningForQ();
  try { rec.start(); } catch { /* already listening */ }
}
function showListeningForQ() {
  $("cm-answer").classList.remove("hidden");
  $("cm-answer").replaceChildren(h("p", { class: "cm-a thinking" }, "🎙 Listening… ask your question"));
}

// Hands-free: messy hands, so let them say "next" (or "aage"), "back" ("peeche"), "repeat" ("dobara").
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (Recognition) $("cm-listen").classList.remove("hidden");
function startListening() {
  cm.rec = new Recognition();
  cm.rec.lang = state.lang === "hi" ? "hi-IN" : "en-IN";
  cm.rec.continuous = true;
  cm.rec.onresult = (e) => {
    if (cm.asking || speechSynthesis?.speaking) return;  // don't hear our own voice as a command
    const raw = e.results[e.results.length - 1][0].transcript.trim();
    const said = raw.toLowerCase();
    if (askOn()) {
      if (cm.awaitQ) { cm.awaitQ = false; return cookAsk(raw); }
      const w = raw.match(WAKE);
      if (w) {
        const q = raw.slice(w[0].length).trim();
        if (q.split(/\s+/).length >= 2) return cookAsk(q);
        cm.awaitQ = true;
        return showListeningForQ();
      }
    }
    // \b doesn't work around Devanagari, so the Hindi words are matched on their own.
    if (/\b(next|aage|agla|aagey)\b|आगे|अगला/.test(said)) go(1);
    else if (/\b(back|previous|peeche|pichla)\b|पीछे|पिछला/.test(said)) go(-1);
    else if (/\b(repeat|again|dobara|read)\b|दोबारा|फिर से/.test(said)) readStep();
    else if (/\b(timer|start timer)\b|टाइमर/.test(said)) $("cm-timer-btn").click();
  };
  cm.rec.onend = () => { if (cm.listening) try { cm.rec.start(); } catch { /* already running */ } };
  cm.rec.start();
  cm.listening = true;
  $("cm-listen").classList.add("on");
  $("cm-listen").textContent = askOn() ? "🎙 Say “next” or “Dadi, …”" : "🎙 Listening: say “next”";
  readStep();
}
function stopListening() {
  cm.listening = false;
  try { cm.rec?.stop(); } catch { /* ignore */ }
  $("cm-listen").classList.remove("on");
  $("cm-listen").textContent = "🎙 Hands-free";
}

$("cook").addEventListener("click", openCook);
$("cm-close").addEventListener("click", closeCook);
$("cm-next").addEventListener("click", () => go(1));
$("cm-prev").addEventListener("click", () => go(-1));
$("cm-read").addEventListener("click", readStep);
$("cm-ask").addEventListener("click", askByVoice);
$("cm-listen").addEventListener("click", () => (cm.listening ? stopListening() : startListening()));
document.addEventListener("keydown", (e) => {
  if ($("cookmode").classList.contains("hidden")) return;
  if (e.key === "ArrowRight") go(1);
  else if (e.key === "ArrowLeft") go(-1);
  else if (e.key === "Escape") closeCook();
});

// ---------- start ----------
(async function start() {
  try {
    if (params.has("demo")) {
      const result = await (await fetch("sample-result.json")).json();
      return renderRecipe(result, null, false);
    }
    if (params.get("file")) {
      const file = params.get("file");
      state.base = file.includes("/") ? file.slice(0, file.lastIndexOf("/") + 1) : "";
      const result = await (await fetch(file)).json();
      return renderRecipe(result, result.video ? state.base + result.video : null, false);
    }
    if (params.get("id") && API) {
      state.id = params.get("id");
      show("progress-view");
      return poll();
    }
  } catch (e) {
    alert(`Couldn't load the recipe: ${e.message}`);
  }
  initHome();
})();
