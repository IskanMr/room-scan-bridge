# Plan: room-scan-bridge
Brief: iPhone 16 Pro LiDAR scan -> <=15 KB Z-up LLM JSON + `.usdz` reference -> editable Blender 5.3 scene; 0 idle RAM/CPU, 0 third-party deps.
Decision: Track A `BUILD NEW` (Rung 6 override) | Track B `BUILD NEW` (Rung 5) | Track C `WRAP` (Rung 3).

## Feasibility Gates
| Gate | Test | Pass Criterion | On Fail |
|---|---|---|---|
| G1: JSON normalizer | `test_bridge.py` on Apple `CapturedRoom` fixture | Valid Z-up JSON <=15 KB, Codable enums + 16-float matrices + glass flags | Stop & fix |
| G2: USDZ + Blender 5.3 | Synthetic `.usdz` -> `normalize_roomplan.py` (`pxr`) -> `import_to_blender.py` via MCP | Locked `00_Scan_Reference`, parity <=0.01 m, floor `min_z == 0` | Stop & fix |
| G3: Receiver security | Live POST to `127.0.0.1` receiver (bad token, zip-slip, >100 MB, valid) | 401/400/413 rejected; 200 saves 1 bundle & exits | Stop & fix |
| G4: iOS CI + Device | Push -> `macos-latest` XcodeGen unsigned `.ipa` -> Sideloadly | Builds `.ipa`; physical LiDAR verified on iPhone 16 Pro | Report CI/Xcode log |

## Milestones
1. Docs + `.gitignore` + `ios-app/` (XcodeGen, SwiftUI `RoomCaptureView`, pure-Swift STORE ZIP with `zlib` CRC32, `Info.plist` ATS/camera/LAN keys) + `.github/workflows/build-unsigned-ipa.yml`.
2. `pc-bridge/normalize_roomplan.py` (0 pip deps, `pxr` fallback for `.usdz`, <=15 KB Z-up output).
3. `pc-bridge/import_to_blender.py` + `pc-bridge/receive_scan.py` (one-shot token-gated stdlib receiver).
4. `tests/fixture_captured_room.json` + `tests/test_bridge.py` + G1–G3 verification + real RAM/CPU/size measurements + `README.md`.

## Stack & Architecture
- iOS: SwiftUI + RoomPlan + ARKit + CoreImage + UniformTypeIdentifiers + system `zlib`. No SPM packages.
- PC: Python 3.14 stdlib + Blender 5.3 bundled `pxr`/`bpy`. No pip installs, no elevated privileges.
- Flow: `iPhone (RoomCaptureView -> STORE zip)` -> Share Sheet or one-shot HTTP POST (`X-Scan-Token`) -> `normalize_roomplan.py` -> `import_to_blender.py` (via Blender MCP or CLI).

## Safety & Failure Modes
- Temp scan files wiped after share/upload, reset, backgrounding, or deinit. `ARFrame` never retained.
- Receiver binds `127.0.0.1` by default, requires 32-hex one-time token (`compare_digest`), caps 100 MB, blocks zip-slip, exits after 1 bundle.
- Existing Blender MCP config and `room_model_v1/v2.blend` untouched.

## Not Building in V1
Android fallback, cloud sync/accounts, multi-room `CapturedStructure`, persistent phone gallery, paid signing automation, background daemons, texture baking.

## Rollback
`Remove-Item -LiteralPath 'e:\Code\desktop-tools\nebs\room-scan-bridge' -Recurse -Force`
