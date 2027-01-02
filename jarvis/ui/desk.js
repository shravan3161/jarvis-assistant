// What stands around the conversation. Python sends the values, see desk.py. A click goes back there as ask("desk", ...).
// The names of apps, songs and places, and the headlines, come from strangers. Like everything here, they only become text.

const MOST_HEADLINES = 6;
const NEXT_PAGE_EVERY = 30;
const SAMPLES = 90;
const LEAST_TRAFFIC = 20 * 1024;
const SURE_FOR = 4000;
const SLIDES_EVERY = 120;
const HIGH = 90;
// The processor and the memory warn in two steps.
const [WARM, HOT] = [75, 85];
const FULL_DISK = 90;
const NOTE_SAVED_AFTER = 700;
const MOST_SOON = 3;
const MOST_PIECES = 14;
const SEARCH = "https://www.google.com/search?q=";
// The rings inside the large round buttons: from where to where each goes, and how wide it is
const ORBITS = [
  [[41, 9, 20, 150], [41, 9, 170, 330]], [[42, 7, -50, 50], [42, 7, 70, 170], [42, 7, 190, 290]], [[40, 11, 300, 520], [44, 3, 172, 288]],
  [[42, 8, 0, 74], [42, 8, 90, 164], [42, 8, 180, 254], [42, 8, 270, 344]], [[41, 10, 200, 340], [45, 2, 0, 180], [38, 2, 20, 160]],
  [[42, 7, 45, 135], [42, 7, 225, 315], [44, 2, 145, 215]], [[40, 10, 100, 260], [44, 3, 275, 445]],
];

const TOPICS = {
  top: "Top", world: "World", business: "Business", tech: "Tech", sport: "Sport", films: "Films", science: "Science",
  health: "Health",
};
const FOLDERS = {
  desktop: "Desktop", documents: "Documents", downloads: "Downloads", pictures: "Pictures", music: "Music",
  videos: "Videos",
};
const WINDOWS_PAGES = {
  settings: "All settings", control: "Old control panel", wifi: "Wi-Fi", network: "Network", bluetooth: "Bluetooth",
  display: "Screen", sound: "Sound", battery: "Battery", power: "Power and sleep", storage: "Storage",
  apps: "Installed apps", updates: "Windows Update", look: "Look and background", time: "Date and time",
  privacy: "Privacy", accounts: "Your account", printers: "Printers", keyboard: "Keyboard",
};
const REPEATS = {
  none: "Once", daily: "Every day", weekdays: "Monday to Friday", weekly: "Every week", monthly: "Every month",
  yearly: "Every year",
};
const WHO = {
  remind: {name: "Remind me", ask: "What should Jarvis remind you of?", add: "Add reminder"},
  plan: {name: "Jarvis does it", ask: "What should Jarvis do then?", add: "Plan it"},
};
const SVG = "http://www.w3.org/2000/svg";
const LANGUAGES = {en: "English", hi: "हिन्दी"};

const places = new Map();
const rings = {};
const icons = new Map();
const iconsAsked = new Set();
const traffic = {down: [], up: []};
let shownMonth = firstOfMonth(new Date());
let shownDay = "";
let onSince = 0;
let reminders = [];
let soonShown = "";
let chosen = {links: [], favourites: [], topic: "top", language: "en", has_apps: false};
let news = [];
let newsPage = 0;
let newsWait = 0;
let song = null;
let report = null;
let savedNote = "";
let noteTimer = 0;
let apps = null;
let pop = null;
let launcherTab = "";

function put(name, text) {
  for (const place of places.get(name) ?? []) if (place.textContent !== text) place.textContent = text;
}

function hasCome(...ids) {
  for (const id of ids) get(id).classList.remove("waits");
}

// Drawing. Angles are in degrees from the top, clockwise.

function shape(parent, tag, attributes, className) {
  const drawn = document.createElementNS(SVG, tag);
  for (const name in attributes) drawn.setAttribute(name, attributes[name]);
  if (className) drawn.setAttribute("class", className);
  parent.append(drawn);
  return drawn;
}

function place(radius, angle) {
  const turn = (angle - 90) * Math.PI / 180;
  return [radius * Math.cos(turn), radius * Math.sin(turn)];
}

function point(radius, angle) {
  return place(radius, angle).map(part => part.toFixed(2)).join(" ");
}

function arc(radius, from, to) {
  // With to before from, it runs back.
  return `M${point(radius, from)}A${radius} ${radius} 0 ${Math.abs(to - from) > 180 ? 1 : 0} ${to > from ? 1 : 0} ${point(radius, to)}`;
}

function ring(parent, radius, width, from, to, kind) {
  return shape(parent, "path", {d: arc(radius, from, to), "stroke-width": width}, kind);
}

function circle(parent, radius, width, kind) {
  return shape(parent, "circle", {r: radius, "stroke-width": width}, kind);
}

function drawing(name) {
  const picture = document.createElementNS(SVG, "svg");
  picture.setAttribute("aria-hidden", "true");
  shape(picture, "use", {href: `#${name}`});
  return picture;
}

function ofBytes(bytes) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let unit = 0;
  while (bytes >= 1000 && unit < units.length - 1) {
    bytes /= 1024;
    unit++;
  }
  return `${bytes >= 100 || !unit ? Math.round(bytes) : bytes.toFixed(1)} ${units[unit]}`;
}

function twoDigits(number) {
  return String(number).padStart(2, "0");
}

function clockTime(date) {
  return `${twoDigits(date.getHours())}:${twoDigits(date.getMinutes())}`;
}

function minutesAndSeconds(seconds) {
  const [hours, minutes] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60];
  return `${hours ? `${hours}:${twoDigits(minutes)}` : minutes}:${twoDigits(Math.floor(seconds % 60))}`;
}

function dayKey(date) {
  return `${date.getFullYear()}-${twoDigits(date.getMonth() + 1)}-${twoDigits(date.getDate())}`;
}

function firstOfMonth(date) {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

function inWords(date, how) {
  return date.toLocaleDateString("en-GB", how);
}

function askTwice(button, action) {
  // The second click within four seconds means it.
  const text = button.textContent;
  let timer = 0;
  button.addEventListener("click", () => {
    if (timer) {
      clearTimeout(timer);
      timer = 0;
      button.textContent = text;
      button.classList.remove("sure");
      action();
      return;
    }
    button.textContent = "Sure?";
    button.classList.add("sure");
    timer = setTimeout(() => {
      timer = 0;
      button.textContent = text;
      button.classList.remove("sure");
    }, SURE_FOR);
  });
  return button;
}

// Round gauges

function dial(id) {
  const picture = document.createElementNS(SVG, "svg");
  picture.setAttribute("viewBox", "-60 -60 120 120");
  picture.setAttribute("aria-hidden", "true");
  get(id).prepend(picture);
  return picture;
}

function gauge(picture, radius, width, from, to, kind = "") {
  const d = arc(radius, from, to);
  shape(picture, "path", {d, "stroke-width": width}, "track");
  return shape(picture, "path", {d, "stroke-width": width, pathLength: 100, "stroke-dasharray": "0 101"}, `value ${kind}`);
}

function fill(ring, percent) {
  ring.setAttribute("stroke-dasharray", `${Math.max(0, Math.min(100, percent))} 101`);
}

function drawDials() {
  const date = dial("date");
  circle(date, 57, 3.4, "solid-ring glows");
  circle(date, 45.5, 1.3, "solid-ring");
  // The seconds run round the edge. Below the number: how much of the day is over.
  rings.seconds = gauge(date, 50.5, 5.4, 0, 359.9);
  rings.day = gauge(date, 38.5, 1.8, 250, 110, "second");

  const energy = dial("energy");
  circle(energy, 57.5, 3, "solid-ring glows");
  ring(energy, 50, 8, 0, 359.9, "low-ring");
  ring(energy, 50, 8, 205, 330, "mid-ring");
  rings.battery = gauge(energy, 42, 5, 0, 359.9);

  const menu = dial("menu");
  ring(menu, 52, 8, 0, 142, "solid-ring glows");
  ring(menu, 52, 8, 162, 300, "solid-ring glows");

  const net = dial("net");
  ring(net, 58, 2.6, -90, 175, "solid-ring glows");
  ring(net, 53, 2.2, -90, 90, "solid-ring");
  for (const [from, to] of [[-84, -40], [-34, 28], [40, 96], [118, 150], [176, 236], [246, 268]]) ring(net, 47.6, 5.6, from, to, "low-ring");
  ring(net, 47.6, 5.6, 100, 114, "mid-ring");
  rings.up = gauge(net, 41, 4, -90, 90);
  rings.down = gauge(net, 41, 4, 268, 92);

  const sky = dial("sky");
  circle(sky, 56, 4.6, "solid-ring glows");
  rings.humidity = gauge(sky, 46.5, 6, 0, 359.9);
  rings.rain = gauge(sky, 50.5, 1.8, 0, 359.9, "second");
}

function orbit(pieces) {
  // The rings of a large round button
  const picture = document.createElementNS(SVG, "svg");
  picture.setAttribute("viewBox", "-60 -60 120 120");
  picture.setAttribute("class", "orbit");
  picture.setAttribute("aria-hidden", "true");
  circle(picture, 56, 5, "solid-ring");
  const inside = shape(picture, "g", {});
  for (const [radius, width, from, to] of pieces) ring(inside, radius, width, from, to, "mid-ring");
  return picture;
}

function showGauges({cpu, memory, swap, net, battery, on_for, address, card: way, programs}) {
  hasCome("system", "energy", "net", "traffic");
  put("cpu", `${cpu}%`);
  put("ram", `${memory.percent}%`);
  put("swap", `${swap.percent}%`);
  showLoad("cpu", cpu);
  showLoad("ram", memory.percent);
  showLoad("swap", swap.percent);
  const running = programs ? `, ${programs} programs are running` : "";
  get("cpu").setAttribute("aria-label", `Processor ${cpu}%${running}. What is using it`);
  get("cpu").title = `What is using the processor${running}`;
  get("ram").setAttribute("aria-label", `Memory ${memory.used} of ${memory.total} GB. What is using it`);
  get("ram").title = `${memory.used} of ${memory.total} GB in use. What is using it`;
  get("swap").title = `Memory on the disk: ${swap.used} of ${swap.total} GB in use`;
  const percent = battery ? battery.percent : 100;
  put("battery", battery ? `${percent}%` : "MAINS");
  get("energy").style.setProperty("--at", `${percent}%`);
  get("energy").classList.toggle("mains", !battery);
  fill(rings.battery, percent);
  rings.battery.classList.toggle("high", Boolean(battery) && !battery.charging && percent <= 20);
  const left = battery?.minutes;
  const lasts = left ? `${Math.floor(left / 60)}:${twoDigits(left % 60)} left` : "On battery";
  put("charging", battery ? (battery.charging ? "Charging" : lasts) : "No battery");
  onSince = Date.now() - on_for * 1000;
  put("address", address || (address === "" ? "Offline" : ""));
  put("card", way ?? "");
  get("net").title = `${way ? `${way}, ${address}. ` : ""}Network settings of Windows`;
  showTraffic(net);
}

function showLoad(id, percent) {
  const line = get(id);
  line.style.setProperty("--at", `${percent}%`);
  const warns = id === "cpu" || id === "ram";
  line.classList.toggle("high", percent >= (warns ? WARM : HIGH));
  line.classList.toggle("critical", warns && percent >= HOT);
}

function partOfMost(values, least) {
  // How the newest value stands against the highest of the last minute and a half
  return values.at(-1) / Math.max(least, ...values);
}

function remember(values, value) {
  values.push(value);
  if (values.length > SAMPLES) values.shift();
}

function showTraffic(net) {
  for (const way of ["down", "up"]) {
    remember(traffic[way], net[way]);
    const part = partOfMost(traffic[way], LEAST_TRAFFIC);
    put(way, `${ofBytes(net[way])}/s`);
    put(`all-${way}`, ofBytes(net[`all_${way}`]));
    fill(rings[way], part * 100);
    drawGraph(document.querySelector(`[data-graph="${way}"]`), traffic[way]);
  }
}

function drawGraph(canvas, values) {
  const width = Math.round(canvas.clientWidth * devicePixelRatio);
  const height = Math.round(canvas.clientHeight * devicePixelRatio);
  if (!width || !height) return;
  if (canvas.width !== width || canvas.height !== height) [canvas.width, canvas.height] = [width, height];
  const brush = canvas.getContext("2d");
  const colours = getComputedStyle(root);
  brush.globalAlpha = 1;
  brush.clearRect(0, 0, width, height);
  // Little traffic stays little to look at.
  const most = Math.max(LEAST_TRAFFIC, ...values);
  const step = width / (SAMPLES - 1);
  brush.beginPath();
  values.forEach((value, n) => brush.lineTo(width - (values.length - 1 - n) * step, height - 1 - value / most * (height - 4)));
  brush.lineJoin = "round";
  brush.lineWidth = 1.3 * devicePixelRatio;
  brush.strokeStyle = colours.getPropertyValue("--neon");
  brush.stroke();
  brush.lineTo(width, height);
  brush.lineTo(width - (values.length - 1) * step, height);
  brush.globalAlpha = .28;
  brush.fillStyle = colours.getPropertyValue("--neon");
  brush.fill();
}

// The day

function tick() {
  const now = new Date();
  put("time", clockTime(now));
  put("seconds", twoDigits(now.getSeconds()));
  const ofDay = (now.getHours() * 60 + now.getMinutes()) / 1440;
  fill(rings.day, ofDay * 100);
  fill(rings.seconds, now.getSeconds() / 60 * 100);
  if (shownDay !== dayKey(now)) {
    const isOnThisMonth = !shownDay || shownDay.startsWith(dayKey(shownMonth).slice(0, 7));
    shownDay = dayKey(now);
    put("month", inWords(now, {month: "long"}));
    put("day", String(now.getDate()));
    put("weekday", inWords(now, {weekday: "long"}));
    put("today", now.toLocaleDateString("en-US", {weekday: "short", month: "short", day: "numeric"}));
    if (isOnThisMonth) shownMonth = firstOfMonth(now);
    drawMonth();
  }
  if (onSince) {
    const minutes = Math.floor((now - onSince) / 60000);
    const [days, hours] = [Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24];
    put("uptime", days ? `${days} d ${hours} h` : `${hours} h ${minutes % 60} m`);
  }
  showNextReminder(now);
  showSongTime();
  if (!document.hidden && ++newsWait >= NEXT_PAGE_EVERY && !get("news").matches(":hover, :focus-within")) turnNews(newsPage + 1);
  pop?.tick?.(now);
  setTimeout(tick, 1000 - Date.now() % 1000);
}

function drawMonth() {
  // The days stay the same elements for as long as their month is shown, because one of them may have the focus.
  const list = get("days");
  const month = dayKey(shownMonth).slice(0, 7);
  const now = new Date();
  if (list.dataset.month !== month) {
    list.dataset.month = month;
    get("month-name").textContent = inWords(shownMonth, {month: "long", year: "numeric"});
    const days = new Date(shownMonth.getFullYear(), shownMonth.getMonth() + 1, 0).getDate();
    // One stop for the Tab key. From there the arrow keys go from day to day.
    const stop = dayKey(now).startsWith(month) ? now.getDate() : 1;
    list.replaceChildren(...Array.from({length: days}, (_, n) => {
      const button = makeButton("", twoDigits(n + 1), () => openDay(dayOfMonth(n + 1), button));
      button.tabIndex = n + 1 === stop ? 0 : -1;
      const item = make("li");
      item.append(button);
      return item;
    }));
  }
  [...list.children].forEach((item, n) => {
    const day = dayOfMonth(n + 1);
    const count = remindersOn(day).length;
    const words = count ? `, ${count} ${count === 1 ? "reminder" : "reminders"}` : "";
    const button = item.firstChild;
    button.title = inWords(day, {weekday: "long", day: "numeric", month: "long"}) + words;
    button.setAttribute("aria-label", button.title);
    item.classList.toggle("today", dayKey(day) === dayKey(now));
    item.classList.toggle("rest", [0, 6].includes(day.getDay()));
    item.classList.toggle("busy", count > 0);
  });
}

function dayOfMonth(number) {
  return new Date(shownMonth.getFullYear(), shownMonth.getMonth(), number);
}

function walkDays(event) {
  const days = [...get("days").querySelectorAll("button")];
  const at = days.indexOf(event.target);
  const to = {ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: days.length - 1}[event.key];
  if (!days[to]) return;
  event.preventDefault();
  days[at].tabIndex = -1;
  days[to].tabIndex = 0;
  days[to].focus();
}

function moveMonth(by) {
  shownMonth = new Date(shownMonth.getFullYear(), shownMonth.getMonth() + by, 1);
  drawMonth();
}

// Reminders

function isOn({due, repeat}, day) {
  const first = new Date(due);
  if (dayKey(day) < dayKey(first)) return false;
  const lastOfMonth = new Date(day.getFullYear(), day.getMonth() + 1, 0).getDate();
  // The 31st of a shorter month is its last day.
  const isSameDate = day.getDate() === Math.min(first.getDate(), lastOfMonth);
  return {
    none: dayKey(day) === dayKey(first),
    daily: true,
    weekdays: ![0, 6].includes(day.getDay()),
    weekly: day.getDay() === first.getDay(),
    monthly: isSameDate,
    yearly: isSameDate && day.getMonth() === first.getMonth(),
  }[repeat] ?? false;
}

function remindersOn(day) {
  return reminders.filter(reminder => isOn(reminder, day));
}

function showReminders({items}) {
  reminders = items.toSorted((one, other) => one.due.localeCompare(other.due));
  drawMonth();
  showNextReminder(new Date());
  pop?.update?.();
}

function showSoon(now) {
  const soon = reminders.filter(({due}) => new Date(due) > now).slice(0, MOST_SOON);
  // It is asked every second, and changes a few times a day.
  const shown = JSON.stringify([dayKey(now), soon]);
  if (shown === soonShown) return;
  soonShown = shown;
  get("soon").replaceChildren(...(soon.length ? soon.map(({due, text}) => {
    const when = new Date(due);
    const day = dayKey(when) === dayKey(now) ? "" : `${inWords(when, {weekday: "short"})} `;
    const row = make("li");
    row.append(make("b", "", day + clockTime(when)), make("span", "", text));
    row.title = text;
    return row;
  }) : [make("li", "faint", "No reminders")]));
}

function showNextReminder(now) {
  showSoon(now);
  const next = reminders.find(({due}) => new Date(due) > now);
  if (!next) {
    put("next", "No reminders");
    get("next-up").title = "";
    return;
  }
  const due = new Date(next.due);
  const seconds = Math.ceil((due - now) / 1000);
  const isToday = dayKey(due) === dayKey(now);
  const words = `${isToday ? "" : `${inWords(due, {weekday: "short", day: "numeric", month: "short"})}, `}${clockTime(due)} ${next.text}`;
  put("next", words);
  get("next-up").title = words;
}

function reminderRow({id, text, due, repeat, job}, day) {
  const row = make("li");
  const words = make("span", "", text);
  const when = new Date(due);
  const date = day ? "" : inWords(when, {weekday: "short", day: "numeric", month: "short"});
  const details = [date, repeat === "none" ? "" : REPEATS[repeat], job ? WHO.plan.name : ""];
  if (details.some(Boolean)) words.append(make("small", "", details.filter(Boolean).join(", ")));
  row.append(make("b", "", clockTime(when)), words, askTwice(makeButton("", "Delete", () => {}), () => ask("desk", "unremind", id)));
  return row;
}

function openDay(day, trigger) {
  const list = make("ul");
  const isPast = dayKey(day) < dayKey(new Date());
  const update = () => {
    const rows = remindersOn(day).map(reminder => reminderRow(reminder, day));
    list.replaceChildren(...(rows.length ? rows : [make("li", "faint", isPast ? "Nothing is left of that day." : "No reminders on this day.")]));
  };
  update();
  const parts = [list];
  if (!isPast) {
    const text = make("input");
    text.placeholder = WHO.remind.ask;
    text.maxLength = 200;
    text.setAttribute("aria-label", "What");
    const time = make("input", "half");
    time.type = "time";
    time.value = "09:00";
    if (dayKey(day) === dayKey(new Date())) time.value = clockTime(new Date(Date.now() + 3600000));
    time.setAttribute("aria-label", "Time");
    const repeat = make("select", "half");
    repeat.setAttribute("aria-label", "How often");
    for (const [value, words] of Object.entries(REPEATS)) repeat.append(new Option(words, value));
    const who = make("select");
    who.setAttribute("aria-label", "Who does it");
    for (const [value, {name}] of Object.entries(WHO)) who.append(new Option(name, value));
    const form = makeForm([text, who, time, repeat], WHO.remind.add, () => {
      if (!text.value.trim() || !time.value) return;
      ask("desk", who.value, text.value, `${dayKey(day)}T${time.value}`, repeat.value);
      text.value = "";
    });
    who.addEventListener("change", () => {
      text.placeholder = WHO[who.value].ask;
      form.querySelector("button").textContent = WHO[who.value].add;
    });
    parts.push(form);
  }
  openPop(inWords(day, {weekday: "long", day: "numeric", month: "long"}), trigger, parts, {update});
}

function makeForm(fields, label, action, className = "") {
  const form = make("form");
  const button = make("button", `main ${className}`, label);
  button.type = "submit";
  form.append(...fields, button);
  form.addEventListener("submit", event => {
    event.preventDefault();
    action();
  });
  return form;
}

// Drives, bin, sound

function showDisks({items}) {
  hasCome("drives");
  get("drives").replaceChildren(...items.map(({drive, name, free, total}) => {
    const used = total ? 100 - free / total * 100 : 0;
    const row = makeButton("", "", () => ask("desk", "drive", drive));
    const line = (words, value) => {
      const text = make("p");
      text.append(make("span", "", words), make("span", "", value));
      return text;
    };
    const bar = make("div", used >= FULL_DISK ? "bar high" : "bar");
    const inside = make("i");
    inside.style.width = `${used * .58}%`;
    bar.append(inside);
    row.append(line("Total:", ofBytes(total)), make("b", "", drive[0]), bar, line("Free:", ofBytes(free)));
    row.title = `${drive} ${name}: ${ofBytes(total - free)} of ${ofBytes(total)} in use. Open it`;
    row.setAttribute("aria-label", row.title);
    return row;
  }));
}

function ofMegabytes(size) {
  return size >= 1000 ? `${(size / 1024).toFixed(1)} GB` : `${size} MB`;
}

function showBin({items, bytes}) {
  hasCome("bin");
  put("bin", `${items.toLocaleString("en")} ${items === 1 ? "item" : "items"}\n${ofBytes(bytes)}`);
  get("bin-empty").disabled = !items;
}

function showSound({volume, muted}) {
  hasCome("rail");
  showSlider("volume", volume, muted ? "Off" : `${volume}`);
  get("mute").disabled = volume === null;
  get("mute").setAttribute("aria-pressed", muted);
  get("mute").querySelector("use").setAttribute("href", muted ? "#i-quiet" : "#i-speaker");
}

function showBrightness({percent}) {
  showSlider("brightness", percent, `${percent}`);
}

function showSlider(id, percent, words) {
  const slider = get(id);
  slider.disabled = percent === null;
  if (percent === null) slider.dataset.sliding = "";
  // In the owner's hand it shows what they choose, not what Windows said a moment ago.
  if (isSliding(slider)) return;
  if (percent !== null) slideTo(slider, percent);
  put(id, percent === null ? "--" : words);
}

function slideTo(slider, percent) {
  slider.value = percent;
  slider.style.setProperty("--at", `${percent}%`);
}

function isSliding(slider) {
  return slider.dataset.sliding === "1";
}

function connectSlider(id, isSlow) {
  // While the mouse holds it, the sound follows. Brightness takes Windows a moment, so it waits for the end.
  const slider = get(id);
  let sentAt = 0;
  const tell = () => ask("desk", id, Number(slider.value));
  slider.addEventListener("input", () => {
    slider.dataset.sliding = "1";
    slideTo(slider, slider.value);
    put(id, slider.value);
    if (isSlow || performance.now() - sentAt < SLIDES_EVERY) return;
    sentAt = performance.now();
    tell();
  });
  const finish = () => {
    if (!isSliding(slider)) return;
    slider.dataset.sliding = "";
    tell();
  };
  // Let go where it was taken, there is no "change".
  for (const end of ["change", "pointerup", "pointercancel", "blur"]) slider.addEventListener(end, finish);
}

// Pictures

function showPicture({picture: data, name, number, count, kind, runs}) {
  hasCome("frame");
  const image = get("picture").querySelector("img");
  image.hidden = !data;
  if (data) image.src = data;
  const words = {wallpaper: "Your wallpaper", own: name}[kind] ?? "No pictures yet";
  put("picture", words);
  get("frame").querySelector(".label").title = words;
  put("picture-number", kind === "own" ? `${number} / ${count}` : "");
  get("picture").setAttribute("aria-label", `${words}. Open this picture`);
  get("picture").disabled = !data;
  const run = document.querySelector('[data-picture="run"]');
  run.setAttribute("aria-pressed", runs);
  run.querySelector("use").setAttribute("href", runs ? "#i-pause" : "#i-play");
}

// The notepad. It is kept while it is being written.

function showNotes({text}) {
  const note = get("note");
  hasCome("notes");
  // Jarvis may add a line while the owner is writing. Then both stay, and the next letter goes to the same place as before.
  if (document.activeElement === note && text.startsWith(savedNote)) {
    note.setRangeText(text.slice(savedNote.length), note.value.length, note.value.length);
  } else if (!noteTimer) note.value = text;
  savedNote = text;
}

function writeNote() {
  clearTimeout(noteTimer);
  noteTimer = setTimeout(saveNote, NOTE_SAVED_AFTER);
  put("note-state", "Writing");
}

function saveNote() {
  if (!noteTimer) return;
  clearTimeout(noteTimer);
  noteTimer = 0;
  savedNote = get("note").value;
  ask("desk", "note", savedNote);
  put("note-state", "Saved");
}

// Music

function showPlaying(event) {
  hasCome("player");
  song = event.title ? {...event, seen: performance.now()} : null;
  put("song", song ? song.title : "Nothing is playing");
  put("artist", song ? song.artist : "");
  put("player", `${song?.on ? "Now playing" : "Paused"}${song?.app ? ` on ${song.app}` : ""}`);
  showPlayer(song);
  get("player").title = song ? [song.title, song.artist, song.app].filter(Boolean).join(", ") : "";
  document.querySelector('[data-media="play_pause"] use').setAttribute("href", song?.on ? "#i-pause" : "#i-play");
  showSongTime();
}

function showSongTime() {
  const isKnown = Boolean(song?.length);
  const at = isKnown ? Math.min(song.length, song.at + (song.on ? secondsSince(song) * (song.speed ?? 1) : 0)) : 0;
  // There is little room beside the buttons, so of a film only the rest is told.
  const isLong = isKnown && song.length >= 3600;
  put("song-time", !isKnown ? "" : isLong ? `\u2212${minutesAndSeconds(song.length - at)}` : `${minutesAndSeconds(at)} / ${minutesAndSeconds(song.length)}`);
  document.querySelector("#player .track i").style.width = isKnown ? `${at / song.length * 100}%` : "0";
}

function secondsSince({as_of, seen}) {
  // Some apps never write down when it was that their song stood there.
  return as_of ? Math.max(0, Date.now() / 1000 - as_of) : (performance.now() - seen) / 1000;
}

// The weather

function showWeather(event) {
  hasCome("weather");
  report = event;
  get("city").textContent = event.city;
  get("city").title = `${event.city}, ${event.region}. Change the city`;
  put("weather-time", `Updated ${event.as_of}`);
  put("degrees", `${event.temperature}°`);
  get("sky").classList.toggle("long", `${event.temperature}`.length > 2);
  put("sky", event.words);
  get("sky").querySelector(".sign").replaceWith(skySign(event));
  fill(rings.humidity, event.humidity);
  fill(rings.rain, event.rain_chance ?? 0);
  get("sky").title = `Humidity ${event.humidity}%, chance of rain ${event.rain_chance ?? 0}%. The next days`;
  get("sky").setAttribute("aria-label", `${event.temperature} degrees, ${event.words}. The weather of the next days`);
  pop?.update?.();
}

function skySign({sky, is_day: isDay, moon: age}) {
  const isMoon = !isDay && ["clear", "partly"].includes(sky);
  const sign = isMoon ? moon(age) : drawing(`s-${sky}`);
  sign.setAttribute("class", "sign");
  return sign;
}

function openWeather(trigger) {
  const details = make("dl", "details");
  const forecast = make("ul", "forecast");
  const update = () => {
    if (!report) return;
    const rows = [
      ["Humidity", `${report.humidity}%`], ["Feels like", `${report.feels}°`], ["Rain", `${report.rain_chance ?? 0}%`],
      ["Visibility", report.sight === null ? "--" : `${report.sight} km`], ["Wind", `${report.wind} km/h ${report.wind_from}`],
      ["UV index", String(report.uv ?? "--")], ["Sunrise", report.sunrise], ["Sunset", report.sunset], ["Moon", report.moon_words],
    ];
    details.replaceChildren(...rows.map(([name, value]) => {
      const row = make("div");
      row.append(make("dt", "", name), make("dd", "", value));
      return row;
    }));
    forecast.replaceChildren(...report.days.slice(1).map(day => {
      const row = make("li");
      const words = make("span", "", day.name);
      words.append(make("small", "", day.words));
      const degrees = make("span", "", `${day.high}° / ${day.low}°`);
      if (day.rain_chance >= 10) degrees.append(make("small", "drops", `Rain ${day.rain_chance}%`));
      row.append(drawing(`s-${day.sky}`), words, degrees);
      row.title = `${day.date}: ${day.words}, ${day.rain_chance ?? 0}% chance of rain`;
      return row;
    }));
  };
  update();
  const parts = report ? [details, forecast] : [make("p", "faint", "There is no weather yet.")];
  openPop(report ? `${report.city}, ${report.words.toLowerCase()}` : "Weather", trigger, parts, {update});
}

function moon(age) {
  // The lit part between its bright edge and the shadow, which is half an ellipse
  const picture = document.createElementNS(SVG, "svg");
  picture.setAttribute("viewBox", "-24 -17 48 34");
  picture.setAttribute("aria-hidden", "true");
  const isGrowing = age < .5;
  const width = Math.cos(age * 2 * Math.PI) * 14;
  const edge = `M0 -14A14 14 0 0 ${isGrowing ? 1 : 0} 0 14`;
  const shadow = `A${Math.abs(width).toFixed(2)} 14 0 0 ${(width > 0) === isGrowing ? 0 : 1} 0 -14Z`;
  shape(picture, "circle", {r: 14}, "moon-dark");
  shape(picture, "path", {d: edge + shadow, fill: "url(#moonlight)"});
  for (const [cx, cy, r] of [[-4, -5, 2.6], [4, 2, 3.2], [-5, 6, 1.8], [6, -7, 1.5]]) {
    shape(picture, "circle", {cx, cy, r}, "moon-spot");
  }
  return picture;
}

function showNoWeather({city, region, text}) {
  // What was there before stays, with its time.
  hasCome("weather");
  get("city").textContent = city;
  get("city").title = `${city}, ${region}. Change the city`;
  if (!report) put("sky", "No weather yet");
  put("weather-time", text);
}

// The news

function showChoices(event) {
  const isOther = event.topic !== chosen.topic || event.language !== chosen.language;
  chosen = event;
  showLook(event);
  showColour();
  get("split-screen").checked = get("settings-split").checked = event.split_screen !== false;
  get("topic").textContent = TOPICS[event.topic];
  get("headlines").lang = event.language;
  if (isOther) showNoHeadlines("Getting the news");
  get("links").querySelector("ul").replaceChildren(...event.links.map(({name, url}) => {
    const button = makeButton("", "", () => ask("open_link", url));
    button.append(make("span", "", name));
    button.title = `${name}\n${url}`;
    const item = make("li");
    item.append(button);
    return item;
  }));
  showFavourites();
  if (launcherTab === "programs") drawLauncher();
  pop?.update?.();
}

function openTopics(trigger) {
  // The buttons stay the same elements, because one of them may have the focus.
  const buttons = new Map();
  const makeList = (kind, names) => {
    const list = make("ul", "topics");
    list.append(...Object.entries(names).map(([id, name]) => {
      const button = makeButton("", name, () => {
        const {topic, language} = {...chosen, [kind]: id};
        ask("desk", "news", topic, language);
      });
      buttons.set(button, () => chosen[kind] === id);
      const item = make("li");
      item.append(button);
      return item;
    }));
    return list;
  };
  const parts = [makeList("topic", TOPICS), make("p", "label", "Language"), makeList("language", LANGUAGES)];
  const update = () => buttons.forEach((isChosen, button) => button.setAttribute("aria-pressed", isChosen()));
  update();
  openPop("News", trigger, parts, {update});
}

function showNews({topic, language, items}) {
  if (topic !== chosen.topic || language !== chosen.language) return;
  news = items;
  if (!items.length) showNoHeadlines("There is no news here.");
  else turnNews(0);
}

function showNoNews({topic, language, text}) {
  if (topic === chosen.topic && language === chosen.language && !news.length) showNoHeadlines(text);
}

function showNoHeadlines(text) {
  news = [];
  get("headlines").replaceChildren(make("li", "empty", text));
  get("pages").replaceChildren();
}

function turnNews(page) {
  newsWait = 0;
  // As many as there is room for. Each has two lines, its source and a little padding, see desk.css.
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
  const height = (Math.max(12, 1.25 * rem) * 2 + Math.max(10, 1.05 * rem)) * 1.3 + .5 * rem;
  const count = Math.max(2, Math.min(MOST_HEADLINES, Math.floor(get("headlines").clientHeight / height)));
  const pages = Math.ceil(news.length / count);
  if (!pages) return;
  newsPage = page % pages;
  const first = newsPage * count;
  get("headlines").replaceChildren(...news.slice(first, first + count).map(({title, source, url, at}, n) => {
    const button = makeButton("", "", () => ask("open_link", url));
    const words = make("span", "title");
    // "Open number five": it counts on from page to page, as Jarvis does.
    words.append(make("b", "", `${first + n + 1}. `), apart(title));
    const small = make("small");
    small.append(apart([source, at ? ago(at) : ""].filter(Boolean).join(", ")));
    button.append(words, small);
    button.title = `${words.textContent}\n${small.textContent}`;
    const item = make("li");
    item.append(button);
    return item;
  }));
  get("pages").replaceChildren(...Array.from({length: pages}, (_, n) => {
    const button = makeButton("", "", () => turnNews(n));
    button.setAttribute("aria-label", `Page ${n + 1} of ${pages}`);
    button.setAttribute("aria-current", n === newsPage);
    return button;
  }));
}

function ago(seconds) {
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - seconds) / 60));
  if (minutes < 60) return `${minutes} min ago`;
  return minutes < 1440 ? `${Math.round(minutes / 60)} h ago` : `${Math.round(minutes / 1440)} d ago`;
}

// Apps

function appIcon(id) {
  const box = make("span", "icon-of");
  box.dataset.icon = id;
  if (icons.has(id)) box.append(picture(icons.get(id)));
  return box;
}

function picture(data) {
  const image = make("img");
  image.src = data;
  image.alt = "";
  return image;
}

function askForIcons(ids) {
  const wanted = ids.filter(id => !iconsAsked.has(id));
  for (const id of wanted) iconsAsked.add(id);
  for (let at = 0; at < wanted.length; at += 40) ask("desk", "icons", wanted.slice(at, at + 40));
}

function showIcon({id, picture: data}) {
  icons.set(id, data);
  for (const box of document.querySelectorAll(".icon-of")) {
    if (box.dataset.icon === id) box.replaceChildren(picture(data));
  }
}

// What is too long for the dock. What opens is still the app itself.
const SHORT_NAMES = {"Visual Studio Code": "VS Code"};

function showFavourites() {
  // The way to talk stands in the middle, all apps at the end.
  const apps = chosen.favourites.map(({id, name}, n) => {
    // The maker's name says nothing here, and would leave no room for what does.
    const short = SHORT_NAMES[name] ?? name.replace(/^(Microsoft Office|Microsoft|Google|Adobe) (?=\S)/, "");
    return dockItem(`Open ${name}`, short, appIcon(id), ORBITS[n], () => {
      closeOverlays();
      ask("desk", "open_app", id);
    });
  });
  const talkTo = dockItem("Click and talk (Ctrl+Space)", "Talk", drawing("i-mic"), [[42, 6, 10, 80], [42, 6, 100, 170], [42, 6, 190, 260], [42, 6, 280, 350]], speakUp);
  talkTo.className = "talk";
  apps.splice(Math.ceil(apps.length / 2), 0, talkTo);
  apps.push(dockItem("All apps", "All apps", drawing("i-apps"), [[42, 6, -80, 80], [42, 6, 100, 260]], () => toggleLauncher("programs")));
  get("favourites").replaceChildren(...apps);
  askForIcons(chosen.favourites.map(({id}) => id));
}

function dockItem(title, name, sign, pieces, action) {
  const button = makeButton("", "", action);
  button.append(orbit(pieces), sign, make("span", "name", name));
  button.title = title;
  const item = make("li");
  item.append(button);
  return item;
}

function toggleLauncher(tab) {
  launcherTab === tab ? closeLauncher() : openLauncher(tab);
}

function showApps({items}) {
  apps = items;
  if (launcherTab === "programs") drawLauncher();
}

const iconWatcher = new IntersectionObserver(entries => {
  const seen = entries.filter(entry => entry.isIntersecting).map(entry => entry.target);
  for (const row of seen) iconWatcher.unobserve(row);
  askForIcons(seen.map(row => row.dataset.app));
});

function openLauncher(tab) {
  if (card) return;
  closePop();
  const wasClosed = get("launcher").hidden;
  launcherTab = tab;
  get("launcher").hidden = false;
  get("launcher-search").value = "";
  // Asked anew every time, because apps come and go.
  if (tab === "programs") ask("desk", "apps");
  drawLauncher();
  if (wasClosed) get("launcher-search").focus();
}

function closeLauncher() {
  if (get("launcher").hidden) return false;
  get("launcher").hidden = true;
  launcherTab = "";
  iconWatcher.disconnect();
  get(get("drawer").hidden ? "input" : "drawer-title").focus();
  return true;
}

function drawLauncher() {
  for (const tab of get("launcher-tabs").children) tab.setAttribute("aria-selected", tab.dataset.tab === launcherTab);
  const wanted = get("launcher-search").value.trim().toLowerCase();
  const isWanted = name => name.toLowerCase().includes(wanted);
  const entries = {
    programs: () => (apps ?? []).filter(({name}) => isWanted(name)).map(appRow),
    folders: () => [
      ...Object.entries(FOLDERS).filter(([, name]) => isWanted(name)).map(([id, name]) => placeRow(name, `i-${id}`, ["folder", id])),
      ...[["pc", "This PC", "i-drive"], ["bin", "Recycle Bin", "i-bin"]].filter(([, name]) => isWanted(name))
        .map(([id, name, sign]) => placeRow(name, sign, ["windows_page", id])),
    ],
    settings: () => Object.entries(WINDOWS_PAGES).filter(([, name]) => isWanted(name))
      .map(([id, name]) => placeRow(name, "i-windows", ["windows_page", id])),
  }[launcherTab]?.() ?? [];
  get("launcher-list").replaceChildren(...entries);
  const isLoading = launcherTab === "programs" && !apps;
  get("launcher-note").textContent = isLoading ? "Getting the list of your apps" : entries.length ? {
    programs: `${entries.length} apps. The star puts one among your favourites.`, folders: "", settings: "These open in Windows.",
  }[launcherTab] : "Nothing with that name.";
}

function appRow({id, name}) {
  const row = make("li");
  row.dataset.app = id;
  const button = makeButton("open", "", () => {
    ask("desk", "open_app", id);
    closeOverlays();
  });
  button.append(appIcon(id), make("span", "name", name));
  button.title = name;
  const isFavourite = chosen.favourites.some(favourite => favourite.id === id);
  const star = makeButton("bare icon star", "", () => ask("desk", "favourite", id, !isFavourite));
  star.append(drawing("i-star"));
  star.setAttribute("aria-pressed", isFavourite);
  star.setAttribute("aria-label", `${name} among your favourites`);
  row.append(button, star);
  if (!icons.has(id)) iconWatcher.observe(row);
  return row;
}

function placeRow(name, sign, call) {
  const button = makeButton("open", "", () => {
    ask("desk", ...call);
    closeOverlays();
  });
  button.append(drawing(sign), make("span", "name", name));
  const row = make("li");
  row.append(button);
  return row;
}

// What opens beside the thing that was clicked

function openPop(title, trigger, parts, {update, tick, close} = {}) {
  const wasFor = pop?.trigger;
  closePop();
  // The same click again closes it.
  if (wasFor && wasFor === trigger) return;
  pop = {trigger, update, tick, close};
  get("pop-title").textContent = title;
  get("pop-body").replaceChildren(...parts);
  get("pop").hidden = false;
  placePop();
  (get("pop-body").querySelector("input") ?? get("pop-title")).focus();
}

function placePop() {
  if (!pop) return;
  const box = get("pop").getBoundingClientRect();
  const from = pop.trigger.getBoundingClientRect();
  const edge = 10;
  if (!from.width) {
    // The thing itself isn't shown, so there is no place beside it.
    get("pop").style.left = `${(innerWidth - box.width) / 2}px`;
    get("pop").style.top = `${Math.max(edge, (innerHeight - box.height) / 3)}px`;
    return;
  }
  // Never behind the strip, also when the thing itself isn't shown and so has no place
  const highest = get("strip").getBoundingClientRect().bottom + edge;
  const isRoomRight = from.right + edge + box.width < innerWidth - edge;
  const isLow = from.height < 40;
  // Below a small thing, beside a large one
  const left = isLow ? from.left : isRoomRight ? from.right + edge : from.left - box.width - edge;
  const top = isLow ? from.bottom + edge : from.top;
  get("pop").style.left = `${Math.max(edge, Math.min(left, innerWidth - box.width - edge))}px`;
  get("pop").style.top = `${Math.max(highest, Math.min(top, innerHeight - box.height - edge))}px`;
}

function closePop() {
  if (!pop) return false;
  const {close, trigger} = pop;
  pop = null;
  get("pop").hidden = true;
  close?.();
  if (trigger.isConnected) trigger.focus();
  return true;
}

function closeOverlays() {
  return [closePop(), closeLauncher(), closeDrawer()].some(Boolean);
}

function closeTopmost() {
  return closePop() || closeLauncher() || closeDrawer();
}

function openPrograms(trigger) {
  const list = make("ul");
  list.append(make("li", "faint", "Looking what is running"));
  openPop("What is using this PC", trigger, [list], {close: () => ask("desk", "programs", false)});
  if (!pop) return;
  pop.programs = list;
  // Only now, because the same list for another button may just have been closed.
  ask("desk", "programs", true);
}

function showPrograms({items}) {
  const list = pop?.programs;
  // A button that waits for its second click mustn't be drawn anew.
  if (!list || list.querySelector(".sure")) return;
  const focused = document.activeElement?.closest?.("[data-program]")?.dataset.program;
  list.replaceChildren(...items.map(({program, name, cpu, memory, can_close}) => {
    const row = make("li");
    row.dataset.program = program;
    const words = make("span", "", name);
    words.title = program;
    const numbers = make("span", "numbers");
    numbers.append(make("span", "", `CPU ${cpu}%`), make("span", "", ofMegabytes(memory)));
    words.append(numbers);
    row.append(words);
    if (can_close) row.append(askTwice(makeButton("", "Close", () => {}), () => ask("desk", "close_program", program)));
    else row.append(make("span"));
    return row;
  }));
  if (focused) list.querySelector(`[data-program="${CSS.escape(focused)}"] button`)?.focus();
}

function openCity(trigger) {
  const name = make("input");
  name.placeholder = "City or town";
  name.setAttribute("aria-label", "City or town");
  const list = make("ul");
  const form = makeForm([name], "Search", () => {
    if (!name.value.trim()) return;
    list.replaceChildren(make("li", "faint", "Searching"));
    ask("desk", "find_city", name.value);
  });
  openPop("Weather for", trigger, [form, list]);
  if (pop) pop.cities = list;
}

function showCities({items, text}) {
  const list = pop?.cities;
  if (!list) return;
  const rows = items.map(({name, region}, n) => {
    const button = makeButton("choice", "", () => {
      ask("desk", "choose_city", n);
      put("weather-time", "Getting the weather");
      closePop();
    });
    button.append(make("b", "", name), " ", make("small", "", region));
    const row = make("li");
    row.append(button);
    return row;
  });
  list.replaceChildren(...(rows.length ? rows : [make("li", "faint", text)]));
}

function openLinks(trigger) {
  const list = make("ul");
  const update = () => list.replaceChildren(...chosen.links.map(({name, url}) => {
    const row = make("li");
    const words = make("span", "", name);
    words.append(make("small", "", url));
    row.append(words, askTwice(makeButton("", "Remove", () => {}), () => ask("desk", "remove_link", url)));
    return row;
  }));
  update();
  const name = make("input", "third");
  name.placeholder = "Name";
  name.maxLength = 24;
  name.setAttribute("aria-label", "Name");
  const url = make("input");
  url.placeholder = "Address, such as github.com";
  url.setAttribute("aria-label", "Address");
  const form = makeForm([url, name], "Add link", () => {
    if (!url.value.trim()) return;
    ask("desk", "add_link", name.value, url.value);
    name.value = url.value = "";
  });
  name.className = "";
  openPop("Your links", trigger, [list, form], {update});
}

// What Jarvis is doing: the last steps as a row of pieces, or the four agents while they build a skill

const PIECES = {done: "done", running: "now", waiting: "now", failed: "failed", declined: "failed", stopped: "failed"};

function showJob() {
  const agents = [...document.querySelectorAll(".agent")];
  const isBuilding = !get("agents").classList.contains("resting");
  const rows = [...get("steps").querySelectorAll(".step")].slice(-MOST_PIECES);
  const running = rows.findLast(({dataset: {status}}) => status === "running" || status === "waiting");
  const agent = isBuilding && agents.find(({dataset: {doing}}) => doing === "working");
  const words = agent ? `${agent.querySelector("b").textContent}: ${agent.querySelector(".doing").textContent}`
    : running ? running.querySelector(".name").textContent
      : body.dataset.state === "thinking" ? "Thinking" : rows.length ? "Done. Ready for more" : "Ready for work";
  if (get("job").textContent !== words) get("job").textContent = words;
  const pieces = isBuilding ? agents.map(({dataset: {doing}}) => ({working: "now", done: "done", failed: "failed"})[doing] ?? "")
    : rows.map(({dataset: {status}}) => PIECES[status] ?? "");
  while (pieces.length < (isBuilding ? 4 : MOST_PIECES)) pieces.push("");
  get("progress").replaceChildren(...pieces.map(kind => make("i", kind)));
}

// Joining it all

const deskActions = {
  gauges: showGauges,
  disks: showDisks,
  bin: showBin,
  sound: showSound,
  brightness: showBrightness,
  playing: showPlaying,
  programs: showPrograms,
  weather: showWeather,
  no_weather: showNoWeather,
  cities: showCities,
  news: showNews,
  no_news: showNoNews,
  desk: showChoices,
  apps: showApps,
  icon: showIcon,
  reminders: showReminders,
  notes: showNotes,
  picture: showPicture,
  split: ({on}) => {
    // As a panel beside an app, Jarvis has one way to become large, and that says so.
    get("expand").hidden = !on;
    get("full-screen").hidden = on;
  },
  // Windows draws the window's buttons there, so the page leaves out its own.
  title_bar: ({on}) => document.documentElement.toggleAttribute("data-framed", on),
  behind: ({on}) => {
    isBehind = on;
    tellSeen();
  },
};

function tellSeen() {
  // While nobody can see the window, nothing moves in it, and nobody has to look for new values either.
  drawLevel();
  ask("desk", "seen", !document.hidden && !isBehind);
}

function startDesk() {
  for (const place of document.querySelectorAll("[data-now]")) {
    const {now} = place.dataset;
    if (!places.has(now)) places.set(now, []);
    places.get(now).push(place);
  }
  for (const id of ["system", "energy", "drives", "bin", "rail", "net", "traffic", "player", "frame", "notes", "weather"]) {
    get(id).classList.add("waits");
  }
  drawDials();
  showFavourites();
  showNoHeadlines("Getting the news");
  showJob();
  tick();
  showFullScreen();
  connectDesk();
}

// The page sees for itself whether it covers the whole screen, whoever has changed that.
function showFullScreen() {
  const isFull = innerHeight >= screen.height - 1;
  const button = get("full-screen");
  button.querySelector("use").setAttribute("href", isFull ? "#i-unframe" : "#i-frame");
  button.title = isFull ? "Restore (F11)" : "Maximise (F11)";
  button.setAttribute("aria-label", isFull ? "Restore" : "Maximise");
}

function connectDesk() {
  const clicks = {
    "month-back": () => moveMonth(-1),
    "month-on": () => moveMonth(1),
    city: event => openCity(event.currentTarget),
    "full-screen": () => ask("desk", "full_screen"),
    date: event => openDay(new Date(), event.currentTarget),
    remind: event => openDay(new Date(), event.currentTarget),
    colours: event => openLooks(event.currentTarget),
    sky: event => openWeather(event.currentTarget),
    topic: event => openTopics(event.currentTarget),
    menu: () => toggleLauncher("programs"),
    expand: () => ask("desk", "full_screen"),
    minimise: () => ask("desk", "minimise"),
    close: () => ask("desk", "close"),
    picture: () => ask("desk", "picture", "open"),
    energy: () => ask("desk", "windows_page", "battery"),
    "bin-open": () => ask("desk", "windows_page", "bin"),
    "bin-empty": () => ask("desk", "empty_bin"),
    "links-edit": event => openLinks(event.currentTarget),
    cpu: event => openPrograms(event.currentTarget),
    ram: event => openPrograms(event.currentTarget),
    net: () => ask("desk", "windows_page", "network"),
    mute: () => ask("desk", "mute", get("mute").getAttribute("aria-pressed") !== "true"),
    refresh: () => ask("desk", "refresh"),
    "launcher-close": closeLauncher,
    "pop-close": closePop,
  };
  for (const id in clicks) get(id).addEventListener("click", clicks[id]);
  for (const button of get("power").children) {
    const {power} = button.dataset;
    button.addEventListener("click", () => power === "lock" ? ask("desk", "lock") : ask("desk", "power", power));
  }
  for (const button of document.querySelectorAll("[data-picture]")) {
    const what = button.dataset.picture;
    button.addEventListener("click", () => what === "run"
      ? ask("desk", "picture", "run", button.getAttribute("aria-pressed") !== "true") : ask("desk", "picture", what));
  }
  get("search-words").addEventListener("keydown", event => {
    const words = get("search-words").value.trim();
    if (event.key !== "Enter" || event.isComposing || !words) return;
    ask("open_link", SEARCH + encodeURIComponent(words));
    get("search-words").value = "";
  });
  get("note").addEventListener("input", writeNote);
  get("note").addEventListener("blur", saveNote);
  for (const tab of get("launcher-tabs").children) tab.addEventListener("click", () => openLauncher(tab.dataset.tab));
  for (const button of get("folders").querySelectorAll("button")) {
    button.addEventListener("click", () => ask("desk", "folder", button.dataset.folder));
  }
  for (const button of document.querySelectorAll("[data-media]")) {
    button.addEventListener("click", () => ask("desk", "media", button.dataset.media));
  }
  get("days").addEventListener("keydown", walkDays);
  get("launcher-search").addEventListener("input", drawLauncher);
  get("launcher-search").addEventListener("keydown", event => {
    if (event.key !== "Enter") return;
    // The focus goes back to the conversation at once, and this key mustn't begin a line there.
    event.preventDefault();
    get("launcher-list").querySelector(".open")?.click();
  });
  get("split-screen").addEventListener("change", () => ask("desk", "split_screen", get("split-screen").checked));
  connectSlider("volume", false);
  connectSlider("brightness", true);
  // A click anywhere else closes what is open beside something.
  document.addEventListener("pointerdown", event => {
    if (pop && !get("pop").contains(event.target) && !pop.trigger.contains(event.target)) closePop();
  });
  // It may grow while it is open, and has to stay inside the window.
  new ResizeObserver(placePop).observe(get("pop"));
  let timer = 0;
  addEventListener("resize", () => {
    showFullScreen();
    clearTimeout(timer);
    timer = setTimeout(() => {
      turnNews(0);
      placePop();
    }, 150);
  });
  for (const kind of ["pointermove", "keydown"]) addEventListener(kind, giveSign, {passive: true});
  document.addEventListener("visibilitychange", tellSeen);
}
