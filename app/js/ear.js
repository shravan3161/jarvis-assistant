// Listening. An ear opens when the owner presses, and gives back what was said.
//
// LiveEar sends the sound to ElevenLabs while it is being spoken, which answers with words and knows when a sentence is
// over. If that connection fails, the whole recording is sent at the end. DeviceEar uses the recognition of the browser.
//
// Both tell the page: onOpen() when they hear, onLevel(0 to 20), onWords(text so far), and once onDone({text, heardAs,
// problem, isCancelled}). isHeld: the owner keeps the finger on the orb, so a pause doesn't end it; release() does.

import {isComputer, isIOS, Recognition} from "./device.js";
import {wait} from "./dom.js";
import {ElevenFailed, HEARD_RATE, hear, openLive, readyToken, reasonFor} from "./eleven.js";
import {earProblem, elevenProblem} from "./problems.js";
import {base64, joined, levelOf, loudness, Resampler, toPcm, useSound} from "./sound.js";
import {scriptAddress} from "./updates.js";

const NOBODY_SPEAKS = 8000;
const LONGEST = 180_000;
const PAUSE_AT_THE_END = 1100;
// ElevenLabs notices the end of a sentence itself. This is for when it doesn't.
const PAUSE_WITHOUT_ANSWER = 2600;
const WAIT_FOR_LAST_WORDS = 2200;
const LOUDER_THAN_THE_ROOM = 9;
const QUIETEST_SPEECH = -50;
const DEAF_AFTER = 9000;
const DEAF_WHILE_SPEAKING = 15_000;
// Some browsers forget to say that they have stopped listening.
const NO_MORE_WORDS = 4000;
const LONGEST_WAKING = 1500;
const LEAST_SPEECH = 200;
const FINAL = new Set(["bad_key", "no_permission", "no_credit"]);

const SOUND_WANTED = {audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true}};
const REFUSALS = {
  NotAllowedError: "not_allowed", SecurityError: "not_allowed", NotFoundError: "no_microphone",
  OverconstrainedError: "no_microphone", NotReadableError: "busy_microphone", AbortError: "busy_microphone",
};

export class LiveEar {
  isHeld = true;

  #key;
  #calls;
  #isOver = false;
  #isReleased = false;
  #isBroken = false;
  #context = null;
  #stream = null;
  #socket = null;
  #recording = [];
  #sent = 0;
  #said = [];
  #partial = "";
  #room = -60;
  #openedAt = 0;
  #spokeAt = 0;
  #spokenFor = 0;
  #clock = 0;
  #stopper = new AbortController();

  constructor(key, calls) {
    this.#key = key;
    this.#calls = calls;
  }

  async start() {
    this.#connect();
    useSound("play-and-record");
    try {
      // Made while the owner is pressing, because some browsers let it start only then
      this.#context = new AudioContext();
      this.#stream = await navigator.mediaDevices.getUserMedia(SOUND_WANTED);
      if (this.#isOver) return this.#close();
      await Promise.race([this.#context.resume(), wait(LONGEST_WAKING)]);
      await this.#context.audioWorklet.addModule(scriptAddress("js/mic.js"));
      if (this.#isOver) return this.#close();
      const microphone = new AudioWorkletNode(this.#context, "microphone", {numberOfOutputs: 0});
      const resampler = new Resampler(this.#context.sampleRate, HEARD_RATE);
      microphone.port.onmessage = ({data}) => this.#take(resampler.push(data));
      this.#context.createMediaStreamSource(this.#stream).connect(microphone);
    } catch (error) {
      return this.#end({problem: earProblem(REFUSALS[error.name] ?? "no_microphone")});
    }
    this.#clock = setInterval(() => this.#lookAtTheTime(), 100);
  }

  release() {
    // The owner has finished, by letting go or by pressing once more.
    const wasHeld = this.isHeld;
    this.isHeld = false;
    if (this.#isReleased || this.#isOver) return;
    // The browser may still be asking whether the microphone is allowed, and the finger was needed for the answer.
    if (!this.#openedAt) return wasHeld ? this.wake() : this.cancel();
    this.#isReleased = true;
    this.#closeMicrophone();
    if (this.#isLive) {
      this.#send(new Uint8Array(HEARD_RATE / 5), true);
      setTimeout(() => this.#endWithWhatIsThere(), WAIT_FOR_LAST_WORDS);
    } else {
      this.#endWithWhatIsThere();
    }
  }

  wake() {
    // Some browsers let the sound come in only after the finger has left the screen for the first time.
    this.#context?.resume().catch(() => {});
  }

  cancel() {
    this.#end({isCancelled: true});
  }

  get #isLive() {
    return this.#socket?.readyState === WebSocket.OPEN;
  }

  get #hasHeard() {
    return Boolean(this.#words) || this.#spokenFor >= LEAST_SPEECH;
  }

  get #words() {
    return [...this.#said, this.#partial].map(part => part.trim()).filter(Boolean).join(" ");
  }

  async #connect() {
    let socket;
    try {
      socket = await openLive(this.#key);
    } catch {
      // The recording is sent as a whole at the end, and says what is wrong if that doesn't work either.
      return;
    }
    if (this.#isOver) return socket.close();
    this.#socket = socket;
    socket.onopen = () => this.#sendWhatIsThere();
    socket.onmessage = ({data}) => { if (!this.#isOver) this.#hearFrom(JSON.parse(data)); };
    socket.onclose = () => { this.#isBroken = true; };
  }

  #hearFrom({message_type: kind, text = ""}) {
    if (kind === "partial_transcript") {
      this.#partial = text;
      if (text.trim()) this.#spokeAt = performance.now();
      this.#calls.onWords(this.#words);
    } else if (kind === "committed_transcript") {
      this.#said.push(text);
      this.#partial = "";
      this.#calls.onWords(this.#words);
      if (this.#words && (this.#isReleased || !this.isHeld)) this.#end({text: this.#words});
    } else if (FINAL.has(reasonFor(kind))) {
      this.#end({problem: notHeard(reasonFor(kind))});
    }
  }

  #take(samples) {
    if (this.#isOver || this.#isReleased) return;
    const now = performance.now();
    if (!this.#openedAt) {
      this.#openedAt = this.#spokeAt = now;
      this.#calls.onOpen();
    }
    const loud = loudness(samples);
    // The room is as loud as its quietest moments. It may get louder, but slowly.
    this.#room = Math.min(this.#room + .06, Math.max(loud, -90));
    if (loud > Math.max(this.#room + LOUDER_THAN_THE_ROOM, QUIETEST_SPEECH)) {
      this.#spokeAt = now;
      this.#spokenFor += 1000 * samples.length / HEARD_RATE;
    }
    this.#calls.onLevel(levelOf(samples));
    this.#recording.push(toPcm(samples));
    this.#sendWhatIsThere();
  }

  #sendWhatIsThere() {
    if (!this.#isLive) return;
    // Pieces of at least a tenth of a second
    while (this.#recording.length - this.#sent >= 2) {
      this.#send(joined(this.#recording.slice(this.#sent, this.#sent + 2), Uint8Array), false);
      this.#sent += 2;
    }
  }

  #send(pcm, commit) {
    const rest = commit ? joined([...this.#recording.slice(this.#sent), pcm], Uint8Array) : pcm;
    this.#socket.send(JSON.stringify({
      message_type: "input_audio_chunk", audio_base_64: base64(rest), commit, sample_rate: HEARD_RATE,
    }));
  }

  #lookAtTheTime() {
    if (!this.#openedAt || this.#isReleased) return;
    const now = performance.now();
    const quiet = now - this.#spokeAt;
    if (now - this.#openedAt > LONGEST) this.release();
    else if (this.isHeld) return;
    else if (!this.#hasHeard) quiet > NOBODY_SPEAKS && this.#end({text: ""});
    else if (quiet > (this.#isLive ? PAUSE_WITHOUT_ANSWER : PAUSE_AT_THE_END)) this.release();
  }

  async #endWithWhatIsThere() {
    if (this.#isOver) return;
    // Of a connection that broke, the last words are missing.
    if (!this.#hasHeard || (this.#words && !this.#isBroken)) return this.#end({text: this.#words});
    try {
      this.#end({text: await hear(this.#key, joined(this.#recording, Uint8Array), this.#stopper.signal)});
    } catch (error) {
      if (this.#words) return this.#end({text: this.#words});
      this.#end({problem: notHeard(error instanceof ElevenFailed ? error.code : "refused")});
    }
  }

  #end(result) {
    if (this.#isOver) return;
    this.#isOver = true;
    this.#close();
    if (!result.problem) readyToken(this.#key).catch(() => {});
    this.#calls.onDone({text: "", heardAs: "", ...result});
  }

  #close() {
    this.#stopper.abort();
    this.#closeMicrophone();
    this.#socket?.close();
  }

  #closeMicrophone() {
    clearInterval(this.#clock);
    this.#stream?.getTracks().forEach(track => track.stop());
    if (this.#context && this.#context.state !== "closed") this.#context.close().catch(() => {});
    [this.#stream, this.#context] = [null, null];
    useSound("auto");
  }
}

export class DeviceEar {
  isHeld = true;

  #language;
  #calls;
  #recognition = null;
  #said = "";
  #now = "";
  #isReleased = false;
  #isOver = false;
  #isOpen = false;
  #timer = 0;

  constructor(language, calls) {
    // language: "en" or "hi"
    this.#language = language;
    this.#calls = calls;
  }

  start() {
    const recognition = this.#recognition = new Recognition();
    recognition.lang = this.#language === "hi" ? "hi-IN" : englishHere();
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.onaudiostart = () => this.#open();
    recognition.onspeechstart = () => { if (!this.#words) this.#expectWords(DEAF_WHILE_SPEAKING); };
    recognition.onresult = event => this.#take(event.results);
    recognition.onerror = event => this.#stumble(event.error);
    recognition.onend = () => this.#pause();
    try {
      recognition.start();
    } catch {
      this.#end({problem: earProblem("not_allowed")});
    }
  }

  release() {
    const wasHeld = this.isHeld;
    this.isHeld = false;
    if (this.#isReleased || this.#isOver) return;
    if (!this.#isOpen) return void (wasHeld || this.cancel());
    this.#isReleased = true;
    // On an iPhone a recognition that is cut short makes the next ones deaf, so it may end by itself.
    if (!isIOS) this.#recognition.stop();
    this.#watch(WAIT_FOR_LAST_WORDS, () => this.#end({text: this.#words}));
  }

  wake() {}

  cancel() {
    this.#end({isCancelled: true});
  }

  get #words() {
    return [this.#said, this.#now].filter(Boolean).join(" ").trim();
  }

  #open() {
    if (this.#isOver) return;
    if (!this.#isOpen) this.#calls.onOpen();
    this.#isOpen = true;
    this.#expectWords(DEAF_AFTER);
  }

  #expectWords(milliseconds) {
    this.#watch(milliseconds, () => this.#end({problem: earProblem("deaf")}));
  }

  #watch(milliseconds, act) {
    clearTimeout(this.#timer);
    this.#timer = setTimeout(act, milliseconds);
  }

  #take(results) {
    clearTimeout(this.#timer);
    // Android tells what was said again and again, each time with a little more. Only the last of such a row counts.
    const parts = [];
    for (const result of results) {
      const text = result[0].transcript.trim();
      if (parts.length && text.startsWith(parts.at(-1))) parts[parts.length - 1] = text;
      else if (text) parts.push(text);
    }
    this.#now = parts.join(" ");
    this.#calls.onWords(this.#words);
    if (!this.isHeld) this.#watch(this.#isReleased ? WAIT_FOR_LAST_WORDS : NO_MORE_WORDS, () => this.#end({text: this.#words}));
  }

  #stumble(error) {
    if (error === "no-speech" || error === "aborted") return;
    // Apple's recognition belongs to its dictation, and is off together with it.
    const code = {
      "audio-capture": "no_microphone",
      // Chromium and Brave have the button for it, but nobody behind it who listens.
      network: isComputer && navigator.onLine ? "no_service" : "offline", "language-not-supported": "no_language",
      "service-not-allowed": "service_off",
    }[error] ?? "not_allowed";
    this.#end({problem: earProblem(code)});
  }

  #pause() {
    // It ends by itself after a pause. As long as the owner keeps pressing, it goes on.
    if (this.#isOver) return;
    clearTimeout(this.#timer);
    this.#said = this.#words;
    this.#now = "";
    if (this.isHeld && !this.#isReleased) this.start();
    else this.#end({text: this.#words});
  }

  #end(result) {
    if (this.#isOver) return;
    this.#isOver = true;
    clearTimeout(this.#timer);
    if (result.problem || !result.text) this.#recognition.abort();
    this.#calls.onDone({text: "", heardAs: this.#language === "hi" ? "Hindi" : "English", ...result});
  }
}

const notHeard = code => ({
  ...elevenProblem(code, "hear", FINAL.has(code) && Recognition ? "listens with this browser's own recognition" : "can't hear you"),
  isFinal: FINAL.has(code),
});

function englishHere() {
  // The English of the owner's country, if the browser says which one that is
  return navigator.languages?.find(language => /^en-/i.test(language))
    ?? (/Kolkata|Calcutta/.test(Intl.DateTimeFormat().resolvedOptions().timeZone) ? "en-IN" : "en-US");
}
