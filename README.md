# room-scan-bridge

Capture a room on an iPhone 16 Pro with LiDAR, normalize the export into a compact Z-up metric JSON blueprint (15 KB or less), and rebuild an editable room scene in Blender 5.3 over a locked 1:1 reference layer.

Zero third-party Swift packages and zero third-party Python dependencies are required.

## Contents

- `ios-app/`: Standalone SwiftUI + RoomPlan app (`project.yml` for XcodeGen, pure-Swift STORE ZIP writer using system `zlib` CRC32, single-screen scan flow, Share Sheet and optional one-shot HTTP upload, immediate temp-file cleanup).
- `.github/workflows/build-unsigned-ipa.yml`: Builds an unsigned `.ipa` artifact on GitHub Actions `macos-latest` using Homebrew `xcodegen` and `xcodebuild`.
- `pc-bridge/normalize_roomplan.py`: Converts Apple RoomPlan `CapturedRoom` JSON, `.zip` bundles, or `.usdz` files (via Blender 5.3 bundled `pxr`) into a compact Z-up metric JSON blueprint with confidence and glass/mirror risk flags.
- `pc-bridge/import_to_blender.py`: Imports the reference mesh/splat (`.usdz`, `.glb`, `.spz`, `.ply`, `.obj`) into a locked `00_Scan_Reference` collection and rebuilds editable `01_Architecture`, `02_Openings`, and `03_Furniture` collections with parity checks.
- `pc-bridge/receive_scan.py`: One-shot stdlib HTTP receiver that accepts one authenticated `.zip` bundle (max 100 MB, zip-slip guarded) and exits immediately.
- `tests/`: RoomPlan Codable fixture and unit/integration tests.

## 1. Build and Sideload the iOS App (from Windows)

1. Push `nebs/room-scan-bridge/` to a GitHub repository (private or public) with branch `main`.
2. Open the repository Actions tab and run **Build Unsigned IPA** (also triggered on push).
3. Download the `RoomScanBridge-unsigned-ipa` artifact (`RoomScanBridge-unsigned.ipa`).
4. Install it on your iPhone 16 Pro using Sideloadly with a free Apple ID (requires re-signing every 7 days) or your own signing certificate.

## 2. Scan and Transfer

1. Open `RoomScanBridge` on the iPhone 16 Pro and tap **Start Scan**.
2. Walk slowly around the room. Optionally tap **Corner Photo** up to 6 times (JPEG saved in memory without retaining `ARFrame`).
3. Tap **Finish Scan**. The app writes `captured_room.json`, `room_parametric.usdz`, `room_mesh.usdz`, and corner JPEGs into `room_scan_bundle.zip`.
4. Transfer using **Share Bundle** (AirDrop, Files, cloud drive) or **Send to PC** after starting the receiver:

```powershell
python pc-bridge\receive_scan.py --host <YOUR_PC_LAN_IP> --port 8765
```

Copy the printed URL and one-time token into the app. The receiver exits after saving one valid upload. Temp scan files on the phone are deleted after share/upload completion, when tapping **Wipe**, or when backgrounding the app.

### ATS / Networking Note

`Info.plist` sets `NSAllowsLocalNetworking: true`, which permits plain `http://` uploads on your local Wi-Fi LAN (for example, `http://192.168.1.50:8765/upload`). Under iOS App Transport Security, Tailscale addresses (`100.64.0.0/10`) are not treated as local LAN; use an `https://` endpoint (such as Tailscale Serve/Funnel) or your LAN IP.

## 3. Normalize and Import into Blender 5.3

```powershell
python pc-bridge\normalize_roomplan.py received_scans\scan_YYYYMMDD_HHMMSS\room_scan_bundle.zip -o normalized_room.json
```

Run inside Blender 5.3 (headless CLI or via live Blender MCP `execute_blender_code`):

```powershell
E:\Blender\blender.exe --background --python pc-bridge\import_to_blender.py -- normalized_room.json --ref received_scans\scan_YYYYMMDD_HHMMSS\room_mesh.usdz --save room_rebuilt.blend
```

## 4. Run Tests

```powershell
python -m unittest discover -s tests -v
```

## Known Limits

- Physical LiDAR capture and Xcode compilation on `macos-latest` require your first GitHub push and iPhone 16 Pro sideload test.
- Glass, mirrors, glossy surfaces, and thin legs can drop out or distort in LiDAR scans. `normalize_roomplan.py` flags these items for visual review against `00_Scan_Reference`.
- Typical LiDAR wall tolerance is 2–3 cm.
- Free Apple ID sideloads expire every 7 days.
- Android non-LiDAR capture, cloud sync, multi-room `CapturedStructure`, and background daemons are intentionally excluded in V1.

## Rollback

Delete the entire project folder:

```powershell
Remove-Item -LiteralPath 'e:\Code\desktop-tools\nebs\room-scan-bridge' -Recurse -Force
```
