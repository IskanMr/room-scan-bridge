#!/usr/bin/env python3
"""Normalize Apple RoomPlan CapturedRoom JSON, .zip bundles, or .usdz scans
into a compact (<=15 KB) Z-up metric JSON blueprint usable by any LLM or Blender 5.3.

Zero third-party Python dependencies (uses stdlib; delegates .usdz parsing to
Blender 5.3's bundled Python `pxr` module via list-arg subprocess when needed).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import subprocess
import sys
import tempfile
import zipfile
from typing import Any

MAX_OUTPUT_BYTES = 15 * 1024
DEFAULT_WALL_THICKNESS_M = 0.12
DEFAULT_CEILING_HEIGHT_M = 2.70
DEFAULT_BLENDER_PYTHON = r"E:\Blender\5.3\python\bin\python.exe"

RISK_KEYWORDS = {
    "glass_or_mirror_risk": ("window", "mirror", "glass", "screen", "television", "tv", "door"),
    "thin_object_risk": ("chair", "stool", "lamp", "rack", "table", "shelf"),
}


def decode_codable_enum(value: Any, default: str = "unknown") -> tuple[str, dict[str, Any]]:
    """Decode Swift Codable enum shapes (e.g. {'chair': {}}, {'door': {'isOpen': False}}) or flat strings."""
    if isinstance(value, str):
        return value.strip() or default, {}
    if isinstance(value, dict) and len(value) == 1:
        key, payload = next(iter(value.items()))
        meta = payload if isinstance(payload, dict) else {}
        return str(key), meta
    return default, {}


def parse_transform_col_major(transform: Any) -> list[float]:
    """Return flat 16-float column-major transform matrix."""
    if isinstance(transform, list):
        if len(transform) == 16 and all(isinstance(v, (int, float)) for v in transform):
            return [float(v) for v in transform]
        if len(transform) == 4 and all(isinstance(r, list) and len(r) == 4 for r in transform):
            return [float(transform[c][r]) for c in range(4) for r in range(4)]
    raise ValueError(f"Expected 16-float column-major transform matrix, got {type(transform).__name__}")


def parse_dimensions_whd(dims: Any) -> tuple[float, float, float]:
    """Parse RoomPlan [width, height, depth] (or dict) into positive (width, height, depth) meters."""
    if isinstance(dims, list) and len(dims) >= 3:
        w, h, d = float(dims[0]), float(dims[1]), float(dims[2])
    elif isinstance(dims, dict):
        w = float(dims.get("width", dims.get("x", 0.0)))
        h = float(dims.get("height", dims.get("y", 0.0)))
        d = float(dims.get("depth", dims.get("z", 0.0)))
    else:
        raise ValueError(f"Expected dimensions [width, height, depth] or dict, got {dims!r}")
    return abs(w), abs(h), abs(d)


def _r4(val: float) -> float:
    v = round(float(val), 4)
    return 0.0 if v == -0.0 else v


def _safe_zip_member(name: str) -> bool:
    if not name or name.startswith(("/", "\\")) or ":" in name or "\\" in name:
        return False
    parts = pathlib.PurePosixPath(name).parts
    return ".." not in parts


def _convert_entity(item: dict[str, Any], kind: str, fallback_thickness: float) -> dict[str, Any]:
    mat = parse_transform_col_major(item["transform"])
    # Column-major ARKit Y-up: translation is col 3 (indices 12, 13, 14); basis X is col 0 (0, 1, 2).
    tx, ty, tz = mat[12], mat[13], mat[14]
    yaw_deg = math.degrees(math.atan2(-mat[2], mat[0]))

    w, h, d = parse_dimensions_whd(item["dimensions"])
    assumed_thickness = False
    if kind in ("wall", "door", "window", "opening") and d <= 0.001:
        d = fallback_thickness
        assumed_thickness = True

    cat_raw = item.get("category", kind)
    cat, cat_meta = decode_codable_enum(cat_raw, default=kind)
    conf_raw = item.get("confidence", "unknown")
    conf, _ = decode_codable_enum(conf_raw, default="unknown")

    flags: list[str] = []
    if conf in ("low", "medium"):
        flags.append(f"{conf}_confidence")
    if assumed_thickness:
        flags.append("assumed_thickness")
    lower_cat = cat.lower()
    for flag_name, kws in RISK_KEYWORDS.items():
        if any(kw in lower_cat for kw in kws):
            flags.append(flag_name)

    rec: dict[str, Any] = {
        "id": str(item.get("identifier") or item.get("id") or f"{kind}_anon"),
        "category": cat,
        # ARKit Y-up -> Blender Z-up: (x, y, z) -> (x, -z, y) (floor shift applied after pass)
        "pos": [_r4(tx), _r4(-tz), _r4(ty)],
        # Positive Blender (width_x, depth_y, height_z) = (roomplan_w, roomplan_d, roomplan_h)
        "size": [_r4(w), _r4(d), _r4(h)],
        "yawDeg": round(yaw_deg, 2),
        "confidence": conf,
    }
    if cat_meta:
        rec["meta"] = {k: v for k, v in cat_meta.items() if isinstance(v, (bool, int, float, str))}
    if flags:
        rec["flags"] = flags
    return rec


def normalize_captured_room(
    room: dict[str, Any],
    source_format: str = "roomplan_json",
    reference_assets: list[str] | None = None,
) -> dict[str, Any]:
    """Convert raw Apple RoomPlan CapturedRoom dict to compact Z-up metric blueprint."""
    if not isinstance(room, dict):
        raise ValueError("CapturedRoom root must be a JSON object")

    walls = [_convert_entity(w, "wall", DEFAULT_WALL_THICKNESS_M) for w in room.get("walls", [])]
    openings: list[dict[str, Any]] = []
    for key, kind in (("doors", "door"), ("windows", "window"), ("openings", "opening")):
        for entry in room.get(key, []):
            rec = _convert_entity(entry, kind, DEFAULT_WALL_THICKNESS_M)
            rec["type"] = kind
            openings.append(rec)
    furniture = [_convert_entity(obj, "object", 0.0) for obj in room.get("objects", [])]

    # Floor baseline from lowest wall bottom (or lowest floor-object bottom if no walls)
    candidates = walls if walls else furniture
    if candidates:
        y_floor = min(c["pos"][2] - c["size"][2] / 2.0 for c in candidates)
    else:
        y_floor = 0.0

    for group in (walls, openings, furniture):
        for item in group:
            item["pos"][2] = _r4(item["pos"][2] - y_floor)

    # Footprint AABB in Blender XY across walls + furniture
    all_xs: list[float] = []
    all_ys: list[float] = []
    for item in walls + furniture:
        cx, cy = item["pos"][0], item["pos"][1]
        hw, hd = item["size"][0] / 2.0, item["size"][1] / 2.0
        ang = math.radians(item["yawDeg"])
        ca, sa = math.cos(ang), math.sin(ang)
        for sx in (-hw, hw):
            for sy in (-hd, hd):
                all_xs.append(cx + sx * ca - sy * sa)
                all_ys.append(cy + sx * sa + sy * ca)

    if all_xs:
        footprint = {
            "min": [_r4(min(all_xs)), _r4(min(all_ys))],
            "max": [_r4(max(all_xs)), _r4(max(all_ys))],
            "span": [_r4(max(all_xs) - min(all_xs)), _r4(max(all_ys) - min(all_ys))],
        }
    else:
        footprint = {"min": [0.0, 0.0], "max": [0.0, 0.0], "span": [0.0, 0.0]}

    ceiling_h = _r4(max((w["pos"][2] + w["size"][2] / 2.0 for w in walls), default=DEFAULT_CEILING_HEIGHT_M))
    flagged_count = sum(1 for g in (walls, openings, furniture) for x in g if x.get("flags"))

    assumed_defaults: list[str] = []
    if not walls:
        assumed_defaults.append(f"ceiling_height_m={DEFAULT_CEILING_HEIGHT_M}")
    if any("assumed_thickness" in x.get("flags", []) for x in walls + openings):
        assumed_defaults.append(f"planar_thickness_m={DEFAULT_WALL_THICKNESS_M}")

    result: dict[str, Any] = {
        "schemaVersion": "1.0",
        "sourceFormat": source_format,
        "units": "meters",
        "upAxis": "+Z",
        "floorBaselineShiftY": _r4(y_floor),
        "ceilingHeightM": ceiling_h,
        "footprintMeters": footprint,
        "walls": walls,
        "openings": openings,
        "furniture": furniture,
        "summary": {
            "wallCount": len(walls),
            "openingCount": len(openings),
            "furnitureCount": len(furniture),
            "flaggedItems": flagged_count,
        },
        "assumedDefaults": assumed_defaults,
        "referenceAssets": sorted(reference_assets or []),
    }
    return result


_PXR_HELPER = r"""
import json, sys, math
from pxr import Usd, UsdGeom

stage = Usd.Stage.Open(sys.argv[1])
if stage is None:
    raise RuntimeError("Failed to open USDZ stage")

up = UsdGeom.GetStageUpAxis(stage)
mpu = float(UsdGeom.GetStageMetersPerUnit(stage) or 1.0)
xcache = UsdGeom.XformCache(Usd.TimeCode.Default())

walls, doors, windows, openings, objects = [], [], [], [], []
for prim in stage.Traverse():
    if not prim.IsA(UsdGeom.Boundable):
        continue
    name = prim.GetName()
    path = str(prim.GetPath())
    if name.startswith("_") or path == "/":
        continue
    if prim.IsA(UsdGeom.Gprim) or (prim.IsA(UsdGeom.Xform) and not any(c.IsA(UsdGeom.Xform) for c in prim.GetChildren())):
        bbox = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_]).ComputeWorldBound(prim)
        rng = bbox.ComputeAlignedRange()
        if rng.IsEmpty():
            continue
        lo, hi = rng.GetMin(), rng.GetMax()
        sx = (hi[0] - lo[0]) * mpu
        sy = (hi[1] - lo[1]) * mpu
        sz = (hi[2] - lo[2]) * mpu
        cx = 0.5 * (lo[0] + hi[0]) * mpu
        cy = 0.5 * (lo[1] + hi[1]) * mpu
        cz = 0.5 * (lo[2] + hi[2]) * mpu
        if max(sx, sy, sz) < 0.01:
            continue
        # Emit ARKit Y-up column-major identity transform with translation
        if up == UsdGeom.Tokens.z:
            # Convert Z-up USD back to Y-up canonical so normalize_captured_room applies one transform
            tx, ty, tz = cx, cz, -cy
            dims = [sx, sz, sy]
        else:
            tx, ty, tz = cx, cy, cz
            dims = [sx, sy, sz]
        mat = [1,0,0,0, 0,1,0,0, 0,0,1,0, tx,ty,tz,1]
        rec = {"identifier": name, "category": name.lower(), "confidence": "unknown", "transform": mat, "dimensions": dims}
        nl = name.lower()
        if "wall" in nl:
            walls.append(rec)
        elif "door" in nl:
            doors.append(rec)
        elif "window" in nl:
            windows.append(rec)
        elif "opening" in nl:
            openings.append(rec)
        else:
            objects.append(rec)

print(json.dumps({"walls": walls, "doors": doors, "windows": windows, "openings": openings, "objects": objects}))
"""


def extract_usdz_via_pxr(usdz_path: pathlib.Path, blender_python: str) -> dict[str, Any]:
    """Extract bounding-box structure from a .usdz file via pxr (bundled with Blender 5.3)."""
    try:
        import pxr  # noqa: F401
        cmd = [sys.executable, "-c", _PXR_HELPER, str(usdz_path)]
    except ImportError:
        if not os.path.exists(blender_python):
            raise RuntimeError(
                f"Neither current Python nor Blender Python ({blender_python}) has pxr available for .usdz parsing"
            )
        cmd = [blender_python, "-c", _PXR_HELPER, str(usdz_path)]

    proc = subprocess.run(cmd, capture_output=True, text=True, shell=False, timeout=60, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"pxr .usdz extraction failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def serialize_bounded(payload: dict[str, Any], max_bytes: int = MAX_OUTPUT_BYTES) -> str:
    """Serialize JSON, compacting automatically if pretty output exceeds max_bytes."""
    pretty = json.dumps(payload, indent=2, ensure_ascii=False)
    if len(pretty.encode("utf-8")) <= max_bytes:
        return pretty + "\n"
    compact = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    if len(compact.encode("utf-8")) <= max_bytes:
        return compact + "\n"
    # Strip optional per-item metadata/flags before failing
    trimmed = json.loads(compact)
    for group_key in ("walls", "openings", "furniture"):
        for item in trimmed.get(group_key, []):
            item.pop("meta", None)
    compact2 = json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False)
    if len(compact2.encode("utf-8")) <= max_bytes:
        return compact2 + "\n"
    raise ValueError(f"Normalized JSON exceeds {max_bytes} byte cap ({len(compact2.encode('utf-8'))} bytes)")


def load_input(input_path: pathlib.Path, blender_python: str) -> tuple[dict[str, Any], str, list[str]]:
    suffix = input_path.suffix.lower()
    if suffix == ".json":
        with input_path.open("r", encoding="utf-8") as f:
            return json.load(f), "roomplan_json", []
    if suffix in (".usdz", ".usd", ".usda", ".usdc"):
        raw = extract_usdz_via_pxr(input_path, blender_python)
        return raw, "usdz_pxr", [input_path.name]
    if suffix == ".zip":
        with zipfile.ZipFile(input_path, "r") as zf:
            names = zf.namelist()
            for n in names:
                if not _safe_zip_member(n):
                    raise ValueError(f"Unsafe ZIP entry path rejected: {n}")
            refs = [n for n in names if n.lower().endswith((".usdz", ".glb", ".spz", ".jpg", ".jpeg"))]
            json_candidates = [n for n in names if n.lower().endswith("captured_room.json") or n.lower().endswith(".json")]
            if json_candidates:
                with zf.open(json_candidates[0], "r") as jf:
                    return json.loads(jf.read().decode("utf-8")), "roomplan_zip_json", refs
            usdz_candidates = [n for n in names if n.lower().endswith(".usdz")]
            if usdz_candidates:
                target = sorted(usdz_candidates, key=lambda s: ("parametric" not in s.lower(), s))[0]
                with tempfile.TemporaryDirectory(prefix="roomplan_usdz_") as td:
                    out_file = pathlib.Path(td) / pathlib.PurePosixPath(target).name
                    out_file.write_bytes(zf.read(target))
                    raw = extract_usdz_via_pxr(out_file, blender_python)
                    return raw, "roomplan_zip_usdz_pxr", refs
            raise ValueError("ZIP bundle contains no .json or .usdz scan file")
    raise ValueError(f"Unsupported input format: {suffix}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Normalize RoomPlan JSON/.zip/.usdz into compact LLM-portable Z-up JSON.")
    parser.add_argument("input", type=pathlib.Path, help="Path to CapturedRoom .json, scan bundle .zip, or .usdz")
    parser.add_argument("-o", "--output", type=pathlib.Path, default=None, help="Output JSON path (default: stdout)")
    parser.add_argument("--blender-python", default=DEFAULT_BLENDER_PYTHON, help="Blender Python path for .usdz pxr fallback")
    args = parser.parse_args(argv)

    if not args.input.exists():
        print(f"Error: input not found: {args.input}", file=sys.stderr)
        return 1

    raw, fmt, refs = load_input(args.input, args.blender_python)
    normalized = normalize_captured_room(raw, source_format=fmt, reference_assets=refs)
    text = serialize_bounded(normalized)

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(f"Wrote {args.output} ({len(text.encode('utf-8'))} bytes, format={fmt})")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
