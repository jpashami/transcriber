"""Transcriber window: a small web app that runs only on this computer.

It listens on 127.0.0.1, so no other computer can reach it. Recordings and transcripts are kept in `library/`
until you delete them in the app. Other websites open in the same browser cannot use it: every request must
carry this computer's own address, and every data request a token that only the app's page knows.
"""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from transcribe import as_text, listen, load_audio, load_model

HERE = Path(__file__).parent
PORT = 8765
MAX_UPLOAD = 4 * 1024 ** 3
MAX_JSON = 100_000
BUSY = ("waiting", "loading", "listening", "translating")


def make_playable(src: Path, dst: Path) -> None:
    """Make a small mp3, because browsers cannot play every format."""
    import imageio_ffmpeg

    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-b:a", "64k", str(dst)],
                       capture_output=True)
    if r.returncode:
        raise RuntimeError("Could not read the audio in this file. " + r.stderr.decode(errors="replace")[:200])


class Library:
    """The recordings on disk, and one worker that transcribes them in turn."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.jobs: dict[str, dict] = {}
        self.stops: set[str] = set()
        self.todo: queue.Queue[str | None] = queue.Queue()
        self.model = None
        for f in folder.glob("*/job.json"):
            try:
                job = json.loads(f.read_text("utf-8"))
                if job["status"] in BUSY:
                    job.update(status="stopped", error="The app was closed before this one finished.")
                self.jobs[job["id"]] = job
            except (ValueError, KeyError, OSError) as err:
                print(f"Skipped a damaged recording in {f.parent}: {err}")
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    def close(self) -> None:
        with self.lock:
            self.stops.update(self.jobs)
        self.todo.put(None)
        self.worker.join(10)

    def save(self, job: dict) -> None:
        with self.lock:
            f = self.folder / job["id"] / "job.json"
            if f.parent.is_dir():
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(job, ensure_ascii=False), "utf-8")
                os.replace(tmp, f)

    def add(self, jid: str, source: str, opt: dict) -> dict:
        job = dict(id=jid, source=source, name=opt["name"], lang=opt["lang"], want_english=opt["english"], words=opt["words"], created=time.time(),
                   status="waiting", progress=0.0, duration=None, error=None, lines=[], english=[])
        with self.lock:
            self.jobs[jid] = job
            self.save(job)
        self.todo.put(jid)
        return job

    def stop(self, jid: str) -> None:
        with self.lock:
            job = self.jobs[jid]
            if job["status"] == "waiting":
                job["status"] = "stopped"
                self.save(job)
            elif job["status"] in BUSY:
                self.stops.add(jid)

    def delete(self, jid: str) -> bool:
        with self.lock:
            if self.jobs[jid]["status"] in BUSY:
                return False
            shutil.rmtree(self.folder / jid)
            del self.jobs[jid]
            return True

    def _set(self, job: dict, **values) -> None:
        with self.lock:
            job.update(values)
            self.save(job)

    def _pass(self, job: dict, audio, key: str, lang: str | None, task: str) -> bool:
        """One pass over the audio. Returns False if the person stopped it."""
        found_lang, found = listen(self.model, audio, lang, task, (job["words"] or None) if task == "transcribe" else None)
        if task == "transcribe":
            self._set(job, lang=found_lang)
        saved = time.monotonic()
        for line in found:
            with self.lock:
                if job["id"] in self.stops:
                    return False
                job[key].append(line)
                job["progress"] = min(1.0, line["e"] / job["duration"])
            if time.monotonic() - saved > 5:
                self.save(job)
                saved = time.monotonic()
        return job["id"] not in self.stops

    def _work(self) -> None:
        while (jid := self.todo.get()) is not None:
            job = self.jobs.get(jid)
            if not job or job["status"] != "waiting":
                continue
            try:
                self._set(job, status="loading")
                here = self.folder / jid
                make_playable(here / job["source"], here / "play.mp3")
                audio = load_audio(here / job["source"])
                self._set(job, duration=len(audio) / 16000)
                if self.model is None:
                    self.model = load_model()
                self._set(job, status="listening", progress=0.0)
                done = self._pass(job, audio, "lines", job["lang"] or None, "transcribe")
                if done and job["want_english"] and job["lang"] != "en":
                    self._set(job, status="translating", progress=0.0)
                    done = self._pass(job, audio, "english", job["lang"], "translate")
                self._set(job, status="done" if done else "stopped", progress=1.0 if done else job["progress"])
            except (Exception, SystemExit) as err:  # noqa: BLE001 - one bad file must not end the worker
                print(f"Failed on {job['name']}: {err}")
                self._set(job, status="failed", error=str(err) or type(err).__name__)
            finally:
                self.stops.discard(jid)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows, reuse would let two copies share the port

    def __init__(self, library: Library, port: int) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.library = library
        self.token = secrets.token_urlsafe(24)


class Refuse(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 60

    def log_message(self, *args) -> None:
        """Keep the console quiet, and file names out of it."""

    def _go(self) -> None:
        try:
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                raise Refuse(403, "Open the app from this computer.")
            url = urlsplit(self.path)
            if url.path.startswith("/api/") and not secrets.compare_digest(self.headers.get("X-Token", "").encode(), self.server.token.encode()):
                raise Refuse(403, "Reload the page: the app was restarted.")
            self._route(self.command, url.path, parse_qs(url.query))
        except Refuse as err:
            self._json(err.status, dict(error=str(err)))
        except (ConnectionError, TimeoutError):
            pass
        except Exception as err:  # noqa: BLE001
            print(f"Error: {err!r}")
            self._json(500, dict(error="Something went wrong. Details are in the black window."))

    do_GET = do_POST = do_PUT = do_DELETE = _go

    def _route(self, method: str, path: str, query: dict[str, list[str]]) -> None:
        lib = self.server.library
        if (method, path) == ("GET", "/"):
            page = (HERE / "ui" / "index.html").read_text("utf-8").replace("__TOKEN__", self.server.token)
            return self._send(200, page.encode(), "text/html; charset=utf-8")
        if (method, path) == ("GET", "/api/jobs"):
            with lib.lock:
                rows = [{k: v for k, v in j.items() if k not in ("lines", "english")} for j in lib.jobs.values()]
            return self._json(200, sorted(rows, key=lambda j: -j["created"]))
        if (method, path) == ("POST", "/api/jobs"):
            return self._upload()
        m = re.fullmatch(r"/(api/jobs|audio)/([0-9a-f]{32})(?:/(lines|text|stop))?", path)
        job = lib.jobs.get(m[2]) if m else None
        if not job:
            raise Refuse(404, "Not found.")
        match (method, m[1], m[3]):
            case ("GET", "audio", None):
                self._audio(lib.folder / job["id"] / "play.mp3")
            case ("GET", "api/jobs", None):
                with lib.lock:
                    body = json.dumps(job, ensure_ascii=False)
                self._send(200, body.encode(), "application/json")
            case ("GET", "api/jobs", "text"):
                which = "english" if query.get("which") == ["english"] else "lines"
                name = f"{Path(job['name']).stem}.{'en' if which == 'english' else job['lang'] or 'txt'}.txt"
                with lib.lock:
                    text = "".join(as_text(x) + "\n" for x in job[which])
                self._send(200, text.encode(), "text/plain; charset=utf-8", {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})
            case ("PUT", "api/jobs", "lines"):
                self._edit(job)
            case ("POST", "api/jobs", "stop"):
                lib.stop(job["id"])
                self._json(200, dict(ok=True))
            case ("DELETE", "api/jobs", None):
                if not lib.delete(job["id"]):
                    raise Refuse(409, "Stop this recording before deleting it.")
                self._json(200, dict(ok=True))
            case _:
                raise Refuse(404, "Not found.")

    def _length(self, limit: int) -> int:
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise Refuse(411, "The file size is missing.") from None
        if not 0 < n <= limit:
            raise Refuse(413 if n > limit else 400, "The file is too large (4 GB at most)." if n > limit else "The file is empty.")
        return n

    def _upload(self) -> None:
        size = self._length(MAX_UPLOAD)
        try:
            raw = json.loads(self.headers.get("X-Options", ""))
            name = re.split(r"[\\/]", str(raw["name"]))[-1].strip()[:200] or "recording"
            lang = str(raw.get("lang") or "")
            opt = dict(name=name, lang=lang, english=raw.get("english") is True, words=str(raw.get("words") or "")[:500])
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Refuse(400, "The options could not be read.") from None
        if not re.fullmatch(r"([a-z]{2,3})?", lang):
            raise Refuse(400, "Unknown language.")
        lib = self.server.library
        if shutil.disk_usage(lib.folder).free < size * 2:
            raise Refuse(507, "There is not enough free space on this computer.")
        jid = uuid.uuid4().hex
        here = lib.folder / jid
        here.mkdir()
        ext = re.search(r"\.([A-Za-z0-9]{1,5})$", name)
        source = f"recording.{ext[1].lower() if ext else 'bin'}"
        try:
            with open(here / source, "wb") as out:
                left = size
                while left:
                    part = self.rfile.read(min(left, 1 << 20))
                    if not part:
                        raise ConnectionError("upload ended early")
                    out.write(part)
                    left -= len(part)
        except BaseException:
            shutil.rmtree(here, ignore_errors=True)
            raise
        self._json(201, dict(id=lib.add(jid, source, opt)["id"]))

    def _edit(self, job: dict) -> None:
        lib = self.server.library
        try:
            d = json.loads(self.rfile.read(self._length(MAX_JSON)))
            which, i, text = d["which"], d["index"], d["text"]
        except (ValueError, KeyError, TypeError):
            raise Refuse(400, "The change could not be read.") from None
        with lib.lock:
            if job["status"] in BUSY:
                raise Refuse(409, "Wait until the transcript is finished.")
            if which not in ("lines", "english") or type(i) is not int or not isinstance(text, str) or not 0 <= i < len(job[which]):
                raise Refuse(400, "That line does not exist.")
            job[which][i].update(text=" ".join(text.split()), unsure=False)
            lib.save(job)
        self._json(200, dict(ok=True))

    def _audio(self, f: Path) -> None:
        if not f.is_file():
            raise Refuse(404, "Not ready yet.")
        size = f.stat().st_size
        a, b, status, extra = 0, size - 1, 200, {"Accept-Ranges": "bytes"}
        if m := re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", "")):
            a, b = int(m[1]), min(int(m[2] or size - 1), size - 1)
            if a > b:
                return self._send(416, b"", "audio/mpeg", {"Content-Range": f"bytes */{size}"})
            status, extra["Content-Range"] = 206, f"bytes {a}-{b}/{size}"
        self._head(status, b - a + 1, "audio/mpeg", extra)
        with open(f, "rb") as src:
            src.seek(a)
            left = b - a + 1
            while left and (part := src.read(min(left, 1 << 18))):
                self.wfile.write(part)
                left -= len(part)

    def _head(self, status: int, size: int, kind: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for k, v in {"Content-Type": kind, "Content-Length": str(size), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                     "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:", **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()

    def _send(self, status: int, body: bytes, kind: str, extra: dict[str, str] | None = None) -> None:
        self._head(status, len(body), kind, extra)
        self.wfile.write(body)

    def _json(self, status: int, value) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json")


def make_server(folder: Path, port: int) -> Server:
    """Take the port first: a second copy must fail before it touches the library."""
    srv = Server(None, port)  # type: ignore[arg-type]
    srv.library = Library(folder)
    return srv


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    url = f"http://127.0.0.1:{PORT}/"
    try:
        srv = make_server(HERE / "library", PORT)
    except OSError:
        print("The transcriber is already open. Showing it in your browser.")
        webbrowser.open(url)
        return
    print(f"Transcriber is open at {url}\nKeep this window open while you use it. Close it to stop the app.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
