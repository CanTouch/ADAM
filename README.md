# A.D.A.M

Adam is a personal computer agent for the Linux desktop. You tell it what you want, by typing or by voice, and it does the job one step at a time: finding and organising files, writing notes, reading your Obsidian vault, opening apps and windows, and working in a web browser. Before anything destructive, it stops and asks you.

**Demo video:** [Watch the 1-minute demo](https://drive.google.com/file/d/1mdsB-dr-N_xFl7QsHNmA5UgzLZhvrqYn/view?usp=sharing)

## What Adam can do

- **Voice or typed commands.** Type in Adam's window, or press a shortcut and speak. Speech is turned into text on your own computer (faster-whisper), and Adam can answer out loud (Piper). No audio leaves the machine.
- **Files.** List, read, search, move and rename files, send them to the Trash, and write markdown notes to `~/AgentSandbox/notes`.
- **Obsidian vault.** Search and read the notes in your vault. Adam never changes the vault.
- **Desktop.** Open installed apps, files and folders; list, focus, minimise and close windows.
- **Web.** Search the web (DuckDuckGo, no key needed) and drive a browser (see below).
- **Memory.** "Remember that..." keeps a fact across restarts; "forget..." removes it.
- **Screen recording.** "Start recording" / "stop recording" films the whole screen through OBS Studio.

### Approval before destructive actions

Adam asks you to answer `y` or `n` (typed or spoken) before it:

- deletes a file (it goes to the Trash)
- moves or renames a file
- clicks or types into a form in your own Chrome
- adds to a note that already exists
- forgets something from its memory

Reading, searching and opening things happen straight away. In the separate Playwright browser, clicks and form filling run without asking, so a task or a recorded demo can go from start to finish.

Every action, with its approval decision and result, is logged to `~/AgentSandbox/logs/adam_log.txt`.

## Two browser backends

| | Chrome Bridge (default) | Playwright |
|---|---|---|
| Browser | Your own Google Chrome, already signed in to your accounts | A separate headless Chromium, nothing shared with your Chrome |
| How it connects | The Adam Bridge extension in `extension/` talks to Adam over a local WebSocket (127.0.0.1, token-protected) | Playwright starts and controls the browser |
| Good for | Everyday tasks on sites you're logged in to; "use this tab" works on the page you're looking at | Repeatable runs and recorded demos |
| Clicks and forms | Ask first | Run without asking |

Pick the default with `"browser_backend"` in `config.json` (`"chrome_bridge"` or `"playwright"`). To use Playwright for one task, include the words **"use the playwright backend"** in the request.

### Record mode (Playwright)

A Playwright task that includes the word **"record"** is filmed. For example:

> Use the playwright backend and record a demo of searching for Linux Mint on duckduckgo.com

- The video (1280×720 .webm) and a Playwright trace (`trace.zip`) are saved to `~/Videos/adam-demos/<task-name>-<YYYYMMDD-HHMM>/`. Adam shows both paths when the task ends, even if a step failed.
- To name the folder, put the name in quotes after the word "task": `record task "Portal Transfer Demo"` saves to `portal-transfer-demo-20261020-2215/`. Without a quoted name the folder is `adam-task-<YYYYMMDD-HHMM>/`. The rest of the request is never used for the name.
- A caption bar at the bottom of the page says what Adam is about to do ("Step 3: clicking 'Submit'"), and the element it's about to use is outlined in orange. Actions are slowed down so viewers can follow.
- Open the trace with `.venv/bin/playwright show-trace trace.zip` to step through every action with screenshots and page snapshots.
- With the Chrome Bridge backend, "record" keeps its usual meaning: an OBS screen recording.

### Portal transfer demo (fixed routine)

Say or type **"run the portal transfer demo"** and Adam runs `demos/portal_transfer.py`, a fixed script with no AI model in it. It reads `~/Videos/adam-demos/jobs.csv` and, for each job, fills in [Selenium's practice web form](https://www.selenium.dev/selenium/web/web-form.html): job ID, client, notes, the status in the dropdown (Completed → One, In progress → Two, Scheduled → Three) and `<job_id>.txt` as the upload. It submits the form and checks for "Form submitted" and "Received!".

- A status with no dropdown option, such as "Option 9", isn't guessed. The row is marked FAILED ("unknown status: Option 9"), a screenshot is taken, and the routine goes on to the next row. A missing upload file fails the row the same way. A submit that doesn't show the confirmation is tried once more before it's marked FAILED.
- At the end the browser shows a table of every row (job_id, client, status, result, reason) with a count of processed, OK and failed, for 5 seconds.
- Adam runs it in a visible window and filmed, like record mode, then shows the video and trace paths. Run it yourself with `.venv/bin/python -m demos.portal_transfer --headed --record` (each flag is optional; `--csv` picks another jobs file).

## Requirements

- Linux with an X11 desktop (developed on Linux Mint Cinnamon). Window tools use `wmctrl`; pop-ups use `notify-send`; spoken replies use `paplay`.
- Python 3.10 or newer, with Tkinter.
- An API key from [Groq](https://console.groq.com) (the default) or [OpenRouter](https://openrouter.ai). The model must support tool calling. Free tiers work, with rate limits.
- Google Chrome, for the Chrome Bridge backend.
- Optional: OBS Studio, for screen recording.

## Install

```bash
# System packages (Debian / Ubuntu / Mint)
sudo apt install python3-venv python3-tk wmctrl libnotify-bin pulseaudio-utils libportaudio2

# Get the code and its Python packages
git clone https://github.com/CanTouch/ADAM.git
cd ADAM
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# The browser Playwright drives
.venv/bin/playwright install chromium

# The voice Adam speaks with (the speech-recognition model downloads itself on first use)
mkdir -p ~/AgentSandbox/voices
.venv/bin/python -m piper.download_voices en_US-lessac-medium --download-dir ~/AgentSandbox/voices
```

### Your key and settings

```bash
cp .env.example .env                 # then put your Groq or OpenRouter key in .env
cp config.example.json config.json   # then set obsidian_vault to your vault folder
```

The key is read only from the environment: `GROQ_API_KEY` or `OPENROUTER_API_KEY`, whichever your `llm_provider` uses, loaded from `.env`. `config.json` holds settings and no secrets. Both files are ignored by git.

| Setting in `config.json` | What it does |
|---|---|
| `llm_provider` | `"groq"` (default, `https://api.groq.com/openai/v1`) or `"openrouter"` (`https://openrouter.ai/api/v1`). |
| `llm_model` | The model to use, e.g. `openai/gpt-oss-120b` on Groq or `deepseek/deepseek-chat` on OpenRouter. It must support tool calling: check [Groq's model list](https://console.groq.com/docs/models). |
| `fallback_models` | Models to try in turn when the main one is busy (OpenRouter only). |
| `max_tokens` | The longest answer the model may give (2048 by default). Providers count it toward their limits, so lower it if you see "requires more credits" or "request too large". |
| `obsidian_vault` | The folder of your Obsidian vault. Leave empty to turn the vault tools off. |
| `speak_replies` | `true` or `false`. The same as saying "voice on" / "voice off". |
| `browser_backend` | `"chrome_bridge"` or `"playwright"`. |

Restart Adam after changing either file. When the provider's rate limit is reached, Adam says so and when it resets.

To keep each request small, Adam sends at most 3,000 characters of a web page, and during browser tasks only the task and its last 6 messages. If the provider still says a request is too large (413), Adam tries once more with the last 2 messages and 1,000 characters of page text, then tells you the provider's limit. The action log shows the rough size of every request in tokens.

### Load the Adam Bridge extension in Chrome

1. Start Adam once (see below). On startup it writes `extension/config.js`, which holds the token the extension uses to connect.
2. In Chrome, open `chrome://extensions` and turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the `extension` folder of this project.

Adam's tab is grouped and labelled **Adam**. The **CHROME** light in Adam's window turns green when the extension is connected.

## Run

```bash
./run_adam.sh
```

- **Type:** write in the box at the bottom of the window and press Enter.
- **Speak:** click the microphone button. For a keyboard shortcut, add a custom shortcut in your desktop's keyboard settings that runs `/path/to/ADAM/run_adam.sh --listen`. Pressing it makes Adam listen without bringing its window forward; press it again when you've finished talking.
- **Stop:** say or type `stop`, or click the square button.
- **Voice replies:** say or type `voice off` or `voice on`.

Only one Adam runs at a time; starting it again brings the window forward.

The orb at the top shows what Adam is doing: blue is standing by, teal is listening, violet is working, sky blue is speaking, amber is waiting for your OK, and red means something went wrong.

## Where things are

| What | Where |
|---|---|
| Notes Adam writes | `~/AgentSandbox/notes/` |
| Screenshots | `~/AgentSandbox/screenshots/` |
| Action log | `~/AgentSandbox/logs/adam_log.txt` |
| Memory | `~/AgentSandbox/memory.md` |
| Recorded demos (Playwright) | `~/Videos/adam-demos/` |
| Crash report | `adam_error.txt` in the project folder |

## Tests

```bash
.venv/bin/python -m unittest tests.test_browser_playwright tests.test_llm_provider tests.test_portal_transfer
```

`tests.test_llm_provider` checks the provider settings, the rate-limit message (with a fake 429, no real request), and how requests are kept small, including the retry after a fake 413. The Playwright tests run a recorded Playwright task against a local page and check that the video and trace are saved, and that approvals behave as described above. `tests.test_portal_transfer` runs the portal transfer routine against a local copy of the form and checks which rows come out OK and FAILED, and that Adam's command runs the script without asking the model.

## License

MIT. See [LICENSE](LICENSE).
