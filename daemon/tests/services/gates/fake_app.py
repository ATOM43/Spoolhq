"""A stand-in app for the acceptance runner: ``python fake_app.py <mode> <pid file> <port>``.

``serve``: the process starts a child that serves HTTP on ``port`` and waits for it, so
the server is a grandchild of whoever started this. ``detach``: the child serves and
this process exits 0 once it listens (a child left behind after a normal exit).
``silent``: runs but never listens. ``once``: as ``serve``, but every start after the first
exits with code 3. ``ignore``: as ``serve``, but its state goes to the
working folder even when ``SPOOLHQ_DATA_DIR`` is set. Every process appends its pid to the
pid file, and the server writes the ``SPOOLHQ_DATA_DIR`` it got to ``<pid file>.datadir``, and adds
it as a line to ``<pid file>.datadirs``.
State (things and demands) is kept in ``state.json`` under ``SPOOLHQ_DATA_DIR``, or in the
working folder without it, like an app's database: it outlives the process.
Routes: ``GET /api/items``, ``POST /api/echo`` (201, the body back), ``POST /api/things``
(201, the body stored with a new ``id``), ``GET /api/things/<id>``, ``POST /api/demands`` (201,
a full demand row: an ``id``, the body, ``status: Open`` and more), ``GET /api/demands?status=X``
(those rows), ``GET /api/things`` (the list), ``POST /api/components`` (201, stored with a new
integer ``id``), ``GET /api/components`` (the list), ``PATCH /api/components/<id>`` (the row,
updated), ``POST /api/refused`` (stores a thing, yet answers 422),
``GET /slow`` (sleeps 60 s); anything else is a JSON 404 naming the path it got.
Standard library only.
"""

import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from typing import Any

ITEMS = {"items": [{"id": 1, "name": "rev1", "mass_kg": 2.5}], "count": 1, "extra": "x"}
THINGS: dict[str, object] = {}
DEMANDS: list[dict[str, object]] = []
COMPONENTS: list[dict[str, object]] = []
STATE = Path("state.json")


def load() -> None:
    if STATE.exists():
        data = json.loads(STATE.read_text(encoding="utf-8"))
        THINGS.update(data["things"])
        DEMANDS.extend(data["demands"])
        COMPONENTS.extend(data["components"])


def save() -> None:
    state = {"things": THINGS, "demands": DEMANDS, "components": COMPONENTS}
    STATE.write_text(json.dumps(state), encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, data: object) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._body()  # closing with unread data resets the connection: WinError 10053
        if self.path == "/api/items":
            self._send(200, ITEMS)
        elif self.path == "/api/things":
            self._send(200, list(THINGS.values()))
        elif self.path == "/api/components":
            self._send(200, COMPONENTS)
        elif self.path.startswith("/api/things/") and self.path[12:] in THINGS:
            self._send(200, THINGS[self.path[12:]])
        elif self.path.startswith("/api/demands?status="):
            wanted = self.path.split("=", 1)[1]
            self._send(200, [row for row in DEMANDS if row["status"] == wanted])
        elif self.path == "/slow":
            time.sleep(60)
            self._send(200, {})
        else:
            self._send(404, {"detail": "not found", "path": self.path})

    def _body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"null")

    def do_PATCH(self) -> None:
        body = self._body()
        for row in COMPONENTS:
            if self.path == f"/api/components/{row['id']}" and isinstance(body, dict):
                row.update(body)
                save()
                return self._send(200, row)
        self._send(404, {"detail": "not found", "path": self.path})

    def do_POST(self) -> None:
        body = self._body()
        if self.path == "/api/things":
            body = {**body, "id": f"t{len(THINGS) + 1}"}
            THINGS[body["id"]] = body
        elif self.path == "/api/refused":
            THINGS["refused"] = {"id": "refused"}
            save()
            return self._send(422, {"detail": "refused"})
        elif self.path == "/api/demands":
            body = {"id": len(DEMANDS) + 1, "component_id": None, **body, "status": "Open"}
            DEMANDS.append({**body, "history": [], "latest": None})
        elif self.path == "/api/components":
            body = {**body, "id": len(COMPONENTS) + 1}
            COMPONENTS.append(body)
        save()
        self._send(201, body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def record(pid_file: Path) -> None:
    with pid_file.open("a", encoding="utf-8") as file:
        file.write(f"{os.getpid()}\n")


class Server(ThreadingHTTPServer):
    def server_bind(self) -> None:
        """Without HTTPServer's reverse DNS lookup, which takes 35 s on a macOS runner."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def main() -> int:
    mode, pid_file, port = sys.argv[1], Path(sys.argv[2]), int(sys.argv[-1])
    record(pid_file)
    if mode.startswith("child"):
        global STATE
        data_dir = os.environ.get("SPOOLHQ_DATA_DIR", "")
        Path(f"{pid_file}.datadir").write_text(data_dir, encoding="utf-8")
        with Path(f"{pid_file}.datadirs").open("a", encoding="utf-8") as file:
            file.write(f"{data_dir}\n")
        if data_dir and mode != "child-ignore":
            STATE = Path(data_dir) / "state.json"
        load()
        server = Server(("127.0.0.1", port), Handler)
        Path(f"{pid_file}.ready").write_text("1", encoding="utf-8")
        server.serve_forever()
        return 0
    if mode == "once" and Path(f"{pid_file}.datadir").exists():
        return 3
    if mode == "silent":
        time.sleep(600)
        return 0
    kind = "child-ignore" if mode == "ignore" else "child"
    child = subprocess.Popen([sys.executable, __file__, kind, str(pid_file), str(port)])  # noqa: S603
    if mode == "detach":
        ready = Path(f"{pid_file}.ready")
        while not ready.exists():
            time.sleep(0.05)
        return 0
    return child.wait()


if __name__ == "__main__":
    sys.exit(main())
