// The colours. Python chooses a look at every start, see desk\looks.py. The window keeps its own quiet blue until the owner
// chooses a colour, and that one stays until Jarvis starts again, or for good if they say so.

const LOOKS = {
  blue: "Arc blue", cyan: "Reactor cyan", orange: "Neon orange", green: "Matrix green", violet: "Plasma violet",
  pink: "Laser pink", gold: "Solar gold", red: "Mark red", ice: "Ice white", lime: "Volt lime", indigo: "Deep indigo",
  aurora: "Aurora",
};

const root = document.documentElement;
let lookStays = false;

function look() {
  return root.dataset.look;
}

function colourOf(name) {
  // Only for those that are written as #RRGGBB in the style sheet. As three numbers from 0 to 1.
  const colour = getComputedStyle(root).getPropertyValue(name).trim();
  return [1, 3, 5].map(at => parseInt(colour.slice(at, at + 2), 16) / 255);
}

function lighter(colour, by) {
  return colour.map(part => part + (1 - part) * by);
}

function chooseLook(name) {
  // The window has a colour of its own until the owner chooses one.
  root.toggleAttribute("data-own", true);
  if (name === look()) recolour();
  else changeLook(name);
}

function chosenLook() {
  return !root.hasAttribute("data-own") ? "blue" : look();
}

function takeLook(name) {
  root.dataset.look = name;
  recolour();
}

function recolour() {
  // What lives in a filter has to be told.
  const neon = colourOf("--neon");
  const [dark, light] = [neon.map(part => part * .06), lighter(neon, .86)];
  ["R", "G", "B"].forEach((part, n) => {
    const table = [dark[n], neon[n] * .62, neon[n] + (light[n] - neon[n]) * .25, light[n]];
    document.querySelector(`#tint feFunc${part}`).setAttribute("tableValues", table.map(value => value.toFixed(3)).join(" "));
  });
  showColour();
  drawLevel();
  // Their list shows which one is chosen. Whatever else may be open has nothing to do with it.
  if (pop?.trigger === get("colours")) pop.update();
}

function changeLook(name) {
  // The new colours run outwards from the orb.
  if (!Object.hasOwn(LOOKS, name) || name === look()) return;
  if (calm.matches || document.hidden || !document.startViewTransition) {
    takeLook(name);
    return;
  }
  const core = get("orb").getBoundingClientRect();
  root.style.setProperty("--from-x", `${core.x + core.width / 2}px`);
  root.style.setProperty("--from-y", `${core.y + core.height / 2}px`);
  root.style.viewTransitionName = "look";
  const change = document.startViewTransition(() => {
    root.style.viewTransitionName = "";
    takeLook(name);
  });
  // Without its picture, for example because the window has just been hidden, the change is made all the same.
  // The same goes for one that the next change overtakes before it has begun.
  change.ready.catch(() => {});
  change.finished.catch(() => {});
}

function showLook({look: name, look_stays: stays, look_asked: isAsked}) {
  lookStays = stays === true;
  const isOther = name !== look() && Object.hasOwn(LOOKS, name);
  if (lookStays && !isOther && !isAsked && chosenLook() !== look()) {
    keepWhatIsSeen();
    return;
  }
  if (lookStays || isOther || isAsked) root.toggleAttribute("data-own", true);
  if (name) changeLook(name);
}

function keepWhatIsSeen() {
  // That can be its own colour, and not the one Jarvis started with.
  const name = chosenLook();
  if (name === look()) return;
  chooseLook(name);
  ask("desk", "look", name);
}

function openLooks(trigger) {
  const list = make("ul", "looks");
  const stays = make("input");
  stays.type = "checkbox";
  stays.addEventListener("change", () => {
    lookStays = stays.checked;
    if (lookStays) keepWhatIsSeen();
    ask("desk", "look_stays", lookStays);
  });
  const label = make("label", "check");
  label.append(stays, make("span", "", "Keep this colour"));
  const update = () => {
    stays.checked = lookStays;
    for (const button of list.querySelectorAll("button")) button.setAttribute("aria-pressed", button.dataset.look === chosenLook());
  };
  list.append(...Object.entries(LOOKS).map(([name, words]) => {
    const button = makeButton("", words, () => {
      chooseLook(name);
      ask("desk", "look", name);
    });
    button.dataset.look = name;
    const row = make("li");
    row.append(button);
    return row;
  }));
  update();
  openPop("Colours", trigger, [list, make("p", "faint", "They stay until Jarvis starts again."), label], {update});
}
