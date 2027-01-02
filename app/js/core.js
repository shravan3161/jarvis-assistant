// The orb, as in the PC version (jarvis/ui/orb.js): bands of light inside a ball of dark glass. They swell with the voice, and
// drift while Jarvis works. At rest they stand still and nothing is drawn any more, which spares the battery of a phone. The
// glass itself and its slow breathing are the style sheet's.

import {get} from "./dom.js";

// How fast the bands drift in each state. In those that aren't here they rest.
const DRIFT = {starting: .7, opening: .8, listening: .8, thinking: 1.7, speaking: 1.1};
const PICTURES = 30;
const MOST_LEVEL = 20;
const CALM_LEVEL_EVERY = 250;
const POINTS = 32;
// Small, the orb needs fewer and stronger lines.
const SMALL = 90;
const STRANDS = {small: 8, large: 18};
const STRENGTH = {small: .5, large: .3};
// For each band: where it lies, how long and how high its waves are, how it drifts, how wide it is, and which of the colours of
// the canvas it has. The browser works out mixtures only for colours that belong to an element.
const BANDS = [
  {at: .16, waves: 1.25, high: .30, drift: .62, wide: .34, colour: "columnRuleColor"},
  {at: -.10, waves: 1.6, high: .24, drift: -.48, wide: .30, colour: "color"},
  {at: .05, waves: 1.05, high: .34, drift: .85, wide: .22, colour: "outlineColor"},
  {at: -.02, waves: 1.9, high: .17, drift: -.95, wide: .12, colour: "caretColor"},
];

const calm = matchMedia("(prefers-reduced-motion: reduce)");
// How far the bands have drifted, how fast they do, and how much they swell
const light = {phase: 0, pace: 0, swell: 0};
let level = 0;
let colours = null;
let nextPicture = 0;
let paintedAt = 0;

const goal = () => DRIFT[document.body.dataset.state] ?? 0;
const mayMove = () => !document.hidden && !calm.matches;

export function drawCore() {
  new ResizeObserver(draw).observe(get("level"));
  document.addEventListener("visibilitychange", wake);
  calm.addEventListener("change", wake);
  wake();
}

function wake() {
  if (!mayMove()) {
    cancelAnimationFrame(nextPicture);
    nextPicture = 0;
    light.pace = 0;
    light.swell = level / MOST_LEVEL;
    if (!document.hidden) draw();
  } else if (!nextPicture) {
    paintedAt = performance.now();
    nextPicture = requestAnimationFrame(move);
  }
}

function move(time) {
  nextPicture = 0;
  if (!mayMove()) return;
  const passed = time - paintedAt;
  if (passed >= 1000 / PICTURES - 4) {
    const seconds = Math.min(passed, 100) / 1000;
    const loud = level / MOST_LEVEL;
    paintedAt = time;
    // It gathers speed and comes to rest slowly, and swells at once.
    light.pace += (goal() - light.pace) * (1 - Math.exp(-seconds * 2.2));
    light.swell += (loud - light.swell) * (1 - Math.exp(-seconds * (loud > light.swell ? 16 : 5)));
    light.phase += seconds * (light.pace + light.swell * 1.4);
    draw();
  }
  if (goal() || level || light.pace > .015 || light.swell > .015) nextPicture = requestAnimationFrame(move);
}

function draw() {
  const canvas = get("level");
  const wide = canvas.clientWidth;
  const size = Math.round(wide * Math.min(devicePixelRatio, 2));
  if (!size) return;
  if (canvas.width !== size) canvas.width = canvas.height = size;
  if (!colours) {
    const style = getComputedStyle(canvas);
    colours = Object.fromEntries(BANDS.map(({colour}) => [colour, style[colour]]));
  }
  const brush = canvas.getContext("2d");
  const kind = wide < SMALL ? "small" : "large";
  const radius = size / 2;
  brush.clearRect(0, 0, size, size);
  brush.globalCompositeOperation = "lighter";
  brush.globalAlpha = STRENGTH[kind];
  brush.lineWidth = Math.max(1, size / 110);
  for (const band of BANDS) {
    brush.strokeStyle = colours[band.colour];
    for (let n = 0; n < STRANDS[kind]; n++) drawStrand(brush, band, n / (STRANDS[kind] - 1) - .5, radius);
  }
  // Towards both sides the light fades.
  const fade = brush.createLinearGradient(0, 0, size, 0);
  for (const [place, strength] of [[0, 0], [.2, .5], [.5, 1], [.8, .5], [1, 0]]) fade.addColorStop(place, `rgb(0 0 0 / ${strength})`);
  brush.globalAlpha = 1;
  brush.globalCompositeOperation = "destination-in";
  brush.fillStyle = fade;
  brush.fillRect(0, 0, size, size);
  brush.globalCompositeOperation = "source-over";
}

function drawStrand(brush, {at, waves, high, drift, wide}, part, radius) {
  const turn = light.phase * drift;
  const height = high * (.72 + light.swell * 1.25);
  brush.beginPath();
  for (let step = 0; step <= POINTS; step++) {
    const x = step / POINTS * 2 - 1;
    // Within the ball, and twisted like cloth: a band is wide at one place and folded at the next.
    const room = Math.sqrt(Math.max(0, 1 - x * x));
    const wave = Math.sin(x * waves * Math.PI + turn + at * 9) * height
      + Math.sin(x * waves * 1.7 * Math.PI - turn * .7 + at * 21) * height * .32;
    const twist = Math.cos(x * 2.3 + turn * .8 + at * 13) * wide * (1 + light.swell * .6);
    brush.lineTo((x + 1) * radius, radius + (at + wave + part * twist) * room * radius);
  }
  brush.stroke();
}

export function redrawLevel() {
  // The colours have changed.
  colours = null;
  draw();
}

export function showLevel(value) {
  // value: from 0 to 20
  if (value === level || (value && calm.matches && performance.now() - paintedAt < CALM_LEVEL_EVERY)) return;
  level = value;
  if (calm.matches) paintedAt = performance.now();
  wake();
}

export function showState(state) {
  // Everything on the page takes its colour from this.
  if (document.body.dataset.state === state) return;
  document.body.dataset.state = state;
  level = 0;
  colours = null;
  draw();
  wake();
}

export function moveOrb(change) {
  // change() gives the orb another place and size. It glides there, as a picture that only the graphics chip moves.
  const ring = get("ring");
  const before = ring.getBoundingClientRect();
  for (const animation of ring.getAnimations()) animation.cancel();
  change();
  const after = ring.getBoundingClientRect();
  if (!mayMove() || !before.width || !after.width) return;
  const from = `translate(${before.left - after.left}px, ${before.top - after.top}px) scale(${before.width / after.width})`;
  ring.animate([{transformOrigin: "0 0", transform: from}, {transformOrigin: "0 0", transform: "none"}],
    {duration: 520, easing: "cubic-bezier(.3, .7, .2, 1)"});
}
