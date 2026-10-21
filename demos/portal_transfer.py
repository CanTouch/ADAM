"""Portal transfer demo: a fixed routine that enters jobs from a CSV into a web form.

No AI model is involved; every step is written out below. For each row it fills in
Selenium's practice form (job_id, client, notes, status, and <job_id>.txt as the upload),
submits it, and checks for "Form submitted" and "Received!". At the end it shows a
results table in the browser.

  .venv/bin/python -m demos.portal_transfer [--csv jobs.csv] [--headed] [--record]

--headed shows the browser window. --record films it the way Adam's record mode does:
video and trace in ~/Videos/adam-demos/portal-transfer-demo-<YYYYMMDD-HHMM>/, a caption
for every step, and an orange outline on the field about to be used.
Adam runs it with --headed --record when you say "run the portal transfer demo".
"""
import argparse
import csv
import html
import sys
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):  # run as a file: .venv/bin/python demos/portal_transfer.py
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import SCREENSHOTS_DIR
from tools.browser_playwright import (CAPTION_JS, DEMOS_DIR, HIGHLIGHT_MS, OUTLINE_JS, SLOW_MO,
                                      TIMEOUT_MS, TYPE_DELAY, VIDEO_SIZE)

URL = "https://www.selenium.dev/selenium/web/web-form.html"
FILES_DIR = DEMOS_DIR  # jobs.csv and the <job_id>.txt files to upload
CSV_PATH = FILES_DIR / "jobs.csv"
TASK_NAME = "portal-transfer-demo"
HEADED_SLOW_MO = 500
HOLD_MS = 5000  # how long the results table stays up, so it's in the video
ATTEMPTS = 2    # the first try and one retry

# CSV status -> the dropdown option's visible text. Anything else is not guessed.
STATUS_LABELS = {"Completed": "One", "In progress": "Two", "Scheduled": "Three"}
CONFIRMATION = ("Form submitted", "Received!")
COLUMNS = ("job_id", "client", "status", "result", "reason")

FORM = "form"
JOB_ID = 'input[name="my-text"]'
CLIENT = 'textarea[name="my-textarea"]'
NOTES = 'input[name="my-password"]'
STATUS = 'select[name="my-select"]'
UPLOAD = 'input[name="my-file"]'
SUBMIT = 'button[type="submit"]'

RESULTS_PAGE = """<!doctype html><title>Portal transfer results</title>
<style>
  body {{ font: 18px/1.5 sans-serif; margin: 40px; background: #fff; color: #222; }}
  table {{ border-collapse: collapse; margin-top: 16px; }}
  th, td {{ border: 1px solid #ccc; padding: 8px 14px; text-align: left; }}
  th {{ background: #f2f2f2; }}
  .OK {{ color: #11772b; font-weight: bold; }}
  .FAILED {{ color: #b3261e; font-weight: bold; }}
</style>
<h1>Portal transfer results</h1>
<p>{summary}</p>
<table><tr>{head}</tr>{rows}</table>"""


class RowFailed(Exception):
    """A row that can't succeed, so it isn't retried (e.g. a status with no dropdown option)."""


def summary(results):
    ok = sum(r["result"] == "OK" for r in results)
    return f"Processed {len(results)}, OK {ok}, failed {len(results) - ok}"


def read_jobs(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = {"job_id", "client", "notes", "status"} - set(reader.fieldnames or [])
        if missing:
            raise SystemExit(f"{path} is missing the column(s): {', '.join(sorted(missing))}")
        return [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]


class Routine:
    def __init__(self, page, url, files_dir, screenshots_dir, record, total):
        self.page = page
        self.url = url
        self.files_dir = Path(files_dir)
        self.screenshots_dir = Path(screenshots_dir)
        self.record = record
        self.total = total

    def caption(self, text):
        """Record mode: the caption bar at the bottom of the page, as in Adam's record mode."""
        if self.record:
            self.page.evaluate(CAPTION_JS, text)

    def field(self, selector):
        """The element, outlined in orange first in record mode."""
        target = self.page.locator(selector)
        if self.record:
            target.scroll_into_view_if_needed()
            target.evaluate(OUTLINE_JS, HIGHLIGHT_MS)
        return target

    def type(self, selector, value):
        target = self.field(selector)
        if self.record:  # key by key, so the video shows it
            target.fill("")
            target.press_sequentially(value, delay=TYPE_DELAY)
        else:
            target.fill(value)

    def attempt(self, n, job):
        """Fill in and submit the form once. Returns '' when the confirmation shows, else why not."""
        step = lambda what: self.caption(f"Row {n} of {self.total}: {job['job_id']} {what}")
        self.page.goto(self.url, wait_until="domcontentloaded")
        self.page.wait_for_selector(FORM)
        step("opening the form")
        step("entering the job ID")
        self.type(JOB_ID, job["job_id"])
        step("entering the client")
        self.type(CLIENT, job["client"])
        step("entering the notes")
        self.type(NOTES, job["notes"])
        step("choosing status")
        label = STATUS_LABELS.get(job["status"])
        if label is None:
            step(f"has unknown status '{job['status']}', skipping")
            raise RowFailed(f"unknown status: {job['status']}")
        self.field(STATUS).select_option(label=label)
        upload = self.files_dir / f"{job['job_id']}.txt"
        step(f"uploading {upload.name}")
        if not upload.is_file():
            raise RowFailed(f"missing file: {upload}")
        self.field(UPLOAD).set_input_files(upload)
        step("submitting")
        with self.page.expect_navigation(wait_until="domcontentloaded"):
            self.field(SUBMIT).click()
        self.page.wait_for_load_state("load")
        step("checking the confirmation")
        text = self.page.inner_text("body")
        if all(s in text for s in CONFIRMATION):
            return ""
        return "no confirmation after submit"

    def process(self, n, job):
        """One CSV row: up to ATTEMPTS tries. Returns its line for the results table."""
        reason = ""
        for _ in range(ATTEMPTS):
            try:
                reason = self.attempt(n, job)
            except RowFailed as e:
                reason = str(e)
                break
            except Exception as e:  # a timeout or a page that didn't load: worth one more try
                reason = f"error: {str(e).splitlines()[0]}"
            if not reason:
                break
        result = {"job_id": job["job_id"], "client": job["client"], "status": job["status"],
                  "result": "FAILED" if reason else "OK", "reason": reason, "screenshot": ""}
        line = f"Row {n} of {self.total}: {job['job_id']} {result['result']}"
        if reason:
            self.caption(f"{line}: {reason}")
            result["screenshot"] = self.screenshot(job["job_id"])
            line += f": {reason}\nScreenshot: {result['screenshot']}"
        print(line, flush=True)
        return result

    def screenshot(self, job_id):
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        path = self.screenshots_dir / f"{job_id}-failed-{datetime.now():%Y%m%d_%H%M%S}.png"
        try:
            self.page.screenshot(path=str(path))
        except Exception as e:
            return f"not saved ({e})"
        return str(path)

    def show_results(self, results, hold):
        head = "".join(f"<th>{c}</th>" for c in COLUMNS)
        cell = lambda r, c: (f'<td class="{r[c]}">' if c == "result" else "<td>") + html.escape(r[c]) + "</td>"
        rows = "".join("<tr>" + "".join(cell(r, c) for c in COLUMNS) + "</tr>" for r in results)
        self.page.set_content(RESULTS_PAGE.format(summary=html.escape(summary(results)), head=head, rows=rows))
        self.caption(f"Done: {summary(results)}")
        print(summary(results), flush=True)
        if hold:  # the only timed wait: the user asked for the table to stay up for the video
            self.page.wait_for_timeout(hold)


def finish(context, page, folder):
    """Close the context (Playwright only writes the video then). Returns where the files are."""
    if not folder:
        context.close()
        return ""
    video, trace = page.video, folder / "trace.zip"
    try:
        context.tracing.stop(path=str(trace))
    except Exception as e:
        trace = f"not saved ({e})"
    finally:
        context.close()
    try:
        video = video.path()
    except Exception as e:
        video = f"not saved ({e})"
    return f"Demo video: {video}\nTrace: {trace}"


def run(csv_path=CSV_PATH, headed=False, record=False, *, url=URL, files_dir=FILES_DIR,
        screenshots_dir=None, hold=HOLD_MS):
    """Run the routine. Returns (results, saved): one dict per CSV row, and in record mode the
    'Demo video: ...' and 'Trace: ...' lines ('' otherwise)."""
    from playwright.sync_api import sync_playwright

    jobs = read_jobs(csv_path)
    folder = DEMOS_DIR / f"{TASK_NAME}-{datetime.now():%Y%m%d-%H%M}" if record else None
    screenshots_dir = screenshots_dir or folder or SCREENSHOTS_DIR
    slow_mo = HEADED_SLOW_MO if headed else SLOW_MO if record else 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed, slow_mo=slow_mo)
        options = {"viewport": VIDEO_SIZE}
        if folder:
            folder.mkdir(parents=True, exist_ok=True)
            options.update(record_video_dir=str(folder), record_video_size=VIDEO_SIZE)
        context = browser.new_context(**options)
        if folder:
            context.tracing.start(screenshots=True, snapshots=True)
        context.set_default_timeout(TIMEOUT_MS)
        page = context.new_page()
        try:
            routine = Routine(page, url, files_dir, screenshots_dir, record, len(jobs))
            results = [routine.process(n, job) for n, job in enumerate(jobs, 1)]
            routine.show_results(results, hold)
        finally:
            saved = finish(context, page, folder)
            browser.close()
    return results, saved


def main(argv=None):
    parser = argparse.ArgumentParser(description="Enter each job from the CSV into the web form.")
    parser.add_argument("--csv", type=Path, default=CSV_PATH, help=f"jobs file (default {CSV_PATH})")
    parser.add_argument("--headed", action="store_true",
                        help="show the browser window (1280x720, slowed down)")
    parser.add_argument("--record", action="store_true",
                        help="film it: video, trace, captions and an orange outline")
    args = parser.parse_args(argv)
    _, saved = run(args.csv, args.headed, args.record, hold=HOLD_MS if args.headed or args.record else 0)
    if saved:
        print(saved, flush=True)


if __name__ == "__main__":
    main()
