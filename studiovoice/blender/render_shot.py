"""Render one shot from a JSON description.  python -m studiovoice.blender.render_shot spec.json

Runs in its own process: Blender keeps global state, and a crash must never take down the worker.
Existing frames are skipped, so an interrupted shot resumes where it stopped.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np

from . import body as B
from .camera import light_subjects, place
from .human import Actor, fcurve, write_curve
from .sets import LOCATIONS, Kit, backdrop
from .shading import mat


def rain(k, F, fps, seed, area=(-9, 9, -6, 16)):
    rng = np.random.default_rng(seed); n = 2600
    m = mat("rain", (.8, .85, .9), .05, emit=(.55, .65, .80), strength=.35, alpha=.42)
    for layer in range(3):
        x, y, z = rng.uniform(area[0], area[1], n), rng.uniform(area[2], area[3], n), rng.uniform(0, 9, n)
        L, w = rng.uniform(.22, .42, n), .0016
        v = np.stack([np.stack([x - w, y, z], 1), np.stack([x + w, y, z], 1), np.stack([x + w + .03, y, z + L], 1), np.stack([x - w + .03, y, z + L], 1)], 1)
        v = np.concatenate([v, v + [0, 0, 9]]).reshape(-1, 3)
        ob = k.add("rain", v, np.arange(len(v)).reshape(-1, 4), m)
        fall = (np.arange(F) / fps * 8.6 + layer * 3) % 9
        write_curve(fcurve(ob, "location", 2), -fall)
        for kp in ob.animation_data.action.fcurve_ensure_for_datablock(ob, "location", index=2).keyframe_points:
            kp.interpolation = "CONSTANT"


def particles(k, F, fps, seed, kind):
    """Dust motes, embers or snow drifting through the light."""
    rng = np.random.default_rng(seed); n = {"dust": 160, "snow": 900, "embers": 140}[kind]
    col, st = {"dust": ((1, .9, .75), .35), "snow": ((.9, .93, 1), .5), "embers": ((1, .35, .06), 9)}[kind]
    m = mat(kind, col, .9, emit=col, strength=st, alpha=.55 if kind == "dust" else 1)
    r = {"dust": .0022, "snow": .009, "embers": .005}[kind]
    p = np.column_stack([rng.uniform(-5, 5, n), rng.uniform(-3, 8, n), rng.uniform(0, 4, n)])
    o = np.array([[1, 0, 0], [0, 0, 1], [-1, 0, 0], [0, 0, -1]]) * r
    v = (p[:, None] + o[None] * rng.uniform(.6, 1.6, (n, 1, 1))).reshape(-1, 3)
    ob = k.add(kind, v, np.arange(len(v)).reshape(-1, 4), m); t = np.arange(F) / fps
    vz = {"dust": .03, "snow": -.55, "embers": .5}[kind]
    write_curve(fcurve(ob, "location", 2), vz * t); write_curve(fcurve(ob, "location", 0), .12 * np.sin(t * .7))


def fog(k, density, interior):
    m = bpy.data.materials.new("haze"); m.use_nodes = True; nt = m.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    v = nt.nodes.new("ShaderNodeVolumePrincipled"); v.inputs["Density"].default_value = density; v.inputs["Anisotropy"].default_value = .35
    nt.links.new(v.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Volume"])
    k.box("haze", (0, 12, 5), (60, 60, 12), m, 0)


def blocking(cast, shot):
    """Marks and facing for up to six people, stable across every shot in a scene."""
    n = len(cast)
    if n == 1:
        return [((0, 0), 0.0)]
    if n == 2:
        gap = .62 if shot.get("size") not in ("wide", "full", "establishing") else .68
        return [((-gap, 0), .98), ((gap, .05), -.98)]
    arc = np.linspace(-1, 1, n)
    return [((x * .75 * (n - 1) / 1.7, .55 * (1 - abs(x))), -x * .8) for x in arc]


def ink_lines(objects, width):
    """Cartoon outlines from an inflated, inside-out shell: constant memory, stable between frames."""
    m = bpy.data.materials.get("ink")
    if not m:
        m = bpy.data.materials.new("ink"); m.use_nodes = True; nt = m.node_tree; N, L = nt.nodes, nt.links
        for n in list(N):
            if n.type != "OUTPUT_MATERIAL":
                N.remove(n)
        g, e, t, x = (N.new(f"ShaderNode{k}") for k in ("NewGeometry", "Emission", "BsdfTransparent", "MixShader"))
        e.inputs[0].default_value = (.022, .016, .022, 1)
        L.new(g.outputs["Backfacing"], x.inputs[0]); L.new(e.outputs[0], x.inputs[1]); L.new(t.outputs[0], x.inputs[2])
        L.new(x.outputs[0], next(n for n in N if n.type == "OUTPUT_MATERIAL").inputs[0])
    skip = ("ground", "grass", "crown", "fronds", "rain", "sky card", "foam", "path", "sea", "snow", "dust", "embers", "artwork", "eye", "shadow")
    for o in objects:
        if o.type != "MESH" or any(q in o.name for q in skip) or not o.data.materials or not o.data.polygons:
            continue
        w = width
        if o.users_collection and o.users_collection[0].name == "Set":
            w = min(.016, max(o.dimensions) * .012)
        base = len(o.data.materials)
        for _ in range(base):
            o.data.materials.append(m)
        s = o.modifiers.new("ink", "SOLIDIFY"); s.thickness = w; s.offset = 1; s.use_flip_normals = True
        s.use_rim = False; s.material_offset = base


def configure(spec):
    sc = bpy.context.scene; r = sc.render
    r.engine = "CYCLES"; c = sc.cycles
    device = os.environ.get("STUDIOVOICE_CYCLES_DEVICE", "CPU").upper()
    if device != "CPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences; prefs.compute_device_type = device; prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == device
        if not any(d.use for d in prefs.devices):
            raise SystemExit(f"STUDIOVOICE_CYCLES_DEVICE={device} but Blender found no such device")
        c.device = "GPU"
    look = spec["look"]
    c.samples = int(spec.get("samples", 24)); c.use_adaptive_sampling = True; c.adaptive_threshold = .04 if look != "2d" else .1; c.adaptive_min_samples = max(1, c.samples // 3)
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces, c.transparent_max_bounces = 4, 2, 2, 2, 8
    c.sample_clamp_indirect = 4; c.sample_clamp_direct = 30; c.caustics_reflective = c.caustics_refractive = False
    c.use_denoising = look != "2d"; c.denoiser = "OPENIMAGEDENOISE"; c.denoising_input_passes = "RGB_ALBEDO_NORMAL"; c.denoising_prefilter = "FAST"
    if c.samples < 64:                                      # approximate deep bounces: half the time, no visible loss
        c.use_fast_gi = True; c.fast_gi_method = "REPLACE"; c.ao_bounces_render = 1; sc.world.light_settings.distance = 3
    c.use_light_tree = sum(o.type == "LIGHT" for o in bpy.data.objects) > 24
    c.use_auto_tile = False; r.use_persistent_data = True; c.seed = 7; c.use_animated_seed = True
    c.volume_step_rate = 4; c.volume_max_steps = 64
    if os.environ.get("STUDIOVOICE_THREADS"):
        r.threads_mode = "FIXED"; r.threads = int(os.environ["STUDIOVOICE_THREADS"])
    r.resolution_x, r.resolution_y, r.resolution_percentage = spec["width"], spec["height"], 100
    r.fps = spec["fps"]; r.use_motion_blur = look == "realistic"; r.motion_blur_shutter = .5
    r.image_settings.file_format = "PNG"; r.image_settings.color_mode = "RGB"; r.image_settings.color_depth = "8"; r.image_settings.compression = 15
    r.film_transparent = bool(spec.get("cutout"))
    if spec.get("cutout"):
        r.image_settings.color_mode = "RGBA"
    r.use_overwrite = False; r.use_placeholder = False
    vs = sc.view_settings
    if look == "2d":
        vs.view_transform = "Standard"; c.transparent_max_bounces = 32
        ink_lines(list(bpy.data.objects), .0034)
    else:
        vs.view_transform = "AgX"; vs.look = "AgX - Medium High Contrast"
        vs.exposure = {"NIGHT": .35, "EVENING": .15}.get(spec["time"], 0) + spec.get("exposure", 0)


def build(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene; sc.world = bpy.data.worlds.new("world")
    look, shot, tod = spec["look"], spec["shot"], spec["time"]
    seconds, fps = spec["seconds"], spec["fps"]
    F = int(math.ceil(seconds * fps)) + 1
    build_set, interior, _ = LOCATIONS[spec["location"]]
    k = Kit(look, B.seed_of("set", spec.get("set_seed", spec["location"])))
    if spec.get("cutout"):                                  # actors alone on a transparent layer, for the 2.5D look
        interior = True; floor = k.plane("shadow", (0, 0, 0), (14, 14), k.m("shadow", (.5, .5, .5), 1)); floor.is_shadow_catcher = True
    else:
        build_set(k, tod, spec.get("weather", ""))
    if interior:
        w = sc.world; w.use_nodes = True
        bg = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND"); bg.inputs[0].default_value = (.55, .62, .75, 1)
        bg.inputs[1].default_value = {"DAY": .30, "MORNING": .22, "EVENING": .14, "NIGHT": .06}[tod] * (2.6 if spec.get("cutout") else 1)
    if spec.get("artwork"):
        backdrop(k, spec["artwork"], interior)
    cast = spec["cast"][:6]
    marks = blocking(cast, shot)
    actors = {}
    hold = 2 if look == "2d" else 1
    for i, (c, (pos, face)) in enumerate(zip(cast, marks)):
        if c.get("model"):
            a = Imported(c, look)
        else:
            a = Actor(c, look)
        act = dict(c.get("act") or {})
        if act.get("clip", "").startswith(("walk", "run")) and act.get("path") is None:
            act["path"] = .5
        heading = act.get("face", face)
        if act.get("clip", "").startswith(("walk", "run")):
            heading = act.get("face", face if n_people(cast) > 1 else .55)
        others = [marks[j][0] for j in range(len(cast)) if j != i]
        if act.get("look_at") == "camera" or not others:
            look_dir = np.array([math.sin(heading * .7), -math.cos(heading * .7), act.get("look_pitch", 0.0)])
        else:
            tgt = np.mean(others, 0) - np.array(pos); look_dir = np.array([tgt[0], tgt[1], 0]) / max(1e-6, np.linalg.norm(tgt)); look_dir[2] = act.get("look_pitch", 0.0)
        act.update(face=heading, position=pos, look=look_dir)
        a.facing = float(heading); a.gaze = look_dir; a.perform(act, seconds, fps, hold); actors[c["name"]] = a
        if act.get("clip", "").startswith("sit"):           # the capture performers sat on a stool
            z = float(a.motion["hips"][0][2]); st = k.wood("stool", (.10, .045, .018), (.20, .10, .045)); y = float(np.median(a.motion["hips"][:, 1])); x = float(np.median(a.motion["hips"][:, 0]))
            k.lathe("stool", [(0, 0), (.17, 0), (.17, z - .16), (.20, z - .13), (.19, z - .11), (0, z - .11)], st, (x, y, 0))
    cam, P, A = place(shot, spec["aspect"], seconds, fps, actors, interior, spec.get("contain"), look == "2d")
    if look != "2d" and actors:
        light_subjects(k, actors, P[F // 2], tod, interior, spec.get("mood", "neutral"),
                       shot.get("size") in ("wide", "establishing", "full"), shot.get("over"))
    wx = spec.get("weather", "")
    if "rain" in wx and not interior:
        rain(k, F, fps, 3)
    if "snow" in wx and not interior:
        particles(k, F, fps, 4, "snow")
    if "fire" in wx and not spec.get("cutout"):
        particles(k, F, fps, 5, "embers")
    if look == "realistic" and interior and not spec.get("cutout") and tod in ("DAY", "MORNING", "EVENING"):
        particles(k, F, fps, 6, "dust")
    if "fog" in wx and look != "2d" and not spec.get("cutout"):
        fog(k, .035, interior)
    configure(spec)
    sc.frame_start, sc.frame_end = 1, max(1, int(round(seconds * fps)))
    return F


def n_people(c):
    return len(c)


class Imported:
    """Owner-supplied rigged GLB/GLTF/FBX. Embedded clips are matched by name to the acting clip."""

    def __init__(self, spec, look):
        before = set(bpy.data.objects)
        path = spec["model"]; ext = Path(path).suffix.lower()
        actions0 = set(bpy.data.actions)
        if ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=path)
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=path)
        else:
            raise ValueError("Character models must be .glb, .gltf or .fbx")
        self.objs = [o for o in bpy.data.objects if o not in before]
        self.actions = [a for a in bpy.data.actions if a not in actions0]
        if not self.objs:
            raise ValueError("The character model contains no objects")
        self.root = bpy.data.objects.new(spec["name"], None); bpy.context.scene.collection.objects.link(self.root)
        for o in self.objs:
            if o.parent is None:
                o.parent = self.root
        self.arm = next((o for o in self.objs if o.type == "ARMATURE"), None)
        self.mesh = [o for o in self.objs if o.type == "MESH"]
        self.want = float(spec.get("metres", 1.55 + .25 * float(spec.get("height", .5))))
        self.spec = spec

    def perform(self, act, seconds, fps, hold=1):
        if self.arm and self.actions:
            want = act.get("clip", "idle").split("_")[0]
            pick = next((a for a in self.actions if want in a.name.lower()), None) or next((a for a in self.actions if "idle" in a.name.lower()), self.actions[0])
            if not self.arm.animation_data:
                self.arm.animation_data_create()
            self.arm.animation_data.action = None
            tr = self.arm.animation_data.nla_tracks.new(); st = tr.strips.new(pick.name, 1, pick)
            st.repeat = max(1, seconds * fps / max(1, pick.frame_range[1] - pick.frame_range[0]))
        bpy.context.view_layer.update()
        pts = np.array([o.matrix_world @ __import__("mathutils").Vector(c) for o in self.mesh for c in o.bound_box])
        s = self.want / max(1e-6, np.ptp(pts[:, 2]))
        self.root.scale = (s, s, s); x, y = act.get("position", (0, 0))
        self.root.location = (x - s * pts[:, 0].mean(), y - s * pts[:, 1].mean(), -s * pts[:, 2].min()); self.root.rotation_euler[2] = act.get("face", 0)
        self.head = np.array([x, y - .08, self.want * .935]); self.motion = {"bones": [self.head] * (int(seconds * fps) + 2)}
        keys = [o for o in self.mesh if o.data.shape_keys]       # drive ARKit/VRM-style mouth shapes when present
        for o in keys:
            for kb in o.data.shape_keys.key_blocks:
                if kb.name.lower() in ("jawopen", "mouthopen", "mouth_open", "aa", "a", "v_aa", "viseme_aa"):
                    F = int(math.ceil(seconds * fps)) + 1; t = np.arange(F) / fps; v = np.zeros(F)
                    for c in act.get("visemes") or []:
                        w = {"AA": 1, "EE": .55, "OO": .75, "II": .35, "UU": .4}.get(c[2], .25 if c[2] != "REST" else 0)
                        v = np.maximum(v, w * np.clip(np.minimum((t - c[0] + .05) / .05, (c[1] + .05 - t) / .06), 0, 1))
                    write_curve(fcurve(o.data.shape_keys, f'key_blocks["{kb.name}"].value'), v * .8); break

    def head_at(self, frame, height=0.0):
        return self.head + [0, 0, height]


def main(path):
    spec = json.loads(Path(path).read_text()); t0 = time.time()
    build(spec); sc = bpy.context.scene; out = Path(spec["out"]); out.mkdir(parents=True, exist_ok=True)
    print(f"SV build {time.time()-t0:.1f}s", flush=True)
    frames = spec.get("frames") or range(sc.frame_start, sc.frame_end + 1)
    step = 2 if spec["look"] == "2d" and spec["shot"].get("move", "static") == "static" and not spec.get("frames") else 1
    for i, f in enumerate(frames):
        target = out / f"f{f:06d}.png"
        if target.exists() and target.stat().st_size > 100:
            continue
        if step == 2 and f % 2 == 0 and (out / f"f{f-1:06d}.png").exists():
            os.link(out / f"f{f-1:06d}.png", target); print(f"SV frame {f}", flush=True); continue
        sc.frame_set(f); tmp = out / f"tmp{f:06d}.png"; sc.render.filepath = str(tmp); sc.render.use_overwrite = True
        bpy.ops.render.render(write_still=True); os.replace(tmp, target); print(f"SV frame {f}", flush=True)
    if spec.get("save_blend"):
        bpy.ops.wm.save_as_mainfile(filepath=spec["save_blend"], compress=True)
    print(f"SV done {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[-1])
