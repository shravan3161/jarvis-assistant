// The colours, as in the PC version (jarvis/ui/looks.js). They stay as they are, or, if the person wants that, there is another
// one each time the app is opened, and from then on a new one every minute or two. The colours themselves are in app.css.

import {redrawLevel} from "./core.js";

export const LOOKS = {
  blue: "Calm blue", cyan: "Reactor cyan", orange: "Neon orange", green: "Matrix green", violet: "Plasma violet",
  pink: "Laser pink", gold: "Solar gold", red: "Mark red", ice: "Ice white", lime: "Volt lime", indigo: "Deep indigo",
  aurora: "Aurora",
};
const SOONEST_CHANGE = 60000;
const LATEST_CHANGE = 120000;
// So many colours have to come before one comes again.
const NOT_AGAIN = 5;

export class Looks {
  #settings;
  #save;
  #seen = [];
  #timer = 0;

  constructor(settings, save) {
    this.#settings = settings;
    this.#save = save;
  }

  get now() { return document.documentElement.dataset.look; }

  start() {
    const {look, lookStays} = this.#settings;
    if (Object.hasOwn(LOOKS, look)) this.#seen.push(look);
    if (lookStays && Object.hasOwn(LOOKS, look)) this.#show(look);
    else this.next();
    // What the canvas shows takes the new colour only when it is drawn again.
    document.documentElement.addEventListener("transitionend", event => {
      if (event.target === document.documentElement) redrawLevel();
    });
    this.wait();
  }

  take(look) {
    this.#show(look);
    this.#save({look});
    this.wait();
  }

  next() {
    const others = Object.keys(LOOKS).filter(name => !this.#seen.includes(name));
    this.take(others[Math.floor(Math.random() * others.length)]);
  }

  wait() {
    clearTimeout(this.#timer);
    if (this.#settings.lookStays) return;
    this.#timer = setTimeout(() => {
      // Nobody sees it, so it can wait.
      if (document.hidden) this.wait();
      else this.next();
    }, SOONEST_CHANGE + Math.random() * (LATEST_CHANGE - SOONEST_CHANGE));
  }

  #show(look) {
    document.documentElement.dataset.look = look;
    this.#seen = [...this.#seen.filter(name => name !== look), look].slice(-NOT_AGAIN);
    redrawLevel();
  }
}
