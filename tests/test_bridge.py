#!/usr/bin/env python3
"""Unit and integration tests for room-scan-bridge (Gates G1, G3, and static Track A checks)."""

from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pc-bridge"))

import normalize_roomplan as norm  # noqa: E402
import receive_scan as recv  # noqa: E402


class TestNormalizeRoomPlan(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture_path = ROOT / "tests" / "fixture_captured_room.json"
        self.raw = json.loads(self.fixture_path.read_text(encoding="utf-8"))

    def test_codable_enum_and_flat_string_parity(self) -> None:
        out = norm.normalize_captured_room(self.raw)
        self.assertEqual(out["units"], "meters")
        self.assertEqual(out["upAxis"], "+Z")
        self.assertEqual(out["summary"]["wallCount"], 4)
        self.assertEqual(out["summary"]["openingCount"], 2)
        self.assertEqual(out["summary"]["furnitureCount"], 3)

        by_id = {x["id"]: x for x in out["furniture"]}
        # Swift Codable enum objects + flat strings
        self.assertEqual(by_id["bed_01"]["category"], "bed")
        self.assertEqual(by_id["desk_01"]["category"], "table")
        self.assertEqual(by_id["chair_01"]["category"], "chair")
        self.assertEqual(by_id["chair_01"]["confidence"], "medium")
        self.assertIn("medium_confidence", by_id["chair_01"]["flags"])
        self.assertIn("thin_object_risk", by_id["chair_01"]["flags"])

        # [width, height, depth] -> Blender positive (width, depth, height)
        self.assertEqual(by_id["bed_01"]["size"], [1.25, 1.9, 0.6])
        self.assertAlmostEqual(by_id["bed_01"]["pos"][2] - by_id["bed_01"]["size"][2] / 2.0, 0.0, places=4)

        # ARKit column-major yaw check (col 0 = [0,0,1] -> atan2(-1, 0) = -90 deg)
        self.assertAlmostEqual(by_id["desk_01"]["yawDeg"], -90.0, places=2)
        self.assertAlmostEqual(by_id["chair_01"]["yawDeg"], -10.0, places=1)

        # Door meta + window low-confidence glass risk + assumed planar thickness
        ops = {x["id"]: x for x in out["openings"]}
        self.assertEqual(ops["door_entry"]["meta"], {"isOpen": False})
        self.assertIn("glass_or_mirror_risk", ops["win_east"]["flags"])
        self.assertIn("low_confidence", ops["win_east"]["flags"])
        self.assertEqual(ops["win_east"]["size"][1], 0.12)

        # Compactness <= 15 KB
        serialized = norm.serialize_bounded(out)
        self.assertLessEqual(len(serialized.encode("utf-8")), 15 * 1024)

    def test_zip_bundle_and_zip_slip_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            good_zip = pathlib.Path(td) / "good.zip"
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("captured_room.json", json.dumps(self.raw))
                zf.writestr("room_mesh.usdz", b"stub")
                zf.writestr("corner_01.jpg", b"\xff\xd8\xff")
            data, fmt, refs = norm.load_input(good_zip, norm.DEFAULT_BLENDER_PYTHON)
            self.assertEqual(fmt, "roomplan_zip_json")
            self.assertEqual(sorted(refs), ["corner_01.jpg", "room_mesh.usdz"])
            self.assertEqual(len(data["walls"]), 4)

            bad_zip = pathlib.Path(td) / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../evil.json", "{}")
            with self.assertRaises(ValueError):
                norm.load_input(bad_zip, norm.DEFAULT_BLENDER_PYTHON)


class TestReceiveScanSecurity(unittest.TestCase):
    def _post(self, url: str, body: bytes, headers: dict[str, str]) -> tuple[int, str]:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")

    def test_one_shot_receiver_auth_zipslip_and_success(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            token = "deadbeef" * 4
            server, state = recv.serve_one_shot("127.0.0.1", 0, token, pathlib.Path(td))
            port = server.server_address[1]
            url = f"http://127.0.0.1:{port}/upload"

            def run_server() -> None:
                while not state["done"]:
                    server.handle_request()
                server.server_close()

            t = threading.Thread(target=run_server, daemon=True)
            t.start()

            # Build valid and zip-slip payloads
            good_buf = io.BytesIO()
            with zipfile.ZipFile(good_buf, "w") as zf:
                zf.writestr("captured_room.json", "{}")
            good_bytes = good_buf.getvalue()

            slip_buf = io.BytesIO()
            with zipfile.ZipFile(slip_buf, "w") as zf:
                zf.writestr("../../pwn.txt", "x")
            slip_bytes = slip_buf.getvalue()

            # 1. Missing/wrong token -> 401
            code, _ = self._post(url, good_bytes, {"Content-Type": "application/zip"})
            self.assertEqual(code, 401)
            code, _ = self._post(url, good_bytes, {"X-Scan-Token": "wrong"})
            self.assertEqual(code, 401)

            # 2. Zip-slip -> 400
            code, _ = self._post(url, slip_bytes, {"X-Scan-Token": token, "Content-Type": "application/zip"})
            self.assertEqual(code, 400)

            # 3. Oversized Content-Length header check via raw socket-free mock check (413)
            import http.client
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("POST", "/upload")
            conn.putheader("X-Scan-Token", token)
            conn.putheader("Content-Length", str(recv.MAX_UPLOAD_BYTES + 1))
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            conn.close()
            self.assertEqual(resp.status, 413)

            # 4. Valid upload -> 200 and server exits immediately
            code, body = self._post(url, good_bytes, {"X-Scan-Token": token, "Content-Type": "application/zip"})
            self.assertEqual(code, 200)
            self.assertIn("captured_room.json", body)
            t.join(timeout=5)
            self.assertFalse(t.is_alive())
            self.assertTrue(state["done"])
            self.assertTrue((pathlib.Path(state["saved_dir"]) / "captured_room.json").exists())


class TestTrackAStaticGuardrails(unittest.TestCase):
    def test_ios_project_and_swift_constraints(self) -> None:
        proj = (ROOT / "ios-app" / "project.yml").read_text(encoding="utf-8")
        for required in (
            "NSCameraUsageDescription",
            "NSLocalNetworkUsageDescription",
            "NSAppTransportSecurity",
            "NSAllowsLocalNetworking: true",
            "CODE_SIGNING_ALLOWED: \"NO\"",
        ):
            self.assertIn(required, proj)
        self.assertNotIn("packages:", proj)

        ci = (ROOT / ".github" / "workflows" / "build-unsigned-ipa.yml").read_text(encoding="utf-8")
        for required in (
            "runs-on: ${{ inputs.runner || 'macos-15-intel' }}",
            "cancel-in-progress: true",
            "xcodegen.zip",
            "shasum -a 256 -c",
            "-sdk iphoneos",
            "CODE_SIGNING_ALLOWED=NO",
            "CODE_SIGNING_REQUIRED=NO",
            "Payload",
            "zip -r",
        ):
            self.assertIn(required, ci)

        ctrl = (ROOT / "ios-app" / "Sources" / "RoomCaptureController.swift").read_text(encoding="utf-8")
        self.assertIn("NSCoding", ctrl)
        self.assertIn("required init?(coder:", ctrl)
        self.assertIn("func encode(with coder:", ctrl)
        self.assertIn(".parametric", ctrl)
        self.assertIn(".mesh", ctrl)
        self.assertIn("autoreleasepool", ctrl)
        self.assertNotIn("var lastFrame", ctrl)
        self.assertNotIn("arSession.delegate =", ctrl)

        # Ensure zero third-party Swift imports
        allowed_imports = {"Foundation", "SwiftUI", "UIKit", "RoomPlan", "ARKit", "CoreImage", "UniformTypeIdentifiers", "zlib"}
        for swift_file in (ROOT / "ios-app" / "Sources").glob("*.swift"):
            for line in swift_file.read_text(encoding="utf-8").splitlines():
                s = line.strip()
                if s.startswith("import "):
                    mod = s.split()[1]
                    self.assertIn(mod, allowed_imports, f"Unexpected import {mod} in {swift_file.name}")


if __name__ == "__main__":
    unittest.main()
