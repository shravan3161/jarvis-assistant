// The page of the window. Python sends lists of events to jarvis.receive(), and the page calls Python through ask().
// What Claude or a web page has written only ever becomes text: nothing here builds HTML from a string.

const MOST_TURNS = 200;
const MOST_STEPS = 50;
const MANY_NOTICES = 3;
const DRAW_EVERY = 100;
const IDLE_AFTER = 400;
const ABOVE_LATEST = 36;
const LINE_SHOWN = 5000;
const COPIED_SHOWN = 1800;
const TOO_SOON = 700;
const JUST_IN_FRONT = 400;
const LONGEST_START = 60000;
const SLOW_START = "Jarvis is taking much longer than usual to get ready. If it isn't ready in another minute, " +
  "close it and start it again.";

// What stands in an empty conversation. Each day has four others, so that the owner comes across more of what Jarvis can do.
const EXAMPLES = [
  ["What is using my memory?", "Draw a birthday invitation.", "Set a timer for ten minutes.", "What did I ask yesterday?"],
  ["Find my lease and open it.", "Make slides about Mars.", "Tell me the news daily at 8.", "Build a skill to sort photos."],
  ["What am I holding up?", "Put my expenses into Excel.", "Kal 8 baje yaad dilana.", "Make a website for my shop."],
  ["What is new on WhatsApp?", "Draw a logo for my shop.", "Find me a good laptop.", "Cut the end off my video."],
];
const DAY = 86400000;

const get = id => document.getElementById(id);
const body = document.body;
const calm = matchMedia("(prefers-reduced-motion: reduce)");

function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function makeButton(className, text, action) {
  const button = make("button", className, text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function ask(name, ...given) {
  window.pywebview?.api?.[name]?.(...given).catch(() => {});
}

// Boxes that scroll along with what is added, unless the owner has scrolled up to read

class Follower {
  constructor(box, lowest = () => Infinity) {
    this.box = box;
    this.lowest = lowest;
    this.ownPlace = 0;
    this.follows = true;
    box.addEventListener("scroll", () => {
      // Only what has something above it fades out at the top.
      box.classList.toggle("scrolled", box.scrollTop > 1);
      if (box.scrollTop !== this.ownPlace) this.follows = box.scrollHeight - box.clientHeight - box.scrollTop < 4;
      showMoreBelow();
    });
  }

  get follows() {
    return this.box.classList.contains("follows");
  }

  set follows(on) {
    this.box.classList.toggle("follows", on);
  }

  goOn() {
    const {box} = this;
    const place = Math.min(box.scrollHeight - box.clientHeight, this.lowest());
    // It never goes back from where the owner has scrolled to.
    if (!this.follows || (place < box.scrollTop && box.scrollTop !== this.ownPlace)) return;
    box.scrollTop = place;
    this.ownPlace = box.scrollTop;
  }
}

const log = get("log");
const talk = new Follower(log, startOfLatest);
const activity = new Follower(get("steps"));
let latest = null;

function startOfLatest() {
  // What is being read aloud stays in sight from its beginning, with its label above it.
  if (!latest?.isConnected) return Infinity;
  return log.scrollTop + latest.getBoundingClientRect().top - log.getBoundingClientRect().top - ABOVE_LATEST;
}

function follow() {
  talk.goOn();
  activity.goOn();
  showMoreBelow();
}

function showEnd() {
  latest = null;
  talk.follows = true;
}

function showMoreBelow() {
  get("more").hidden = !hasMoreBelow(log);
  get("card-more").hidden = !hasMoreBelow(get("card-body"));
}

function hasMoreBelow(box) {
  // The empty space at the end is nothing to scroll down for.
  const texts = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
  let last = texts.lastChild();
  while (last && !last.data.trim()) last = texts.previousNode();
  if (!last) return false;
  const range = document.createRange();
  range.selectNodeContents(last);
  return range.getBoundingClientRect().bottom > box.getBoundingClientRect().bottom + 1;
}

// A click on the orb, or its key: the owner wants to say something now.
let inFrontSince = 0;
let hasSpokenUpAt = -TOO_SOON;

function speakUp(event) {
  // When it was pressed. On a busy PC the page hears of it later, and of two clicks at different times.
  const now = event.timeStamp;
  // One click can do two things: bring the window to the front, and hit the orb by chance. That mustn't end a job.
  const isByChance = body.dataset.state === "thinking" && now - inFrontSince < JUST_IN_FRONT;
  // The next click ends the sentence, so whoever double-clicks would send half of one.
  const isSecond = now - hasSpokenUpAt < TOO_SOON;
  if (event.repeat || isByChance || isSecond) return;
  hasSpokenUpAt = now;
  ask("talk");
}

// The state. Between two other states Jarvis is often idle for a moment, which would only flicker.

const BRIEFLY = {
  starting: "Getting ready", no_key: "Needs a key", listening: "Listening", thinking: "Thinking", speaking: "Speaking",
  approval: "Needs your OK", error: "Problem",
};
const WHILE_IDLE = {on: "Listening ready", loading: "Getting ready"};
let idle = null;
let idleTimer = 0;

function takeState(event) {
  if (event.state !== "idle" || body.dataset.state === "idle") {
    stopWaitingForIdle();
    showState(event);
    return;
  }
  idle = event;
  idleTimer ||= setTimeout(() => {
    stopWaitingForIdle();
    showState(idle);
  }, IDLE_AFTER);
  hearNothing();
  drawLevel();
}

function stopWaitingForIdle() {
  clearTimeout(idleTimer);
  idleTimer = 0;
}

function showState({state, word, hint}) {
  const before = body.dataset.state;
  body.dataset.state = state;
  watchStart();
  get("word").textContent = word;
  // Python still speaks of the ring, which was where the orb is now.
  get("hint").textContent = hint.replaceAll("the ring", "the orb");
  sayBriefly();
  giveSign();
  if (state === "idle") foldSteps();
  if (state === "idle" && !["idle", "listening"].includes(before)) endWork();
  if (state !== "listening" && state !== "speaking") hearNothing();
  drawLevel();
  showJob();
  arrange();
}

function sayBriefly() {
  const {state, ear} = body.dataset;
  const words = BRIEFLY[state] ?? WHILE_IDLE[ear] ?? "Ready";
  // A screen reader reads out every change, also one to the same words.
  if (get("brief").textContent !== words) get("brief").textContent = words;
  get("brand").title = words;
}

function showBattery(text) {
  // "82%" runs on it. "82%, charging" doesn't, and neither does "none".
  isOnBattery = text.endsWith("%");
}

// Markdown: text is split into blocks, and each block knows how to draw itself.

const FENCE = /^ {0,3}(`{3,}|~{3,}) *([\w+#.-]{0,20})/;
const HEADING = /^ {0,3}#{1,6} +/;
const QUOTE = /^ {0,3}> ?/;
const ITEM = /^( *)([-*+]|(\d{1,9})[.)])( +|$)/;
const DEEPEST = 3;
const MOST_OPEN_MARKS = 8;

function blocksOf(text, depth = 0) {
  const lines = text.split("\n");
  const blocks = [];
  for (let at = 0; at < lines.length;) {
    if (!lines[at].trim()) {
      at++;
      continue;
    }
    const read = readerFor(lines, at, depth);
    const [end, draw] = read(lines, at, depth);
    blocks.push({source: lines.slice(at, end).join("\n"), draw});
    at = end;
  }
  return blocks;
}

function readerFor(lines, at, depth) {
  const line = lines[at];
  if (FENCE.test(line)) return readCode;
  if (HEADING.test(line)) return readHeading;
  if (depth < DEEPEST && QUOTE.test(line)) return readQuote;
  if (depth < DEEPEST && ITEM.test(line)) return readList;
  if (isTable(lines, at)) return readTable;
  return readParagraph;
}

function addBlocks(parent, text, depth) {
  for (const block of blocksOf(text, depth)) parent.append(block.draw());
  return parent;
}

function readCode(lines, at) {
  const [, mark, language] = FENCE.exec(lines[at]);
  const isEnd = line => line.trim().startsWith(mark) && !line.trim().replaceAll(mark[0], "");
  let end = at + 1;
  while (end < lines.length && !isEnd(lines[end])) end++;
  const code = lines.slice(at + 1, end).join("\n");
  return [end + 1, () => {
    const box = make("div", "code");
    const head = make("div", "code-head", language || "Code");
    const text = make("pre");
    head.append(copyButton("Copy this code", () => ({text: code})));
    text.append(make("code", "", code));
    box.append(head, text);
    return box;
  }];
}

function readHeading(lines, at) {
  // It may end with more of the same marks, which don't belong to it. In "About C#" the mark does.
  const text = lines[at].replace(HEADING, "").trimEnd();
  let end = text.length;
  while (text[end - 1] === "#") end--;
  const isMark = !end || text[end - 1] === " ";
  return [at + 1, () => addInline(make("h3"), isMark ? text.slice(0, end).trimEnd() : text)];
}

function readQuote(lines, at, depth) {
  let end = at;
  while (end < lines.length && QUOTE.test(lines[end])) end++;
  const inside = lines.slice(at, end).map(line => line.replace(QUOTE, "")).join("\n");
  return [end, () => addBlocks(make("blockquote"), inside, depth + 1)];
}

function readList(lines, at, depth) {
  const [, margin, , number] = ITEM.exec(lines[at]);
  const items = [];
  let end = at;
  while (end < lines.length) {
    const found = ITEM.exec(lines[end]);
    if (!found || found[1].length > margin.length + 1 || !found[3] !== !number) break;
    const next = endOfItem(lines, end, found[1].length);
    const width = found[0].length;
    const inside = lines.slice(end + 1, next).map(line => line.replace(new RegExp(`^ {0,${width}}`), ""));
    items.push([lines[end].slice(width), ...inside].join("\n"));
    end = next;
  }
  return [end, () => {
    const list = make(number ? "ol" : "ul");
    if (number) list.start = Number(number);
    list.append(...items.map(item => addBlocks(make("li"), item, depth + 1)));
    return list;
  }];
}

function endOfItem(lines, at, margin) {
  // To an item belongs what is indented more than its own mark, also after empty lines.
  let end = at + 1;
  for (let next = end; next < lines.length; next++) {
    if (!lines[next].trim()) continue;
    if (lines[next].search(/\S/) <= margin + 1) {
      const goesOn = ITEM.test(lines[next]);
      return goesOn ? next : end;
    }
    end = next + 1;
  }
  return end;
}

function cellsOf(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map(cell => cell.trim());
}

function isTable(lines, at) {
  if (!lines[at].includes("|") || !lines[at + 1]?.includes("-")) return false;
  const rule = cellsOf(lines[at + 1]);
  return rule.length === cellsOf(lines[at]).length && rule.every(cell => /^:?-+:?$/.test(cell));
}

function readTable(lines, at) {
  let end = at + 2;
  while (end < lines.length && lines[end].includes("|")) end++;
  return [end, () => {
    const box = make("div", "table");
    const table = make("table");
    for (const [n, line] of [lines[at], ...lines.slice(at + 2, end)].entries()) {
      const row = make("tr");
      for (const cell of cellsOf(line)) row.append(addInline(make(n ? "td" : "th"), cell));
      table.append(row);
    }
    box.append(table);
    return box;
  }];
}

function readParagraph(lines, at, depth) {
  let end = at + 1;
  while (end < lines.length && lines[end].trim() && readerFor(lines, end, depth) === readParagraph) end++;
  const text = lines.slice(at, end).map(line => line.trim()).join("\n");
  return [end, () => addInline(make("p"), text)];
}

// Markdown inside a line

const LINK = /\[([^\[\]]+)\]\(([^()\s]+(?:\([^()\s]*\)[^()\s]*)*)\)/y;

function addInline(parent, text, canLink = true) {
  // The first is a Windows path, in which backslashes and underscores are nothing but themselves.
  const marks = /\b[a-z]:\\[^\s<>"`|*]*|\\[\\*_`[\]#|]|`+|\*+|_+|\[|https?:\/\/[^\s<>"`|*]+|\n/gi;
  const pieces = [];
  const open = [];
  const codeEnds = endsOfCode(text);
  let from = 0;
  for (let found; (found = marks.exec(text));) {
    const [mark] = found;
    const at = found.index;
    let end = at + mark.length;
    if (at > from) pieces.push(text.slice(from, at));
    if (mark === "\n") {
      pieces.push(make("br"));
    } else if (mark[0] === "\\") {
      pieces.push(mark[1]);
    } else if (mark[0] === "`") {
      const close = codeEnds.get(at);
      pieces.push(close ? make("code", "", withoutPadding(text.slice(end, close))) : mark);
      if (close) end = close + mark.length;
    } else if (mark === "[") {
      LINK.lastIndex = at;
      const link = canLink && LINK.exec(text);
      const address = link && webAddress(link[2]);
      pieces.push(address ? linkButton(addInline(make("span"), link[1], false).childNodes, address) : mark);
      if (address) end = at + link[0].length;
    } else if (mark[0] === "*" || mark[0] === "_") {
      takeEmphasis(pieces, open, text, at, mark);
    } else {
      const plain = withoutEnding(mark);
      const address = canLink && webAddress(plain);
      pieces.push(address ? linkButton([plain], address) : plain);
      end = at + plain.length;
    }
    from = marks.lastIndex = end;
  }
  pieces.push(text.slice(from));
  for (const piece of pieces) parent.append(piece.text ?? piece);
  parent.normalize();
  return parent;
}

function endsOfCode(text) {
  // For every run of backticks, where the next run of the same length is
  const ends = new Map();
  const next = new Map();
  for (const run of [...text.matchAll(/`+/g)].reverse()) {
    ends.set(run.index, next.get(run[0].length));
    next.set(run[0].length, run.index);
  }
  return ends;
}

function withoutPadding(code) {
  const isPadded = code.startsWith(" ") && code.endsWith(" ") && code.trim();
  return isPadded ? code.slice(1, -1) : code;
}

function takeEmphasis(pieces, open, text, at, mark) {
  const isWord = letter => /[\p{L}\p{N}]/u.test(letter ?? "");
  const isSpace = letter => !letter?.trim();
  const [before, after] = [text[at - 1], text[at + mark.length]];
  // An underscore inside a word belongs to the word, as in a file name.
  const canClose = !isSpace(before) && !(mark[0] === "_" && isWord(after));
  const canOpen = !isSpace(after) && !(mark[0] === "_" && isWord(before)) && !(isWord(before) && !isWord(after));
  let left = mark.length;
  while (canClose && left && open.some(start => start.text[0] === mark[0])) {
    while (open.at(-1).text[0] !== mark[0]) open.pop();
    const start = open.at(-1);
    const size = Math.min(2, left, start.text.length);
    const inside = pieces.splice(start.at + 1);
    const element = make(size === 2 ? "strong" : "em");
    for (const piece of inside) element.append(piece.text ?? piece);
    pieces.push(element);
    start.text = start.text.slice(size);
    if (!start.text) open.pop();
    left -= size;
  }
  if (!left) return;
  const rest = {text: mark.slice(0, left), at: pieces.length};
  pieces.push(rest);
  if (canOpen) open.push(rest);
  if (open.length > MOST_OPEN_MARKS) open.shift();
}

function withoutEnding(address) {
  // A full stop or a bracket behind an address isn't part of it, unless the bracket was opened inside.
  let unopened = address.split(")").length - address.split("(").length;
  let end = address.length;
  while (/[.,;:!?'\])}]/.test(address[end - 1])) {
    if (address[end - 1] === ")" && unopened-- <= 0) break;
    end--;
  }
  return address.slice(0, end);
}

function webAddress(text) {
  let address;
  try {
    address = new URL(text);
  } catch {
    return null;
  }
  const isPlain = /^https?:\/\//i.test(text) && !address.username && !address.password;
  return isPlain ? address : null;
}

function linkButton(label, address) {
  const button = makeButton("link", "", () => ask("open_link", address.href));
  button.title = address.href;
  button.append(apart(...label));
  // An address that is there in full needn't repeat its host. "a.com" doesn't show that a link leads to "a.co".
  const start = `${address.protocol}//${address.host}`;
  const text = button.textContent.toLowerCase();
  const showsHost = text.startsWith(start) && ["/", "?", "#", undefined].includes(text[start.length]);
  if (!showsHost) button.append(" ", make("span", "", `(${address.host})`));
  return button;
}

function apart(...parts) {
  // Strangers write these. In a <bdi>, a mark for writing backwards can't turn round what comes after it.
  const name = make("bdi");
  name.append(...parts);
  return name;
}

// Copying an answer, or the code in it. The page of the window isn't a secure context, so the browser has no clipboard for
// it. Python puts the text there and says how it went. The word on the button comes from the style sheet: whoever marks
// the conversation with the mouse doesn't take it along.

const copying = new Map();
let copies = 0;

function copyButton(what, take) {
  const button = makeButton("copy", "", () => {
    const id = String(++copies);
    copying.set(id, word => {
      show(word);
      setTimeout(show, COPIED_SHOWN, "Copy");
    });
    const {text, html = ""} = take();
    ask("copy", id, text, html);
  });
  const show = word => {
    button.dataset.word = word;
    button.setAttribute("aria-label", word === "Copy" ? what : word);
  };
  show("Copy");
  return button;
}

function showCopied({id, problem}) {
  copying.get(id)?.(problem ? "Not copied" : "Copied");
  copying.delete(id);
  if (problem) showLine(problem);
}

function addCopy(turn) {
  if (!turn.querySelector(".stretch")) return;
  const take = () => {
    const parts = [...turn.children].filter(part => part.matches(".stretch, .sources"));
    return {text: parts.map(part => plainBlocks(part)).join("\n\n"), html: styledText(parts)};
  };
  turn.querySelector(".label").append(" ", copyButton("Copy this answer", take));
}

// Without any style, as it goes into a chat or a plain file: lists keep their marks, and a table has tabs between its cells.

function plainBlocks(parent, between = "\n\n") {
  return [...parent.children].filter(block => !block.matches(".code-head")).map(plainBlock).join(between);
}

function plainBlock(block) {
  if (block.matches("pre")) return block.textContent;
  if (block.matches("div")) return plainBlocks(block);
  if (block.matches("table")) return [...block.rows].map(row => [...row.cells].map(plainLine).join("\t")).join("\n");
  if (block.matches("blockquote")) return plainBlocks(block).replace(/^/gm, "> ");
  if (!block.matches("ul, ol")) return plainLine(block);
  return [...block.children].map((item, n) => {
    const mark = block.matches("ol") ? `${block.start + n}. ` : "- ";
    const text = item.firstElementChild?.matches("button") ? plainLine(item) : plainBlocks(item, "\n");
    return mark + text.replaceAll("\n", `\n${" ".repeat(mark.length)}`);
  }).join("\n");
}

function plainLine(element) {
  return [...element.childNodes].map(part => {
    if (part.nodeType === Node.TEXT_NODE) return part.data;
    if (part.matches("br")) return "\n";
    if (!part.matches("button")) return plainLine(part);
    const [name, address] = linkOf(part);
    return [address, address.replace(/\/$/, "")].includes(name) ? name : `${name} (${address})`;
  }).join("");
}

function linkOf(button) {
  return [button.querySelector("bdi").textContent, button.dataset.address ?? button.title];
}

function styledText(parts) {
  // For Word and for mail: headings, lists and tables are what they are, and links are links again.
  const whole = make("div");
  whole.append(...parts.map(part => part.cloneNode(true)));
  for (const head of whole.querySelectorAll(".code-head")) head.remove();
  for (const button of whole.querySelectorAll("button")) {
    const [name, address] = linkOf(button);
    const link = make("a", "", name);
    link.href = address;
    button.replaceWith(link);
  }
  for (const table of whole.querySelectorAll("table")) {
    table.border = "1";
    table.cellPadding = "6";
    table.style.borderCollapse = "collapse";
  }
  for (const element of whole.querySelectorAll("[class]")) element.removeAttribute("class");
  return new XMLSerializer().serializeToString(whole);
}

// The conversation

let reply = null;

class Stretch {
  // A part of a reply that is spoken or read in one go. While it grows, only its last blocks are drawn again.
  constructor(turn) {
    this.box = make("div", "stretch");
    this.text = "";
    this.drawn = [];
    this.timer = 0;
    turn.append(this.box);
    latest = this.box;
  }

  add(text) {
    this.text += text;
    this.timer ||= setTimeout(() => this.draw(), this.drawn.length ? DRAW_EVERY : 0);
  }

  show(text) {
    this.text = text;
    this.draw();
  }

  draw() {
    clearTimeout(this.timer);
    this.timer = 0;
    const blocks = blocksOf(this.text);
    let same = 0;
    while (same < blocks.length && blocks[same].source === this.drawn[same]) same++;
    while (this.box.children.length > same) this.box.lastChild.remove();
    for (const block of blocks.slice(same)) this.box.append(block.draw());
    this.drawn = blocks.map(block => block.source);
    arrange();
    follow();
  }
}

function addTurn(kind, who, time) {
  const turn = make("div", `turn ${kind}`);
  const label = make("p", "label", who);
  if (time) label.append(" ", make("time", "", time));
  turn.append(label);
  log.append(turn);
  while (log.children.length > MOST_TURNS) log.firstElementChild.remove();
  return turn;
}

function whoAsks(spoken, planned) {
  return planned ? "Planned job" : spoken ? "You, by voice" : "You";
}

function endStretch() {
  reply?.stretch?.draw();
  if (reply) reply.stretch = null;
}

function closeReply({note}) {
  if (!reply) return;
  endStretch();
  reply.turn.classList.remove("open");
  addCopy(reply.turn);
  if (note) reply.turn.append(make("p", "stopped", note));
  reply = null;
}

function addSources({items}) {
  const turn = reply?.turn ?? [...log.querySelectorAll(".jarvis")].at(-1);
  if (!turn) return;
  endStretch();
  const box = make("div", "sources");
  const list = make("ul");
  for (const {title, url, host} of items) {
    const button = makeButton("quiet", "", () => ask("open_link", url));
    // The pill cuts a long title off, so this says all of it. The address has a line of its own, which no title can imitate.
    button.title = `${title.replace(/\s+/g, " ").trim()}\n${url}`;
    button.dataset.address = url;
    button.append(apart(title), " ", make("span", "", host));
    const item = make("li");
    item.append(button);
    list.append(item);
  }
  box.append(make("p", "label", "Sources"), list);
  turn.append(box);
}

function addProblem({text, link_label, link, action}) {
  const turn = addTurn("problem", "Problem");
  turn.append(make("p", "said", text));
  if (action === "model_panel") turn.append(makeButton("", link_label, () => ask("open_model_panel")));
  else if (link) turn.append(makeButton("", link_label, () => ask("open_link", link)));
}

// Notices

const notices = new Map();
const dismissAll = makeButton("quiet", "Dismiss all", () => {
  for (const id of notices.keys()) removeNotice(id);
  get("input").focus();
});

function addNotice(id, className, text, action) {
  const row = make("div", `notice ${className}`);
  row.setAttribute("role", "alert");
  const buttons = make("div");
  if (action) buttons.append(action);
  buttons.append(makeButton("quiet", "Dismiss", () => {
    removeNotice(id);
    get("input").focus();
  }));
  row.append(make("p", "", text), buttons);
  if (notices.has(id)) notices.get(id).replaceWith(row);
  else get("notices").append(row);
  notices.set(id, row);
  placeDismissAll();
}

function removeNotice(id) {
  notices.get(id)?.remove();
  notices.delete(id);
  placeDismissAll();
}

function placeDismissAll() {
  const buttons = get("notices").querySelector(".notice div");
  if (notices.size < MANY_NOTICES) dismissAll.remove();
  else if (dismissAll.parentElement !== buttons) buttons.append(dismissAll);
}

function removeReminders() {
  for (const id of notices.keys()) if (id.startsWith("reminder-")) removeNotice(id);
}

// When a start stands still, nothing may come from Python any more. So the page has to notice by itself.
let startTimer = 0;

function watchStart() {
  clearTimeout(startTimer);
  removeNotice("slow-start");
  if (body.dataset.state === "starting") {
    startTimer = setTimeout(addNotice, LONGEST_START, "slow-start", "", SLOW_START);
  }
}

function showNotice({id, text, action, action_label, link}) {
  const actions = {
    mic: () => ask("set_mic", true),
    link: () => ask("open_link", link),
    voice_panel: () => ask("open_voice_panel"),
  };
  // What has become ready beside the conversation has a card, from which it can be opened.
  if (id.startsWith("ending-") && showReady(text, id)) return;
  const known = Object.hasOwn(actions, action);
  addNotice(`notice-${id}`, "", text, known && makeButton("quiet", action_label, actions[action]));
}

// Activity

const HOW = {
  running: "Running", waiting: "Needs OK", failed: "Failed", declined: "Declined", stopped: "Stopped",
  not_run: "Not run",
};
const steps = new Map();

function lasted(seconds) {
  if (seconds >= 60) return `${Math.floor(seconds / 60)} min ${Math.floor(seconds % 60)} s`;
  return seconds >= 10 ? `${Math.floor(seconds)} s` : `${Math.max(seconds, 0.1).toFixed(1)} s`;
}

function showStep({id, label, detail, status, seconds}) {
  let step = steps.get(id);
  if (!step) {
    const row = make("li", "step");
    row.append(make("span", "mark"), make("span", "name"), make("span", "how"));
    get("steps").append(row);
    step = {row, began: performance.now()};
    steps.set(id, step);
    if (steps.size > MOST_STEPS) {
      const [oldest] = steps.keys();
      const {row: gone, task} = steps.get(oldest);
      gone.remove();
      steps.delete(oldest);
      if (task && ![...steps.values()].some(other => other.task === task)) task.remove();
    }
  }
  const {row} = step;
  step.seconds = seconds;
  row.dataset.status = Object.hasOwn(HOW, status) ? status : "done";
  row.querySelector(".name").textContent = label;
  row.querySelector(".how").textContent = HOW[status] ?? lasted(seconds);
  row.querySelector("small")?.remove();
  if (detail) row.append(make("small", "", detail));
  showJob();
}

function foldSteps() {
  // A task has ended, so one line stands for all steps, also those of the tasks before, until the owner wants to see them.
  if ([...steps.values()].some(step => !step.task)) {
    for (const step of steps.values()) {
      step.task?.remove();
      step.task = null;
    }
  }
  const done = [...steps.values()].filter(step => !step.task);
  if (!done.length || done.some(({row}) => ["running", "waiting"].includes(row.dataset.status))) return;
  const good = done.filter(({row}) => row.dataset.status === "done").length;
  const count = good === done.length ? `${good}` : `${good} of ${done.length}`;
  const seconds = done.reduce((sum, step) => sum + (step.seconds || 0), 0);
  const task = make("li", "task");
  const button = makeButton("bare", "", () => showStepsOf(task, button.getAttribute("aria-expanded") !== "true"));
  button.append(make("span", "mark"), make("span", "name", `Completed ${count} ${done.length === 1 ? "step" : "steps"} · ${lasted(seconds)}`));
  task.dataset.status = good === done.length ? "done" : "failed";
  task.append(button);
  done[0].row.before(task);
  for (const step of done) step.task = task;
  showStepsOf(task, false);
}

function showStepsOf(task, open) {
  const button = task.querySelector("button");
  button.setAttribute("aria-expanded", open);
  button.title = open ? "Hide the steps" : "Show the steps";
  for (const step of steps.values()) if (step.task === task) step.row.hidden = !open;
  if (open) {
    // Otherwise the list would jump to its end with the next step that comes.
    activity.follows = false;
    task.scrollIntoView({block: "start"});
  } else {
    activity.follows = true;
  }
}

function showRunningTimes() {
  for (const {row, began} of steps.values()) {
    const seconds = (performance.now() - began) / 1000;
    if (row.dataset.status === "running" && seconds >= 2) {
      row.querySelector(".how").textContent = lasted(Math.floor(seconds));
    }
  }
}

function showAgents({skill, round, agents}) {
  const isResting = agents.every(agent => agent.state === "idle");
  get("agents").classList.toggle("resting", isResting);
  const build = document.querySelector(".build");
  build.hidden = isResting;
  build.querySelector(".skill").textContent = skill;
  build.querySelector(".round").textContent = /^\d/.test(round) ? `Round ${round}` : round;
  document.querySelectorAll(".agent").forEach((row, n) => {
    const {name, state, note} = agents[n];
    row.dataset.doing = state;
    row.querySelector("b").textContent = name;
    row.querySelector(".doing").textContent = note;
  });
  showJob();
}

// The card

// What the second button stands for. Python only accepts the choice that the card really offers.
const REMEMBER = {"Yes, until Jarvis closes": "session", "Always allow this skill": "always"};
let card = null;

function openCard(event) {
  const now = performance.now();
  card = {id: event.id, opened: now, ends: now + event.seconds * 1000, remember: REMEMBER[event.remember_label]};
  const shown = card;
  // The owner sees it from the next frame on. On a busy PC, or if the window was minimised, that is later.
  requestAnimationFrame(() => requestAnimationFrame(() => { shown.opened = performance.now(); }));
  // A draft is only opened. Everything else does something.
  const isDraft = /^Open this .*draft\?$/.test(event.title);
  get("card").querySelector(".label").textContent = isDraft ? "Draft ready" : "Needs your OK";
  get("card-no").textContent = isDraft ? "Dismiss" : "No";
  get("card-title").textContent = event.title;
  get("card-yes").textContent = event.yes;
  get("card-remember").textContent = event.remember_label;
  get("card-remember").hidden = !event.remember_label;
  const rows = make("dl");
  for (const [label, text] of event.rows) {
    const row = make("div", "row");
    row.append(make("dt", "", label), make("dd", "", text));
    rows.append(row);
  }
  get("card-body").replaceChildren(rows, ...event.blocks.map(makeBlock));
  get("card").hidden = false;
  get("card-body").scrollTop = 0;
  closeOverlays();
  showCardTime();
  allowPanels();
  if (!get("input").value) get("card-title").focus();
}

function makeBlock({label, kind, text}) {
  const block = make("div", "block");
  const box = make("pre", kind === "text" ? "words" : "");
  if (kind === "text") box.textContent = text;
  else box.append(...codeLines(text, kind === "diff"));
  block.append(make("p", "label", label), box);
  return block;
}

function codeLines(text, isDiff) {
  return text.split("\n").map(line => {
    // Every line of a file has a sign or a space in front. The others say where in which file it is.
    const kind = isDiff ? {"+": "added", "-": "removed", " ": ""}[line[0]] ?? "place" : "";
    return make("code", `code-line ${kind}`, line);
  });
}

function closeCard({id}) {
  if (id !== card?.id) return;
  card = null;
  get("card").hidden = true;
  allowPanels();
  get("input").focus();
}

function answer(choice, event) {
  // A click or a key that was meant for something else mustn't agree to a card that has just come up. What counts is
  // when it was pressed: on a busy PC the page may hear of it a second later.
  if (!card || (choice !== "no" && event.timeStamp - card.opened < TOO_SOON)) return;
  ask("answer_card", card.id, choice);
}

function showCardTime() {
  if (!card) return;
  const seconds = Math.max(0, Math.ceil((card.ends - performance.now()) / 1000));
  const time = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  get("card-time").textContent = `No answer in ${time} counts as no`;
}

// What stands below the columns

const MIC = {loading: "Loading", on: "Mic on", off: "Mic off", unavailable: "No mic"};
const MIC_TITLE = {
  loading: "The microphone is getting ready",
  on: "Mic on. Click to switch it off (Ctrl+M).",
  off: "Mic off. Click to switch it on (Ctrl+M).",
  unavailable: "No mic. Click to try again (Ctrl+M).",
};
let countdown = null;
let lineTimer = 0;
let sent = "";
let sentAt = 0;
let wasWriting = false;

function showSwitch(id, state, text, title, drawing) {
  // Only the drawing is seen. The words are for the tooltip and for a screen reader.
  const button = get(id);
  button.dataset.is = state;
  button.querySelector("span").textContent = text;
  button.querySelector("use").setAttribute("href", drawing);
  button.setAttribute("aria-label", text);
  button.title = title;
  button.disabled = state === "loading";
}

function showCountdown() {
  if (!countdown) return;
  const seconds = Math.max(0, Math.ceil((countdown.ends - performance.now()) / 1000));
  const when = countdown.at ? `at ${countdown.at}` : `in ${seconds} ${seconds === 1 ? "second" : "seconds"}`;
  const line = get("countdown").querySelector("p");
  const text = `${countdown.text} ${when}`;
  // A screen reader reads out every change, also one to the same words.
  if (line.textContent !== text) line.textContent = text;
}

function showLine(text) {
  clearTimeout(lineTimer);
  get("line").textContent = text;
  get("line").hidden = !text;
  if (text) lineTimer = setTimeout(showLine, LINE_SHOWN, "");
}

// Files and pictures for the next message. Python has them, and says which there are.

const PIECE = 768 * 1024;
const LARGEST_FILE = 30 * 1024 * 1024;
const arriving = new Set();
let attached = [];
let filesGiven = 0;
let isSendingSoon = false;

function attachFiles(files) {
  for (const file of files) {
    if (file.size > LARGEST_FILE) {
      showLine(`${file.name} has more than 30 MB. Tell Jarvis where it is, and it reads it there.`);
      continue;
    }
    const work = attach(file).finally(() => arriving.delete(work));
    arriving.add(work);
  }
}

async function attach(file) {
  const id = `${Date.now()}-${++filesGiven}`;
  const of = Math.max(1, Math.ceil(file.size / PIECE));
  // A picture that was copied has no name of its own.
  const name = file.name || "picture.png";
  try {
    for (let n = 0; n < of; n++) {
      const data = await inBase64(file.slice(n * PIECE, (n + 1) * PIECE));
      await window.pywebview?.api?.attach(id, name, n, of, data);
    }
  } catch {
    // The drive it was on may be gone. Nobody waits for the rest.
    showLine(`${name} can't be read.`);
    ask("detach", id);
    return;
  }
  // Python says so itself in a moment.
  if (!attached.some(known => known.id === id)) attached.push({id, name, state: "reading"});
}

function inBase64(piece) {
  return new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result.slice(reader.result.indexOf(",") + 1));
    reader.onerror = fail;
    // Of nothing at all, there is nothing behind the comma.
    piece.size ? reader.readAsDataURL(piece) : done("");
  });
}

function showAttached({items}) {
  attached = items;
  get("attached").hidden = !items.length;
  get("attached").replaceChildren(...items.map(({id, name, state}) => {
    const row = make("li");
    row.dataset.state = state;
    const how = {arriving: "on its way", reading: "being read", unread: "Jarvis can't show what is in it, but knows where it is"}[state];
    // The name may have been too long for its place.
    row.title = how ? `${name}: ${how}` : name;
    const remove = makeButton("bare icon", "", () => {
      ask("detach", id);
      get("input").focus();
    });
    remove.append(drawing("i-close"));
    remove.setAttribute("aria-label", `Remove ${name}`);
    row.append(apart(name), remove);
    return row;
  }));
}

function takeFiles(event, transfer) {
  const files = [...transfer?.files ?? []];
  // The box is out of reach while a panel covers the window.
  if (!files.length || get("input").closest("[inert]")) return;
  event.preventDefault();
  attachFiles(files);
  get("input").focus();
}

function send() {
  if (arriving.size) {
    // Once is enough, however often the owner presses Enter meanwhile.
    if (!isSendingSoon) {
      Promise.allSettled(arriving).then(() => {
        isSendingSoon = false;
        send();
      });
    }
    isSendingSoon = true;
    return;
  }
  const {value} = get("input");
  if (!value.trim() && !attached.length) return;
  sent = value;
  sentAt = 0;
  ask("send_text", sent);
}

function emptyInput() {
  // Whatever was typed after what was sent stays, and so does what has come back in front of it since.
  const {value} = get("input");
  const isThere = sent && value.startsWith(sent, sentAt);
  // What a card has asked for never stood in the box.
  if (sent) get("input").value = value.slice(0, sentAt) + (isThere ? value.slice(sentAt + sent.length) : "");
  sent = "";
  sentAt = 0;
  showEnd();
}

function giveBack({text}) {
  const input = get("input");
  const {value, selectionStart, selectionEnd} = input;
  const front = value ? `${text}\n` : text;
  input.value = front + value;
  input.setSelectionRange(selectionStart + front.length, selectionEnd + front.length);
  if (sent) sentAt += front.length;
}

function showNext({text}) {
  get("next").querySelector("span").textContent = text;
  get("next").hidden = !text;
}

// What covers the window: the panel of the first run, and those for the voice and the model

function coverWith(panel, open, first) {
  const wasOpen = !panel.hidden;
  panel.hidden = !open;
  const shown = [...document.querySelectorAll(".panel")].filter(other => !other.hidden);
  const isCovered = shown.length > 0;
  // The others open over the settings, and lead back there.
  const settings = get("settings-panel");
  settings.inert = shown.some(other => other !== settings);
  for (const part of document.querySelectorAll("main, #strip, #drawer")) part.inert = isCovered;
  if (open && !wasOpen) first.focus();
  if (isCovered) closeOverlays();
  if (wasOpen && !open && isCovered && !settings.inert) get("settings-title").focus();
  if (isCovered || !wasOpen) return;
  if (card && !get("input").value) get("card-title").focus();
  else get("input").focus();
}

function showKeyState(what, {open, message, kind}) {
  get(`${what}-status`).textContent = message;
  get(`${what}-status`).dataset.kind = kind;
  get(`${what}-save`).disabled = kind === "busy";
  const input = get(what === "key" ? "key-input" : "voice-key");
  if (kind === "busy" || !open) input.value = "";
}

function showKeyPanel(event) {
  showKeyState("key", event);
  get("key-done").hidden = !event.can_close || event.kind === "busy";
  coverWith(get("key-panel"), event.open, get("key-input"));
}

function saveKey() {
  if (!get("key-save").disabled) ask("save_key", get("key-input").value);
}

let voiceShown = {};
let wantsOtherKey = false;
let hasVoicePanel = false;

function showVoicePanel(event) {
  voiceShown = event;
  if (!event.open || event.kind === "ok") wantsOtherKey = false;
  const needsKey = !event.has_key || wantsOtherKey;
  get("voice-form").hidden = !needsKey;
  get("voice-choice").hidden = needsKey;
  get("voice-hindi").hidden = !event.hindi;
  get("voice-built-in").hidden = !event.has_key;
  get("voice-done").textContent = event.has_key ? "Done" : "Skip for now";
  get("voice-later").hidden = event.has_key;
  showLanguages(event);
  showVoices(event);
  showKeyState("voice", event);
  coverWith(get("voice-panel"), event.open, get(needsKey ? "voice-key" : "voice-title"));
}

const rowsShown = new Map();

function showRows(list, things, makeRow, chosen) {
  // Rows that are still right stay as they are, and keep the focus.
  const rows = JSON.stringify(things);
  if (rows !== rowsShown.get(list)) list.replaceChildren(...things.map(makeRow));
  rowsShown.set(list, rows);
  for (const choice of list.querySelectorAll("input")) choice.checked = choice.value === chosen;
}

function makeChoice(group, id, choose, ...text) {
  const choice = make("input");
  choice.type = "radio";
  choice.name = group;
  choice.value = id;
  choice.addEventListener("change", () => choose(id));
  const words = make("span");
  words.append(...text);
  const label = make("label");
  label.append(choice, words);
  return label;
}

function showVoices({voices, chosen, kind}) {
  showRows(get("voice-list"), voices, makeVoiceRow, chosen);
  for (const listen of get("voice-list").querySelectorAll("button")) listen.disabled = kind === "busy";
}

function showLanguages({language, languages = []}) {
  const list = get("voice-language");
  if (!list.options.length) {
    for (const {group, id, name} of languages) {
      let place = list;
      if (group) {
        place = [...list.querySelectorAll("optgroup")].find(({label}) => label === group) ?? make("optgroup");
        place.label = group;
        list.append(place);
      }
      const row = make("option", "", name);
      row.value = id;
      place.append(row);
    }
    list.addEventListener("change", () => ask("choose_language", list.value));
  }
  list.value = language;
}

function makeVoiceRow({id, name, about}) {
  const choose = chosen => ask("choose_voice", chosen);
  const listen = makeButton("quiet", "Listen", () => ask("hear_voice", id));
  listen.setAttribute("aria-label", `Listen to ${name}`);
  const row = make("div", "voice-row");
  row.append(makeChoice("voice", id, choose, apart(name), " ", make("span", "about", about)), listen);
  return row;
}

function askForOtherKey() {
  wantsOtherKey = true;
  showVoicePanel({...voiceShown, message: "", kind: "info"});
  get("voice-key").focus();
}

function saveVoiceKey() {
  if (!get("voice-save").disabled) ask("save_voice_key", get("voice-key").value);
}

function showNameOn(button, text, what) {
  // The word before the colon already stands beside the button.
  button.textContent = text.replace(/^[^:]+: /, "");
  button.setAttribute("aria-label", text);
  button.title = `${text}. ${what}`;
}

function showVoiceName({text, can_open}) {
  showNameOn(get("voice-name"), text, "Choose Jarvis's voice");
  get("speaks-as").textContent = get("voice-name").textContent;
  hasVoicePanel = can_open;
  allowPanels();
}

function showModelPanel(event) {
  showRows(get("model-list"), event.models, makeModelRow, event.chosen);
  get("model-status").textContent = event.message;
  get("model-status").dataset.kind = event.kind;
  get("model-before").hidden = !event.before;
  get("model-before").textContent = `Go back to ${event.before}`;
  coverWith(get("model-panel"), event.open, get("model-title"));
  // In a low window with a long list, the owner wouldn't see how their choice ended.
  if (["ok", "error"].includes(event.kind)) get("model-status").scrollIntoView({block: "nearest"});
}

function makeModelRow({id, name, about, price}) {
  const choose = chosen => ask("choose_model", chosen);
  const more = [about, price].filter(Boolean).map(text => make("span", "about", text));
  const row = make("div", "model-row");
  row.append(makeChoice("model", id, choose, make("b", "", name), ...more));
  return row;
}

let talksTimer = 0;

function showRecent({items}) {
  get("recent-list").replaceChildren(...items.map(({id, title, when, is_current: isCurrent}) => {
    const button = makeButton("", title, () => ask("open_talk", id));
    button.title = `${title}\n${when}`;
    if (isCurrent) button.setAttribute("aria-current", "true");
    const row = make("li");
    row.append(button);
    return row;
  }));
}

function showTalksPanel(event) {
  const panel = get("talks-panel");
  if (event.open && panel.hidden) get("talks-words").value = "";
  showRows(get("talks-list"), event.items, makeTalkRow);
  get("talks-status").textContent = event.message;
  get("talks-keep").checked = event.keep;
  coverWith(panel, event.open, get("talks-words"));
}

function makeTalkRow({id, title, when, about}) {
  const open = makeButton("open", "", () => ask("open_talk", id));
  open.append(make("b", "", title), make("span", "about", when));
  if (about) open.append(make("span", "about", about));
  const remove = makeButton("bare icon", "", () => ask("delete_talk", id));
  remove.append(drawing("i-close"));
  remove.title = "Move it to the Recycle Bin";
  remove.setAttribute("aria-label", `Delete ${title}`);
  const row = make("li");
  row.append(open, remove);
  return row;
}

function findTalks() {
  // Not at every key: each time all conversations are looked through.
  clearTimeout(talksTimer);
  talksTimer = setTimeout(() => ask("find_talks", get("talks-words").value), 250);
}

function recall({when, turns}) {
  log.append(make("p", "recalled label", `Earlier conversation, ${when}`));
  for (const {who, text, time, spoken, planned} of turns) {
    if (who === "owner") {
      addTurn("you", whoAsks(spoken, planned), time).append(make("p", "said", text));
    } else {
      const turn = addTurn("jarvis", "Jarvis", time);
      new Stretch(turn).show(text);
      addCopy(turn);
    }
  }
  showEnd();
  follow();
}

function allowPanels() {
  // They would cover a card, or the last seconds before the PC shuts down.
  const mustWait = Boolean(card) || Boolean(countdown && !countdown.at);
  get("voice-name").disabled = !hasVoicePanel || mustWait;
  get("model-name").disabled = mustWait;
  get("talks").disabled = mustWait;
  get("recent-all").disabled = mustWait;
  get("settings").disabled = mustWait;
  get("apps").disabled = mustWait;
}

// Events from Python

const actions = {
  state: takeState,
  level: hearVoice,
  room: hearRoom,
  user: ({text, spoken, time, files, planned}) => {
    beginWork();
    const turn = addTurn("you", whoAsks(spoken, planned), time);
    if (text) turn.append(make("p", "said", text));
    if (files) turn.append(make("p", "files", files.join(", ")));
    // For what was typed, that was done when it was sent. It may have waited since.
    if (spoken) showEnd();
  },
  reply_open: ({time}) => {
    reply = {turn: addTurn("jarvis open", "Jarvis", time), stretch: null};
  },
  reply_text: ({text}) => {
    if (reply) (reply.stretch ??= new Stretch(reply.turn)).add(text);
  },
  reply_note: ({text}) => {
    endStretch();
    reply?.turn.append(make("p", "note", text));
  },
  reply_break: endStretch,
  reply_close: event => {
    closeReply(event);
    endWork();
    showReady(event.note);
    foldSteps();
  },
  reply_drop: () => {
    endStretch();
    reply?.turn.remove();
    reply = null;
  },
  sources: addSources,
  problem: event => {
    endWork();
    addProblem(event);
  },
  cleared: () => {
    endStretch();
    reply = null;
    log.replaceChildren();
    Object.assign(work, {began: 0, took: 0});
    showSteps(false);
    showEnd();
    removeReminders();
  },
  notice: showNotice,
  notice_clear: ({id}) => removeNotice(`notice-${id}`),
  reminder: ({id, text}) => addNotice(`reminder-${id}`, "reminder", text),
  step: showStep,
  agents: showAgents,
  card: openCard,
  card_close: closeCard,
  mic: ({state}) => {
    showSwitch("mic", state, MIC[state], MIC_TITLE[state], ["off", "unavailable"].includes(state) ? "#i-mic-off" : "#i-mic");
    body.dataset.ear = state;
    showEar(state);
    sayBriefly();
  },
  voice: ({on}) => {
    if (on) showSwitch("voice", "on", "Voice on", "Voice on. Click to switch it off.", "#i-speaker");
    else showSwitch("voice", "off", "Voice off", "Voice off. Click to switch it on.", "#i-speaker-off");
    get("settings-speaks").checked = on;
  },
  can_stop: ({on}) => {
    get("stop").disabled = !on;
  },
  status: event => {
    for (const place of document.querySelectorAll("[data-value]")) place.textContent = event[place.dataset.value];
    showBattery(event.battery);
  },
  countdown: ({text, seconds, at}) => {
    countdown = {text, at, ends: performance.now() + seconds * 1000};
    get("countdown").classList.toggle("last", !at);
    get("countdown").hidden = false;
    showCountdown();
    allowPanels();
  },
  countdown_close: () => {
    countdown = null;
    get("countdown").hidden = true;
    allowPanels();
  },
  hint: ({text}) => showLine(text),
  copied: showCopied,
  accepted: emptyInput,
  attached: showAttached,
  next: showNext,
  give_back: giveBack,
  key_panel: showKeyPanel,
  voice_used: showVoiceName,
  voice_panel: showVoicePanel,
  model_used: ({text}) => {
    showNameOn(get("model-name"), text, "Choose the model that thinks for Jarvis");
    get("thinks-with").textContent = get("pill-model").textContent = get("model-name").textContent;
  },
  model_panel: showModelPanel,
  talks_panel: showTalksPanel,
  settings: showSettings,
  recent_talks: showRecent,
  recalled: recall,
};

function receive(events) {
  for (const event of events) {
    try {
      if (Object.hasOwn(actions, event.type)) actions[event.type](event);
    } catch (error) {
      // One event that goes wrong mustn't take the others with it.
      reportError(error);
    }
  }
  if (events.some(({type}) => !QUIET.includes(type))) {
    showWork();
    arrange();
  }
  follow();
}

// What the owner does

function connectControls() {
  const clicks = {
    // The second half of a double click would send the same words again if Python hasn't taken them yet.
    send: event => event.detail < 2 && send(),
    stop: () => ask("stop"),
    new: () => ask("new_conversation"),
    mic: () => ask("set_mic", get("mic").dataset.is !== "on"),
    voice: () => ask("set_voice", get("voice").dataset.is !== "on"),
    "card-yes": event => answer("yes", event),
    "card-remember": event => answer(card?.remember, event),
    "card-no": () => answer("no"),
    "countdown-stop": () => ask("stop_power"),
    "key-open": () => ask("open_key_page"),
    "key-save": saveKey,
    "voice-name": () => ask("open_voice_panel"),
    "model-name": () => ask("open_model_panel"),
    "model-before": () => ask("use_model_before"),
    "model-price": () => ask("open_price_page"),
    "model-done": () => ask("close_model_panel"),
    talks: () => ask("open_talks"),
    "recent-all": () => ask("open_talks"),
    attach: () => get("files").click(),
    "talks-done": () => ask("close_talks"),
    "talks-keep": () => ask("keep_talks", get("talks-keep").checked),
    "voice-open": () => ask("open_voice_page", "key"),
    "voice-save": saveVoiceKey,
    "voice-library": () => ask("open_voice_page", "library"),
    "voice-change": askForOtherKey,
    "voice-built-in": () => ask("use_built_in_voice"),
    "voice-done": () => ask("close_voice_panel"),
    large: showLarge,
  };
  for (const id in clicks) get(id).addEventListener("click", clicks[id]);
  // An example only goes into the box. Whether it is sent is for the owner to say.
  const today = EXAMPLES[Math.floor(Date.now() / DAY) % EXAMPLES.length];
  get("examples").append(...today.map(words => makeButton("", words, () => {
    get("input").value = words;
    get("input").focus();
  })));

  get("input").addEventListener("input", () => {
    const {value} = get("input");
    if (value && !wasWriting) ask("expect");
    wasWriting = value !== "";
  });
  get("input").addEventListener("keydown", event => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!event.repeat) send();
  });
  for (const [id, save] of [["key-input", saveKey], ["voice-key", saveVoiceKey]]) {
    get(id).addEventListener("keydown", event => {
      if (event.key === "Enter") save();
    });
  }
  get("talks-words").addEventListener("input", findTalks);
  document.addEventListener("keydown", useShortcut);
  addEventListener("focus", () => { inFrontSince = performance.now(); });
  get("card-body").addEventListener("scroll", showMoreBelow);
  const sizes = new ResizeObserver(follow);
  for (const box of [log, get("steps"), get("card-body")]) sizes.observe(box);

  // The browser would open a file or a link that is dropped here in the place of this page.
  for (const kind of ["dragover", "drop"]) {
    addEventListener(kind, event => {
      event.preventDefault();
      event.dataTransfer.dropEffect = event.dataTransfer.types.includes("Files") ? "copy" : "none";
      if (kind === "drop") takeFiles(event, event.dataTransfer);
    }, true);
  }
  document.addEventListener("paste", event => {
    // What is copied in Word or Excel comes as text and as a picture of it.
    if (!event.clipboardData?.types.includes("text/plain")) takeFiles(event, event.clipboardData);
  });
  get("files").addEventListener("change", () => {
    attachFiles([...get("files").files]);
    // Otherwise the same file couldn't be chosen twice.
    get("files").value = "";
    get("input").focus();
  });
}

function showLarge() {
  const isLarge = body.classList.toggle("large");
  get("large").setAttribute("aria-pressed", isLarge);
  follow();
}

function useShortcut(event) {
  // The first key can't be left out.
  if (!get("key-panel").hidden && get("key-done").hidden) return;
  // From the top down: the settings lie beneath the others.
  for (const [panel, close] of [["key-panel", "close_key_panel"], ["voice-panel", "close_voice_panel"], ["model-panel", "close_model_panel"],
    ["talks-panel", "close_talks"], ["settings-panel", "close_settings"]]) {
    if (get(panel).hidden) continue;
    if (event.key === "Escape") ask(close);
    return;
  }
  const isPlain = !event.ctrlKey && !event.altKey && !event.metaKey;
  const letter = event.ctrlKey && !event.altKey && !event.shiftKey ? event.key.toLowerCase() : "";
  // What lies on top goes first. A card is never closed by chance: for it, Esc is a clear no.
  if (event.key === "Escape") card ? answer("no") : closeTopmost() || ask("stop");
  else if (letter === "n") ask("new_conversation");
  else if (letter === "h" && !get("talks").disabled) ask("open_talks");
  else if (letter === "," && !get("settings").disabled) ask("open_settings");
  else if (letter === " ") speakUp(event);
  else if (letter === "m" && !get("mic").disabled) get("mic").click();
  else if (event.key === "F11") ask("desk", "full_screen");
  else {
    // Whoever types without clicking into the input first means the input. A space presses buttons and scrolls.
    const isWriting = event.target.matches("input:not([type='range'], [type='checkbox']), textarea, select");
    if (isPlain && event.key.length === 1 && event.key !== " " && !isWriting) get("input").focus();
    return;
  }
  event.preventDefault();
}

function connectPython() {
  ask("ready");
  // Started with Windows, Jarvis waits in the taskbar.
  if (document.hidden) ask("desk", "seen", false);
  body.dataset.ready = "1";
}

function start() {
  Object.assign(actions, deskActions);
  drawLevel();
  startDesk();
  connectSettings();
  connectStage();
  takeLook(look());
  connectControls();
  watchStart();
  setInterval(() => {
    showCardTime();
    showCountdown();
    showRunningTimes();
    if (work.began) showWork();
    body.classList.toggle("still", isResting());
  }, 250);
  window.jarvis = Object.freeze({receive});
  addEventListener("pywebviewready", connectPython, {once: true});
}
