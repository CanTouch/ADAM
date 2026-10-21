"""The portal transfer routine against a local copy of the web form, and Adam's command for it.

Run from the project folder: .venv/bin/python -m unittest tests.test_portal_transfer
"""
import csv
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import agent
from demos import portal_transfer

# Same field names and dropdown as the Selenium form: the options' values are 1/2/3, their text One/Two/Three.
FORM = """<!doctype html><title>Web form</title>
<form method="get" action="submitted-form.html">
  <input type="text" name="my-text">
  <input type="password" name="my-password">
  <textarea name="my-textarea"></textarea>
  <select name="my-select">
    <option selected>Open this select menu</option>
    <option value="1">One</option><option value="2">Two</option><option value="3">Three</option>
  </select>
  <input type="file" name="my-file">
  <button type="submit">Submit</button>
</form>"""
RECEIVED = "<!doctype html><title>Web form - target page</title><h1>Form submitted</h1><p>Received!</p>"
REJECTED = "<!doctype html><title>Web form - target page</title><h1>Something went wrong</h1>"

JOBS = [  # job_id, client, notes, status
    ("JOB-001", "Harbour Plumbing", "Replace pump housing", "Completed"),  # OK
    ("JOB-002", "Eastside Cooling", "Inspect compressor", "Option 9"),     # FAILED: no dropdown option
    ("JOB-003", "Northgate Electrical", "Rewire panel", "In progress"),    # rejected once, OK on the retry
    ("JOB-004", "Westbank Roofing", "Patch flashing", "Scheduled"),        # rejected twice: FAILED
]
REJECT = {"JOB-003": 1, "JOB-004": 2}  # job_id -> how many of its submits the portal turns down


class Portal(SimpleHTTPRequestHandler):
    """Serves the form; the result page says Received! unless REJECT says to turn the job down."""

    def do_GET(self):
        url = urlparse(self.path)
        if url.path != "/submitted-form.html":
            return super().do_GET()
        fields = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        self.server.submits.append(fields)
        job = fields.get("my-text", "")
        rejected = sum(s.get("my-text") == job for s in self.server.submits) <= REJECT.get(job, 0)
        body = (REJECTED if rejected else RECEIVED).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class RoutineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "web-form.html").write_text(FORM, encoding="utf-8")
        with open(self.tmp / "jobs.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["job_id", "client", "notes", "status"])
            writer.writerows(JOBS)
        for job_id, *_ in JOBS:
            (self.tmp / f"{job_id}.txt").write_text(f"Report for {job_id}\n", encoding="utf-8")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Portal, directory=str(self.tmp)))
        self.server.submits = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def run_routine(self):
        url = f"http://127.0.0.1:{self.server.server_port}/web-form.html"
        return portal_transfer.run(self.tmp / "jobs.csv", url=url, files_dir=self.tmp,
                                   screenshots_dir=self.tmp / "shots", hold=0)

    def test_ok_and_failed_counts(self):
        results, saved = self.run_routine()
        self.assertEqual(saved, "")
        self.assertEqual([r["result"] for r in results], ["OK", "FAILED", "OK", "FAILED"])
        self.assertEqual(sum(r["result"] == "OK" for r in results), 2)
        self.assertEqual(sum(r["result"] == "FAILED" for r in results), 2)
        self.assertEqual(portal_transfer.summary(results), "Processed 4, OK 2, failed 2")

        unknown, rejected = results[1], results[3]
        self.assertEqual(unknown["reason"], "unknown status: Option 9")
        self.assertIn("no confirmation", rejected["reason"])
        for r in (unknown, rejected):
            self.assertTrue(Path(r["screenshot"]).is_file(), r)
        self.assertEqual(results[0]["reason"], "")

    def test_form_gets_the_csv_values(self):
        self.run_routine()
        submits = self.server.submits
        tries = {job_id: sum(s["my-text"] == job_id for s in submits) for job_id, *_ in JOBS}
        # JOB-002 is never submitted; a turned-down job is tried once more, and no more than that.
        self.assertEqual(tries, {"JOB-001": 1, "JOB-002": 0, "JOB-003": 2, "JOB-004": 2})
        first = submits[0]
        self.assertEqual({k: first[k] for k in ("my-text", "my-textarea", "my-password", "my-select", "my-file")},
                         {"my-text": "JOB-001", "my-textarea": "Harbour Plumbing",
                          "my-password": "Replace pump housing", "my-select": "1", "my-file": "JOB-001.txt"})
        self.assertEqual({s["my-text"]: s["my-select"] for s in submits},
                         {"JOB-001": "1", "JOB-003": "2", "JOB-004": "3"})

    def test_missing_upload_file_fails_the_row(self):
        (self.tmp / "JOB-001.txt").unlink()
        results, _ = self.run_routine()
        self.assertEqual(results[0]["result"], "FAILED")
        self.assertIn("missing file", results[0]["reason"])
        self.assertNotIn("JOB-001", [s["my-text"] for s in self.server.submits])


class FakeUI:
    def __init__(self):
        self.posts, self.notes = [], []
        self.done = threading.Event()

    def post(self, text):
        self.posts.append(text)

    def show_image(self, path):
        pass

    def notify(self, title, body, urgent=False):
        self.notes.append((title, body))
        if title == "Adam's demo is saved":
            self.done.set()


class AdamCommandTest(unittest.TestCase):
    def test_phrase_is_recognised(self):
        for said in ["run the portal transfer demo", "Run the portal transfer demo.",
                     "Adam, run the portal-transfer demo, please"]:
            self.assertEqual(agent._routine(said), "run the portal transfer demo", said)
        for said in ["what is the portal transfer demo", "use the playwright backend and record a demo"]:
            self.assertIsNone(agent._routine(said), said)

    def test_runs_headed_and_recorded(self):
        self.assertEqual(agent.ROUTINES["run the portal transfer demo"],
                         ["-m", "demos.portal_transfer", "--headed", "--record"])

    def test_adam_runs_the_script_without_the_model(self):
        script = "print('Row 1 of 1: JOB-001 OK'); print('Demo video: /v/video.webm'); print('Trace: /v/trace.zip')"
        brain = mock.Mock()
        ui = FakeUI()
        with mock.patch.dict(agent.ROUTINES, {"run the portal transfer demo": ["-c", script]}), \
                mock.patch.object(agent, "log"):
            adam = agent.Agent(ui, brain)
            try:
                adam.handle_input("Run the portal transfer demo.")
                self.assertTrue(ui.done.wait(30), ui.posts)
            finally:
                adam.shutdown()
        brain.next.assert_not_called()
        self.assertEqual(adam.history, [])
        self.assertIn("  Row 1 of 1: JOB-001 OK", ui.posts)
        self.assertIn(("Adam's demo is saved", "Demo video: /v/video.webm\nTrace: /v/trace.zip"), ui.notes)


if __name__ == "__main__":
    unittest.main()
