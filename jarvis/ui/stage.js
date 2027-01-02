// What stands round the orb: one line that says what goes on, a pill with the model, the time and the cost, and cards for what
// matters just now. A short exchange stays there. A longer one moves the orb up, and the conversation gets the room.
// At the end is the drawer with the day, the PC and the apps.

// An answer that is longer than this, or has more than a paragraph, is for reading.
const SHORT_ANSWER = 200;
const MANY_QUESTIONS = 3;
// So long a song that was stopped can be gone on with from here.
const SONG_STAYS = 180000;
const MOST_READY = 2;
const MOVES_FOR = 480;
// What comes many times a second and says nothing about the conversation
const QUIET = ["level", "room", "gauges", "status", "sound", "brightness", "icon", "behind"];
const FOR_READING = "ul, ol, table, .code, h3, blockquote, .link, .sources, p + p";
// How Python says where something is that it has made, see ending.py
const SAVED_AT = /(?:Saved at|यहाँ सेव है:) (.+)$/;
const KINDS = {
  "i-pictures": /\.(png|jpe?g|gif|webp|svg|bmp)$/i, "i-videos": /\.(mp4|mov|mkv|webm|avi)$/i, "i-music": /\.(mp3|wav|m4a|flac|ogg)$/i,
  "i-documents": /\.\w{1,5}$/,
};

const work = {began: 0, took: 0};
let isFolded = false;
let foldedAt = null;
let songTimer = 0;

// The line below the orb

function arrange() {
  const turn = log.lastElementChild;
  const questions = log.querySelectorAll(".turn.you").length;
  if (!turn) {
    isFolded = false;
    foldedAt = null;
    setReading(false);
  } else if (turn !== foldedAt && (isForReading(turn) || (!isFolded && questions >= MANY_QUESTIONS))) setReading(true);
  get("unfold").hidden = !turn || isReading();
  showCaption();
}

function isForReading(turn) {
  if (turn.matches(".problem") || log.querySelector(".recalled")) return true;
  if (!turn.matches(".jarvis")) return false;
  return Boolean(turn.querySelector(FOR_READING)) || answerOf(turn).length > SHORT_ANSWER;
}

function answerOf(turn) {
  // While Jarvis works it may say what it does first. What comes last counts.
  return [...turn.querySelectorAll(".stretch, .note")].at(-1)?.textContent ?? "";
}

function captionOf(turn) {
  // Of a long answer only how it begins. The rest is for reading.
  if (!isForReading(turn)) return answerOf(turn);
  return turn.querySelector(".stretch > p, .said")?.textContent ?? "Here is your answer";
}

function showCaption() {
  const {state} = body.dataset;
  const turn = log.lastElementChild;
  const answer = turn?.matches(".jarvis, .problem") ? captionOf(turn) : "";
  const question = turn?.matches(".you") ? turn.querySelector(".said")?.textContent : "";
  const fixed = {starting: "Getting ready", no_key: "Connect Jarvis to Claude to begin", approval: "I need your OK for this", error: "Something went wrong"}[state];
  let words = fixed ?? answer;
  if (state === "thinking") words = runningStep() || answer || (question ? `\u201C${question}\u201D` : "Thinking");
  words ||= state === "listening" ? "I'm listening" : question ? `\u201C${question}\u201D` : greeting();
  // A screen reader reads out every change, also one to the same words.
  if (get("caption").textContent !== words) get("caption").textContent = words;
}

function runningStep() {
  const isBusy = !get("agents").classList.contains("resting") || get("steps").querySelector('.step:is([data-status="running"], [data-status="waiting"])');
  return isBusy ? get("job").textContent : "";
}

function greeting() {
  const hour = new Date().getHours();
  return `Good ${hour < 5 ? "evening" : hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening"}. What can I do for you?`;
}

// The pill

function beginWork() {
  Object.assign(work, {began: performance.now(), took: 0});
  for (const card of [...get("ready").children]) if (!card.dataset.stays) card.remove();
  showWork();
}

function endWork() {
  if (!work.began) return;
  const took = (performance.now() - work.began) / 1000;
  // A page that has been loaded again hears all of it at once, and doesn't know how long it was.
  Object.assign(work, {began: 0, took: took > .05 ? took : 0});
  showWork();
}

function showWork() {
  const seconds = work.began ? (performance.now() - work.began) / 1000 : work.took;
  get("pill").hidden = !work.began && !work.took && !steps.size;
  // While it runs, only whole seconds: tenths would flicker.
  const words = !seconds ? "" : work.began ? `${Math.floor(seconds)} s` : lasted(seconds);
  const text = work.began && seconds >= 60 ? lasted(seconds) : words;
  if (get("pill-time").textContent !== text) get("pill-time").textContent = text;
}

function showSteps(on) {
  body.classList.toggle("steps", on);
  get("pill").setAttribute("aria-expanded", on);
  get("pill").title = on ? "Hide the steps" : "Show the steps";
  follow();
}

// The orb in the middle, or above the conversation

function isReading() {
  return body.classList.contains("reading");
}

function setReading(on) {
  if (isReading() === on) return;
  const orb = get("orb");
  const before = orb.getBoundingClientRect();
  body.classList.toggle("reading", on);
  talk.follows = true;
  follow();
  drawLevel();
  if (calm.matches || document.hidden || !before.width) return;
  // It is where it belongs at once, and only its picture travels there.
  const after = orb.getBoundingClientRect();
  const [x, y] = [before.x + before.width / 2 - after.x - after.width / 2, before.y + before.height / 2 - after.y - after.height / 2];
  const how = {duration: MOVES_FOR, easing: "cubic-bezier(.3, .8, .3, 1)"};
  orb.animate([{transform: `translate(${x}px, ${y}px) scale(${before.width / after.width})`}, {transform: "none"}], how);
  if (on) log.animate([{opacity: 0, transform: "translateY(16px)"}, {opacity: 1, transform: "none"}], how);
}

function fold() {
  isFolded = true;
  foldedAt = log.lastElementChild;
  setReading(false);
  arrange();
  get("input").focus();
}

function unfold() {
  isFolded = false;
  foldedAt = null;
  setReading(true);
  arrange();
  get("input").focus();
}

// The cards below it

function showPlayer(song) {
  clearTimeout(songTimer);
  const player = get("player");
  if (song?.on) player.hidden = false;
  else if (!song) player.hidden = true;
  // Something that was stopped long ago doesn't matter now.
  else if (!player.hidden) songTimer = setTimeout(() => { player.hidden = true; }, SONG_STAYS);
}

function showReady(text, id) {
  // Whether there is something to open. What went wrong has no place where it was saved.
  const found = SAVED_AT.exec(text ?? "");
  if (!found) return false;
  const [path, ...others] = found[1].split(/, (?=[A-Z]:\\)/);
  const name = path.split("\\").filter(Boolean).at(-1);
  const sign = Object.keys(KINDS).find(kind => KINDS[kind].test(name)) ?? "i-web";
  const card = make("div", "ready");
  card.title = text;
  card.setAttribute("role", "group");
  if (id) card.dataset.stays = id;
  const words = make("p");
  words.append(make("small", "", others.length ? `Ready, with ${others.length} more` : "Ready"), make("b", "", name), make("span", "", path.slice(0, -name.length - 1)));
  const picture = drawing(sign);
  picture.setAttribute("class", "art");
  const open = makeButton("main", "Open", () => {
    openMade(path);
    card.remove();
  });
  open.setAttribute("aria-label", `Open ${name}`);
  card.append(picture, words, open, makeButton("", "Dismiss", () => {
    card.remove();
    get("input").focus();
  }));
  for (const old of get("ready").children) if (old.title === text) old.remove();
  get("ready").append(card);
  while (get("ready").children.length > MOST_READY) get("ready").firstElementChild.remove();
  return true;
}

function openMade(path) {
  // Jarvis opens it, just as if the owner had asked for it, and with the same checks.
  const words = `Open ${path}`;
  const input = get("input");
  if (!attached.length) ask("send_text", words);
  // Files that wait for the next message would go along with this one.
  else if (!input.value) input.value = words;
  input.focus();
}

// The drawer

function openDrawer() {
  if (get("apps").disabled) return;
  closeOverlays();
  get("drawer").hidden = false;
  get("hud").inert = true;
  get("apps").setAttribute("aria-expanded", true);
  get("drawer-title").focus();
}

function closeDrawer() {
  if (get("drawer").hidden) return false;
  get("drawer").hidden = true;
  get("hud").inert = [...document.querySelectorAll(".panel")].some(panel => !panel.hidden);
  get("apps").setAttribute("aria-expanded", false);
  get("input").focus();
  return true;
}

function connectStage() {
  const clicks = {
    orb: speakUp,
    pill: () => showSteps(!body.classList.contains("steps")),
    fold,
    unfold,
    apps: () => get("drawer").hidden ? openDrawer() : closeDrawer(),
    "drawer-close": closeDrawer,
    "talks-new": () => {
      ask("close_talks");
      ask("new_conversation");
    },
  };
  for (const id in clicks) get(id).addEventListener("click", clicks[id]);
  // A click beside a drawer closes it.
  get("drawer").addEventListener("pointerdown", event => {
    if (event.target === get("drawer")) closeDrawer();
  });
  get("talks-panel").addEventListener("pointerdown", event => {
    if (event.target === get("talks-panel")) ask("close_talks");
  });
  new ResizeObserver(drawOrb).observe(get("orb").querySelector("canvas"));
}
