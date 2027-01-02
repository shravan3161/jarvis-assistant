// Puts everything together: what is kept on the device, the ears, the voice, the brain and the page.

import {Alarm} from "./alarm.js";
import {Bar} from "./bar.js";
import {Brain, TOO_LONG_AGO} from "./brain.js";
import {drawCore, showLevel, showState} from "./core.js";
import {canPickContacts, isComputer, isInstalled, isIOS, thisDevice} from "./device.js";
import {get, make, makeButton} from "./dom.js";
import {hasDevanagari, languageOf} from "./language.js";
import {Listener} from "./listener.js";
import {Looks} from "./looks.js";
import {Memory} from "./memory.js";
import {Panel} from "./panel.js";
import {watchPresses} from "./press.js";
import {MODELS, STANDARD_MODEL} from "./prices.js";
import {Reminders, whenDue} from "./reminders.js";
import {unlock} from "./sound.js";
import {SpeechFeed, speakable, splitSentences} from "./speech.js";
import {allTalks, dropTalk, forgetEverything, keepTalk, read, write} from "./store.js";
import {contactWords} from "./tools.js";
import {Updates} from "./updates.js";
import {Screen} from "./view.js";
import {Voice} from "./voice.js";

const MOST_TALKS = 100;
const NOTHING_HEARD_FOR = 4000;
const EXAMPLES = [
  "What's the weather like where I am?",
  "Kal subah 9 baje doctor ke paas jaana hai, calendar mein daal do",
  "WhatsApp Mum that I'm on my way",
  "Set a timer for ten minutes",
];

const kept = await read("settings", {});
const settings = {
  claudeKey: "", model: STANDARD_MODEL, effort: "medium", readAloud: "when_spoken_to", listensAgain: true, elevenKey: "",
  elevenVoice: null, elevenCannotHear: false, deviceVoices: {}, look: "blue", lookStays: true,
  language: navigator.language.startsWith("hi") ? "hi" : "en",
  ...kept,
};
// Before the calm look the colours changed by themselves, and nobody had asked for that. Whoever wants it can still have it.
if (!kept.isCalm && !kept.lookStays) Object.assign(settings, {look: "blue", lookStays: true});
settings.isCalm = true;
if (!MODELS.some(({id}) => id === settings.model)) settings.model = STANDARD_MODEL;

function save(changes) {
  Object.assign(settings, changes);
  // Whether ElevenLabs can hear is found out afresh each time the app is opened.
  write("settings", {...settings, elevenCannotHear: false});
  refresh();
}

let lastWords = {spoken: false, inHindi: false};
let hintUntil = 0;
let hint = "";
let wasBusy = false;
let installPrompt = null;
// Whether the last conversation and the timers have been read
let isThere = false;

// Speaking and showing

const voice = new Voice({
  settings, onChange: () => { refresh(); listenAgain(); },
  onProblem: found => screen.addNotice("voice", found),
});
// What Jarvis has said last, to know whether it was a question
let lastSentence = "";
const feed = new SpeechFeed(words => {
  lastSentence = words;
  voice.say(words);
});

const screen = new Screen({
  onAgain: request => brain.ask(request), onPage: page => panel.open(page), onChange: () => refresh(),
  onReadAloud: text => {
    hush();
    const sentences = text.split("\n").flatMap(line => splitSentences(line.replace(/^\s*(?:[-*+•]|\d{1,3}[.)]|#{1,6}|>)\s+/, ""), true)[0]);
    sentences.map(speakable).filter(Boolean).forEach(words => voice.say(words));
  },
});

function hush() {
  lastSentence = "";
  voice.stop();
}

const sayLine = (line, inHindi) => voice.say(inHindi && voice.speaksHindi ? line.hi : line.en);
const isHindi = text => hasDevanagari(text) || languageOf(text) === "hi";

// What Jarvis remembers and reminds of

const memory = new Memory({...await read("memory", {facts: [], next: 1}), keep: kept => write("memory", kept)});

const alarm = new Alarm({
  onRing: () => { listener.cancel(); hush(); },
  say: (line, text) => sayLine(line, text ? isHindi(text) : lastWords.inHindi),
  isSpeaking: () => voice.isSpeaking,
});
const reminders = new Reminders({
  ...await read("reminders", {items: [], next: 1}), keep: kept => write("reminders", kept), onChange: () => alarm.draw(),
  onDue: (item, isLate) => {
    if (!isLate) return alarm.ring(item);
    const what = item.kind === "timer" ? `The timer${item.text ? ` "${item.text}"` : ""} was up` : `You wanted to be reminded: "${item.text}"`;
    screen.addNotice(item.id, {text: `While Jarvis was closed or in the background: ${what}, ${whenDue(item.at)}.`});
  },
});

// Thinking

const brain = new Brain({
  settings, memory, screen, feed,
  tools: {
    memory, reminders, addCard: (card, made) => screen.addCard(card, made), takePhoto: from => bar.pick(from),
    chooseContact: canPickContacts ? chooseContact : null, setVoice: readAloud => save({readAloud}),
  },
  calls: {onChange: refresh, sayLine, keep: keepTalk, spent, buttons: () => screen.buttons()},
});

function ask(text, {photos = [], spoken = false, heardAs = "", extra = ""} = {}) {
  if (!settings.claudeKey) {
    if (!bar.text) bar.text = text;
    return panel.open("key");
  }
  hush();
  lastWords = {spoken, inHindi: isHindi(text)};
  const isAloud = settings.readAloud === "always" || (settings.readAloud === "when_spoken_to" && spoken);
  brain.ask({text, photos, spoken, heardAs, extra, isAloud});
}

async function chooseContact() {
  const chosen = await navigator.contacts.select(["name", "tel"], {multiple: false});
  if (!chosen.length) return false;
  ask(`I chose ${chosen[0].name?.[0] ?? "a person"}.`, {extra: contactWords(chosen)});
  return true;
}

const spending = await read("spending", {month: "", dollars: 0});

function spent(dollars) {
  const month = new Date().toLocaleString("en-GB", {month: "long", year: "numeric"});
  if (dollars !== undefined) {
    Object.assign(spending, {month, dollars: (spending.month === month ? spending.dollars : 0) + dollars});
    write("spending", spending);
  }
  return {month, dollars: spending.month === month ? spending.dollars : 0};
}

// Listening

const listener = new Listener(settings, {
  onChange: refresh, onLevel: showLevel, onWords: words => showHint(words, true),
  onSaid: (text, heardAs) => ask(text, {spoken: true, heardAs}),
  onProblem: found => screen.addNotice("ear", found),
  onNothing: wasAsked => { if (!wasAsked) showHint("I didn't hear anything."); },
});

const isBusy = () => brain.isBusy || voice.isSpeaking;

function stopEverything() {
  brain.stop();
  hush();
}

let press = "";

watchPresses({
  canHold: () => listener.canHold,
  down() {
    if (!settings.claudeKey) press = "key";
    else if (listener.isOn) press = "finish";
    else {
      press = isBusy() ? "stop" : "talk";
      if (press === "stop") stopEverything();
      begin(true);
    }
  },
  up(wasLong) {
    if (press === "key") panel.open("key");
    else if (press === "finish" || wasLong) listener.finish();
    // A short touch while Jarvis was busy only stops it.
    else if (press === "stop") listener.cancel();
    else listener.letGoAtOnce();
  },
  tap() {
    if (!settings.claudeKey) panel.open("key");
    else if (listener.isOn) listener.finish();
    else if (isBusy()) stopEverything();
    else begin(false);
  },
  escape() {
    listener.cancel();
    stopEverything();
  },
});

function begin(isHeld, wasAsked = false) {
  screen.removeNotice("ear");
  hintUntil = 0;
  listener.start({isHeld, wasAsked});
}

function listenAgain() {
  // Jarvis has just asked something aloud, so the owner can answer without pressing.
  const isOver = !voice.isSpeaking && !brain.isBusy;
  const hasAsked = isOver && lastWords.spoken && /[?？]["'”’)]*$/.test(lastSentence);
  if (!hasAsked || !settings.listensAgain || document.hidden || panel.isOpen || get("alarm").open || !bar.isEmpty) return;
  if (listener.kind === "eleven" || (listener.kind && !isIOS)) {
    lastSentence = "";
    begin(false, true);
  }
}

// The page

const bar = new Bar({
  onSend: (text, photos) => ask(text, {photos}), onStop: stopEverything, onTrouble: text => screen.addNotice("photo", {text}),
});
bar.onChange = refresh;

const looks = new Looks(settings, save);

const panel = new Panel({
  settings, save, looks, memory, screen, brain, voice, reminders, spent: () => spent(), openTalk: talk => { hush(); brain.open(talk); refresh(); },
  sayTry: words => { hush(); voice.say(words); }, onChange: refresh,
  install: {get prompt() { return installPrompt; }, set prompt(value) { installPrompt = value; }},
  async forgetAll() {
    brain.close();
    listener.cancel();
    hush();
    await forgetEverything();
    location.reload();
  },
});

const TOUCH = isComputer ? "Click" : "Touch";

function wordsFor(state) {
  // The word at the orb, the line below it, and what the button is called
  const press = `${TOUCH} and speak${listener.canHold ? isComputer ? ", or hold the space bar while you speak" : ", or hold while you speak" : ""}`;
  return {
    no_key: ["Not connected yet", `${TOUCH} to put in your Claude key`, "Put in your Claude key"],
    idle: ["Ready", listener.kind ? press : "Type below. This browser can't listen by itself.", "Talk to Jarvis"],
    opening: ["One moment", "The microphone is being switched on", "Cancel"],
    listening: ["Listening", listener.isHeld ? "Let go when you have finished" : "I notice when you have finished", "I have finished speaking"],
    thinking: ["Thinking", `${TOUCH} to stop me`, "Stop Jarvis"],
    speaking: ["Speaking", `${TOUCH} to stop me${listener.canHold ? ", hold to interrupt" : ""}`, "Stop Jarvis"],
    offline: ["No connection", "You can read here. I can answer when it is back.", "Talk to Jarvis"],
  }[state];
}

function showHint(words, isHeard = false) {
  // For a few seconds, or, for what has been heard so far, until the next one
  if (!words) return;
  hint = words;
  hintUntil = isHeard ? Infinity : Date.now() + NOTHING_HEARD_FOR;
  if (!isHeard) setTimeout(refresh, NOTHING_HEARD_FOR + 50);
  refresh();
}

function refresh() {
  // Whoever begins to type before the last conversation is there would lose either of them.
  if (!isThere) return;
  const state = !settings.claudeKey ? "no_key" : listener.state === "open" ? "listening" : listener.isOn ? "opening"
    : voice.isSpeaking ? "speaking" : brain.isBusy ? "thinking" : navigator.onLine === false ? "offline" : "idle";
  if (state !== "listening" && hintUntil === Infinity) hintUntil = 0;
  const [word, line, name] = wordsFor(state);
  showState(state);
  arrange();
  if (get("state").textContent !== word) get("state").textContent = word;
  const isHint = Date.now() < hintUntil;
  get("hint").textContent = isHint ? hint : line;
  get("hint").classList.toggle("heard", isHint && hintUntil === Infinity);
  for (const id of ["ring", "mic"]) get(id).setAttribute("aria-label", name);
  get("mic").title = name;
  document.body.dataset.ear = listener.state === "open" ? "on" : "off";

  // What is typed while Jarvis is busy can be sent, and Jarvis can still be stopped.
  get("stop").hidden = !isBusy();
  get("send").hidden = isBusy() && bar.isEmpty;
  const isQuiet = settings.readAloud === "never";
  get("sound").setAttribute("aria-pressed", String(!isQuiet));
  get("sound").title = isQuiet ? "Answers aren't read aloud" : "Answers are read aloud when you speak";
  get("sound").querySelector("use").setAttribute("href", isQuiet ? "#i-quiet" : "#i-speaker");
  const usesDevice = listener.kind === "device" && settings.claudeKey;
  get("language").hidden = !usesDevice;
  get("language").textContent = settings.language === "hi" ? "हिन्दी" : "English";
  get("language").title = settings.language === "hi" ? "मैं हिन्दी सुन रहा हूँ" : "Listening for English. Touch for Hindi.";
  get("language").lang = settings.language;

  // The orb follows Jarvis's own voice, too.
  if (voice.isSpeaking && !isFollowingVoice) followVoice();
  if (wasBusy && !isBusy()) updateIfIdle();
  wasBusy = isBusy();
}

let isFollowingVoice = false;

function followVoice() {
  isFollowingVoice = voice.isSpeaking;
  if (!isFollowingVoice || document.hidden) {
    isFollowingVoice = false;
    if (!listener.isOn) showLevel(0);
    return;
  }
  showLevel(voice.level());
  requestAnimationFrame(followVoice);
}

const updates = new Updates(updateIfIdle);

function updateIfIdle() {
  // A new version takes over when nothing is going on that loading the page again could disturb.
  const isIdle = !isBusy() && !listener.isOn && !panel.isOpen && bar.isEmpty && !screen.hasCards && !get("alarm").open;
  if (updates.isWaiting && isIdle) updates.install();
}

function welcome() {
  const hour = new Date().getHours();
  get("greeting").textContent = `Good ${hour < 5 ? "night" : hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}.`;
  get("advice").textContent = settings.claudeKey ? "Try one of these, or ask anything." : "I'm Jarvis. I need your own Claude key before I can think.";
}

function start() {
  drawCore();
  looks.start();
  welcome();
  for (const example of EXAMPLES) {
    const line = make("li");
    line.append(makeButton("", example, () => ask(example)));
    if (isHindi(example)) line.lang = "hi-Latn";
    get("examples").append(line);
  }
  get("new").addEventListener("click", () => { hush(); brain.startOver(); welcome(); refresh(); bar.refresh(); });
  get("sound").addEventListener("click", () => {
    hush();
    save({readAloud: settings.readAloud === "never" ? "when_spoken_to" : "never"});
    showHint(settings.readAloud === "never" ? "Answers stay on the screen." : "When you speak, I answer aloud.");
  });
  get("settings").addEventListener("click", () => panel.open("menu"));
  get("talks").addEventListener("click", () => panel.open("talks"));
  get("language").addEventListener("click", () => save({language: settings.language === "hi" ? "en" : "hi"}));

  // Phones let a page make sound only after a touch, and only from inside that touch.
  let isUnlocked = false;
  for (const kind of ["touchend", "click", "keydown"]) {
    document.addEventListener(kind, () => {
      unlock();
      if (!isUnlocked && !listener.isOn) voice.unlock();
      isUnlocked = true;
    }, {capture: true, passive: true});
  }

  for (const kind of ["online", "offline"]) window.addEventListener(kind, refresh);
  get("install").hidden = isInstalled;
  get("install").textContent = `Install on this ${thisDevice}`;
  get("install").addEventListener("click", () => panel.open("install"));
  window.addEventListener("beforeinstallprompt", event => {
    event.preventDefault();
    installPrompt = event;
    // Whoever is reading the steps by hand doesn't need them any more.
    panel.refresh("install");
  });
  window.addEventListener("appinstalled", () => {
    installPrompt = null;
    get("install").hidden = true;
  });
  document.addEventListener("visibilitychange", () => {
    // Nobody wants a microphone that stays on in a pocket.
    if (document.hidden) listener.cancel();
    else {
      welcome();
      fitIn();
      refresh();
      updateIfIdle();
    }
  });
  // The keyboard of an iPhone lies on top of the page, so the page has to end above it.
  window.visualViewport?.addEventListener("resize", fitIn);
  for (const kind of ["focus", "blur"]) get("say").addEventListener(kind, arrange);
  fitIn();
}

const room = {isWide: false, high: 50};               // how high the page is, in letters, as everything on it

function fitIn() {
  // Whoever has zoomed in wants to see less of the page, and not a smaller page.
  const {height, width, scale} = window.visualViewport ?? {};
  if (!height || scale > 1.01) return;
  const page = document.documentElement;
  page.style.setProperty("--seen", `${Math.round(height)}px`);
  page.style.fontSize = "";
  const chosen = parseFloat(getComputedStyle(page).fontSize);
  const letters = Math.min(chosen, 34, width / 11.5);  // twice the usual size; larger ones leave no room for a whole word
  if (letters < chosen) page.style.fontSize = `${letters}px`;
  room.isWide = width / height >= 4 / 3;
  room.high = height / letters;
  arrange();
  window.scrollTo(0, 0);
}

function arrange() {
  const least = room.isWide ? 15.6 : 20.6;
  document.body.classList.toggle("low", room.high < (room.isWide ? least : screen.hasCards ? 58 : 30));
  document.body.classList.toggle("lowest", room.high < least && document.activeElement === get("say"));
}

async function takeUp() {
  // The conversation goes on where it was, if that isn't long ago. Of the older ones the last hundred stay.
  const talks = await allTalks();
  const [last] = talks;
  if (last && Date.now() - last.changed < TOO_LONG_AGO) brain.open(last);
  for (const talk of talks.slice(MOST_TALKS)) dropTalk(talk.id);
}

if (window !== window.top) {
  // Another site could lay its own buttons over this page.
  document.body.replaceChildren("Jarvis can't be shown inside another page.");
} else {
  start();
  await takeUp();
  alarm.watch(reminders);
  isThere = true;
  reminders.look();
  bar.refresh();
  refresh();
  updates.start();
  // Whoever comes from the page for all devices wants to install it.
  const wantsInstall = location.hash === "#install" && !isInstalled;
  if (location.hash) history.replaceState(null, "", location.pathname);
  if (wantsInstall) panel.open("install");
  else if (!settings.claudeKey) panel.open("key");
}
