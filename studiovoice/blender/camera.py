"""Shot design: framing, coverage, camera moves, lenses and motivated lighting."""
from __future__ import annotations

import math

import bpy
import numpy as np
from mathutils import Vector

from .camera_math import gate_fov
from .human import fcurve, write_curve

# size -> (vertical extent of the subject in metres at 16:9, aim offset below the eyes, lens mm)
SIZES = {"extreme_close": (.24, .005, 100), "close_up": (.42, .035, 85), "medium_close": (.66, .13, 70), "medium": (1.02, .28, 50),
         "medium_full": (1.45, .50, 42), "full": (2.15, .78, 35), "wide": (3.6, .70, 28), "establishing": (6.2, -.35, 24)}
MOVES = ("static", "push_in", "pull_out", "pan_left", "pan_right", "track_left", "track_right", "crane_up", "crane_down", "orbit", "handheld", "tilt_up")
GATES = {"16:9": 16 / 9, "1.90": 1.90, "2.39": 2.39, "1.43": 1.43, "9:16": 9 / 16, "1:1": 1.0, "4:5": .8}


def place(shot: dict, aspect: float, seconds: float, fps: int, actors: dict, interior: bool, contain: float | None = None, flat=False):
    cam = bpy.data.cameras.new("camera"); ob = bpy.data.objects.new("camera", cam)
    bpy.context.scene.collection.objects.link(ob); bpy.context.scene.camera = ob
    F = int(math.ceil(seconds * fps)) + 1
    size = shot.get("size", "medium"); extent, drop, lens = SIZES[size]
    lens = shot.get("lens") or lens
    subject = actors.get(shot.get("subject")) or (next(iter(actors.values())) if actors else None)
    side = -1 if shot.get("side", "left") == "left" else 1
    names = [n for n in (shot.get("cast") or []) if n in actors]
    mid = F // 2
    if size in ("wide", "establishing", "full") and len(names) > 1:
        pts = np.array([actors[n].head_at(mid) for n in names]); target = pts.mean(0)
        extent = max(extent, float(np.ptp(pts[:, 0])) * .80 + 1.3)
    elif subject is not None:
        target = np.array(subject.head_at(mid)); 
    else:
        target = np.array([0, 2.0, 1.45])
    eye = target.copy()
    aim = target - [0, 0, drop]
    if size == "establishing":
        aim[2] = max(aim[2], 1.75)
    ty = 36 / 2 / lens * 9 / 16
    dist = extent / 2 / ty
    ang = math.radians(shot.get("angle", {"close_up": 24, "extreme_close": 18, "medium_close": 26, "medium": 22}.get(size, 12))) * side
    facing = getattr(subject, "facing", 0.0) if size not in ("wide", "establishing", "full") else 0.0
    if size not in ("wide", "establishing", "full"):
        ang = facing * .92 + ang * .30                      # look into the eyeline without crossing the 180° line
    d = np.array([math.sin(ang), -math.cos(ang), 0])
    height = {"low": -.55, "high": .75, "eye": .04, "top": 1.8}[shot.get("height", "eye")] * (1 if extent > .8 else .35)
    pos = aim + d * dist + [0, 0, height + (.12 if size in ("wide", "establishing") else 0)]
    partner = actors.get(shot.get("over"))
    if partner is not None:                                 # over-the-shoulder: camera behind the listener
        ph = np.array(partner.head_at(mid)); line = ph - eye; line[2] = 0; n = np.linalg.norm(line); line /= max(n, 1e-6)
        out = np.array([line[1], -line[0], 0]); out *= -1 if out[1] > 0 else 1
        pos = ph + line * .62 + out * .30 + [0, 0, .06]; aim = eye - [0, 0, .10]
        dist = np.linalg.norm(pos - aim); lens = 36 / 2 * 9 / 16 / (.88 / 2 / dist)
    if interior:                                            # stay inside the set; widen instead of cutting through walls
        over = max(0.0, -4.85 - pos[1])
        if over:
            f = (abs(pos[1] - aim[1]) - over) / abs(pos[1] - aim[1])
            pos = aim + (pos - aim) * f; lens = max(17, lens * f)
        pos[0] = float(np.clip(pos[0], -3.7, 3.7)); pos[2] = float(np.clip(pos[2], .25, 2.75))
    pos[2] = max(pos[2], .18)
    # camera move, eased
    t = np.linspace(0, 1, F); e = t * t * (3 - 2 * t)
    P, A = np.repeat(pos[None], F, 0), np.repeat(aim[None], F, 0)
    move, amt = shot.get("move", "static"), float(shot.get("move_amount", 1.0))
    v = pos - aim; reach = np.linalg.norm(v); right = np.cross(v / reach, [0, 0, 1.0]); right = -right / np.linalg.norm(right)
    k = .13 * amt
    if move == "push_in":
        P = aim + np.outer(1 + k * .5 - k * e * 1.5, v)
    elif move == "pull_out":
        P = aim + np.outer(1 - k + k * e * 1.5, v)
    elif move in ("track_left", "track_right"):
        s = (1 if move.endswith("right") else -1) * min(1.4, reach * .22) * amt; P = pos + np.outer((e - .5) * s, right); A = aim + np.outer((e - .5) * s * .55, right)
    elif move in ("pan_left", "pan_right"):
        s = (1 if move.endswith("right") else -1) * reach * .22 * amt; A = aim + np.outer((e - .5) * s, right)
    elif move in ("crane_up", "crane_down"):
        s = (1 if move.endswith("up") else -1) * min(1.6 if not interior else .7, reach * .3) * amt; P = pos + np.outer((e - .5) * s, [0, 0, 1])
    elif move == "tilt_up":
        A = aim + np.outer((e - .7) * reach * .22 * amt, [0, 0, 1])
    elif move == "orbit":
        a = (e - .5) * .42 * amt * side; c, s = np.cos(a), np.sin(a)
        P = aim + np.column_stack([v[0] * c - v[1] * s, v[0] * s + v[1] * c, np.full(F, v[2])])
    if subject is not None and size not in ("wide", "establishing") and partner is None:   # operator follows the actor
        track = np.array([subject.head_at(f) for f in range(F)]) - eye
        w = max(3, int(fps * .9)) | 1; ker = np.hanning(w + 2)[1:-1]; ker /= ker.sum()
        track = np.stack([np.convolve(np.pad(track[:, i], w // 2, mode="edge"), ker, "valid") for i in range(3)], 1)
        A = A + track * [1, 1, .85]; P = P + track * [.8, .5, .3]
    rng = np.random.default_rng(shot.get("seed", 1))
    gain = {"handheld": 1.0}.get(move, .10 if size not in ("wide", "establishing") else .04)
    tt = np.arange(F) / fps
    for i in range(3):                                      # operator breathing / handheld energy
        n = sum(np.sin(tt * w * 2 * math.pi + rng.uniform(0, 6)) * a for w, a in ((.23, .6), (.61, .3), (1.37, .14), (2.9, .05)))
        A[:, i] += n * .010 * gain * reach; P[:, i] += np.roll(n, 5) * .007 * gain
    ground = .18
    P[:, 2] = np.maximum(P[:, 2], ground)
    prev = None; eul = []
    for a, b in zip(P, A):
        q = (Vector(b) - Vector(a)).to_track_quat("-Z", "Y"); r = q.to_euler("XYZ", prev) if prev else q.to_euler("XYZ"); prev = r; eul.append(tuple(r))
    eul = np.array(eul)
    for i in range(3):
        write_curve(fcurve(ob, "location", i), P[:, i]); write_curve(fcurve(ob, "rotation_euler", i), eul[:, i])
    tx, ty = gate_fov(lens, contain or aspect)
    if contain:                                             # 16:9 plate holding the whole target gate, for AI clips
        tx = max(tx, ty * aspect)
    cam.sensor_fit = "HORIZONTAL"; cam.sensor_width = 36; cam.lens = 18 / tx
    cam.clip_start, cam.clip_end = .05, 500
    cam.dof.use_dof = shot.get("dof", True) and not flat and size not in ("establishing",)
    cam.dof.aperture_fstop = {"extreme_close": 3.2, "close_up": 2.4, "medium_close": 2.4, "medium": 2.8}.get(size, 5.6) * (cam.lens / lens)
    cam.dof.aperture_blades = 9
    if subject is not None and cam.dof.use_dof:
        fd = np.linalg.norm(np.array([subject.head_at(f) for f in range(F)]) - P, axis=1); write_curve(fcurve(cam, "dof.focus_distance"), fd)
    else:
        cam.dof.focus_distance = float(reach)
    return ob, P, A


def light_subjects(k, actors, cam_pos, tod, interior, mood="neutral", wide=False, over=None):
    """Three-point lighting that respects the time of day and keeps contrast cinematic."""
    warm, cool = (1, .80, .60), (.62, .78, 1)
    spec = {"DAY": (21, warm, .34, cool), "MORNING": (22, (1, .74, .48), .28, cool), "EVENING": (18, (1, .60, .32), .22, (.55, .60, 1)), "NIGHT": (15, (1, .70, .44), .16, (.42, .58, 1))}[tod]
    power, key, fill, fillc = spec
    if not interior:
        power *= {"DAY": .26, "MORNING": .24, "EVENING": .8, "NIGHT": 1.35}[tod]       # the sun is the key by day; this only opens the shadows
    power *= 1 if tod in ("DAY", "MORNING") and not interior else .62 if wide else 1
    fill *= {"tense": .5, "sad": .8, "happy": 1.7}.get(mood, 1)
    for name, a in actors.items():
        h = np.array(a.head_at(len(a.motion["bones"]) // 2)); c = cam_pos - h; c[2] = 0; c /= max(1e-6, np.linalg.norm(c))
        r = np.array([-c[1], c[0], 0]); s = 1 if a.facing <= 0 else -1
        share = 1 / max(1, len(actors)) ** .5
        def soft(p, e, col, size):
            p[2] = min(p[2], 2.85) if interior else p[2]
            l = k.light("AREA", p, e * share, col, size, h - [0, 0, .12]); l.data.spread = math.radians(110); l.visible_camera = False
        g = np.array([a.gaze[0], a.gaze[1], 0.0]); g /= max(1e-6, np.linalg.norm(g)); toward = g * .95 + c * .75; toward /= max(1e-6, np.linalg.norm(toward))
        soft(h + toward * 1.5 + [0, 0, .62], power, key, .85)      # key follows the eyeline, so faces are never lost
        if name == over:                                    # we see only the back of this head: keep it a dark foreground shape
            continue
        soft(h + c * 1.5 - r * s * .7 + [0, 0, .10], power * fill, fillc, 1.5)
        soft(h - c * 1.45 - r * s * .75 + [0, 0, .95], power * .95, fillc if tod != "DAY" else (1, .93, .84), .45)
