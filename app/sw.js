// Keeps the whole app on the device, so that it opens without a connection. Only the files of the app go through here;
// Claude and ElevenLabs are called by the page itself and are never kept.
//
// The version comes from the files: tests/app_files.py writes it here, together with their names. A change to any of them
// therefore changes this file, which is what a browser looks at to find out that there is something new.

const VERSION = "2.0.0-4d1f88f6";
const FILES = [
  "./",
  "app.css",
  "fonts/rajdhani-bold.woff2",
  "fonts/rajdhani-medium.woff2",
  "icons/apple-touch-icon.png",
  "icons/icon-192.png",
  "icons/icon-512.png",
  "icons/maskable-512.png",
  "js/actions.js",
  "js/alarm.js",
  "js/bar.js",
  "js/brain.js",
  "js/calendar.js",
  "js/claude.js",
  "js/core.js",
  "js/device.js",
  "js/dom.js",
  "js/ear.js",
  "js/eleven.js",
  "js/history.js",
  "js/language.js",
  "js/lines.js",
  "js/listener.js",
  "js/looks.js",
  "js/main.js",
  "js/markdown.js",
  "js/memory.js",
  "js/mic.js",
  "js/numbers.js",
  "js/old.js",
  "js/panel.js",
  "js/photo.js",
  "js/press.js",
  "js/prices.js",
  "js/problems.js",
  "js/prompts.js",
  "js/reminders.js",
  "js/secrets.js",
  "js/sound.js",
  "js/sources.js",
  "js/speech.js",
  "js/store.js",
  "js/tools.js",
  "js/trial.js",
  "js/updates.js",
  "js/view.js",
  "js/voice.js",
  "js/voices.js",
  "manifest.webmanifest",
];

// Two copies in different folders of the same site mustn't throw each other's files away.
const MINE = `jarvis ${new URL(self.registration.scope).pathname} `;
const STORE = MINE + VERSION;

self.addEventListener("install", event => {
  event.waitUntil(caches.open(STORE).then(store => Promise.all(FILES.map(file => keep(store, file)))));
});

async function keep(store, file) {
  const answer = await fetch(new Request(file, {cache: "reload"}));
  if (!answer.ok) throw new Error(`${file}: ${answer.status}`);
  // Some web spaces lead from one name of a file to another. A browser doesn't take such an answer for a page.
  await store.put(file, answer.redirected ? new Response(answer.body, {headers: answer.headers}) : answer);
}

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) if (name.startsWith(MINE) && name !== STORE) await caches.delete(name);
    await self.clients.claim();
  })());
});

self.addEventListener("message", event => {
  if (event.data === "take over") self.skipWaiting();
  if (event.data === "which version") event.ports[0]?.postMessage(VERSION);
});

self.addEventListener("fetch", event => {
  const {request} = event;
  const address = new URL(request.url);
  if (request.method !== "GET" || !address.href.startsWith(self.registration.scope)) return;
  event.respondWith((async () => {
    const store = await caches.open(STORE);
    const kept = await store.match(request, {ignoreSearch: true});
    return kept ?? fetch(request);
  })());
});
