# Research: room-scan-bridge

Goal ref: see `01-brief.md`.

## Verdicts
- **Track A (iOS LiDAR Capture):** `VERDICT: BUILD NEW` (Rung 6 — user override at Checkpoint 2 to avoid third-party scanner apps; zero-dep SwiftUI + RoomPlan app compiled via XcodeGen + GitHub Actions `macos-latest` unsigned `.ipa`).
- **Track B (Scan -> LLM JSON <=15 KB):** `VERDICT: BUILD NEW` (Rung 5 — stdlib Python normalizer + Blender 5.3 bundled `pxr` fallback for `.usdz`).
- **Track C (Blender 5.3 Reconstruction):** `VERDICT: WRAP` (Rung 3 — thin script over native `wm.usd_import`/`import_scene.gltf`/`wm.spz_import` + one-shot stdlib HTTP receiver).

| Option | Source / Date | Fit | License | Rejected / Selected |
|---|---|---|---|---|
| Polycam | `poly.cam`, 2026 `[VERIFIED: 2026-12-24]` | LiDAR + Room Mode | Commercial | Rejected: `.usdz` and Room Mode gated behind paid plans |
| 3D Scanner App (Laan Labs) | App Store / vendor, 2026 `[VERIFIED: 2026-12-24]` | LiDAR + RoomPlan | Commercial | Rejected: full CAD/USDZ/GLTF exports gated behind Pro ($69.99/yr) |
| Voxelio + Scaniverse Classic | `voxelio.app`, `nianticspatial.com`, 2026 `[VERIFIED: 2026-12-24]` | RoomPlan + `.glb`/`.spz` | Free tier / Proprietary | Overridden by user: prefer zero-third-party standalone SwiftUI app |
| `LiteReality/LiteReality` | GitHub, `2026-08-07` `[VERIFIED: API, 2026-12-24]` | RGB-D -> Blender | Apache-2.0 | Rejected: heavy ML stack (`torch`, `transformers`, `open3d`) |
| `YxuanAr/Code-as-Room` | GitHub, `2026-10-21` `[VERIFIED: API, 2026-12-24]` | MLLM image -> bpy | Apache-2.0 | Rejected: image-to-code, not deterministic RoomPlan parser |
| `grebtsew/FloorplanToBlender3d` | GitHub, `2024-10-09` `[VERIFIED: API, 2026-12-24]` | 2D image -> Blender | GPL-3.0 | Rejected: stale (>24 mo), 2D raster CV |
| Blender 5.3 native `pxr` + importers | Local `E:\Blender\blender.exe` `[VERIFIED: 2026-12-24]` | USDZ/GLB/SPZ | GPL-3.0 | Selected (Track C) |

## Unknowns
- Exact Xcode version preinstalled on `macos-latest` at push time and iOS 17+ simulator/device behavior on physical iPhone 16 Pro.
