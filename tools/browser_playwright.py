"""Browser tools in a separate, headless Chromium run by Playwright.

The other backend, tools/browser.py, works in the user's own Chrome. This one is used
when config.json has "browser_backend": "playwright", or when a task says "use the
playwright backend". Clicks and form filling here run without a y/n (see approval.py).

Record mode (a Playwright task that says "record") films the browser for a demo: the
video and a trace go to ~/Videos/adam-demos/<task-name>-<YYYYMMDD-HHMM>/, every step gets a
caption at the bottom of the page, and the element Adam is about to use is outlined in
orange first.

Everything runs on the agent's worker thread: Playwright's sync API must stay on the
thread that started it.
"""
import re
from datetime import datetime
from pathlib import Path

from config import SCREENSHOTS_DIR

MAX_TEXT_CHARS = 15000
DEMOS_DIR = Path.home() / "Videos" / "adam-demos"
VIDEO_SIZE = {"width": 1280, "height": 720}
SLOW_MO = 350        # ms pause before each browser action in record mode, so viewers can follow
HIGHLIGHT_MS = 600
TYPE_DELAY = 40      # ms per key when typing in record mode
TIMEOUT_MS = 15000
DEFAULT_TASK_NAME = "adam-task"
# The quoted name after the word "task": task "Portal Transfer Demo", task: 'jobs-upload'
TASK_NAME = re.compile(r"""\btask(?:\s*[:=]\s*|\s+)(?:"([^"]*)"|“([^”"]*)[”"]|'([^']*)'|‘([^’']*)[’'])""", re.I)

CAPTION_JS = """text => {
  let bar = document.getElementById('__adam_caption');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = '__adam_caption';
    bar.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2147483647;'
      + 'background:rgba(0,0,0,.85);color:#fff;font:20px/1.4 sans-serif;padding:10px 16px;'
      + 'pointer-events:none';
    document.documentElement.appendChild(bar);
  }
  bar.textContent = text;
}"""

OUTLINE_JS = """(el, ms) => new Promise(done => {
  const old = [el.style.outline, el.style.outlineOffset];
  el.style.outline = '3px solid orange';
  el.style.outlineOffset = '2px';
  setTimeout(() => { [el.style.outline, el.style.outlineOffset] = old; done(); }, ms);
})"""


def _task_name(text, n=80):
    """Record-mode folder name, only from the quoted name after "task", never the rest of the request:
    'record task "Portal Transfer Demo" on the jobs site' -> 'portal-transfer-demo'; no quoted name -> 'adam-task'.
    Characters that don't belong in a folder name (slashes and the like) are dropped."""
    m = TASK_NAME.search(text)
    if not m:
        return DEFAULT_TASK_NAME
    name = next(g for g in m.groups() if g is not None)
    name = re.sub(r"\s+", "-", name.strip().lower())
    name = re.sub(r"[^\w.-]", "", name).lstrip(".-")[:n]
    return name or DEFAULT_TASK_NAME


def _short(text, n=60):
    return text if len(text) <= n else text[:n] + "..."


def _name(selector):
    """How a caption names an element: the visible text for text=..., else the selector."""
    if selector.startswith("text="):
        return "'" + selector[5:].strip().strip("'\"") + "'"
    return selector


class PlaywrightBrowser:
    def __init__(self):
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self.recording = None  # folder for this task's video and trace, while in record mode
        self._step = 0
        self.current = ""  # caption of the step in progress

    def start_task(self, task, record):
        """Called before each Playwright task. Record mode starts a fresh, filmed browser."""
        self._step = 0
        if record:
            self.close()
            self.recording = DEMOS_DIR / f"{_task_name(task)}-{datetime.now():%Y%m%d-%H%M}"

    def end_task(self):
        """Called after each task, even one that failed. In record mode, close the context
        (Playwright only finishes the video then) and say where the files are."""
        if not self.recording:
            return ""
        folder, self.recording = self.recording, None
        if not self._context:
            return "Record mode was on, but Adam didn't use the browser, so nothing was filmed."
        video, trace = self._page.video, folder / "trace.zip"
        try:
            self._context.tracing.stop(path=str(trace))
        except Exception as e:
            trace = f"not saved ({e})"
        finally:
            self.close()
        try:
            video = video.path()
        except Exception as e:
            video = f"not saved ({e})"
        return f"Demo video: {video}\nTrace: {trace}"

    def close(self):
        """Close the browser. Safe to call any time; errors on the way out are ignored."""
        for part in (self._context, self._browser):
            if part:
                try:
                    part.close()
                except Exception:
                    pass
        self._context = self._browser = self._page = None

    def shutdown(self):
        self.end_task()
        self.close()
        if self._pw:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def page(self):
        """The page Adam works in, starting the browser on first use."""
        if self._page:
            return self._page
        from playwright.sync_api import sync_playwright
        try:
            if not self._pw:
                self._pw = sync_playwright().start()
            if self.recording:
                self.recording.mkdir(parents=True, exist_ok=True)
                self._browser = self._pw.chromium.launch(headless=True, slow_mo=SLOW_MO)
                self._context = self._browser.new_context(
                    viewport=VIDEO_SIZE, record_video_dir=str(self.recording), record_video_size=VIDEO_SIZE)
                self._context.tracing.start(screenshots=True, snapshots=True)
            else:
                self._browser = self._pw.chromium.launch(headless=True)
                self._context = self._browser.new_context(viewport=VIDEO_SIZE)
            self._context.set_default_timeout(TIMEOUT_MS)
            self._page = self._context.new_page()
        except Exception:
            self.close()
            raise
        return self._page

    def announce(self, what, target=None):
        """Record mode: caption the step, then outline the element about to be used."""
        if not self.recording:
            return
        self._step += 1
        self.current = f"Step {self._step}: {what}"
        self.caption(self.current)
        if target is not None:
            target.scroll_into_view_if_needed()
            target.evaluate(OUTLINE_JS, HIGHLIGHT_MS)

    def caption(self, text):
        self.page().evaluate(CAPTION_JS, text)

    def where(self):
        return f"Now at: '{self._page.title()}' {self._page.url}"


pw = PlaywrightBrowser()


def start_task(task, record):
    pw.start_task(task, record)


def end_task():
    return pw.end_task()


def shutdown():
    pw.shutdown()


def open_url(url):
    if not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):
        url = ("http://" if re.match(r"^(localhost|127\.|\[::1\])", url, re.I) else "https://") + url
    page = pw.page()
    pw.announce(f"opening {_short(url)}")
    page.goto(url, wait_until="domcontentloaded")
    if pw.recording:  # the new page needs the caption too
        pw.caption(pw.current)
    return pw.where()


def use_current_tab():
    raise RuntimeError("The Playwright browser is separate from your Chrome, so it can't use "
                       "your tab. Open the page with open_url instead.")


def click(selector):
    target = pw.page().locator(selector).first
    pw.announce(f"clicking {_short(_name(selector))}", target)
    target.click()
    pw.page().wait_for_load_state("domcontentloaded")
    return "Clicked. " + pw.where()


def fill_form(selector, value):
    target = pw.page().locator(selector).first
    pw.announce(f"typing '{_short(value, 40)}' into {_short(_name(selector), 40)}", target)
    if pw.recording:  # type key by key so the video shows it
        target.fill("")
        target.press_sequentially(value, delay=TYPE_DELAY)
    else:
        target.fill(value)
    return f"Filled {selector}."


def get_page_text():
    page = pw.page()
    pw.announce("reading the page")
    text = pw.where() + "\n\n" + page.inner_text("body")
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + f"\n... [truncated, page is {len(text):,} chars]"
    return text


def screenshot():
    page = pw.page()
    pw.announce("taking a screenshot")
    path = SCREENSHOTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}.png"
    page.screenshot(path=str(path))
    return f"Screenshot saved: {path}"
