#!/usr/bin/env python3
"""One-shot stdlib HTTP receiver for RoomScanBridge scan bundles (.zip).

Security defaults:
- Binds to 127.0.0.1 by default (pass --host <LAN-IP> explicitly for phone upload).
- Requires a one-time bearer token (X-Scan-Token or Authorization: Bearer <token>).
- Enforces 100 MB Content-Length cap, validates ZIP entries against zip-slip/traversal.
- Exits immediately after saving 1 valid bundle (0 idle RAM/CPU).
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.server
import io
import json
import pathlib
import secrets
import sys
import zipfile

MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def is_safe_member(info: zipfile.ZipInfo) -> bool:
    name = info.filename
    if not name or name.startswith(("/", "\\")) or ":" in name or "\\" in name:
        return False
    if ".." in pathlib.PurePosixPath(name).parts:
        return False
    # Reject symlinks (UNIX mode S_IFLNK = 0o120000)
    mode = (info.external_attr >> 16) & 0o170000
    if mode == 0o120000:
        return False
    return True


def make_handler(expected_token: str, out_dir: pathlib.Path, state: dict):
    class OneShotHandler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args) -> None:
            sys.stderr.write(f"[receiver] {self.address_string()} - {format % args}\n")

        def do_POST(self) -> None:
            if self.path != "/upload":
                self._send_json(404, {"error": "use POST /upload"})
                return

            auth_header = self.headers.get("X-Scan-Token", "")
            if not auth_header:
                bearer = self.headers.get("Authorization", "")
                if bearer.startswith("Bearer "):
                    auth_header = bearer[7:].strip()
            if not auth_header or not secrets.compare_digest(auth_header, expected_token):
                self._send_json(401, {"error": "invalid or missing token"})
                return

            try:
                content_len = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "invalid Content-Length"})
                return
            if content_len <= 0:
                self._send_json(400, {"error": "empty payload"})
                return
            if content_len > MAX_UPLOAD_BYTES:
                self._send_json(413, {"error": f"payload exceeds {MAX_UPLOAD_BYTES} bytes"})
                return

            payload = self.rfile.read(content_len)
            if len(payload) != content_len:
                self._send_json(400, {"error": "truncated upload"})
                return

            try:
                zf = zipfile.ZipFile(io.BytesIO(payload), "r")
            except zipfile.BadZipFile:
                self._send_json(400, {"error": "invalid ZIP archive"})
                return

            with zf:
                infos = zf.infolist()
                if not infos:
                    self._send_json(400, {"error": "empty ZIP archive"})
                    return
                total_uncompressed = 0
                for info in infos:
                    if not is_safe_member(info):
                        self._send_json(400, {"error": f"unsafe archive member rejected: {info.filename}"})
                        return
                    total_uncompressed += info.file_size
                if total_uncompressed > MAX_UPLOAD_BYTES * 2:
                    self._send_json(413, {"error": "expanded archive too large"})
                    return

                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                dest = out_dir / f"scan_{stamp}"
                dest.mkdir(parents=True, exist_ok=True)
                bundle_file = dest / "room_scan_bundle.zip"
                bundle_file.write_bytes(payload)

                saved_files = [bundle_file.name]
                for info in infos:
                    if info.is_dir():
                        continue
                    target = (dest / info.filename).resolve()
                    if not str(target).startswith(str(dest.resolve())):
                        self._send_json(400, {"error": "path traversal blocked"})
                        return
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(info))
                    saved_files.append(info.filename)

            state["saved_dir"] = str(dest)
            state["files"] = saved_files
            state["done"] = True
            self._send_json(200, {"status": "ok", "files": saved_files})

    return OneShotHandler


def serve_one_shot(host: str, port: int, token: str, out_dir: pathlib.Path) -> tuple[http.server.ThreadingHTTPServer, dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    state = {"done": False, "saved_dir": None, "files": []}
    server = http.server.ThreadingHTTPServer((host, port), make_handler(token, out_dir, state))
    server.timeout = 0.5
    return server, state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-shot authenticated HTTP receiver for RoomScanBridge bundles.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind IP (default 127.0.0.1; pass LAN IP explicitly for phone)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default 8765)")
    parser.add_argument("--token", default=None, help="Optional one-time token (default: random 32-hex)")
    parser.add_argument("--out-dir", type=pathlib.Path, default=pathlib.Path("received_scans"), help="Output directory")
    args = parser.parse_args(argv)

    token = args.token or secrets.token_hex(16)
    server, state = serve_one_shot(args.host, args.port, token, args.out_dir)
    actual_port = server.server_address[1]
    print(f"LISTENING: http://{args.host}:{actual_port}/upload")
    print(f"ONE_TIME_TOKEN: {token}")
    print("Waiting for 1 valid ZIP bundle (Ctrl+C to cancel)...")
    try:
        while not state["done"]:
            server.handle_request()
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130
    finally:
        server.server_close()

    print(f"SAVED_TO: {state['saved_dir']} | FILES: {state['files']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
