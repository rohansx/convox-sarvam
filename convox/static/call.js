// One page, two ways to call: a story, where Sarvam 105B plays the other person, or a real
// person who opens your link. Your phone is on the right ("b"), theirs on the left ("a").
const CLOSED = { 4404: "gone", 4409: "full", 4410: "time" };
const $ = (id) => document.getElementById(id);
const words = (key, code = lang) => (TEXT[code] ?? TEXT["en-IN"])[key];

let languages = [], stories = [];
let lang = "en-IN", room = location.pathname.match(/^\/call\/([\w-]+)$/)?.[1], joining = Boolean(room);
let ws, audio, stream, story, finished, timer, muted = false, playUntil = 0, waits = [], cues = [];

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

// --- choosing a call -----------------------------------------------------------------------

const native = (code) => languages.find((l) => l.code === code)?.native ?? "";

function languageOptions(select, except) {
  select.replaceChildren(...languages.filter((l) => l.code !== except).map((l) => {
    const option = el("option", "", l.native === l.english ? l.native : `${l.native} · ${l.english}`);
    option.value = l.code;
    return option;
  }));
  const mine = navigator.languages.map((l) => l.slice(0, 2)).filter((l) => l !== "en");
  const guess = languages.find((l) => l.code !== except && mine.includes(l.code.slice(0, 2)));
  select.value = guess?.code ?? "hi-IN";
}

function field(label, select) {
  const wrap = el("label", "field");
  wrap.append(el("span", "", label), select);
  return wrap;
}

function storyCard(s) {
  const form = el("form", "card");
  const who = el("div", "who"), them = el("p"), role = el("small", "", `${s.role} · speaks only `);
  const theirs = el("span", "", native(s.lang));
  theirs.lang = s.lang;
  role.append(theirs);
  them.append(el("b", "", s.name), el("span", "ai", "AI"), role);
  const pickLang = el("select"), pickVoice = el("select");
  pickLang.name = "lang";
  languageOptions(pickLang, s.lang);
  pickVoice.name = "voice";
  pickVoice.append(new Option("A woman's voice", "woman"), new Option("A man's voice", "man"));
  who.append(them, field(`You, the ${s.you}, speak`, pickLang), field(`${s.name} hears you in`, pickVoice));
  const go = el("button", "btn btn-dark", `Call ${s.name}`);
  form.append(el("p", "kind", s.title), el("h2", "", s.headline), el("p", "stakes", s.stakes), who, go);
  form.addEventListener("submit", (event) => start(event, s));
  return form;
}

function paint() {
  document.querySelectorAll("[data-t]").forEach((node) => { node.textContent = words(node.dataset.t); });
  $("person").querySelector("button").textContent = joining ? words("join") : words("start");
  $("mute").textContent = words(muted ? "unmute" : "mute");
  document.body.classList.toggle("joining", joining);
  document.querySelectorAll("[data-solo]").forEach((node) => { node.hidden = joining; });
  $("stories").hidden = $("ai-note").hidden = joining;
  document.documentElement.lang = joining ? lang.slice(0, 2) : "en";
  if (joining) {
    $("pick-title").textContent = words("title");
    $("pick-lead").textContent = words("lead");
  }
}

function fail(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
  if (message) $("error").scrollIntoView({ block: "center" });
}

// --- the two phones ------------------------------------------------------------------------

const phone = (side) => document.querySelector(`.iphone[data-side="${side}"]`);

function setPhone(side, name, code, tag, ai) {
  const p = phone(side);
  p.querySelector(".avatar").textContent = name[0];
  p.querySelector(".name").textContent = name;
  p.querySelector(".callhead b .ai")?.remove();
  if (ai) p.querySelector(".callhead b").append(el("span", "ai", "AI"));
  p.querySelector(".via").textContent = native(code);
  p.querySelector(".tag").textContent = tag;
  p.querySelector(".convo").lang = code;
}

// Numbers are what people get wrong, so make them stand out.
function withNumbers(node, text) {
  text.split(/(\p{Nd}+(?:[.,:]\p{Nd}+)*)/u).forEach((part, i) => {
    node.append(i % 2 ? Object.assign(document.createElement("mark"), { textContent: part }) : part);
  });
  return node;
}

function bubble(side, mine, text, small, warning) {
  const b = el("div", `bubble ${mine ? "mine" : "heard"}`), convo = phone(side).querySelector(".convo");
  withNumbers(b, text);
  if (small) b.append(el("small", "", small));
  if (warning) b.append(el("span", "check", warning));
  convo.append(b);
  convo.scrollTop = convo.scrollHeight;
}

function caption(m) {
  const feeling = m.feeling === "neutral" ? "" : ` · ${words(m.feeling)}`;
  const warning = m.doubt ? words(m.doubt) : "";
  bubble("a", !m.mine, m.mine ? m.translated : m.said, "", "");
  bubble("b", m.mine, m.mine ? m.said : m.translated, (m.mine ? m.translated : m.said) + feeling, warning);
  const row = el("li");
  row.append(el("b", "", m.mine ? words("you") : story?.name ?? words("them")), el("span", "", m.said), el("span", "", `→ ${m.translated}`));
  $("transcript").append(row);
  $("s-lines").textContent = $("transcript").children.length;
  if (m.doubt !== "numbers") {
    $("s-numbers").textContent = Number($("s-numbers").textContent) + (m.said.match(/\p{Nd}+(?:[.,:]\p{Nd}+)*/gu) ?? []).length;
  }
}

function waited(seconds) {
  waits = [...waits, seconds];
  const sorted = [...waits].sort((a, b) => a - b), mid = sorted.length >> 1;
  const median = sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  $("s-delay").textContent = `${median.toFixed(1)} s`;
  $("timing").textContent = `${seconds.toFixed(1)} s`;
}

// Who is talking and who is listening right now.
function show(left, right, direction, message) {
  const states = { a: left, b: right };
  for (const side of ["a", "b"]) {
    phone(side).classList.toggle("speaking", states[side] === "speaking");
    phone(side).classList.toggle("hearing", states[side] === "hearing");
  }
  if (direction) $("line").dataset.dir = direction;
  else delete $("line").dataset.dir;
  $("pill").textContent = message;
}

const quiet = () => show("", "", "", finished ? `${story.name} has said goodbye. Call again any time.` : words("ready"));

// --- sound ---------------------------------------------------------------------------------

const CUES = {
  them: () => show("speaking", "", "ab", `${story.name} is speaking`),
  me: () => show("hearing", "", "ba", `${story.name} is hearing you`),
  interpreted: () => show("", "hearing", "ab", story ? `You are hearing ${story.name}` : words("speaking")),
};

const playing = () => audio && audio.currentTime < playUntil + 0.3;

function play(buffer, rate, who) {
  const pcm = new Int16Array(buffer);
  if (!pcm.length) return;
  const clip = audio.createBuffer(1, pcm.length, rate), out = clip.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) out[i] = pcm[i] / 32768;
  const source = audio.createBufferSource();
  source.buffer = clip;
  source.connect(audio.destination);
  const at = Math.max(playUntil, audio.currentTime + 0.08); // a little slack hides network jitter
  source.start(at);
  playUntil = at + clip.duration;
  cues = [...cues.filter((c) => c.until > audio.currentTime), { from: at, until: playUntil, who }];
}

let cue = "";
function tick() {
  if (!audio) return;
  const now = cues.find((c) => audio.currentTime >= c.from && audio.currentTime < c.until)?.who ?? "";
  if (now === cue) return;
  cue = now;
  if (now) CUES[now]();
  else quiet();
}

const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;

// --- the call ------------------------------------------------------------------------------

function receive({ data }) {
  if (data instanceof ArrayBuffer) return play(data, 24000, "interpreted");
  const m = JSON.parse(data);
  if (m.type === "overheard" && $("both").getAttribute("aria-pressed") === "true") play(bytes(m.audio), m.rate, m.who);
  if (m.type === "room" && !story) {
    $("invite").hidden = Boolean(m.other);
    setPhone("a", words("them"), m.other ?? "", "Their phone");
    $("pill").textContent = words(m.other ? "ready" : "waiting");
  }
  if (m.type === "speaking" && !story) show(m.active ? "speaking" : "", "", m.active ? "ab" : "", words(m.active ? "speaking" : "translating"));
  if (m.type === "heard") $("pill").textContent = words("translating");
  if (m.type === "missed") $("pill").textContent = words("missed");
  if (m.type === "voice") waited(m.seconds);
  if (m.type === "done") finished = true;
  if (m.type === "caption") {
    caption(m);
    if (!cue) $("pill").textContent = words("ready");
  }
}

function hangUp(message = "") {
  if (ws) ws.onclose = null;
  ws?.close();
  stream?.getTracks().forEach((track) => track.stop());
  audio?.close();
  clearInterval(timer);
  ws = audio = stream = undefined;
  playUntil = 0;
  cue = "";
  cues = [];
  muted = false;
  $("mute").setAttribute("aria-pressed", false);
  $("call").hidden = true;
  $("pick").hidden = false;
  document.querySelectorAll("#pick button").forEach((b) => { b.disabled = false; });
  if (story) { room = undefined; story = undefined; }
  fail(message);
  paint();
}

function openCall(code) {
  const them = story ? story.name : words("them");
  finished = false;
  waits = [];
  $("call-label").textContent = story ? `Live call · ${them} is an AI` : "Live call";
  $("call-title").textContent = story ? story.headline : words("title");
  $("call-stakes").textContent = story ? story.stakes : words("lead");
  $("both").hidden = !story;
  $("invite").hidden = true;
  $("note").textContent = story
    ? `Let ${them} finish, answer in ${native(code)}, then pause. With "Hear both phones" on, you also hear ${them}'s own voice and your words in ${native(story.lang)}.`
    : words("ready");
  setPhone("a", them, story?.lang ?? "", story ? `${story.role}'s phone` : "Their phone", Boolean(story));
  setPhone("b", words("you"), code, "Your phone");
  $("transcript").replaceChildren();
  document.querySelectorAll(".convo").forEach((c) => c.replaceChildren());
  $("s-lines").textContent = $("s-numbers").textContent = "0";
  $("s-delay").textContent = "–";
  $("timing").textContent = "ready";
  $("pick").hidden = true;
  $("call").hidden = false;
  show("", "", "", story ? `Calling ${them}` : words("waiting"));
  document.querySelector(".stage-wrap").scrollIntoView(); // the phones, not the heading
  const began = Date.now();
  timer = setInterval(() => {
    const s = Math.floor((Date.now() - began) / 1000);
    $("clock").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    tick();
  }, 100);
}

async function newRoom() {
  const r = await fetch("/call/rooms", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ story: story?.key ?? null }),
  }).catch(() => null);
  return r?.ok ? (await r.json()).id : undefined;
}

async function start(event, chosen) {
  event.preventDefault();
  const form = new FormData(event.target), code = form.get("lang");
  lang = code;
  story = chosen;
  document.querySelectorAll("#pick button").forEach((b) => { b.disabled = true; });
  event.target.querySelector("button").textContent = words("connecting");
  fail("");
  try {
    audio = new AudioContext(); // must be created inside the tap, or phones stay silent
    audio.resume();
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    await audio.audioWorklet.addModule("/call/static/mic.js");
  } catch {
    restore();
    return hangUp(words("mic", code));
  }
  if (story || !room) room = await newRoom();
  if (!room) { restore(); return hangUp(words("busy", code)); }
  if (!story) history.replaceState(null, "", `/call/${room}`);
  $("link").textContent = location.href;
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/call/ws/${room}`);
  ws.binaryType = "arraybuffer";
  ws.onmessage = receive;
  ws.onclose = ({ code: why }) => {
    if (why === 4404 || why === 4410) leaveRoom();
    restore();
    hangUp(words(CLOSED[why] ?? "lost", code));
  };
  ws.onopen = () => {
    openCall(code);
    restore();
    paint();
    ws.send(JSON.stringify({ lang: code, voice: form.get("voice") }));
    const mic = new AudioWorkletNode(audio, "mic", { numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit" });
    // Silence still goes out while muted, so a half-finished sentence ends. In a story the mic
    // also rests while the page is talking, or a loudspeaker would be heard as you.
    mic.port.onmessage = ({ data }) => {
      const rest = muted || (story && playing());
      if (ws?.readyState === WebSocket.OPEN) ws.send(rest ? new ArrayBuffer(data.byteLength) : data);
    };
    audio.createMediaStreamSource(stream).connect(mic);
  };
}

function restore() {
  $("stories").replaceChildren(...stories.map(storyCard));
}

function leaveRoom() {
  room = undefined;
  joining = false;
  history.replaceState(null, "", "/call");
}

$("person").addEventListener("submit", (event) => start(event));
$("person").elements.lang.addEventListener("change", ({ target }) => { lang = target.value; paint(); });
$("end").addEventListener("click", () => {
  if (!story) leaveRoom();
  hangUp();
  $("pick-title").textContent = "Call someone who doesn't speak your language.";
  $("pick-lead").textContent = "Pick a call and the language you speak. The person on the other end understands only theirs. Convox interprets every line both ways, live.";
});
$("both").addEventListener("click", ({ currentTarget }) => {
  currentTarget.setAttribute("aria-pressed", currentTarget.getAttribute("aria-pressed") !== "true");
});
$("mute").addEventListener("click", () => {
  muted = !muted;
  $("mute").setAttribute("aria-pressed", muted);
  $("mute").textContent = words(muted ? "unmute" : "mute");
});
$("share").addEventListener("click", async () => {
  try {
    if (navigator.share) await navigator.share({ url: location.href });
    else { await navigator.clipboard.writeText(location.href); $("share").textContent = words("copied"); }
  } catch { /* the person closed the share sheet; the link is on screen anyway */ }
});

(async () => {
  document.querySelectorAll(".wave").forEach((w) => w.append(...Array.from({ length: 28 }, (_, i) => bar(i))));
  document.querySelectorAll(".isl-wave").forEach((w) => w.append(...Array.from({ length: 5 }, (_, i) => bar(i))));
  const r = await fetch("/call/stories").catch(() => null);
  if (!r?.ok) return fail("Convox could not load. Please refresh the page.");
  ({ languages, stories } = await r.json());
  languageOptions($("person").elements.lang);
  if (joining) lang = $("person").elements.lang.value;
  restore();
  paint();
})();

function bar(i) {
  const node = el("i");
  node.style.setProperty("--i", i);
  return node;
}
