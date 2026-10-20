"""Record mode end to end: a filmed task on a local page must leave a .webm video and a trace.

Run from the project folder: .venv/bin/python -m unittest tests.test_browser_playwright
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import approval
import tools
from tools import browser_playwright

PAGE = """<!doctype html><title>Adam test page</title>
<h1>Job upload</h1>
<input name="job" placeholder="Job name">
<button onclick="document.querySelector('h1').textContent = 'Uploaded ' + document.querySelector('input').value">
  Submit</button>"""


class RecordModeTest(unittest.TestCase):
    def test_record_mode_saves_video_and_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            page = tmp / "page.html"
            page.write_text(PAGE, encoding="utf-8")
            run = tools.FUNCTIONS
            with mock.patch.object(browser_playwright, "DEMOS_DIR", tmp / "demos"):
                note = tools.start_task("Use the playwright backend and record a demo of the job page",
                                        "chrome_bridge")
                try:
                    self.assertIn("Record mode", note)
                    run["open_url"](url=page.as_uri())
                    run["fill_form"](selector="input[name=job]", value="job-002.txt")
                    run["click"](selector="text=Submit")
                    self.assertIn("Uploaded job-002.txt", run["get_page_text"]())
                finally:
                    saved = tools.end_task()
                    tools.shutdown()
            videos = list((tmp / "demos").glob("*/*.webm"))
            self.assertEqual(len(videos), 1, saved)
            self.assertGreater(videos[0].stat().st_size, 0)
            self.assertTrue((videos[0].parent / "trace.zip").exists())
            self.assertIn(str(videos[0]), saved)


class ApprovalTest(unittest.TestCase):
    def test_playwright_clicks_and_forms_run_without_asking(self):
        tools.start_task("fill in the form", "playwright")
        try:
            self.assertFalse(approval.needs_confirm("click", {}))
            self.assertFalse(approval.needs_confirm("fill_form", {}))
            self.assertTrue(approval.needs_confirm("delete_file", {}))
        finally:
            tools.end_task()

    def test_chrome_still_asks(self):
        tools.start_task("fill in the form", "chrome_bridge")
        self.assertTrue(approval.needs_confirm("click", {}))
        self.assertTrue(approval.needs_confirm("fill_form", {}))


if __name__ == "__main__":
    unittest.main()
