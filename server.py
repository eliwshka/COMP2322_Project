#!/usr/bin/env python3
"""
Multi-threaded HTTP server implemented from basic sockets.

Supported methods:
  - GET (text + image/binary files)
  - HEAD

Supported response statuses only:
  - 200 OK
  - 304 Not Modified
  - 400 Bad Request
  - 403 Forbidden
  - 404 File Not Found
"""

import argparse
import datetime
import email.utils
import mimetypes 
import os
import socket
import threading
from pathlib import Path
from typing import Dict, Optional, Tuple


SERVER_NAME = "COMP2322ThreadedServer/1.0"
SUPPORTED_HTTP_VERSION = "HTTP/1.1"
SUPPORTED_METHODS = {"GET", "HEAD"}
STATUS_REASONS = {
    200: "OK",
    304: "Not Modified",
    400: "Bad Request",
    403: "Forbidden",
    404: "File Not Found",
}


class ThreadedWebServer:
    """A basic multi-threaded web server using socket + threading."""

    def __init__(self, host: str, port: int, web_root: Path, log_file: Path) -> None:
        self.host = host
        self.port = port
        self.web_root = web_root.resolve()
        self.log_file = log_file
        self.server_socket: Optional[socket.socket] = None
        self.log_lock = threading.Lock()
        self.shutdown_event = threading.Event()

    def start(self) -> None:
        """Start listening and spawn one thread per accepted client socket."""
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind((self.host, self.port))
        self.server_socket.listen(100)
        print(f"Server listening on http://{self.host}:{self.port}")
        print(f"Serving files from: {self.web_root}")
        print(f"Logging requests to: {self.log_file}")

        try:
            while not self.shutdown_event.is_set():
                try:
                    client_socket, client_address = self.server_socket.accept()
                except OSError:
                    break

                handler_thread = threading.Thread(
                    target=self.handle_connection,
                    args=(client_socket, client_address),
                    daemon=True,
                )
                handler_thread.start()
        except KeyboardInterrupt:
            print("\nShutting down server...")
        finally:
            self.stop()

    def stop(self) -> None:
        """Stop server socket."""
        self.shutdown_event.set()
        if self.server_socket is not None:
            try:
                self.server_socket.close()
            except OSError:
                pass

    def handle_connection(self, client_socket: socket.socket, client_address: Tuple[str, int]) -> None:
        """
        Handle requests for one TCP connection.
        Each request on this connection is handled sequentially and independently.
        """
        with client_socket:
            client_socket.settimeout(10.0)
            keep_alive = True

            while keep_alive and not self.shutdown_event.is_set():
                parsed = self._read_request(client_socket)
                if parsed is None:
                    break

                request_line, headers = parsed
                method, target, version, parse_error = self._parse_request_line(request_line)

                # Connection behavior defaults to persistent for HTTP/1.1.
                connection_header = headers.get("connection", "").strip().lower()
                if connection_header == "close":
                    keep_alive = False
                elif connection_header == "keep-alive":
                    keep_alive = True
                else:
                    keep_alive = (version == "HTTP/1.1")

                status_code = 400
                requested_display = target if target else "-"

                if parse_error:
                    response = self._build_error_response(400, keep_alive)
                    client_socket.sendall(response)
                elif method not in SUPPORTED_METHODS:
                    response = self._build_error_response(400, keep_alive)
                    client_socket.sendall(response)
                else:
                    status_code, response = self._build_file_response(
                        method=method,
                        raw_target=target,
                        headers=headers,
                        keep_alive=keep_alive,
                    )
                    requested_display = target
                    client_socket.sendall(response)

                self._write_log(client_address[0], requested_display, status_code)

                if not keep_alive:
                    break

    def _read_request(self, client_socket: socket.socket) -> Optional[Tuple[str, Dict[str, str]]]:
        """
        Read one HTTP request (headers only, no request body expected here).
        Returns (request_line, headers) or None if socket closed/timeout.
        """
        buffer = b""
        while b"\r\n\r\n" not in buffer:
            try:
                chunk = client_socket.recv(4096)
            except socket.timeout:
                return None
            if not chunk:
                return None
            buffer += chunk
            if len(buffer) > 65536:
                return None

        head = buffer.split(b"\r\n\r\n", 1)[0]
        try:
            text = head.decode("iso-8859-1")
        except UnicodeDecodeError:
            return ("", {})

        lines = text.split("\r\n")
        if not lines:
            return ("", {})

        request_line = lines[0]
        headers: Dict[str, str] = {}
        for line in lines[1:]:
            if not line:
                continue
            if ":" not in line:
                continue
            name, value = line.split(":", 1)
            headers[name.strip().lower()] = value.strip()

        return (request_line, headers)

    def _parse_request_line(self, request_line: str) -> Tuple[str, str, str, bool]:
        """Parse and validate HTTP request line."""
        parts = request_line.split()
        if len(parts) != 3:
            return "", "", "", True

        method, target, version = parts
        if version not in {"HTTP/1.0", "HTTP/1.1"}:
            return method, target, version, True
        if not target.startswith("/"):
            return method, target, version, True

        return method.upper(), target, version, False

    def _build_file_response(
        self,
        method: str,
        raw_target: str,
        headers: Dict[str, str],
        keep_alive: bool,
    ) -> Tuple[int, bytes]:
        """Generate a response for GET/HEAD requests."""
        cleaned_target = raw_target.split("?", 1)[0]
        if cleaned_target == "/":
            cleaned_target = "/index.html"

        relative_path = cleaned_target.lstrip("/")
        file_path = (self.web_root / relative_path).resolve()

        # Forbid path traversal and any access outside web root.
        if not str(file_path).startswith(str(self.web_root)):
            return 403, self._build_error_response(403, keep_alive)
        if not file_path.exists() or not file_path.is_file():
            return 404, self._build_error_response(404, keep_alive)

        last_modified_dt = datetime.datetime.fromtimestamp(
            file_path.stat().st_mtime, tz=datetime.timezone.utc
        ).replace(microsecond=0)
        last_modified_http = email.utils.format_datetime(last_modified_dt, usegmt=True)

        # Handle If-Modified-Since -> 304 Not Modified
        ims = headers.get("if-modified-since")
        if ims:
            parsed_ims = self._parse_http_date(ims)
            if parsed_ims is not None and last_modified_dt <= parsed_ims:
                header_bytes = self._build_headers(
                    status_code=304,
                    content_length=0,
                    content_type="text/plain",
                    connection_keep_alive=keep_alive,
                    last_modified=last_modified_http,
                )
                return 304, header_bytes

        try:
            body = file_path.read_bytes()
        except PermissionError:
            return 403, self._build_error_response(403, keep_alive)
        except OSError:
            return 404, self._build_error_response(404, keep_alive)

        guessed_type, _ = mimetypes.guess_type(str(file_path))
        content_type = guessed_type or "application/octet-stream"

        header_bytes = self._build_headers(
            status_code=200,
            content_length=len(body),
            content_type=content_type,
            connection_keep_alive=keep_alive,
            last_modified=last_modified_http,
        )

        if method == "HEAD":
            return 200, header_bytes
        return 200, header_bytes + body

    def _build_error_response(self, status_code: int, keep_alive: bool) -> bytes:
        """Build plain-text body for allowed error statuses."""
        reason = STATUS_REASONS[status_code]
        body = f"{status_code} {reason}\n".encode("utf-8")
        header = self._build_headers(
            status_code=status_code,
            content_length=len(body),
            content_type="text/plain; charset=utf-8",
            connection_keep_alive=keep_alive,
            last_modified=None,
        )
        return header + body

    def _build_headers(
        self,
        status_code: int,
        content_length: int,
        content_type: str,
        connection_keep_alive: bool,
        last_modified: Optional[str],
    ) -> bytes:
        reason = STATUS_REASONS[status_code]
        date_header = email.utils.format_datetime(datetime.datetime.now(datetime.timezone.utc), usegmt=True)
        connection_value = "keep-alive" if connection_keep_alive else "close"

        lines = [
            f"{SUPPORTED_HTTP_VERSION} {status_code} {reason}",
            f"Date: {date_header}",
            f"Server: {SERVER_NAME}",
            f"Connection: {connection_value}",
            f"Content-Length: {content_length}",
            f"Content-Type: {content_type}",
        ]
        if last_modified is not None:
            lines.append(f"Last-Modified: {last_modified}")
        lines.append("")
        lines.append("")
        return "\r\n".join(lines).encode("iso-8859-1")

    def _parse_http_date(self, value: str) -> Optional[datetime.datetime]:
        """Parse RFC 7231 HTTP-date format into UTC datetime."""
        try:
            dt = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).replace(microsecond=0)

    def _write_log(self, client_host: str, requested_file: str, status_code: int) -> None:
        """Write one log line per request in the required format."""
        access_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        response_type = f"{status_code} {STATUS_REASONS.get(status_code, '')}".strip()
        line = f"{client_host} | {access_time} | {requested_file} | {response_type}\n"

        with self.log_lock:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a", encoding="utf-8") as log:
                log.write(line)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="COMP2322 Multi-threaded Web Server")
    parser.add_argument("--host", default="127.0.0.1", help="Host/IP to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port to bind (default: 8080)")
    parser.add_argument(
        "--root",
        default="www",
        help="Web root directory containing files to serve (default: www)",
    )
    parser.add_argument(
        "--log",
        default="logs/server.log",
        help="Log file path (default: logs/server.log)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    web_root = Path(args.root)
    log_file = Path(args.log)

    if not web_root.exists():
        raise FileNotFoundError(f"Web root directory not found: {web_root}")

    server = ThreadedWebServer(args.host, args.port, web_root, log_file)
    server.start()


if __name__ == "__main__":
    main()
