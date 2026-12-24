# Brief: room-scan-bridge

Goal: capture a 1:1 room scan on an iPhone 16 Pro (LiDAR), export a compact LLM-portable JSON blueprint (<=15 KB) plus `.usdz` reference geometry, and rebuild an editable model in local Blender 5.3 via Blender MCP.

## Environment and Assets
- Host: Windows 11 64-bit (`10.0.26300`), Python `3.14.3`, `uv 0.12.1`, `git 2.56.0`, Blender `5.3.1` (bundled Python `3.13.13` with `pxr`), live Blender MCP on `localhost:9876` `[VERIFIED: Stage 0 local cmd, 2026-12-24]`.
- Target device: iPhone 16 Pro (hardware LiDAR, iOS 17+) `[STATED]`.
- No macOS/Xcode/Apple signing toolchain on host `[VERIFIED: local cmd, 2026-12-24]`.

## Targets
- Zero idle/background RAM, 0% idle CPU, zero persistent phone/PC storage after export/cleanup `[STATED/REFRAMED]`.
- Wall/opening dimensional tolerance <= 2–3 cm (hardware LiDAR limit; glass/mirrors/thin objects flagged).
- Compact LLM-portable JSON <= 15 KB per room, Z-up meters.
- Zero third-party Swift/SPM or Python pip dependencies.

## Claims Verified
| Claim | Status | Source |
|---|---|---|
| RoomPlan requires LiDAR iPhone Pro, exports `.usdz` (`.parametric`/`.mesh`) + `Codable` JSON | `[VERIFIED: developer.apple.com, 2026-12-24]` | Apple RoomPlan docs |
| Blender 5.3 ships native `wm.usd_import`, `import_scene.gltf`, `wm.spz_import`, and `pxr` | `[VERIFIED: Blender 5.3.1 local cmd, 2026-12-24]` | Local Blender MCP |
| Windows host lacks `xcodebuild`/`swiftc` | `[VERIFIED: local cmd, 2026-12-24]` | PowerShell check |
| GitHub Actions `macos-latest` installs `xcodegen` via Homebrew and builds unsigned `.ipa` | `[ASSUMED: verify on first GitHub push]` | `docs.github.com` |
| Physical LiDAR scan export on iPhone 16 Pro | `[UNVERIFIED-BLOCKER until sideloaded]` | Pending user hardware test |

## Not Building in V1
Android non-LiDAR fallback, cloud accounts/storage, multi-room stitching (`CapturedStructure`), persistent scan gallery, paid signing automation, background daemons, texture baking.
