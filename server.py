"""Loopback HTTP entry point for Lead Review Studio."""
from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

from state_store import ConflictError, InputError, StateStore, StorageError
from workspace_codec import MAX_STATE_BYTES, no_constant, strict_object

APP_DIR = Path(__file__).resolve().parent
MAX_BODY_BYTES = 12 * 1024 * 1024 + 4096
MAX_ASSET_BYTES = 2 * 1024 * 1024
MAX_EDIT_BYTES = 24 * 1024
MAX_BATCH_BYTES = 128 * 1024
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
STATIC = {
    "/": ("assets/index.html", "text/html; charset=utf-8"),
    "/assets/style.css": ("assets/style.css", "text/css; charset=utf-8"),
    "/assets/app.js": ("assets/app.js", "text/javascript; charset=utf-8"),
    "/assets/mark.svg": ("assets/mark.svg", "image/svg+xml"),
    "/README.md": ("README.md", "text/plain; charset=utf-8"),
}
API = {
    "/api/state": "GET, HEAD",
    "/api/preview": "POST",
    "/api/import": "POST",
    "/api/item": "PATCH",
    "/api/item/identity": "PATCH",
    "/api/batch/preview": "POST",
    "/api/batch": "PATCH",
    "/api/history": "GET, HEAD",
    "/api/screening/preview": "POST",
    "/api/screening/profiles": "GET, HEAD, POST, PATCH, DELETE",
    "/api/export": "GET, HEAD",
    "/api/export/selected": "POST",
    "/api/backup": "GET, HEAD",
    "/api/backup/inspect": "POST",
}


class RequestError(Exception):
    def __init__(self, status, message, *, headers=None):
        super().__init__(message)
        self.status = status
        self.headers = headers or {}


class StudioServer(ThreadingHTTPServer):
    """A local-only server with a bounded read timeout per connection."""

    daemon_threads = True

    def __init__(self, address, store):
        self.store = store
        super().__init__(address, Handler)

    def get_request(self):
        connection, peer = super().get_request()
        connection.settimeout(8)
        return connection, peer

    def server_close(self):
        super().server_close()
        self.store.close()

    def handle_error(self, _request, _client_address):
        # Do not log request URLs or bodies. They may contain workspace details.
        print("Локальная операция прервана.", file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    # Closing after each request avoids ambiguity around unread invalid bodies.
    protocol_version = "HTTP/1.0"
    server_version = "LeadReviewStudio"
    sys_version = ""

    def log_message(self, _format, *_args):
        return

    def _send(self, status, payload, content_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Connection", "close")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _json(self, status, value, headers=None):
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self._send(status, payload, "application/json; charset=utf-8", headers)

    def send_error(self, code, message=None, explain=None):
        # This also handles malformed protocol requests before dispatch.
        if code == HTTPStatus.NOT_IMPLEMENTED:
            code = HTTPStatus.METHOD_NOT_ALLOWED
        self._json(code, {"error": "HTTP-запрос не поддерживается."})

    def _request_origin(self):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            allowed |= {"127.0.0.1", "localhost"}
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in allowed:
            raise RequestError(403, "Этот адрес не относится к локальному приложению.")
        origins = self.headers.get_all("Origin", [])
        if origins and (len(origins) != 1 or origins[0].lower() != f"http://{hosts[0].lower()}"):
            raise RequestError(403, "Запрос пришёл с другого сайта.")
        fetch_sites = self.headers.get_all("Sec-Fetch-Site", [])
        if fetch_sites and (len(fetch_sites) != 1 or fetch_sites[0] not in {"none", "same-origin"}):
            raise RequestError(403, "Запрос пришёл с другого сайта.")

    def _read_body(self, max_bytes):
        if self.headers.get_all("Transfer-Encoding"):
            raise RequestError(400, "Потоковая передача тела запроса не поддерживается.")
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            raise RequestError(411, "Не указан размер запроса.")
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]):
            raise RequestError(400, "Некорректный размер запроса.")
        length = int(lengths[0])
        if length > max_bytes:
            raise RequestError(413, "Запрос превышает допустимый размер.")
        types = self.headers.get_all("Content-Type", [])
        if len(types) != 1 or self.headers.get_content_type() != "application/json":
            raise RequestError(415, "Ожидается запрос в формате application/json.")
        charset = self.headers.get_content_charset()
        if charset not in (None, "utf-8"):
            raise RequestError(415, "Ожидается текст UTF-8.")
        try:
            raw = self.rfile.read(length)
        except TimeoutError as exc:
            raise RequestError(408, "Не удалось дочитать запрос вовремя.") from exc
        if len(raw) != length:
            raise RequestError(400, "Тело запроса получено не полностью.")
        return raw

    def _read_json(self, keys, optional=frozenset(), *, max_bytes=MAX_BODY_BYTES):
        raw = self._read_body(max_bytes)
        try:
            decoded = json.loads(raw.decode("utf-8"), object_pairs_hook=strict_object, parse_constant=no_constant)
        except (ValueError, RecursionError) as exc:
            raise RequestError(400, "Не удалось прочитать JSON запроса.") from exc
        if not isinstance(decoded, dict) or not keys <= decoded.keys() <= keys | optional:
            raise RequestError(400, "В запросе отсутствуют обязательные поля или переданы лишние.")
        return decoded

    def _serve_static(self, filepath):
        name, mime = STATIC[filepath]
        try:
            asset = (APP_DIR / name).resolve()
            if not asset.is_relative_to(APP_DIR):
                raise RequestError(404, "Файл интерфейса не найден.")
            with asset.open("rb") as source:
                body = source.read(MAX_ASSET_BYTES + 1)
        except FileNotFoundError as exc:
            raise RequestError(404, "Файл интерфейса не найден.") from exc
        except (OSError, RuntimeError) as exc:
            raise RequestError(503, "Файл интерфейса не удалось открыть.") from exc
        if len(body) > MAX_ASSET_BYTES:
            raise RequestError(503, "Файл интерфейса превышает допустимый размер.")
        self._send(200, body, mime)

    @staticmethod
    def _history_params(query):
        try:
            fields = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
        except ValueError as exc:
            raise RequestError(400, "Некорректные параметры истории.") from exc
        if not set(fields) <= {"limit", "offset", "action"} or any(len(values) != 1 for values in fields.values()):
            raise RequestError(400, "Некорректные параметры истории.")
        options = {}
        for key, values in fields.items():
            value = values[0]
            if key == "action":
                options[key] = value
            elif re.fullmatch(r"[0-9]{1,2}", value):
                options[key] = int(value)
            else:
                raise RequestError(400, "Некорректная страница истории.")
        return options

    @staticmethod
    def _backup_revision(query):
        try:
            fields = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
        except ValueError as exc:
            raise RequestError(400, "Укажите текущую ревизию для проверки копии.") from exc
        versions = fields.get("revision", [])
        if set(fields) != {"revision"} or len(versions) != 1 or not re.fullmatch(r"[0-9]{1,16}", versions[0]):
            raise RequestError(400, "Укажите текущую ревизию для проверки копии.")
        return int(versions[0])

    def _route(self):
        self._request_origin()
        try:
            parsed = urlsplit(self.path)
        except ValueError as exc:
            raise RequestError(400, "Некорректный адрес запроса.") from exc
        if parsed.scheme or parsed.netloc or parsed.fragment:
            raise RequestError(400, "Некорректный адрес запроса.")
        path = parsed.path
        allowed = API.get(path)
        if path in STATIC:
            allowed = "GET, HEAD"
        if not allowed:
            raise RequestError(404, "Запрошенная страница не найдена.")
        if self.command not in allowed.split(", "):
            raise RequestError(405, "Метод не поддерживается для этого адреса.", headers={"Allow": allowed})

        if path in STATIC:
            self._serve_static(path)
            return
        store = self.server.store
        if path == "/api/state":
            self._json(200, store.get())
        elif path == "/api/preview":
            data = self._read_json({"revision", "csv"})
            self._json(200, store.preview(data["revision"], data["csv"]))
        elif path == "/api/import":
            data = self._read_json({"revision", "csv"})
            self._json(200, store.import_csv(data["revision"], data["csv"]))
        elif path == "/api/item":
            data = self._read_json({"revision", "id", "status", "note"}, max_bytes=MAX_EDIT_BYTES)
            self._json(200, store.patch_item(data["revision"], data["id"], data["status"], data["note"]))
        elif path == "/api/item/identity":
            data = self._read_json({"revision", "id", "company", "city", "website"}, max_bytes=MAX_EDIT_BYTES)
            self._json(200, store.correct_identity(data["revision"], data["id"], data["company"],
                                                 data["city"], data["website"]))
        elif path == "/api/batch/preview":
            data = self._read_json({"revision", "ids", "status"}, max_bytes=MAX_BATCH_BYTES)
            self._json(200, store.preview_batch(**data))
        elif path == "/api/batch":
            data = self._read_json({"revision", "ids", "status", "confirmation"}, max_bytes=MAX_BATCH_BYTES)
            self._json(200, store.commit_batch(**data))
        elif path == "/api/history":
            self._json(200, store.history(**self._history_params(parsed.query)))
        elif path == "/api/screening/preview":
            data = self._read_json({"revision", "rules"}, {"limit"}, max_bytes=MAX_EDIT_BYTES)
            self._json(200, store.preview_screening(**data))
        elif path == "/api/screening/profiles":
            if self.command in {"GET", "HEAD"}:
                result = store.profiles()
            elif self.command == "POST":
                data = self._read_json({"revision", "name", "rules"}, max_bytes=MAX_EDIT_BYTES)
                result = store.create_profile(**data)
            elif self.command == "PATCH":
                data = self._read_json({"revision", "id", "name"}, max_bytes=MAX_EDIT_BYTES)
                result = store.rename_profile(data["revision"], data["id"], data["name"])
            else:
                data = self._read_json({"revision", "id"}, max_bytes=MAX_EDIT_BYTES)
                result = store.delete_profile(data["revision"], data["id"])
            self._json(200, result)
        elif path == "/api/backup":
            self._send(200, store.export_backup(), "application/json; charset=utf-8", {
                "Content-Disposition": 'attachment; filename="lead-review-workspace.json"',
            })
        elif path == "/api/backup/inspect":
            revision = self._backup_revision(parsed.query)
            self._json(200, store.inspect_backup(revision, self._read_body(MAX_STATE_BYTES)))
        elif path == "/api/export":
            self._csv_download(store.export(), "lead-review.csv")
        elif path == "/api/export/selected":
            data = self._read_json({"revision", "ids"}, max_bytes=MAX_BATCH_BYTES)
            self._csv_download(store.export_selected(**data), "lead-review-selected.csv")

    def _csv_download(self, csv_text, filename):
        self._send(200, csv_text.encode("utf-8"), "text/csv; charset=utf-8", {
            "Content-Disposition": f'attachment; filename="{filename}"',
        })

    def _dispatch(self):
        try:
            try:
                self._route()
            except RequestError as exc:
                self._json(exc.status, {"error": str(exc)}, exc.headers)
            except InputError as exc:
                self._json(400, {"error": str(exc)})
            except ConflictError as exc:
                self._json(409, {"error": str(exc)})
            except StorageError as exc:
                self._json(503, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return  # The browser tab can close at any point.

    do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = do_OPTIONS = do_TRACE = _dispatch


def create_server(data_path, port=8765):
    """Bind the workspace exclusively to IPv4 loopback (port 0 selects a free port)."""
    store = StateStore(data_path)
    try:
        return StudioServer(("127.0.0.1", port), store)
    except BaseException:
        store.close()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description="Локальная мастерская для разбора CSV со списком компаний.")
    parser.add_argument("--port", type=int, default=8765, help="Локальный порт (0 для свободного).")
    parser.add_argument("--data", type=Path, default=Path("workspace.json"), help="Путь к рабочему файлу.")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("Порт должен быть числом от 0 до 65535.")
    try:
        with create_server(args.data, args.port) as httpd:
            print(f"Lead Review Studio: http://127.0.0.1:{httpd.server_port}", flush=True)
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
    except StorageError as exc:
        print(f"Не удалось запустить: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("Не удалось открыть локальный порт. Попробуйте выбрать другой порт.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
