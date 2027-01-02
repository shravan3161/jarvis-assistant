# Jarvis

Jarvis is an assistant for this PC. You talk or type to it, and it answers out loud and on screen. It can look things up on the web, open apps and files, find and tidy files, make Word, Excel, PowerPoint and PDF files with charts and pictures, set reminders, do a job by itself at a set time, remember what you tell it, run scripts, and build new skills when something is missing. It thinks with Claude, the AI made by Anthropic.

![Jarvis Calm Desktop UI](docs/images/calm-ui.png)

## Table of Contents

- [Recent Highlights](#recent-highlights)
- [Start](#start)
- [What to say](#what-to-say)
- [The window](#the-window)
- [A better voice with ElevenLabs](#a-better-voice-with-elevenlabs)
- [Hindi and Hinglish](#hindi-and-hinglish)
- [When Jarvis asks first](#when-jarvis-asks-first)
- [Other apps, web pages, WhatsApp and videos](#other-apps-web-pages-whatsapp-and-videos)
- [Websites](#websites)
- [What leaves this PC](#what-leaves-this-pc)
- [Settings](#settings)
- [If something doesn't work](#if-something-doesnt-work)
- [Jarvis on other devices](#jarvis-on-other-devices)
- [Credits and licences](#credits-and-licences)

## Recent Highlights

- **Calm desktop window.** Three quiet zones on obsidian black. Processor and memory turn amber, then red, when they run high. The apps in the bottom dock have readable names, such as `VS Code`, Activity is a single line that unfolds, and "Theme" changes the colour.
- **One `Settings` drawer.** Connections (Claude, ElevenLabs, WhatsApp), voice, language, model and general settings in one place. It shows whether a key is connected, never the key itself.
- **Auto Split-Screen.** Apps, browser pages and drafts that Jarvis opens appear side by side with it, without Alt+Tab (`jarvis/pc/beside.py`, `jarvis/ui/split.py`).
- **Quicker in apps.** Songs in Spotify have a shortcut of their own (`jarvis/tools/spotify.py`), and Jarvis brings apps to the front faster and checks that they are there.
- **`Auto` model.** On from the start. Small, quick Claudes answer short questions, carry out simple commands, and take care of messages and reminders, which saves time and money. The model you chose does the rest.
- **Speed and cost log.** Each request's time and estimated cost go to `data/logs/perf.jsonl`, and `scripts/perf_report.py` sums them up. `.env.example` shows which keys Jarvis can use. Both are explained under [Settings](#settings).
- **Calmer checks on GitHub.** The full `Jarvis checkup` runs once a week instead of sending emails about every push. The fast `Does Jarvis start?` runs when the code changes.

## Start

1. If Jarvis came with a setup file, start it with its icon on the desktop or in the start menu. If you have downloaded this folder from GitHub, install Python 3.13 from https://www.python.org/downloads/ first and double-click **Set up Jarvis**, once: it loads the packages and the speech models. Then double-click **Start Jarvis** (Windows may show it as `Start Jarvis.bat`). The very first start takes about half a minute, later ones about ten seconds. For an icon on the desktop, right-click the file and choose Show more options, Send to, Desktop (create shortcut). Don't move the file itself, it only works in its folder.
2. The first time, Jarvis asks for a Claude key. Press "Open the key page" (https://platform.claude.com/keys/api-keys), sign in, or sign up if you have no account there, and create a key. Copy it straight away, because the page shows it only once. Then paste it into Jarvis and save. You only do this once.
3. Using Claude costs money, and a new account needs some credit before Jarvis can answer. You add it on the same site, under Billing. A Claude subscription doesn't pay for Jarvis by itself, but Max, Ultra and Team come with monthly API credit, which you claim on claude.ai, in the settings under Billing. The System box in the window shows an estimate of what Claude has cost in this session. ElevenLabs isn't included.

Closing the window ends Jarvis. Your conversations, reminders and what you asked Jarvis to remember stay. While it is minimised, it keeps listening.

Reminders sound only while Jarvis is open and the PC is awake. "Hey Jarvis, start with Windows" makes it open by itself, minimised, whenever you sign in; the same words with "don't" end that.

## What to say

Say "Hey Jarvis" and then what you want, in one breath or after the short chime. Or click the orb and talk: that also works with the microphone switched off, which then opens for this one sentence. After an answer you can carry on for six seconds without saying the name again, up to five times in a row. Typing works at any time. What you type while Jarvis is still busy waits its turn. Jarvis calls you "sir"; if you'd like something else, say "Hey Jarvis, call me ..." and it remembers.

- "Hey Jarvis, what's using up my memory?" "What am I holding?" "What does this error on my screen mean?"
- "Hey Jarvis, find the PDF about my lease and sum it up." "Make a PowerPoint about solar energy with eight slides." "Put my costs of this month into an Excel file, with a chart."
- "Hey Jarvis, remind me every weekday at nine to take my tablets." "Every morning at eight, tell me the news about AI." "Move the photos in Downloads to a new folder called Holiday."
- "Hey Jarvis, remember that I like short answers." "What did we say about the trip to Goa last week?"
- "Hey Jarvis, text my sister that I'm running late." "Download the video Priya sent and cut the first ten seconds."
- "Hey Jarvis, make me a website exactly like Flipkart." "Make the header red." "Research which scooter suits me, and be thorough."
- "Hey Jarvis, what's the weather in Mumbai?" "Show me the sports news." "What song is this?" "What's on my notepad?" "Make the window orange."

You can also use it like this:

- **Files and pictures.** Click the paper clip, drop them on the window, or paste a picture with Ctrl+V. Then ask about them: "What does this letter want from me?" Up to ten go with one message, each up to 30 MB. When Jarvis sums up a document, it names the page, slide or sheet behind each point. In a Word file it also sees tracked changes: "What did the other side change?"
- **Copying.** "Copy" beside an answer takes it along to Word, a mail or a chat, with its headings and tables. Or say it: "Write a birthday wish for Priya and copy it." Then press Ctrl+V where you want it.
- **Earlier conversations.** The clock button or Ctrl+H shows them all. Search them, open one to go on with it, or delete it. If you don't want them kept, switch that off there.
- **By itself.** Once every morning between 5 and 12, when you are at the PC, Jarvis tells you the day, the weather and today's reminders. It also warns you when the battery is low or a drive is almost full. It doesn't talk into a call, a film, a game or a presentation. That costs nothing at Claude. "Hey Jarvis, no more morning briefings" ends it, and the same goes for the warnings.
- **Jobs on time.** "Every Friday at five, look up the price of that phone and add it to my list." Jarvis does it by itself then, also while you are away, and tells you when you are back. "Next up" in the drawer "Apps and system" shows what comes next. Click the date to see, delete or add something for today, and ask Jarvis for any other day. Jarvis has to be open and the PC awake; if not, it makes up for it within 12 hours. A job costs at Claude what it would cost if you asked for it yourself.
- **Skills.** Ask for something Jarvis can't do yet, such as renaming your photos by date, and it can build a skill for it. Four agents share the work: one plans, one writes the code, one tests it, and one runs it. You see the plan, the code and the tests before anything runs. A finished skill is kept in the `skills` folder, and Jarvis uses it whenever it fits. The first time, the card also offers to always allow it.

You can go on after a short breath, such as "and play a song": Jarvis takes it as the rest of your request. If it didn't catch something, it listens again by itself. Before a big task, such as a presentation, it first asks what it needs to know. To interrupt or correct it, click the orb and say what you want instead, or say "Hey Jarvis" or "Hey Jarvis, stop". While Jarvis is speaking it hears you most of the time, better after its first sentences. The orb, the Stop button and the Esc key always work.

**Keys:** Enter sends, Shift+Enter begins a new line. Esc says "No" to an open question and otherwise stops Jarvis. Ctrl+Space talks, like a click on the orb. Ctrl+N begins a new conversation, Ctrl+H shows earlier ones, Ctrl+M switches the mic on or off, and F11 fills the whole screen.

## The window

In the middle is the orb. It moves with your voice and with Jarvis's, drifts while Jarvis works, and rests otherwise. Click it to talk. Everything else stays out of sight until it matters.

- **Below the orb**: what goes on in one line, and a pill with the model, how long it took and what Claude has cost since the start. Click the pill to see the steps.
- **Cards**: the music that is playing, a file, video or website that is ready ("Open" asks Jarvis to open it), a draft, and what needs your OK. They only come when there is something to do.
- **Conversation**: a long answer, or the third question, moves the orb up and gives the conversation the room. The arrow at its right goes back to the orb, and "Show the conversation" brings it back.
- **Bottom**: where you type, with files, the microphone, the voice and send. "Stop" is there while Jarvis works.
- **Top right**: the clock button has your recent conversations. The four squares open "Apps and system": the time, the weather (a click on the name changes the city, one on the sky shows the next days), your reminders with "+ Add", the processor, memory and battery, the model, the voice, your favourite apps, the volume and "Theme". The processor and the memory turn amber from 75 percent and red from 85. A click on them shows what is using the PC, and there you can also close a program. "All apps" also has your folders and the pages of Windows' settings, and the star there makes an app a favourite. The gear opens the settings.
- **Less motion.** If "Animation effects" is off in Windows (Settings, Accessibility, Visual effects), the orb doesn't drift or breathe. It still shows the voice.
- **The colours.** Click "Theme" for one of twelve colours. It stays until the next start, or for good with "Keep this colour".
- **Settings.** Click "Settings" at the top right, or press Ctrl+comma. "Connections" shows whether Claude, ElevenLabs and WhatsApp are connected, and there you change a key. "Voice" has the voice, the language, the microphone and how easily Jarvis hears its name. "Model" has the model, how hard it thinks, and the cost. "General" has the morning briefing, the warnings, starting with Windows, your conversations, what Jarvis remembers, the colour, the city and the news. A key itself is never shown.
- **Beside an app.** When Jarvis opens an app, a web page, an email draft or a file, or works in an app, that window gets the left 70 percent of the screen, and Jarvis stands beside it as a narrow panel. "Expand" at the top, or F11, makes Jarvis large again. If you don't want that, take the tick from "Open apps beside Jarvis" under "All apps".
- **By asking.** The news, the notepad, the music and timers have no panel. Ask Jarvis for them.
- **Another model.** Jarvis thinks with Claude Opus 5.6. Click its name beside "Mind" in "Apps and system" to choose another Claude and to see what each of them costs. Your conversation goes on, and the voice, your files, what Jarvis remembers and what it has to ask you stay the same. One more click goes back to the model before. "Auto", at the top of that list, is on from the start and saves time and money: Claude Haiku answers short questions and does simple commands such as "play" and "open", Claude Sonnet takes care of messages and reminders, and the model you had chosen does everything else, such as documents, code, websites and research. Click a model to have it do everything.

## A better voice with ElevenLabs

Without it, Jarvis speaks with a voice that is built in. With a key from ElevenLabs it sounds more natural, and ElevenLabs also turns what you say into text. Open "Settings" at the top right, click "Add key" beside ElevenLabs, press "Open the key page", sign in and create a key. If you are asked what it may do, allow text to speech, speech to text and reading voices. Copy the key straight away, because the page shows it only once. Then paste it into Jarvis and save. Jarvis picks a voice and says hello. In the same place you can listen to other voices or go back to the built-in one.

- It uses the credit of your ElevenLabs account. By the price list of 24 December 2026, a minute of speech costs about 4 US cents and an hour of listening 20. The free plan may not be enough; the smallest paid one costs 6 dollars a month. You have to be 18 or older.
- What you say after "Hey Jarvis", or while Jarvis waits for your answer, goes to ElevenLabs as sound, and so does the text Jarvis reads aloud. ElevenLabs keeps both in the history of your account. On its site, under "Data use", you can forbid it to learn from them.
- Some voices stop working on 31 December 2026. If yours is one of them, Jarvis picks another and tells you.
- If Jarvis suddenly sounds different, ElevenLabs couldn't be used and the built-in voice has taken over. A message in the window says why.

## Hindi and Hinglish

Type in English, Hindi or Hinglish, mixed and in short spellings if you like: "Rahul ko msg kro ki main 10 minute late hoon." Jarvis answers in the same language and letters. It does so in other languages too: Punjabi, Haryanvi, Bengali, Marathi, Gujarati, Tamil, Telugu, Kannada, Malayalam, Odia, Assamese, Urdu, Nepali, Sindhi, Bhojpuri, Rajasthani, Maithili, Chhattisgarhi and Konkani from India, and Korean, Japanese, German, French, Spanish, Chinese, Arabic, Russian and 22 more from the rest of the world. To talk with it in any but English you need ElevenLabs (see above), because what is built in knows only English. Without it, those answers are only on the screen. Jarvis finds out by itself which language it is, and changes when you do. If it often takes yours for a similar one, such as Punjabi for Hindi, click the name beside "Voice" and choose it under "The language you talk in". Haryanvi, Bhojpuri, Rajasthani, Maithili and Chhattisgarhi are read aloud by the Hindi voice, Konkani by the Marathi one.

Yes: "haan", "theek hai", "kar do". No: "nahi", "mat karo". Stop: "ruko", "bas", "rehne do". "Band karo" alone also stops Jarvis; to close something, say what: "Chrome band karo". If Jarvis isn't sure, it asks again. The window itself stays in English.

## When Jarvis asks first

What you ask for in your own words, Jarvis does without asking again: it makes the website and opens it, moves the files, deletes the one you named, shuts the PC down after a countdown that you can stop. Harmless things happen at once anyway, such as opening apps and web pages, looking for files, setting the volume, or reading a file in your own folders.

It asks when something isn't your own idea, such as when a page or a file it has read led to it, when it isn't clear what you meant, and always before these:

- running a script or opening a program, building a new skill, or running one that has changed since you agreed to it;
- deleting a folder you haven't named, more than 25 things at once, or what is in the Recycle Bin; moving more than 60 things at once;
- reading a file whose name suggests that it holds passwords;
- in other apps: deleting or installing something, or agreeing to something for you.

It asks aloud, and a card on the screen shows exactly what is about to happen. Say yes or no, type it, or click. You never have to click.

- No answer counts as no. Deleted files go to the Recycle Bin. When Jarvis replaces a file, the old version stays in `data\backups`.
- By itself, Jarvis never opens saved passwords, keys or browser data, and never changes anything in the folders of Windows, of your programs or of Jarvis itself.

**A yes is a real yes.** Scripts and skills don't run in a sandbox. Once you have agreed, they can do anything you can do on this PC. If a card doesn't make sense to you, say no and ask Jarvis what it is for.

## Other apps, web pages, WhatsApp and videos

Jarvis can work in another app or on a web page: read it, press buttons and fill in fields. "Hey Jarvis, in WhatsApp, write to Asha that I'm ten minutes late." "Fill in this form, but don't send it."

- Name the app or the site, and Jarvis uses it. If you haven't named it, Jarvis asks the first time whether it may. What is in that window then goes to Anthropic.
- A message goes out at once if you have said its words and whom it is for: "Text Asha on WhatsApp that I'm on my way" sends exactly "I'm on my way". If the words are Jarvis's own, it reads them to you first and sends them after your yes. Right before it deletes, installs or agrees to anything, it always asks and shows you what the window says and all that goes with it. For an email that you'd rather send yourself, it opens Gmail with the text filled in, and you press Send.
- To type a message, it brings the app to the front. Leave keyboard and mouse alone for that moment; if you touch them, it stops. The strip at the top of the screen says what Jarvis is doing and has a Stop button.
- It never pays or orders, never reads or types passwords, codes or card numbers, and stays out of banks, password managers and private windows. Some programs, such as games, can't be used this way.
- **Web pages.** "Find the cheapest morning train to Pune on Friday." "Fill in this form." Jarvis does that by itself in a browser window of its own, beside the main one. Sign-ins made there last, but it doesn't know those of your own browser. Right before something is sent, booked or agreed to, it tells you what it is and asks; a spoken yes is enough. Passwords, codes and paying stay with you.
- **WhatsApp.** The first time, a code appears in that window. On your phone open WhatsApp, Linked devices, Link a device, and point it at the code. Jarvis notices and carries on. When you say whom to write to and what, the message goes out at once. When Jarvis has written the text itself, it reads it out first and waits for your yes. It also reads chats and downloads what somebody has sent, into `Downloads\WhatsApp`. WhatsApp doesn't officially support being used by a program, so use this for your own ordinary messages only, not for many people at once.
- **Music.** "Play [song name] by [artist] on Spotify" searches in the Spotify app, presses play and checks that it plays. "Pause", "next song" and "previous song" work for whatever is playing.
- **Videos and pictures.** Cut, join, faster, slower, backwards, mute, music, text in any language, 9:16 or square, small enough for WhatsApp, MP3, GIF. The original always stays as it is, and the new file opens when it is ready. Jarvis draws pictures too: "Make an invitation for Aarav's birthday, in Hindi." Posters, cards, logos, menus, certificates and diagrams, as a picture or as a PDF to print, with your own photo in it if you like. That takes a minute or two. Then say what should be different, or "take that back". It can't make pictures that look like photos.

## Websites

Say what it is for, and a window opens in which the site grows while Jarvis builds it. You can talk about something else meanwhile; after a few minutes Jarvis says that it is ready. Then say what you'd like changed, or "take that back", which works for the last 20 changes. "Show me the website" opens it again.

- The sites are in `Documents\Websites`, each in its own folder. They work by double-clicking `index.html`, on phones too, and any web host can put the folder online as it is.
- Name a site, as in "make me one exactly like Flipkart", and Jarvis opens it in a hidden browser, on a large screen and as on a phone, measures it, and builds yours with the same arrangement, colours, sizes and functions. Then it holds the two side by side and corrects what differs. The name, logo, texts and photos are your own, because those belong to the other company. Some sites don't let themselves be looked at (in December 2026 Zomato and Swiggy); then Jarvis says so and works from what is known about them, which is less exact. "Make my own website www... again" takes over everything, the name, logo, texts and pictures too. Say that it is yours.
- Shops, prices and reviews in a site are examples. Nothing is charged and no order is sent: for a real business, somebody still has to connect payment and delivery. The photos are free ones from Openverse. `credits.html` names who took them, and it has to stay on the site.
- A large site costs about one to two dollars of your Claude credit, one like another site two to three, a small one much less, a change a few cents.

## What leaves this PC

- The Mic and Voice buttons switch listening and speaking off. With the mic off, the microphone is really closed. The microphone is on from the first start. Until it hears "Hey Jarvis", sound is only checked in memory. What you say after that is turned into text here and only the text is sent, unless you use ElevenLabs (see above). Jarvis never saves sound.
- Anybody in the room can talk to Jarvis: switch the mic off or close Jarvis if that matters. While the PC is locked the microphone is closed, and it opens again when you unlock it.
- What you say and type goes to Anthropic, and so does whatever Jarvis needs for the answer: the text of files it reads, what it remembers about you, results of scripts, what is in the window of an app you let it use, what it reads on web pages or in a WhatsApp chat you ask about, and a picture of the screen, a picture through the camera or the copied text if you asked for that or agreed to it. The camera is on for about two seconds then, and the picture isn't kept. The sign-ins of its own browser stay on this PC, in `data\browser`.
- Your conversations are kept only on this PC, in `data\conversations`. When you go on with an earlier one, or ask about it, it goes to Anthropic again. Files and pictures that you attach go there with your message.
- The weather comes from Open-Meteo and the headlines from Google News. They learn the city and the topic you have chosen, and nothing else about you. Like every site, they see the address of your internet connection. For a website, Openverse learns two or three words for photos, such as "indian food", and typefaces come from the library Fontsource.
- Anthropic keeps these requests for 30 days. If a safety check declines one, another Claude model may answer it.
- Your keys are kept in the file `.env` in this folder. The Claude key is only ever sent to Anthropic, the ElevenLabs key only to ElevenLabs.

## Settings

Most of them are in the window, under "Settings". You can also close Jarvis, open `data\settings.json` with Notepad, change a value, save, and start Jarvis again.

| Name | What it does |
|---|---|
| `effort` | How hard Claude thinks: `low`, `medium`, `high`, `xhigh` or `max`. More takes longer and costs more. |
| `wake_threshold` | From 0.1 to 0.9. Lower it if Jarvis doesn't hear its name, raise it if it wakes up by itself. |
| `voice_speaker` | The built-in voice, a number from 0 to 108. 95 is the usual one, 23 is deeper. |
| `voice_model` | The ElevenLabs model that speaks. Leave this as it is. |
| `language` | What Jarvis listens for: `auto` is any language, `both` is Hindi and English, `en` only English. Or the code of one language, such as `pa` or `ko`. The list in the voice panel sets it too. |

**Keys in a file.** You can also enter the keys without the window: copy `.env.example` to `.env` in the same folder and fill in `ANTHROPIC_API_KEY` (needed) and `ELEVENLABS_API_KEY` (optional). Never write a real key into `.env.example`, because that file is shared and `.env` is not.

**Speed and cost.** To see the average time and cost, the slowest tools and the most expensive requests, open a command window in the Jarvis folder and run `.venv\Scripts\python.exe scripts\perf_report.py`. It reads `data\logs\perf.jsonl`, which stays on this PC and holds only times, costs and the names of models and tools, never what you or Jarvis said.

## If something doesn't work

- **Jarvis doesn't hear you.** Look at the Mic button. In Windows, open Settings, Privacy & security, Microphone, and let desktop apps use it. If that is right, open Settings, System, Sound, and see whether the right microphone is chosen and its bar moves when you speak.
- **Jarvis says that the account has no credit.** Add some on the Anthropic site, under Billing. **You want to use another Claude key.** Open "Settings" and click "Change key" beside Claude.
- **You want to know what is wrong.** Close Jarvis first. Open the Jarvis folder in File Explorer, click into the address bar, type `cmd` and press Enter. Then copy this line, paste it there and press Enter: `.venv\Scripts\python.exe -m jarvis --check`. It tries every part and prints a line about each.
- **Details for someone who helps you** are in `data\logs`. The key and your conversations are never written there.

## Jarvis on other devices

- **One page for all of them**: `installer\out\site` is a finished website. Online, it recognises the device of whoever opens it and shows the right button and steps. `installer\README.md` says how to make it, `app\READ ME.md` how to put it online.
- **iPhone, iPad, Android, Mac, Linux and Chromebook**: the folder `app` is a Jarvis for the browser that can be installed like an app. It talks and listens, looks things up, reads photos, sets timers, and prepares messages, calls, routes and calendar entries for you to send. It can't control the device the way this one controls the PC. `app\READ ME.md` says how to put it online and how to install it.
- **Another PC with Windows 11 or 10**: a setup file brings this Jarvis there, without your keys and data. `installer\README.md` says how to make it.

## Credits and licences

- The "Hey Jarvis" wake word model comes from openWakeWord. Its licence is CC BY-NC-SA 4.0, so Jarvis is for personal, non-commercial use only.
- The voice is made with piper-tts, which is under the GPL-3.0. The recordings behind it: CSTR VCTK Corpus, University of Edinburgh, CC BY 4.0.
- Speech is understood by Whisper from OpenAI (MIT), through faster-whisper (MIT). Silero VAD (MIT) notices when you stop talking. The letters of the window are Rajdhani by the Indian Type Foundry and Orbitron by Matt McInerney (both SIL Open Font License 1.1).
- The weather data is by Open-Meteo.com (CC BY 4.0), free for non-commercial use. The headlines are from Google News, for personal use. Videos are edited with FFmpeg (GPL-3.0), which comes with imageio-ffmpeg (BSD-2-Clause).
- Websites use icons from Lucide (ISC licence) and typefaces under the SIL Open Font License, loaded through Fontsource. Their licences lie in the folder of each site.
