#!/usr/bin/env python3
"""Import a normalized room blueprint JSON and optional reference mesh/splat
into Blender 5.3 via native importers, preserving exact 1:1 metric parity.

Callable from live Blender MCP (`execute_blender_code`) or headless:
  blender --background --python import_to_blender.py -- normalized.json --ref room_mesh.usdz --save out.blend
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys
from typing import Any


def _make_mat(bpy, name: str, rgba: tuple[float, float, float, float], roughness: float = 0.65, alpha: float = 1.0):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = roughness
        if "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = alpha
    return mat


def _create_box(bpy, bmesh, name: str, size: list[float], pos: list[float], yaw_deg: float, mat, col, props: dict[str, Any]):
    w, d, h = float(size[0]), float(size[1]), float(size[2])
    hw, hd, hh = w / 2.0, d / 2.0, h / 2.0
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    verts = [
        bm.verts.new((-hw, -hd, -hh)),
        bm.verts.new((hw, -hd, -hh)),
        bm.verts.new((hw, hd, -hh)),
        bm.verts.new((-hw, hd, -hh)),
        bm.verts.new((-hw, -hd, hh)),
        bm.verts.new((hw, -hd, hh)),
        bm.verts.new((hw, hd, hh)),
        bm.verts.new((-hw, hd, hh)),
    ]
    for fidx in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        bm.faces.new([verts[i] for i in fidx])
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.rotation_mode = 'XYZ'
    obj.location = (float(pos[0]), float(pos[1]), float(pos[2]))
    obj.rotation_euler = (0.0, 0.0, math.radians(float(yaw_deg)))
    obj.scale = (1.0, 1.0, 1.0)
    obj.data.materials.append(mat)
    for k, v in props.items():
        obj[k] = v
    col.objects.link(obj)
    return obj


def _import_reference(bpy, ref_path: pathlib.Path, col_ref) -> list[str]:
    suffix = ref_path.suffix.lower()
    before = set(bpy.data.objects)
    def _run_op():
        if suffix in (".usdz", ".usd", ".usda", ".usdc"):
            bpy.ops.wm.usd_import(filepath=str(ref_path))
        elif suffix in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=str(ref_path))
        elif suffix == ".spz":
            bpy.ops.wm.spz_import(filepath=str(ref_path))
        elif suffix == ".ply":
            bpy.ops.wm.ply_import(filepath=str(ref_path))
        elif suffix == ".obj":
            bpy.ops.wm.obj_import(filepath=str(ref_path))
        else:
            raise ValueError(f"Unsupported reference format: {suffix}")

    windows = list(bpy.context.window_manager.windows)
    if windows and not getattr(bpy.context, "window", None):
        win = windows[0]
        screen = win.screen
        area = next((a for a in screen.areas if a.type == 'VIEW_3D'), screen.areas[0] if screen.areas else None)
        override = {"window": win, "screen": screen}
        if area is not None:
            override["area"] = area
            region = next((r for r in area.regions if r.type == 'WINDOW'), None)
            if region is not None:
                override["region"] = region
        with bpy.context.temp_override(**override):
            _run_op()
    else:
        _run_op()

    new_objs = [o for o in bpy.data.objects if o not in before]
    for obj in new_objs:
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
        col_ref.objects.link(obj)
        obj.lock_location = (True, True, True)
        obj.lock_rotation = (True, True, True)
        obj.lock_scale = (True, True, True)
        obj.hide_select = True
        if obj.type == 'MESH':
            obj.display_type = 'WIRE'
    return [o.name for o in new_objs]


def import_normalized_room(
    normalized_json_path: str | pathlib.Path,
    reference_mesh_path: str | pathlib.Path | None = None,
    clear_scene: bool = True,
) -> dict[str, Any]:
    import bpy
    import bmesh
    from mathutils import Vector

    json_path = pathlib.Path(normalized_json_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))

    if clear_scene:
        # Safe empty reset without resetting user preferences or disabling MCP addon
        bpy.ops.wm.read_homefile(use_empty=True)

    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1.0
    scene.unit_settings.length_unit = 'METERS'

    cols = {}
    for cname in ("00_Scan_Reference", "01_Architecture", "02_Openings", "03_Furniture", "04_Lighting_Camera"):
        c = bpy.data.collections.get(cname) or bpy.data.collections.new(cname)
        if c.name not in scene.collection.children:
            scene.collection.children.link(c)
        cols[cname] = c

    mat_floor = _make_mat(bpy, "Mat_Bridge_Floor", (0.76, 0.73, 0.68, 1.0), 0.85)
    mat_wall = _make_mat(bpy, "Mat_Bridge_Wall", (0.88, 0.86, 0.83, 1.0), 0.88)
    mat_door = _make_mat(bpy, "Mat_Bridge_Door", (0.55, 0.39, 0.24, 1.0), 0.55)
    mat_window = _make_mat(bpy, "Mat_Bridge_Window", (0.52, 0.74, 0.88, 1.0), 0.15, alpha=0.45)
    mat_furn = _make_mat(bpy, "Mat_Bridge_Furniture", (0.34, 0.45, 0.56, 1.0), 0.62)

    ref_names: list[str] = []
    if reference_mesh_path:
        ref_names = _import_reference(bpy, pathlib.Path(reference_mesh_path), cols["00_Scan_Reference"])

    fp = data["footprintMeters"]
    fx0, fy0 = fp["min"]
    fx1, fy1 = fp["max"]
    fcx, fcy = 0.5 * (fx0 + fx1), 0.5 * (fy0 + fy1)
    fw, fd = max(fx1 - fx0, 0.5), max(fy1 - fy0, 0.5)
    ceil_h = float(data.get("ceilingHeightM", 2.70))

    _create_box(bpy, bmesh, "Floor_Slab_Assumed", [fw, fd, 0.04], [fcx, fcy, -0.02], 0.0, mat_floor, cols["01_Architecture"], {"assumed": True})
    ceil_obj = _create_box(bpy, bmesh, "Ceiling_Assumed", [fw, fd, 0.04], [fcx, fcy, ceil_h + 0.02], 0.0, mat_wall, cols["01_Architecture"], {"assumed": True})
    ceil_obj.hide_viewport = True
    ceil_obj.hide_render = True

    for w in data.get("walls", []):
        _create_box(
            bpy, bmesh, w["id"], w["size"], w["pos"], w["yawDeg"], mat_wall, cols["01_Architecture"],
            {"category": w.get("category", "wall"), "confidence": w.get("confidence", "unknown"), "flags": ",".join(w.get("flags", []))},
        )

    for op in data.get("openings", []):
        omat = mat_window if op.get("type") == "window" else mat_door
        _create_box(
            bpy, bmesh, op["id"], op["size"], op["pos"], op["yawDeg"], omat, cols["02_Openings"],
            {"opening_type": op.get("type", "opening"), "confidence": op.get("confidence", "unknown"), "flags": ",".join(op.get("flags", []))},
        )

    created_furn = []
    for f_item in data.get("furniture", []):
        obj = _create_box(
            bpy, bmesh, f_item["id"], f_item["size"], f_item["pos"], f_item["yawDeg"], mat_furn, cols["03_Furniture"],
            {"category": f_item.get("category", "object"), "confidence": f_item.get("confidence", "unknown"), "flags": ",".join(f_item.get("flags", []))},
        )
        created_furn.append((f_item, obj))

    # Neutral area light + camera
    ld = bpy.data.lights.new("Light_Bridge_Main", type='AREA')
    ld.size = max(fw, fd) * 0.8
    ld.energy = 200.0
    lo = bpy.data.objects.new("Light_Bridge_Main", ld)
    lo.location = (fcx, fcy, ceil_h + 0.8)
    cols["04_Lighting_Camera"].objects.link(lo)

    cd = bpy.data.cameras.new("Cam_Bridge_Overview")
    cd.lens = 32.0
    co = bpy.data.objects.new("Cam_Bridge_Overview", cd)
    co.location = (fcx + fw * 1.1, fcy - fd * 1.1, ceil_h * 1.45)
    co.rotation_euler = (Vector((fcx, fcy, ceil_h * 0.35)) - co.location).to_track_quat('-Z', 'Y').to_euler()
    cols["04_Lighting_Camera"].objects.link(co)
    scene.camera = co

    bpy.context.view_layer.update()

    # Parity verification
    max_aabb_err = 0.0
    max_floor_z_err = 0.0
    for rec, obj in created_furn:
        wc = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        b_min = (min(v.x for v in wc), min(v.y for v in wc), min(v.z for v in wc))
        b_max = (max(v.x for v in wc), max(v.y for v in wc), max(v.z for v in wc))
        cx, cy, cz = rec["pos"]
        w, d, h = rec["size"]
        ang = math.radians(rec["yawDeg"])
        ca, sa = math.cos(ang), math.sin(ang)
        ex, ey, ez = [], [], []
        for sx in (-w / 2, w / 2):
            for sy in (-d / 2, d / 2):
                for sz in (-h / 2, h / 2):
                    ex.append(cx + sx * ca - sy * sa)
                    ey.append(cy + sx * sa + sy * ca)
                    ez.append(cz + sz)
        err = max(
            max(abs(b_min[i] - min(lst)) for i, lst in enumerate((ex, ey, ez))),
            max(abs(b_max[i] - max(lst)) for i, lst in enumerate((ex, ey, ez))),
        )
        max_aabb_err = max(max_aabb_err, err)
        max_floor_z_err = max(max_floor_z_err, max(0.0, -b_min[2]))

    ref_locked = all(bpy.data.objects[n].hide_select for n in ref_names) if ref_names else True
    return {
        "wall_count": len(data.get("walls", [])),
        "opening_count": len(data.get("openings", [])),
        "furniture_count": len(created_furn),
        "reference_count": len(ref_names),
        "reference_locked": ref_locked,
        "max_aabb_err_m": round(max_aabb_err, 8),
        "max_floor_z_err_m": round(max_floor_z_err, 8),
    }


def _parse_cli_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Import normalized room JSON + optional scan reference into Blender 5.3.")
    parser.add_argument("normalized_json", help="Normalized JSON blueprint path")
    parser.add_argument("--ref", default=None, help="Optional reference .usdz/.glb/.spz/.ply/.obj path")
    parser.add_argument("--save", default=None, help="Optional output .blend path")
    return parser.parse_args(argv)


if __name__ == "__main__":
    import bpy

    args = _parse_cli_args()
    summary = import_normalized_room(args.normalized_json, reference_mesh_path=args.ref, clear_scene=True)
    if args.save:
        out = pathlib.Path(args.save)
        out.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(out))
        summary["saved"] = str(out)
    print(json.dumps(summary, indent=2))
