// The orb: bands of light inside a ball of dark glass. Python takes the voice apart into its tones, from the deepest to the
// sharpest, and sends some slices at a time. The bands swell with that sound, and drift while Jarvis works. At rest they
// stand still and nothing is drawn any more: the slow breathing is the style sheet's, and costs next to nothing.

const BANDS = 22;
// In milliseconds: how long a slice of the sound lasts, and when the last one is over although nothing has come after it
const SLICE_TIME = 40;
const GONE_AFTER = 300;
// How fast the light follows the voice, up and down
const RISE = 45;
const FALL = 10;
// Nobody has called Jarvis yet. It shows that it has ears, but no more than that.
const IN_THE_ROOM = .4;
const PICTURES = 30;
// Whoever wants less motion gets a new picture only so often.
const STILL_LEVEL_EVERY = 250;
const REST_AFTER = 180000;
// How fast the bands drift in each state. Those that aren't here rest.
const DRIFT = {starting: .7, listening: .8, thinking: 1.7, speaking: 1.1, approval: .35};
const STRANDS = 30;
const POINTS = 40;
// For each band: where it lies, how long and how high its waves are, how it drifts, and which colour it has
const RIBBONS = [
  {at: .16, waves: 1.25, high: .30, drift: .62, wide: .34, colour: "deep"}, {at: -.10, waves: 1.6, high: .24, drift: -.48, wide: .30, colour: "neon"},
  {at: .05, waves: 1.05, high: .34, drift: .85, wide: .22, colour: "spark"}, {at: -.02, waves: 1.9, high: .17, drift: -.95, wide: .12, colour: "pearl"},
];

const sound = {slices: [], cameAt: 0, strength: 1, isMoving: false};
const tones = Array(BANDS).fill(0);
// How far the bands have drifted, how fast they do, and how much they swell
const light = {phase: 0, pace: 0, swell: 0, colours: null};
let isOnBattery = false;
// Other windows hide all of this one.
let isBehind = false;
let lastSign = 0;
let levelDrawn = 0;
let levelTimer = 0;
let nextPicture = 0;
let paintedAt = 0;

function hearVoice({value, bands}) {
  if (idleTimer || !["listening", "speaking"].includes(body.dataset.state)) return;
  hear(bands ?? [Array(BANDS).fill(value * 5)], 1);
}

function hearRoom({bands}) {
  if (idleTimer || body.dataset.state !== "idle") return;
  hear(bands, IN_THE_ROOM);
}

function hear(slices, strength) {
  if (isResting()) return;
  Object.assign(sound, {slices, strength, cameAt: performance.now()});
  if (calm.matches) levelTimer ||= setTimeout(drawLevel, Math.max(0, levelDrawn + STILL_LEVEL_EVERY - performance.now()));
  else wakeOrb();
}

function hearNothing() {
  // What is still to be seen of the voice sinks by itself.
  sound.slices = [];
}

function followVoice(seconds) {
  // Up at once and down slowly, as the needle of an instrument does. seconds: 0 puts everything where it belongs.
  const now = performance.now();
  const age = now - sound.cameAt;
  const at = Math.min(Math.floor(age / SLICE_TIME), sound.slices.length - 1);
  const slice = age < GONE_AFTER || calm.matches ? sound.slices[at] : null;
  for (let n = 0; n < BANDS; n++) {
    const aim = (slice?.[n] ?? 0) / 100 * sound.strength;
    tones[n] = seconds ? tones[n] + (aim - tones[n]) * (1 - Math.exp(-seconds * (aim > tones[n] ? RISE : FALL))) : aim;
  }
  sound.isMoving = Math.max(...tones) > .004;
  if (!sound.isMoving) tones.fill(0);
}

function loudness() {
  return Math.min(1, tones.reduce((sum, tone) => sum + tone, 0) / BANDS * 1.8);
}

function goalOfDrift() {
  return isResting() ? 0 : DRIFT[body.dataset.state] ?? 0;
}

function drawLevel() {
  // For whatever isn't a movement, such as another state.
  clearTimeout(levelTimer);
  levelTimer = 0;
  levelDrawn = performance.now();
  body.classList.toggle("still", isResting());
  if (calm.matches || isResting()) {
    followVoice(0);
    light.pace = 0;
    light.swell = loudness();
  } else if (goalOfDrift()) wakeOrb();
  drawOrb();
}

function wakeOrb() {
  if (nextPicture) return;
  paintedAt = performance.now();
  nextPicture = setTimeout(moveOrb);
}

function moveOrb() {
  const time = performance.now();
  const seconds = Math.min(time - paintedAt, 100) / 1000;
  paintedAt = time;
  followVoice(seconds);
  // It gathers speed and comes to rest slowly, and swells at once.
  const [goal, loud] = [goalOfDrift(), loudness()];
  light.pace += (goal - light.pace) * (1 - Math.exp(-seconds * 2.2));
  light.swell += (loud - light.swell) * (1 - Math.exp(-seconds * (loud > light.swell ? 16 : 5)));
  light.phase += seconds * (light.pace + light.swell * 1.4);
  drawOrb();
  // What has just come may begin with silence.
  const isComing = sound.slices.length > 0 && time - sound.cameAt < GONE_AFTER;
  const goesOn = !isResting() && (goal > 0 || light.pace > .015 || light.swell > .015 || sound.isMoving || isComing);
  nextPicture = goesOn ? setTimeout(moveOrb, Math.max(4, 1000 / PICTURES - (performance.now() - time))) : 0;
}

function coloursOfOrb() {
  // They change with the look and with the state: what has gone wrong is red.
  const {state} = body.dataset;
  const key = `${look()} ${root.hasAttribute("data-own")} ${state === "error"}`;
  if (light.colours?.key !== key) {
    const neon = colourOf(state === "error" ? "--red" : "--neon");
    const spark = state === "error" ? lighter(neon, .4) : colourOf("--spark");
    const mix = (one, other, by) => one.map((part, n) => part + (other[n] - part) * by);
    light.colours = {key, neon, spark: lighter(spark, .15), deep: mix(neon, [.16, .12, .62], .35), pearl: lighter(spark, .78)};
  }
  return light.colours;
}

function drawOrb() {
  const canvas = get("orb").querySelector("canvas");
  const size = Math.round(canvas.clientWidth * Math.min(devicePixelRatio, 2));
  if (!size) return;
  if (canvas.width !== size) canvas.width = canvas.height = size;
  const brush = canvas.getContext("2d");
  const colours = coloursOfOrb();
  const radius = size / 2;
  // Small, it needs fewer and stronger lines.
  const strands = size < 120 ? 9 : STRANDS;
  brush.clearRect(0, 0, size, size);
  brush.globalCompositeOperation = "lighter";
  brush.lineWidth = Math.max(1, size / 120);
  for (const {at, waves, high, drift, wide, colour} of RIBBONS) {
    const rgb = colours[colour].map(part => Math.round(part * 255)).join(" ");
    const across = brush.createLinearGradient(0, 0, size, 0);
    for (const [place, strength] of [[0, 0], [.2, .5], [.5, 1], [.8, .5], [1, 0]]) {
      across.addColorStop(place, `rgb(${rgb} / ${(strength * (size < 120 ? .5 : .2)).toFixed(3)})`);
    }
    brush.strokeStyle = across;
    const turn = light.phase * drift;
    const height = high * (.72 + light.swell * 1.25);
    for (let n = 0; n < strands; n++) {
      const part = n / (strands - 1) - .5;
      brush.beginPath();
      for (let step = 0; step <= POINTS; step++) {
        const x = step / POINTS * 2 - 1;
        // Within the ball, and twisted like cloth: a band is wide at one place and folded at the next.
        const room = Math.sqrt(Math.max(0, 1 - x * x));
        const wave = Math.sin(x * waves * Math.PI + turn + at * 9) * height + Math.sin(x * waves * 1.7 * Math.PI - turn * .7 + at * 21) * height * .32;
        const twist = Math.cos(x * 2.3 + turn * .8 + at * 13) * wide * (1 + light.swell * .6);
        brush.lineTo((x + 1) * radius, radius + (at + wave + part * twist) * room * radius);
      }
      brush.stroke();
    }
  }
  brush.globalCompositeOperation = "source-over";
}

function isResting() {
  // Nothing moves in a window that nobody sees, nor on battery once nobody has been here for a while.
  if (document.hidden || isBehind) return true;
  return isOnBattery && body.dataset.state === "idle" && performance.now() - lastSign > REST_AFTER;
}

function giveSign() {
  // Somebody is here, or something happens.
  lastSign = performance.now();
}
