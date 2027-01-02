// The conversation on the screen: what was said, the steps Jarvis takes, and the cards with the buttons for other apps.
//
// Everything that is shown also goes into the turns of the conversation, which are kept on the device, so that it can be
// shown again: {who: "you", text, at, photos} and {who: "jarvis", at, parts, sources, mark, problem}. A part is
// {kind: "text" or "note", text}, {kind: "step", doing, what, status} or {kind: "card", name, input, state, at}.

import {moveOrb} from "./core.js";
import {apart, clock, get, icon, make, makeButton} from "./dom.js";
import {blocksOf} from "./markdown.js";
import {cardAgain} from "./tools.js";

const MOST_OPEN_STEPS = 3;
const LONGEST_IN_CONTEXT = 80;

export class Screen {
  #log = get("log");
  #ready = get("ready");
  #calls;
  #bubbles = new Map();
  #cards = [];
  #current = null;
  #isFollowing = true;
  #isDrawing = false;

  constructor(calls) {
    // calls: onAgain(request), onPage(name), onReadAloud(text), onChange()
    this.#calls = calls;
    for (const kind of ["wheel", "touchmove", "keydown"]) {
      this.#log.addEventListener(kind, () => { this.#isFollowing = false; }, {passive: true});
    }
    new ResizeObserver(() => this.follow()).observe(this.#log);
  }

  clear(hint = "", waiting = []) {
    this.#log.replaceChildren(...(hint ? [make("p", "hint-line", hint)] : []));
    this.#ready.replaceChildren();
    this.#cards.length = 0;
    this.#current = null;
    const bubbles = waiting.map(request => this.#bubbles.get(request)).filter(Boolean);
    this.#log.append(...bubbles);
    this.#showWhetherEmpty();
  }

  show(turns) {
    // Draws a conversation that was kept.
    for (const turn of turns) {
      if (turn.who === "you") this.#log.append(drawBubble(turn));
      else new Reply(this, turn, null).showAgain();
    }
    this.#showWhetherEmpty();
    this.#log.scrollTop = this.#log.scrollHeight;
  }

  addWaiting(request) {
    const bubble = drawBubble({text: request.text, at: Date.now(), photos: request.photos.map(photo => photo.thumb)});
    bubble.classList.add("waiting");
    this.#bubbles.set(request, bubble);
    this.#log.append(bubble);
    this.#showWhetherEmpty();
    this.follow();
  }

  takeAway(request) {
    // A request that was still waiting when the owner stopped everything
    const bubble = this.#bubbles.get(request);
    this.#bubbles.delete(request);
    bubble?.classList.replace("waiting", "left-out");
    bubble?.append(make("p", "mark-line", "Not asked"));
  }

  startRequest(request, turns) {
    // Returns what shows the reply.
    this.putCardsAway();
    const bubble = this.#bubbles.get(request);
    this.#bubbles.delete(request);
    bubble.classList.remove("waiting");
    turns.push({who: "you", text: request.text, at: Date.now(), photos: request.photos.map(photo => photo.thumb)});
    const turn = {who: "jarvis", at: Date.now(), parts: [], sources: []};
    turns.push(turn);
    this.#current = new Reply(this, turn, request, bubble);
    this.#isFollowing = true;
    this.follow();
    return this.#current;
  }

  addCard(card, made) {
    // The card stands near the thumb until the next request. Then it goes to its place in the conversation.
    const part = {kind: "card", ...made, state: "waiting", at: Date.now()};
    const shown = {part, label: card.button.label, title: card.title, told: ""};
    const element = drawCard(card, part, {
      onUsed: () => this.#calls.onChange(),
      onClosed: () => this.#putAway(shown),
    });
    Object.assign(shown, {element, home: this.#current.addCard(part)});
    this.#cards.push(shown);
    this.#ready.append(element);
    this.#ready.scrollTop = this.#ready.scrollHeight;
    this.#showWhetherEmpty();
    this.#calls.onChange();
  }

  buttons() {
    // What has become of the buttons since this was asked the last time, for Claude
    const news = this.#cards.filter(card => card.told !== card.part.state);
    for (const card of news) card.told = card.part.state;
    const clean = text => text.replace(/[<>"\s]+/g, " ").trim().slice(0, LONGEST_IN_CONTEXT);
    const states = {waiting: () => "not touched", closed: () => "put away without touching it", touched: at => `touched at ${clock(at)}`};
    return news.map(({label, title, part}) => `"${clean(label)}" (${clean(title)}): ${states[part.state](part.at)}`);
  }

  get hasCards() {
    return this.#ready.childElementCount > 0;
  }

  putCardsAway() {
    for (const card of this.#cards) card.home.append(card.element);
  }

  addNotice(id, {text, button = null}) {
    // One that is there already moves to the end.
    this.removeNotice(id);
    const notice = make("div", "notice");
    notice.dataset.id = id;
    notice.append(make("p", "", text));
    const row = make("div", "row");
    if (button) row.append(this.#problemButton(button));
    notice.append(row, closeButton("Close this message", () => notice.remove()));
    get("notices").append(notice);
  }

  removeNotice(id) {
    get("notices").querySelector(`[data-id="${CSS.escape(id)}"]`)?.remove();
  }

  follow() {
    // The answer grows below the question, and the question stays in sight as long as nobody scrolls.
    if (!this.#isFollowing) return;
    const log = this.#log;
    const end = log.scrollHeight - log.clientHeight;
    const bubble = this.#current?.bubble;
    log.scrollTop = bubble?.isConnected ? Math.min(end, bubble.offsetTop - 8) : end;
  }

  drawSoon(draw) {
    // Many pieces of a reply can come between two pictures.
    draw.isDue = true;
    if (this.#isDrawing) return;
    this.#isDrawing = true;
    const act = () => {
      this.#isDrawing = false;
      this.#current?.drawNow();
      this.follow();
    };
    if (document.hidden) setTimeout(act, 100);
    else requestAnimationFrame(act);
  }

  append(box) {
    this.#log.append(box);
  }

  makeFoot(reply) {
    // What can be done with a finished reply
    const foot = make("div", "foot");
    const problem = reply.turn.problem;
    if (problem) {
      const line = make("div", "problem");
      line.append(make("p", "", problem.text));
      const row = make("div", "row");
      if (problem.button) row.append(this.#problemButton(problem.button));
      if (reply.request) row.append(makeButton("", "Ask again", () => this.#calls.onAgain(reply.request)));
      line.append(row);
      foot.append(line);
    }
    if (reply.turn.mark) foot.append(make("p", "mark-line", reply.turn.mark));
    if (reply.turn.sources?.length) foot.append(drawSources(reply.turn.sources));
    const text = reply.text;
    if (text) {
      const row = make("div", "tools");
      row.append(make("time", "", clock(reply.turn.at)), smallButton("speaker", "Read aloud", () => this.#calls.onReadAloud(text)));
      const copy = smallButton("copy", "Copy", async () => {
        const isDone = await navigator.clipboard.writeText(text).then(() => true, () => false);
        copy.replaceChildren(icon("copy"), make("span", "", isDone ? "Copied" : "Not possible"));
      });
      row.append(copy);
      foot.append(row);
    }
    return foot;
  }

  #problemButton({label, link, page}) {
    if (page) return makeButton("", label, () => this.#calls.onPage(page));
    return outside(label, link);
  }

  #putAway(card) {
    if (card.part.state === "waiting") card.part.state = "closed";
    card.home.append(card.element);
    this.#showWhetherEmpty();
    this.#calls.onChange();
  }

  #showWhetherEmpty() {
    // With a conversation the orb makes room, and without one it comes back.
    const isEmpty = !this.#log.childElementCount;
    if (isEmpty !== document.body.classList.contains("empty")) moveOrb(() => document.body.classList.toggle("empty", isEmpty));
    document.body.classList.toggle("has-cards", this.hasCards);
  }
}

class Reply {
  // One reply of Jarvis's. bubble: the question it belongs to
  #screen;
  #box = make("article", "reply");
  #texts = [];
  #steps = null;
  #lines = new Map();

  constructor(screen, turn, request, bubble = null) {
    this.#screen = screen;
    this.turn = turn;
    this.request = request;
    this.bubble = bubble;
    this.#box.append(make("h3", "unseen", "Jarvis"));
    // A reply stands right behind its question, in front of those that still wait.
    if (bubble) bubble.after(this.#box);
    else screen.append(this.#box);
  }

  get text() {
    return this.turn.parts.filter(part => part.kind === "text").map(part => part.text.trim()).filter(Boolean).join("\n\n");
  }

  showAgain() {
    for (const part of this.turn.parts) {
      if (part.kind === "text") this.#startText(part);
      else if (part.kind === "note") this.#drawNote(part);
      else if (part.kind === "step") this.#drawStep(part);
      else if (part.kind === "card") this.#drawOldCard(part);
    }
    this.drawNow();
    this.#finish();
  }

  breakText() {
    this.open = null;
  }

  addText(text) {
    if (!this.open) {
      const part = {kind: "text", text: ""};
      this.turn.parts.push(part);
      this.open = this.#startText(part);
    }
    this.open.part.text += text;
    this.#screen.drawSoon(this.open);
  }

  addNote(text) {
    const part = {kind: "note", text};
    this.turn.parts.push(part);
    this.#drawNote(part);
    this.#screen.follow();
  }

  startStep(id, doing, what) {
    const part = {kind: "step", doing, what, status: "running"};
    this.turn.parts.push(part);
    this.#lines.set(id, {part, line: this.#drawStep(part)});
    this.#screen.follow();
  }

  endStep(id, status) {
    const step = this.#lines.get(id);
    if (!step || step.part.status !== "running") return;
    step.part.status = status;
    showStatus(step.line, status);
  }

  endSteps(status) {
    for (const id of this.#lines.keys()) this.endStep(id, status);
  }

  addCard(part) {
    // Returns the place where the card goes later.
    this.turn.parts.push(part);
    return this.#cardPlace();
  }

  takeBack() {
    this.turn.parts = this.turn.parts.filter(part => part.kind === "card");
    this.#texts.length = 0;
    this.#steps = null;
    this.#box.replaceChildren(...this.#box.querySelectorAll(":scope > .unseen, :scope > .cards"));
  }

  close({mark = "", sources = [], problem = null} = {}) {
    this.endSteps(problem ? "failed" : "stopped");
    Object.assign(this.turn, {mark, sources, problem});
    this.drawNow();
    this.#finish();
    this.#screen.follow();
  }

  drawNow() {
    for (const text of this.#texts) {
      if (text.isDue) drawText(text);
      text.isDue = false;
    }
  }

  #finish() {
    if (this.#steps) this.#steps.open = this.#lines.size <= MOST_OPEN_STEPS && this.#steps.querySelectorAll("li").length <= MOST_OPEN_STEPS;
    this.#box.append(this.#screen.makeFoot(this));
    this.#box.classList.add("whole");
  }

  #startText(part) {
    const text = {part, box: make("div", "text"), drawn: [], isDue: true};
    this.#texts.push(text);
    this.#box.append(text.box);
    return text;
  }

  #drawNote(part) {
    this.#box.append(make("p", "note", part.text));
  }

  #drawStep(part) {
    if (!this.#steps) {
      this.#steps = make("details", "steps");
      this.#steps.open = true;
      this.#steps.append(make("summary"), make("ol"));
      this.#box.append(this.#steps);
    }
    const list = this.#steps.lastChild;
    const line = make("li");
    line.append(make("i", "mark"), make("span", "", part.doing), ...(part.what ? [apart(part.what)] : []), make("small"));
    showStatus(line, part.status);
    list.append(line);
    const count = list.childElementCount;
    this.#steps.firstChild.textContent = count === 1 ? "1 step" : `${count} steps`;
    return line;
  }

  #cardPlace() {
    const place = this.#box.querySelector(":scope > .cards") ?? make("div", "cards");
    if (!place.isConnected) this.#box.append(place);
    return place;
  }

  #drawOldCard(part) {
    const card = cardAgain(part);
    if (card) this.#cardPlace().append(drawCard(card, part, {}));
  }
}

const STATUS_WORDS = {running: "", done: "", failed: "failed", stopped: "stopped", not_run: "not done"};

function showStatus(line, status) {
  line.dataset.status = status;
  line.lastChild.textContent = STATUS_WORDS[status];
}

function drawText(text) {
  // Only what has changed is drawn again: as a rule the last block.
  const blocks = blocksOf(text.part.text);
  let same = 0;
  while (same < blocks.length && text.drawn[same]?.source === blocks[same].source) same++;
  while (text.box.childElementCount > same) text.box.lastChild.remove();
  for (const block of blocks.slice(same)) text.box.append(block.draw());
  text.drawn = blocks;
}

function drawBubble({text, at, photos = []}) {
  const bubble = make("article", "you");
  const head = make("header");
  head.append(make("h3", "", "You"), make("time", "", clock(at)));
  bubble.append(head);
  if (photos.length) {
    const row = make("div", "photos");
    row.append(...photos.map((address, n) => {
      const picture = make("img");
      picture.src = address;
      picture.alt = photos.length > 1 ? `Your photo ${n + 1}` : "Your photo";
      return picture;
    }));
    bubble.append(row);
  }
  if (text) bubble.append(make("p", "words", text));
  return bubble;
}

function drawSources(sources) {
  const box = make("div", "sources");
  const list = make("ul");
  for (const {title, url, host} of sources) {
    const line = make("li");
    const link = make("a", "");
    Object.assign(link, {href: url, target: "_blank", rel: "noopener noreferrer"});
    link.append(apart(title), make("small", "", host));
    line.append(link);
    list.append(line);
  }
  box.append(make("h4", "label", sources.length > 1 ? "Sources" : "Source"), list);
  return box;
}

function drawCard(card, part, {onUsed, onClosed}) {
  const box = make("section", "card");
  const title = make("h3", "");
  title.append(apart(card.title));
  const head = make("header");
  head.append(icon(card.icon), title);
  if (onClosed) head.append(closeButton("Put this away", onClosed));
  box.append(head);
  if (card.facts?.length) {
    const facts = make("dl");
    for (const [name, value] of card.facts) {
      const said = make("dd");
      said.append(apart(value));
      facts.append(make("dt", "", name), said);
    }
    box.append(facts);
  }
  if (card.text) box.append(make("blockquote", "", card.text));
  const status = make("p", "said");
  status.setAttribute("role", "status");
  const used = done => {
    Object.assign(part, {state: "touched", at: Date.now()});
    status.textContent = `${done} at ${clock(part.at)}`;
    box.classList.add("used");
    onUsed?.();
  };
  const buttons = [card.button, ...(card.others ?? [])].map((button, n) => cardButton(button, n === 0, used, status));
  const row = make("div", "row");
  row.append(...buttons.slice(1));
  box.append(make("p", "tells", card.note), buttons[0], ...(buttons.length > 1 ? [row] : []), status);
  if (part.state === "touched") status.textContent = `Opened at ${clock(part.at)}`;
  return box;
}

function cardButton({label, href, act, done = "Opened"}, isMain, used, status) {
  const className = isMain ? "main large" : "";
  if (href) {
    const link = outside(label, href, className);
    link.addEventListener("click", () => used(done));
    return link;
  }
  const button = makeButton(className, label, async () => {
    status.textContent = "";
    try {
      if (await act()) used(done);
    } catch {
      status.textContent = "That isn't possible in this browser.";
    }
  });
  return button;
}

export function outside(label, address, className = "") {
  // A link that looks like a button. Only a web page opens beside Jarvis; a call or a message goes to its own app.
  const link = make("a", `button ${className}`.trim(), label);
  link.href = address;
  if (/^https?:/.test(address)) link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function smallButton(picture, label, act) {
  const button = makeButton("small-button", "", act);
  button.append(icon(picture), make("span", "", label));
  return button;
}

export function closeButton(name, act) {
  const button = makeButton("icon close", "", act);
  button.append(icon("close"));
  button.setAttribute("aria-label", name);
  return button;
}
