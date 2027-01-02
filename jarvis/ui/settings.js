// The drawer with all settings. Python says how each of them is, see settingspanel.py, and a click goes to the part that has
// it. What takes more room, such as a key or the list of voices, opens in its own panel over the drawer.

const CONNECTED = {
  on: "Connected", idle: "Connected", checking: "Checking", trouble: "Not working", off: "Not set", unknown: "Not checked yet",
};
const CLAUDE_NOTES = {
  on: "Your key is saved on this PC. Jarvis thinks with it.",
  off: "Jarvis needs a key from your Anthropic account to think.",
};
const VOICE_NOTES = {
  on: "Your key is saved on this PC. Jarvis speaks with ElevenLabs.",
  idle: "Your key is saved on this PC. You have chosen the built-in voice, so it isn't used.",
  checking: "Looking for your key and your voice.",
  trouble: "Your key is saved on this PC, but ElevenLabs doesn't answer as it should. Jarvis uses its built-in voice.",
  off: "Without a key, Jarvis uses its built-in voice.",
};
const EAR_NOTES = {
  loading: "Getting ready.",
  on: 'On. Jarvis listens for "Hey Jarvis".',
  off: "Off. Jarvis hears nothing until you switch it on.",
  unavailable: "No microphone found. Look at the sound settings of Windows.",
};

let afterSettings = null;

function showSettings(event) {
  if (event.open) fillSettings(event);
  coverWith(get("settings-panel"), event.open, get("settings-title"));
  if (event.open) return;
  const next = afterSettings;
  afterSettings = null;
  next?.();
}

function fillSettings(event) {
  showConnection("claude", event.claude, CLAUDE_NOTES[event.claude]);
  showConnection("elevenlabs", event.elevenlabs, VOICE_NOTES[event.elevenlabs]);
  showConnection("whatsapp", event.whatsapp, event.whatsapp_note);
  get("claude-change").textContent = event.claude === "on" ? "Change key" : "Add key";
  get("elevenlabs-change").textContent = ["off", "checking"].includes(event.elevenlabs) ? "Add key" : "Change key";
  get("whatsapp-connect").textContent = {checking: "Stop", on: "Check"}[event.whatsapp] ?? "Connect";
  // While it isn't known whether there is a key, the panel couldn't say it either.
  get("elevenlabs-change").disabled = !event.can_open_voice || event.elevenlabs === "checking";
  get("settings-voice").disabled = get("settings-language").disabled = !event.can_open_voice;

  const usesElevenLabs = event.elevenlabs === "on";
  get("settings-built-in").hidden = !["on", "trouble"].includes(event.elevenlabs);
  get("language-note").textContent = usesElevenLabs ? event.language : "English. For other languages Jarvis needs ElevenLabs.";
  get("settings-wake").value = event.wake_threshold;
  get("wake-note").textContent = wakeWords(event.wake_threshold);

  get("settings-model").disabled = !event.can_choose_model;
  get("settings-effort").value = event.effort;

  get("settings-briefing").checked = event.briefing;
  get("settings-warnings").checked = event.warnings;
  get("settings-startup").checked = event.starts_with_windows;
  get("settings-keep").checked = event.keep_talks;
  get("city-note").textContent = get("city").textContent;
  get("news-note").textContent = `${TOPICS[chosen.topic]}, ${LANGUAGES[chosen.language]}`;
  showFacts(event.facts);
  get("settings-status").textContent = event.message;
}

function showConnection(name, state, note) {
  get(`${name}-state`).textContent = name === "whatsapp" && state === "off" ? "Not signed in" : CONNECTED[state];
  get(`${name}-state`).dataset.is = state;
  get(`${name}-note`).textContent = note;
}

function wakeWords(threshold) {
  // The lower it is, the less sure Jarvis has to be that it has heard its name.
  if (threshold < .25) return "Hears its name easily, and may wake up by itself.";
  if (threshold <= .4) return "As usual.";
  return "Only wakes up when it is sure. Say its name clearly.";
}

function showFacts(facts) {
  get("facts-note").textContent = facts.length ? `${facts.length} ${facts.length === 1 ? "thing" : "things"} you asked it to remember`
    : 'Nothing yet. Say "Remember that ...".';
  get("facts").hidden = !facts.length;
  showRows(get("facts-list"), facts, ({id, text}) => {
    const row = make("li");
    row.append(make("span", "", text), askTwice(makeButton("quiet", "Forget", () => {}), () => ask("forget_fact", id)));
    return row;
  });
}

function showEar(state) {
  get("settings-mic").checked = state === "on";
  get("settings-mic").disabled = !["on", "off"].includes(state);
  get("ear-note").textContent = EAR_NOTES[state];
}

function showColour() {
  get("settings-colour").value = chosenLook();
  get("settings-colour-stays").checked = lookStays;
}

function openPart(name) {
  for (const tab of get("settings-tabs").children) tab.setAttribute("aria-selected", tab.dataset.part === name);
  for (const part of get("settings-parts").children) part.hidden = part.dataset.part !== name;
}

function leaveSettings(next) {
  // What opens then lies beneath the drawer, so it waits until that is gone.
  afterSettings = next;
  ask("close_settings");
}

function openFromDrawer(open, id) {
  // What opens stands beside its own place, which is in the drawer.
  openDrawer();
  open(get(id));
}

function connectSettings() {
  const clicks = {
    settings: () => ask("open_settings"),
    "settings-close": () => ask("close_settings"),
    "claude-change": () => ask("open_key_panel"),
    "elevenlabs-change": () => {
      wantsOtherKey = true;
      ask("open_voice_panel");
    },
    "whatsapp-connect": () => ask("connect_whatsapp"),
    "settings-voice": () => ask("open_voice_panel"),
    "settings-language": () => ask("open_voice_panel"),
    "settings-built-in": () => ask("use_built_in_voice"),
    "settings-sound": () => ask("desk", "windows_page", "sound"),
    "settings-model": () => ask("open_model_panel"),
    "settings-price": () => ask("open_price_page"),
    "settings-talks": () => ask("open_talks"),
    "settings-city": () => leaveSettings(() => openFromDrawer(openCity, "city")),
    "settings-news": () => leaveSettings(() => openTopics(get("topic"))),
    "settings-windows": () => leaveSettings(() => openLauncher("settings")),
    "key-done": () => ask("close_key_panel"),
  };
  for (const id in clicks) get(id).addEventListener("click", clicks[id]);
  // A click beside the drawer closes it.
  get("settings-panel").addEventListener("pointerdown", event => {
    if (event.target === get("settings-panel")) ask("close_settings");
  });
  for (const tab of get("settings-tabs").children) tab.addEventListener("click", () => openPart(tab.dataset.part));

  const switches = {
    "settings-mic": on => ask("set_mic", on),
    "settings-speaks": on => ask("set_voice", on),
    "settings-briefing": on => ask("set_briefing", on),
    "settings-warnings": on => ask("set_warnings", on),
    "settings-startup": on => ask("set_startup", on),
    "settings-keep": on => ask("keep_talks", on),
    "settings-split": on => ask("desk", "split_screen", on),
  };
  for (const id in switches) {
    const box = get(id);
    box.addEventListener("change", () => {
      const on = box.checked;
      // It shows how things are, and changes when Python says that they have.
      box.checked = !on;
      switches[id](on);
    });
  }
  get("settings-effort").addEventListener("change", () => ask("set_effort", get("settings-effort").value));
  get("settings-wake").addEventListener("change", () => ask("set_wake_threshold", Number(get("settings-wake").value)));

  get("settings-colour").append(...Object.entries(LOOKS).map(([name, words]) => {
    const row = make("option", "", words);
    row.value = name;
    return row;
  }));
  get("settings-colour").addEventListener("change", () => {
    const name = get("settings-colour").value;
    chooseLook(name);
    ask("desk", "look", name);
  });
  get("settings-colour-stays").addEventListener("change", () => {
    lookStays = get("settings-colour-stays").checked;
    if (lookStays) keepWhatIsSeen();
    ask("desk", "look_stays", lookStays);
  });
  openPart("connections");
}
