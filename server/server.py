"""The local web server: 127.0.0.1 only, and every API call needs the session token.

Stdout is the channel to the mod, one JSON object per line. Claude questions go
out that way, and answers come back as POSTs to /internal/ask_result.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from courses import CourseError  # noqa: E402
from engine import Engine, UserError  # noqa: E402
from library import MAX_FILE_BYTES, MAX_IMPORT_BYTES, LibraryError, class_label  # noqa: E402
from palette import palette_css  # noqa: E402
from storage import read_json, write_json  # noqa: E402
import spaces  # noqa: E402
from topics import topic_key  # noqa: E402
import stats  # noqa: E402
import system  # noqa: E402
import updates  # noqa: E402

WEB = HERE.parent / "web"
# Read once, so an update that arrives while this server runs can't pair a newer page with this older code.
WEB_FILES = {path.relative_to(WEB).as_posix(): path.read_bytes() for path in WEB.rglob("*") if path.is_file()}
PLUGIN_FILE = HERE.parent / ".claude-plugin" / "plugin.json"
STARTED_WITH = read_json(PLUGIN_FILE, {}).get("version")
MAX_BODY = 2_000_000
MAX_CLIENT_LOG = 256_000


def update_waiting() -> bool:
    """True when the program on disk is another version than the one running."""
    return read_json(PLUGIN_FILE, {}).get("version", STARTED_WITH) != STARTED_WITH


class Worker:
    """One math process. A hang past the timeout kills it, and the next call starts a new one."""

    def __init__(self, name: str):
        self.name = name
        self.process: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.next_id = 0

    def _ensure(self) -> subprocess.Popen:
        if self.process is None or self.process.poll() is not None:
            self.process = subprocess.Popen(
                [sys.executable, "-B", str(HERE / "worker.py")],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr, text=True,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self._read_line(self.process, 60)
        return self.process

    def _read_line(self, process: subprocess.Popen, timeout: float) -> dict:
        box: list = []
        reader = threading.Thread(target=lambda: box.append(process.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout)
        if reader.is_alive():
            process.kill()
            self.process = None
            raise TimeoutError
        if not box or not box[0]:
            self.process = None
            raise RuntimeError(f"the {self.name} worker stopped unexpectedly")
        return json.loads(box[0])

    def call(self, op: str, args: dict, timeout: float) -> dict:
        with self.lock:
            process = self._ensure()
            self.next_id += 1
            process.stdin.write(json.dumps({"id": self.next_id, "op": op, "args": args}) + "\n")
            process.stdin.flush()
            reply = self._read_line(process, timeout)
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply["result"]

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.kill()


class App:
    def __init__(self, data: Path, emit_stdout: bool = True, allow_local_sources: bool = False):
        self.data = data
        self.workers = {"grade": Worker("grading"), "build": Worker("verification")}
        self.token = ""
        self.test_token = secrets.token_urlsafe(32)
        self.allow_local_sources = allow_local_sources
        self.test_engine: Engine | None = None
        self.test_requests: set[str] = set()
        self.test_lock = threading.Lock()
        self.port = 0
        self.url = ""
        self.emit_lock = threading.Lock()
        self.emit_stdout = emit_stdout
        self.engine = Engine(data, self.call_worker, self.emit, allow_local_sources)

    def emit(self, event: dict) -> None:
        if not self.emit_stdout:
            return
        with self.emit_lock:
            sys.stdout.write(json.dumps(event) + "\n")
            sys.stdout.flush()

    # --- The test space --------------------------------------------------------

    def test_space(self) -> Engine:
        """Made the first time it's opened."""
        with self.test_lock:
            if self.test_engine is None:
                folder = spaces.prepare(spaces.folder_for(self.data))
                self.test_engine = Engine(folder, self.call_worker, self._emit_test, self.allow_local_sources)
                self.test_engine.interrupt_requests()
                self.test_engine.join_originals()
            return self.test_engine

    def _emit_test(self, event: dict) -> None:
        if event.get("event") == "prompt":
            self.test_requests.add(event["id"])
            event = {**event, "text": event["text"] + spaces.NOTE}
        self.emit(event)

    def existing_test_space(self) -> Engine | None:
        made = self.test_engine or (spaces.folder_for(self.data) / spaces.MARKER).is_file()
        return self.test_space() if made else None

    def engine_for(self, token: str) -> Engine | None:
        """The token says which space a page belongs to. None when it's neither."""
        if secrets.compare_digest(token.encode(), self.token.encode()):
            return self.engine
        if secrets.compare_digest(token.encode(), self.test_token.encode()):
            return self.test_space()
        return None

    def engine_for_tool(self, args: dict) -> Engine:
        """Claude says which space with `space`. If it forgot, the ids it named decide, and a mix is refused."""
        wanted = args.pop("space", None)
        if wanted == "test":
            return self.test_space()
        test = None if wanted == "real" else self.existing_test_space()
        if test is None:
            return self.engine
        places = [(self.engine.holds(i), test.holds(i) or i in self.test_requests) for i in spaces.ids_in(args)]
        only_real, only_test = any(p == (True, False) for p in places), any(p == (False, True) for p in places)
        if (only_real and only_test) or (not only_real and not only_test and (True, True) in places):
            raise UserError('That could be the real one or the one in the test space. Say which, with space: "real" or "test".')
        return test if only_test else self.engine

    def space_view(self, engine: Engine) -> dict:
        if engine is self.engine:
            return {"test": False, "token": self.test_token if spaces.usable(spaces.folder_for(self.data)) else ""}
        return {"test": True, "token": self.token,
                "topics": [{"name": c["class"], "files": c["files"]} for c in self.engine.library.overview()["classes"]]}

    def copy_topic(self, engine: Engine, label: str) -> dict:
        if engine is self.engine:
            raise UserError("Files are only ever copied into the test space.")
        copied = engine.library.copy_from(self.engine.library, label)
        known = self.engine.topics.all()
        for entry in engine.library.all():
            if entry["class_name"] and class_label(entry) == label:
                engine.topics.note(entry["class_name"], known.get(topic_key(entry["class_name"]), {}).get("area") or entry["subject"])
                break
        return {"copied": copied}

    def empty_test_space(self, engine: Engine) -> dict:
        if engine is self.engine:
            raise UserError("Only the test space can be emptied.")
        if any(r["state"] == "waiting" for r in engine._load_requests()):
            raise UserError("Claude is still making something here. Wait for it, or dismiss it on the dashboard first.")
        with self.test_lock:
            spaces.empty(engine.data)
            self.test_engine = None
        self.test_space()
        return {"emptied": True}

    def ask_result(self, ask_id: str, text: str | None, error: str) -> None:
        test = self.test_engine
        (test if test and ask_id in test.asks else self.engine).ask_result(ask_id, text, error)

    def request_failed(self, request_id: str, reason: str) -> None:
        (self.test_space() if request_id in self.test_requests else self.engine).request_failed(request_id, reason)

    def call_worker(self, which: str, op: str, args: dict, timeout: float) -> dict:
        try:
            return self.workers[which].call(op, args, timeout)
        except TimeoutError:
            if op == "grade":
                # A hung check says nothing about the answer, so it isn't marked wrong.
                return {"status": "unparsed", "message": "The check took too long, so nothing was marked. "
                        "Try simplifying the expression or writing it another way.", "rename": {}}
            raise UserError(f"That took longer than {int(timeout)} seconds and was stopped.")
        except RuntimeError as failure:
            if op == "grade":
                return {"status": "unparsed", "message": f"The checker hit an error, so nothing was marked: {failure}",
                        "rename": {}}
            raise UserError(str(failure))

    def open_browser(self) -> str:
        if sys.platform == "darwin":
            # The Mac's default browser, whatever it is.
            done = subprocess.run(["open", self.url], capture_output=True)
            return "your default browser" if done.returncode == 0 else ""
        if sys.platform.startswith("win"):
            return "your default browser" if webbrowser.open(self.url) else ""
        # WSL has no browser of its own, so Windows' default one opens it.
        wsl = [["wslview", self.url], ["cmd.exe", "/c", "start", "", self.url.replace("&", "^&")]] if system.is_wsl() else []
        for command in (*wsl, ["librewolf", "--new-window", self.url], ["xdg-open", self.url]):
            try:
                subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return command[0]
            except FileNotFoundError:
                continue
        # Windows has neither, and Python knows its default browser.
        return "your default browser" if webbrowser.open(self.url) else ""

    def status(self) -> dict:
        return {"url": self.url, "sets": self.engine.list_sets()}

    def tool(self, name: str, args: dict) -> dict:
        args = dict(args)
        engine = self.engine_for_tool(args)
        result = self._tool(engine, name, args)
        return result if engine is self.engine else {"space": "test", **result}

    def _tool(self, engine: Engine, name: str, args: dict) -> dict:
        if name == "list_methods":
            return engine.list_methods()
        if name == "check_coverage":
            return engine.check_coverage(args.get("textbook") or {}, args.get("sections") or [])
        if name == "add_method":
            return engine.add_method(args["file"])
        if name == "record_coverage":
            return engine.record_coverage(args.get("textbook") or {}, args.get("entries") or [])
        if name == "study_plan":
            return engine.study_plan(args.get("methods") or [], int(args.get("count") or 1))
        if name == "error_log":
            return engine.error_log()
        if name == "create_set":
            return engine.create_set(args)
        if name == "create_doc":
            return engine.create_doc(args)
        if name == "read_doc":
            return engine.read_doc(args.get("doc", ""))
        if name == "system_check":
            return system.checkup()
        if name == "library_overview":
            return engine.library.overview(args.get("class_name") or "")
        if name == "library_set_topic":
            return engine.library_set_topic(args.get("files") or [], args.get("topic", ""), args.get("area", ""), args.get("doc_type", ""))
        if name == "library_search":
            return engine.library.search(args.get("query", ""), args.get("class_name") or "", args.get("file") or "")
        if name == "library_read":
            if args.get("outline"):
                return {"file": args.get("file"), "outline": engine.library.outline(args.get("file", ""))}
            return engine.library.read(args.get("file", ""), args.get("pages") or [])
        if name == "library_pending":
            ids = args.get("files") or []
            return {"pending": engine.library.pending([engine.library.get(i) for i in ids] if ids else None)}
        if name == "library_save_index":
            return engine.save_library_index(args)
        if name == "replace_questions":
            return engine.replace_questions(args)
        if name == "course_create":
            return engine.course_create(args)
        if name == "course_save_research":
            return engine.course_save_research(args)
        if name == "course_save_plan":
            return engine.course_save_plan(args)
        if name == "course_save_syllabus":
            return engine.course_save_syllabus(args)
        if name == "course_save_sources":
            return engine.course_save_sources(args)
        if name == "course_overview":
            return engine.course_overview(args.get("course") or "")
        if name == "course_section":
            return engine.course_section(args.get("course") or "", args.get("section") or "")
        if name == "course_placement":
            return engine.course_placement(args.get("course") or "", args.get("sections") or [])
        if name == "status":
            return self.status()
        raise UserError(f"Unknown tool {name}")

    def action(self, body: dict, engine: Engine | None = None) -> dict:
        engine = engine or self.engine
        action = body.get("action")
        if action == "test_copy":
            return self.copy_topic(engine, str(body.get("topic") or ""))
        if action == "test_empty":
            return self.empty_test_space(engine)
        set_id = body.get("set", "")
        problem = body.get("problem", "")
        step = body.get("step", "")
        if action == "update_plugin":
            return updates.update(HERE.parent)
        if action == "library_index":
            return engine.request_index(body.get("files") or [], bool(body.get("sort")), bool(body.get("everything")))
        if action == "library_undo":
            engine.library.undo_replace(body.get("id", ""))
            return engine.library_view()
        if action == "library_remove_original":
            engine.library.remove_original(body.get("id", ""))
            return engine.library_view()
        if action == "update_sources":
            return engine.update_sources(str(body.get("kind") or ""), str(body.get("id") or ""))
        if action == "library_update":
            engine.library.update(body.get("id", ""), body.get("details") or {})
            return engine.library_view()
        if action == "library_export":
            return {"export": engine.library.export(body.get("files") or [])}
        if action == "library_delete":
            return engine.delete_library_file(body.get("id", ""))
        if action == "request_set":
            return engine.request_set(body.get("form") or {})
        if action == "save_exam":
            return engine.save_exam(body)
        if action == "delete_exam":
            return engine.delete_exam(body)
        if action == "set_reviews":
            return engine.set_reviews(body)
        if action == "practice":
            return engine.request_practice(body)
        if action == "course_request":
            return engine.course_request(body)
        if action == "course_delete":
            return engine.course_delete(body.get("id", ""), bool(body.get("remove_items")))
        if action == "delete_items":
            return engine.delete_items(body.get("items") or [])
        if action == "revise_doc":
            return engine.revise_doc_request(body)
        if action == "doc_ask":
            return engine.ask_doc(body.get("doc", ""), body.get("block"), body.get("question", ""))
        if action == "doc_question_delete":
            return engine.delete_doc_question(body.get("doc", ""), body.get("id", ""))
        if action == "retry_request":
            return engine.retry_request(body.get("id", ""))
        if action == "dismiss_request":
            return engine.dismiss_request(body.get("id", ""))
        if action == "submit":
            return {"view": engine.submit(set_id, problem, step, body.get("latex", ""))}
        if action == "hint":
            return {"view": engine.hint(set_id, problem, step)}
        if action == "explain":
            return engine.explain(set_id, problem, step)
        if action == "walkthrough":
            return engine.walkthrough(set_id, problem)
        if action == "own":
            return engine.own_method(set_id, problem, step, body.get("work", ""), body.get("result", ""))
        if action == "skip_step":
            return {"view": engine.skip_step(set_id, problem, step)}
        if action == "unskip_step":
            return {"view": engine.unskip_step(set_id, problem, step)}
        if action == "skip_problem":
            return {"view": engine.skip_problem(set_id, problem)}
        if action == "unskip_problem":
            return {"view": engine.unskip_problem(set_id, problem)}
        if action == "fade":
            return {"view": engine.set_fade(set_id, problem, body.get("fade", 0))}
        if action == "final_only":
            return {"view": engine.set_final_only(set_id, problem, bool(body.get("on")))}
        if action == "grading":
            return {"view": engine.set_grading(set_id, problem, body.get("level") or "")}
        if action == "tab":
            return {"view": engine.set_active(set_id, problem)}
        if action == "draft":
            engine.draft(set_id, problem, step, body.get("latex", ""))
            return {}
        if action == "exam_start":
            return {"view": engine.exam_start(set_id, body.get("minutes"))}
        if action == "exam_own":
            return {"view": engine.exam_own(set_id, problem, step, body.get("work", ""), body.get("result", ""))}
        if action == "exam_submit":
            return {"view": engine.exam_submit(set_id)}
        if action == "exam_close":
            return {"view": engine.exam_close(set_id)}
        if action == "add_problem":
            added = engine.add_problem(set_id, body.get("spec") or {})
            return {"view": engine.view(set_id, added["id"])}
        raise UserError(f"Unknown action {action}")


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "worksheet"

        def log_message(self, format, *args):
            pass

        def _note(self, line: str) -> None:
            """A small local log, since a browser's console can't be read from here."""
            path = app.data / "page.log"
            if path.exists() and path.stat().st_size > MAX_CLIENT_LOG:
                path.unlink()
            with open(path, "a") as out:
                out.write(f"{time.strftime('%H:%M:%S')} {line}\n")

        def _send(self, status: int, payload: bytes, content_type: str, headers: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def do_HEAD(self):
            if not self._trusted_origin():
                return self._send(HTTPStatus.FORBIDDEN, b"", "text/plain")
            self._static(urlparse(self.path).path)

        def _json(self, value, status: int = 200) -> None:
            self._send(status, json.dumps(value).encode(), "application/json", {"X-Worksheet-Restart": "1"} if update_waiting() else None)

        def _trusted_origin(self) -> bool:
            """Only this page may call the API, and DNS rebinding can't reach it."""
            allowed_hosts = {f"127.0.0.1:{app.port}", f"localhost:{app.port}"}
            if self.headers.get("Host") not in allowed_hosts:
                return False
            origin = self.headers.get("Origin")
            return origin is None or origin in {f"http://{host}" for host in allowed_hosts}

        def _authorised(self) -> bool:
            supplied = self.headers.get("X-Worksheet-Token", "")
            return self._trusted_origin() and self._choose_space(supplied)

        def _choose_space(self, token: str) -> bool:
            """Every request says by its token whose files it's about, and everything after this uses that one."""
            try:
                self.engine = app.engine_for(token)
            except spaces.SpaceError:
                self.engine = None
            return self.engine is not None

        def _length(self) -> int | None:
            """The body size from Content-Length, or None when the header isn't a number."""
            try:
                return int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return None

        def do_GET(self):
            url = urlparse(self.path)
            self._note(f"GET {url.path}")
            if url.path.startswith("/source/"):
                return self._source_file(url)
            if url.path.startswith(("/file/", "/original/")):
                return self._library_file(url)
            if url.path.startswith("/export/"):
                return self._export_file(url)
            if url.path.startswith("/api/"):
                if not self._authorised():
                    return self._json({"error": "not authorised"}, HTTPStatus.FORBIDDEN)
                return self._api_get(url)
            if not self._trusted_origin():
                return self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain")
            if url.path == "/palette.css":
                # Read on every load, so a desktop theme switch shows on the next refresh.
                return self._send(HTTPStatus.OK, palette_css().encode(), "text/css; charset=utf-8", {"Cache-Control": "no-store"})
            self._static(url.path)

        def _source_file(self, url) -> None:
            """A link can't send a header, so this one takes the token in its address."""
            supplied = parse_qs(url.query).get("token", [""])[0]
            if not self._trusted_origin() or not self._choose_space(supplied):
                return self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain")
            path = self.engine.source_file(url.path.removeprefix("/source/"))
            if path is None:
                return self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            self._send(HTTPStatus.OK, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")

        def _library_file(self, url) -> None:
            supplied = parse_qs(url.query).get("token", [""])[0]
            if not self._trusted_origin() or not self._choose_space(supplied):
                return self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain")
            library = self.engine.library
            path = (library.original_path(url.path.removeprefix("/original/")) if url.path.startswith("/original/")
                    else library.view_path(url.path.removeprefix("/file/")))
            if path is None or not path.is_file():
                return self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            # Text stays plain and never runs as a page, whatever the file holds.
            kind = "text/plain; charset=utf-8" if path.suffix in (".txt", ".md") else mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self._send(HTTPStatus.OK, path.read_bytes(), kind, {"X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"})

        def _export_file(self, url) -> None:
            """Sent once and then deleted, so a copy of the library doesn't linger."""
            supplied = parse_qs(url.query).get("token", [""])[0]
            if not self._trusted_origin() or not self._choose_space(supplied):
                return self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain")
            path = self.engine.library.export_path(url.path.removeprefix("/export/"))
            if path is None:
                return self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            try:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(path.stat().st_size))
                self.send_header("Content-Disposition", 'attachment; filename="library-export.zip"')
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                with open(path, "rb") as source:
                    shutil.copyfileobj(source, self.wfile, 1_048_576)
            finally:
                path.unlink(missing_ok=True)

        def _import(self, url) -> None:
            """A library export, or a zip or folder of documents. The details are for the last two."""
            if not self._authorised():
                return self._json({"error": "not authorised"}, HTTPStatus.FORBIDDEN)
            length = self._length()
            if length is None:
                return self._json({"error": "bad request"}, HTTPStatus.BAD_REQUEST)
            if length > MAX_IMPORT_BYTES:
                self.close_connection = True
                return self._json({"error": f"That file is over {MAX_IMPORT_BYTES // 1_000_000_000} GB."}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            handle, temporary = tempfile.mkstemp(dir=self.engine.data, prefix="import", suffix=".tmp")
            try:
                with os.fdopen(handle, "wb") as out:
                    remaining = length
                    while remaining:
                        chunk = self.rfile.read(min(1_048_576, remaining))
                        if not chunk:
                            break
                        out.write(chunk)
                        remaining -= len(chunk)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                return self._json(self.engine.library_added(self.engine.library.add_packed(Path(temporary), query, query.get("folder") == "1")))
            except LibraryError as refusal:
                return self._json({"error": str(refusal)}, HTTPStatus.BAD_REQUEST)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                return self._json({"error": "Something broke while importing that file."}, HTTPStatus.INTERNAL_SERVER_ERROR)
            finally:
                Path(temporary).unlink(missing_ok=True)

        def _upload(self, url) -> None:
            if not self._authorised():
                return self._json({"error": "not authorised"}, HTTPStatus.FORBIDDEN)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            length = self._length()
            if length is None:
                return self._json({"error": "bad request"}, HTTPStatus.BAD_REQUEST)
            if length > MAX_FILE_BYTES:
                self.close_connection = True
                return self._json({"error": f"That file is over {MAX_FILE_BYTES // 1_000_000} MB."}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            handle, temporary = tempfile.mkstemp(dir=self.engine.data, prefix="upload", suffix=".tmp")
            try:
                with os.fdopen(handle, "wb") as out:
                    remaining = length
                    while remaining:
                        chunk = self.rfile.read(min(1_048_576, remaining))
                        if not chunk:
                            break
                        out.write(chunk)
                        remaining -= len(chunk)
                if query.get("original_of"):
                    return self._json(self.engine.library.attach_original(Path(temporary), query["original_of"], query.get("name", "")))
                return self._json(self.engine.library_added(self.engine.library.add(Path(temporary), query.get("name", ""), query)))
            except LibraryError as refusal:
                return self._json({"error": str(refusal)}, HTTPStatus.BAD_REQUEST)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                return self._json({"error": "Something broke while saving that file."}, HTTPStatus.INTERNAL_SERVER_ERROR)
            finally:
                Path(temporary).unlink(missing_ok=True)

        def _static(self, path: str) -> None:
            relative = "index.html" if path == "/" else path.lstrip("/")
            if relative not in WEB_FILES:
                return self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            self._send(HTTPStatus.OK, WEB_FILES[relative], mimetypes.guess_type(relative)[0] or "application/octet-stream")

        def _api_get(self, url) -> None:
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/api/health":
                    return self._json({"ok": True, "pid": os.getpid()})
                if url.path == "/api/space":
                    return self._json(app.space_view(self.engine))
                if url.path == "/api/sets":
                    return self._json({"sets": self.engine.list_sets()})
                if url.path == "/api/files":
                    return self._json(self.engine.library_view())
                if url.path == "/api/files/originals":
                    return self._json({"files": self.engine.library.originals()})
                if url.path == "/api/files/search":
                    return self._json(self.engine.library.search(query.get("q", ""), limit=200, narrow=True))
                if url.path == "/api/doc":
                    return self._json(self.engine.load_doc(query["id"]))
                if url.path == "/api/doc_questions":
                    return self._json(self.engine.doc_questions(query["id"]))
                if url.path == "/api/library":
                    return self._json(self.engine.home_view())
                if url.path == "/api/view":
                    return self._json(self.engine.view(query["set"], query.get("problem")))
                if url.path == "/api/ask":
                    return self._json(self.engine.ask_status(query["id"]))
                if url.path == "/api/courses":
                    return self._json(self.engine.courses_view())
                if url.path == "/api/course":
                    return self._json(self.engine.course_view(query["id"]))
                if url.path == "/api/methods":
                    return self._json(self.engine.list_methods())
                if url.path == "/api/statistics":
                    return self._json(stats.view(self.engine.data, query.get("class", ""), query.get("topic", ""), query.get("kind", "")))
                if url.path == "/api/due":
                    return self._json(stats.coming_up(self.engine.data))
                if url.path == "/api/practice":
                    return self._json(self.engine.practice_view(query))
                if url.path == "/api/system":
                    return self._json(system.checkup())
            except (UserError, LibraryError, CourseError, spaces.SpaceError) as refusal:
                return self._json({"error": str(refusal)}, HTTPStatus.BAD_REQUEST)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                return self._json({"error": "Something broke in the worksheet server."}, HTTPStatus.INTERNAL_SERVER_ERROR)
            self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self):
            if urlparse(self.path).path == "/client_log":
                # Same-origin only, and only ever appended to a capped local file.
                if not self._trusted_origin():
                    return self._json({"error": "not authorised"}, HTTPStatus.FORBIDDEN)
                length = min(self._length() or 0, 4000)
                self._note("PAGE " + self.rfile.read(length).decode(errors="replace").replace("\n", " "))
                return self._json({"ok": True})
            if urlparse(self.path).path == "/api/files/upload":
                return self._upload(urlparse(self.path))
            if urlparse(self.path).path == "/api/files/import":
                return self._import(urlparse(self.path))
            if not self._authorised():
                return self._json({"error": "not authorised"}, HTTPStatus.FORBIDDEN)
            length = self._length()
            if length is None:
                return self._json({"error": "bad request"}, HTTPStatus.BAD_REQUEST)
            if length > MAX_BODY:
                return self._json({"error": "too large"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                path = urlparse(self.path).path
                if path == "/api/action":
                    return self._json(app.action(body, self.engine))
                if self.engine is not app.engine:
                    return self._json({"error": "not authorised"}, HTTPStatus.FORBIDDEN)
                if path == "/internal/tool":
                    return self._json(app.tool(body["name"], body.get("args") or {}))
                if path == "/internal/ask_result":
                    app.ask_result(body["id"], body.get("text"), body.get("error", ""))
                    return self._json({"ok": True})
                if path == "/internal/request_failed":
                    app.request_failed(body["id"], body.get("reason", ""))
                    return self._json({"ok": True})
                if path == "/internal/open":
                    return self._json({"opened": app.open_browser(), "url": app.url})
                if path == "/internal/shutdown":
                    self._json({"ok": True})
                    threading.Thread(target=shutdown, args=(app,), daemon=True).start()
                    return None
            except (UserError, LibraryError, CourseError, spaces.SpaceError) as refusal:
                return self._json({"error": str(refusal)}, HTTPStatus.BAD_REQUEST)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                return self._json({"error": "Something broke in the worksheet server."}, HTTPStatus.INTERNAL_SERVER_ERROR)
            self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def shutdown(app: App) -> None:
    for worker in app.workers.values():
        worker.stop()
    os._exit(0)


def take_over_old_server(saved: dict) -> None:
    """A newer Claude session takes the worksheet, keeping the page's address."""
    if not saved.get("port"):
        return
    request = urllib.request.Request(
        f"http://127.0.0.1:{saved['port']}/internal/shutdown", data=b"{}", method="POST",
        headers={"X-Worksheet-Token": saved.get("token", ""), "Host": f"127.0.0.1:{saved['port']}"})
    try:
        urllib.request.urlopen(request, timeout=2)
        time.sleep(0.3)
    except (urllib.error.URLError, OSError, ValueError):
        pass


def bind(port: int, handler_factory) -> ThreadingHTTPServer:
    for candidate in ([port, port, port] if port else []) + [0]:
        try:
            return ThreadingHTTPServer(("127.0.0.1", candidate), handler_factory)
        except OSError:
            time.sleep(0.4)
    raise RuntimeError("couldn't bind a local port")


def watch_parent(app: App, parent: int) -> None:
    """Exit with the Claude session that started this, whatever way it ended."""
    while True:
        time.sleep(2)
        if os.getppid() != parent:
            shutdown(app)


def default_data_folder() -> Path:
    """An existing install keeps its folder. A new one gets a name not tied to one class."""
    legacy = Path.home() / ".local/share/mae692-worksheets"
    return legacy if legacy.exists() else Path.home() / ".local/share/math-worksheet"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=str(default_data_folder()))
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-parent-watch", action="store_true")
    parser.add_argument("--allow-local-sources", action="store_true", help="for tests: let sources be on this machine")
    options = parser.parse_args()
    data = Path(options.data)
    data.mkdir(parents=True, exist_ok=True)
    os.chmod(data, 0o700)

    state_file = data / "server.json"
    saved = read_json(state_file, {})
    take_over_old_server(saved)

    app = App(data, allow_local_sources=options.allow_local_sources)
    app.engine.interrupt_requests()
    app.engine.join_originals()
    app.token = saved.get("token") or secrets.token_urlsafe(32)
    app.test_token = saved.get("test_token") or app.test_token
    server = bind(options.port or int(saved.get("port") or 0), make_handler(app))
    app.port = server.server_address[1]
    app.url = f"http://127.0.0.1:{app.port}/?token={app.token}"
    write_json(state_file, {"port": app.port, "token": app.token, "test_token": app.test_token})
    os.chmod(state_file, 0o600)

    if not options.no_parent_watch:
        threading.Thread(target=watch_parent, args=(app, os.getppid()), daemon=True).start()
    app.emit({"event": "ready", "port": app.port, "token": app.token, "url": app.url})
    server.serve_forever()


if __name__ == "__main__":
    main()
