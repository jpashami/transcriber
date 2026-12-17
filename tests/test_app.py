"""Server tests. The speech model is replaced by a stub, so they take seconds."""
from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import app  # noqa: E402

LINES = [dict(t=0.0, e=1.0, text="salam", unsure=False), dict(t=1.0, e=2.0, text="donya", unsure=True)]


class AppTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.gate = threading.Event()
        self.gate.set()

        def listen(model, audio, lang, task, words):
            def lines():
                for x in LINES:
                    self.gate.wait(5)
                    yield {**x, "text": ("EN " if task == "translate" else "") + x["text"]}
            return lang or "fa", lines()

        def playable(src: Path, dst: Path) -> None:
            dst.write_bytes(b"0123456789")

        for p in (mock.patch.object(app, "load_model", lambda: object()), mock.patch.object(app, "listen", listen),
                  mock.patch.object(app, "load_audio", lambda p: np.zeros(32000)), mock.patch.object(app, "make_playable", playable)):
            p.start()
            self.addCleanup(p.stop)
        self.srv = app.make_server(Path(self.tmp.name), 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.gate.set()
        self.srv.shutdown()
        self.srv.server_close()
        self.srv.library.close()
        self.tmp.cleanup()

    def req(self, method: str, path: str, body=None, token: bool = True, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {k.replace("_", "-"): v for k, v in headers.items()}
        if token:
            h["X-Token"] = self.srv.token
        c.request(method, path, body, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def add(self, english: bool = False, name: str = "note.ogg") -> str:
        r, d = self.req("POST", "/api/jobs", b"audio", X_Options=json.dumps(dict(name=name, lang="fa", english=english, words="")))
        self.assertEqual(r.status, 201, d)
        return json.loads(d)["id"]

    def wait(self, jid: str, status: str = "done") -> dict:
        for _ in range(100):
            j = json.loads(self.req("GET", f"/api/jobs/{jid}")[1])
            if j["status"] == status:
                return j
            time.sleep(0.05)
        self.fail(f"never {status}: {j}")

    def test_transcribes_and_translates(self) -> None:
        j = self.wait(self.add(english=True))
        self.assertEqual([x["text"] for x in j["lines"]], ["salam", "donya"])
        self.assertEqual(j["english"][0]["text"], "EN salam")

    def test_edit_is_saved_and_exported(self) -> None:
        jid = self.add()
        self.wait(jid)
        r, _ = self.req("PUT", f"/api/jobs/{jid}/lines", json.dumps(dict(which="lines", index=1, text="دنیا")).encode())
        self.assertEqual(r.status, 200)
        r, d = self.req("GET", f"/api/jobs/{jid}/text?which=lines")
        self.assertEqual(d.decode().splitlines(), ["[0:00:00] salam", "[0:00:01] دنیا"])  # a corrected line is no longer unclear
        self.assertIn("note.fa.txt", r.getheader("Content-Disposition"))

    def test_bad_edits_refused(self) -> None:
        jid = self.add()
        self.wait(jid)
        for bad in (dict(which="status", index=0, text="x"), dict(which="lines", index=9, text="x"), dict(which="lines", index=-1, text="x"), dict(which="lines", index=0, text=5), []):
            self.assertEqual(self.req("PUT", f"/api/jobs/{jid}/lines", json.dumps(bad).encode())[0].status, 400, bad)

    def test_no_edit_while_running(self) -> None:
        self.gate.clear()
        jid = self.add()
        self.wait(jid, "listening")
        self.assertEqual(self.req("PUT", f"/api/jobs/{jid}/lines", b'{"which":"lines","index":0,"text":"x"}')[0].status, 409)

    def test_stop_keeps_job(self) -> None:
        self.gate.clear()
        jid = self.add()
        self.wait(jid, "listening")
        self.assertEqual(self.req("POST", f"/api/jobs/{jid}/stop", b"")[0].status, 200)
        self.gate.set()
        self.wait(jid, "stopped")

    def test_delete_removes_files(self) -> None:
        jid = self.add()
        self.wait(jid)
        self.assertEqual(self.req("DELETE", f"/api/jobs/{jid}")[0].status, 200)
        self.assertFalse((Path(self.tmp.name) / jid).exists())

    def test_other_sites_are_refused(self) -> None:
        self.assertEqual(self.req("GET", "/api/jobs", token=False)[0].status, 403)
        self.assertEqual(self.req("GET", "/", Host="evil.example")[0].status, 403)

    def test_odd_paths_and_names(self) -> None:
        for p in ("/api/jobs/..%2f..", "/audio/../../app.py", "/audio/" + "a" * 32, "/transcribe.py"):
            self.assertEqual(self.req("GET", p)[0].status, 404, p)
        jid = self.add(name="..\\..\\evil.py\\bad.sh;x")
        self.assertEqual(self.wait(jid)["name"], "bad.sh;x")
        self.assertEqual({p.parent.name for p in Path(self.tmp.name).rglob("*") if p.is_file()}, {jid})

    def test_audio_can_seek(self) -> None:
        jid = self.add()
        self.wait(jid)
        r, d = self.req("GET", f"/audio/{jid}", token=False, Range="bytes=3-5")
        self.assertEqual((r.status, d, r.getheader("Content-Range")), (206, b"345", "bytes 3-5/10"))
        self.assertEqual(self.req("GET", f"/audio/{jid}", token=False, Range="bytes=50-")[0].status, 416)

    def test_failure_is_explained(self) -> None:
        with mock.patch.object(app, "load_audio", side_effect=SystemExit("Could not read the audio")):
            self.assertIn("Could not read", self.wait(self.add(), "failed")["error"])

    def test_unfinished_job_is_marked_after_restart(self) -> None:
        jid = self.add()
        self.wait(jid)
        f = Path(self.tmp.name) / jid / "job.json"
        f.write_text(json.dumps({**json.loads(f.read_text("utf-8")), "status": "listening"}), "utf-8")
        lib = app.Library(Path(self.tmp.name))
        self.addCleanup(lib.close)
        self.assertEqual(lib.jobs[jid]["status"], "stopped")


if __name__ == "__main__":
    unittest.main()
