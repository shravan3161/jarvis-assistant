// Pressing the orb or the microphone in the bar, with a finger, the mouse or the keyboard. A short press and a long one mean different things, and
// what a press means depends on what Jarvis is doing.

import {get} from "./dom.js";
import {HOLD_AFTER} from "./listener.js";

// A click that follows a press belongs to it. One without comes from a screen reader.
const SAME_PRESS = 700;
const TYPES_HERE = "input, textarea, select, button, a, summary, dialog, [contenteditable]";

export function watchPresses({down, up, tap, escape, canHold}) {
  // down(): the press begins. up(wasLong): it ends. tap(): a whole short press at once. canHold(): whether it matters how
  // long a press is. If not, everything happens with the click, because an iPhone allows some things only then.
  const buttons = [get("ring"), get("mic")];
  let since = 0;
  // With 0, the first touch would belong to a press that never was, as long as the page is younger than SAME_PRESS.
  let endedAt = -Infinity;

  const begin = (button = buttons[0]) => {
    if (since) return;
    since = performance.now();
    button.classList.add("pressed");
    if (canHold()) down();
  };
  const end = () => {
    if (!since) return;
    const lasted = performance.now() - since;
    since = 0;
    for (const button of buttons) button.classList.remove("pressed");
    if (!canHold()) return;
    endedAt = performance.now();
    up(lasted >= HOLD_AFTER);
  };

  for (const button of buttons) {
    button.addEventListener("pointerdown", event => {
      if (event.button || !event.isPrimary) return;
      button.setPointerCapture(event.pointerId);
      begin(button);
    });
    button.addEventListener("pointerup", event => { if (event.isPrimary) end(); });
    button.addEventListener("pointercancel", end);
    button.addEventListener("click", () => {
      // Whoever talks needs no keyboard, and an iPhone leaves it there. Not before: the button moves when it goes.
      get("say").blur();
      if (performance.now() - endedAt > SAME_PRESS) tap();
    });
    // A long touch would open a menu.
    button.addEventListener("contextmenu", event => event.preventDefault());
  }

  const isPressKey = event => {
    if (buttons.includes(event.target)) return event.key === " " || event.key === "Enter";
    return event.key === " " && !event.target.closest?.(TYPES_HERE);
  };
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !document.querySelector("dialog[open]")) return escape();
    if (event.ctrlKey || event.altKey || event.metaKey || !isPressKey(event)) return;
    event.preventDefault();
    if (!event.repeat) begin(buttons.find(button => button === event.target));
  });
  document.addEventListener("keyup", event => {
    if (!since || (event.key !== " " && event.key !== "Enter")) return;
    event.preventDefault();
    end();
    if (!canHold()) tap();
  });
  // The key or the finger can be let go where the page doesn't see it.
  window.addEventListener("blur", end);
}
