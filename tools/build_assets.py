"""Pack third-party CC0 / freely-usable source data into the compact runtime bundle in assets/.

Only needed when changing the asset set; the packed output is committed.

    git clone --depth 1 https://github.com/makehumancommunity/mpfb2  EXT/mpfb
    git clone --depth 1 --filter=blob:none https://github.com/una-dinosauria/cmu-mocap EXT/cmu
    python tools/build_assets.py EXT assets
"""
from __future__ import annotations

import gzip
import json
import shutil
import sys
from pathlib import Path

import numpy as np

EXT, OUT = Path(sys.argv[1]), Path(sys.argv[2])
DATA = EXT / "mpfb/src/mpfb/data"
FACE_DIRS = ("nose", "mouth", "eyes", "chin", "cheek", "head", "eyebrows", "forehead", "ears", "neck")

# clip name -> (CMU trial, start second, end second, loops?)
MOCAP = {
    "walk": ("07_01", 0.2, None, True), "walk_slow": ("07_04", 0.2, None, True),
    "walk_brisk": ("07_12", 0.2, None, True), "walk_sad": ("91_13", 1.0, 9.0, True),
    "walk_scared": ("91_32", 1.0, 9.0, True), "run": ("09_01", 0.1, None, True),
    "idle": ("111_28", 0.5, 20.0, False), "idle_wait": ("40_11", 2.0, 26.0, False),
    "idle_shift": ("141_20", 1.0, 20.0, False), "look_around": ("77_01", 0.5, 14.0, False),
    "talk_a": ("18_08", 0.3, None, False), "talk_b": ("19_08", 0.3, None, False),
    "argue_a": ("18_10", 0.3, None, False), "argue_b": ("19_10", 0.3, None, False),
    "argue_c": ("18_11", 0.3, None, False), "laugh": ("13_14", 0.5, 16.0, False),
    "sit": ("13_04", 2.0, 20.0, False), "sit_think": ("14_30", 2.0, 20.0, False),
    "sit_grief": ("22_03", 2.0, 16.0, False), "wave_point": ("13_27", 1.0, 20.0, False),
    "handshake": ("18_01", 0.5, None, False), "pick_up": ("80_08", 0.3, None, False),
    "phone": ("79_36", 0.3, None, False), "shrug": ("111_25", 0.3, None, False),
    "drink": ("13_09", 1.0, 14.0, False), "sad": ("79_71", 0.3, None, False),
}


def read_target(path: Path) -> tuple[np.ndarray, np.ndarray]:
    idx, vec = [], []
    with gzip.open(path, "rt") as fh:
        for line in fh:
            if line[:1] in "#\n":
                continue
            p = line.split()
            idx.append(int(p[0]))
            vec.append([float(x) for x in p[1:4]])
    return np.array(idx, np.uint16), np.array(vec, np.float32).reshape(-1, 3)


def pack_human() -> None:
    verts, uvs, faces, face_uv, face_group, groups = [], [], [], [], [], []
    group = 0
    for line in open(DATA / "3dobjs/base.obj"):
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            verts.append([float(x) for x in p[1:4]])
        elif p[0] == "vt":
            uvs.append([float(x) for x in p[1:3]])
        elif p[0] == "g":
            if p[1] not in groups:
                groups.append(p[1])
            group = groups.index(p[1])
        elif p[0] == "f":
            corners = [c.split("/") for c in p[1:]]
            vi = [int(c[0]) - 1 for c in corners]
            ti = [int(c[1]) - 1 if len(c) > 1 and c[1] else 0 for c in corners]
            if len(vi) == 3:
                vi.append(65535); ti.append(0)
            faces.append(vi); face_uv.append(ti); face_group.append(group)

    targets: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    root = DATA / "targets"
    for path in sorted(root.glob("macrodetails/*.target.gz")):
        name = path.name[:-10]
        if "-baby" in name or "cup" in name:
            continue
        targets["macro/" + name] = read_target(path)
    for path in sorted(root.glob("macrodetails/height/*averagemuscle-averageweight*.target.gz")):
        if "-baby" not in path.name:
            targets["height/" + path.name[:-10]] = read_target(path)
    for d in FACE_DIRS:
        for path in sorted((root / d).glob("*.target.gz")):
            targets[f"{d}/{path.name[:-10]}"] = read_target(path)
    for path in sorted((root / "expression/units/caucasian").glob("*.target.gz")):
        targets["expr/" + path.name[:-10]] = read_target(path)

    names, offsets, all_i, all_v = [], [0], [], []
    for name, (i, v) in targets.items():
        keep = np.abs(v).max(1) > 4e-4 if len(v) else np.zeros(0, bool)
        names.append(name); all_i.append(i[keep]); all_v.append(v[keep]); offsets.append(offsets[-1] + int(keep.sum()))
    rig = json.loads((DATA / "rigs/standard/rig.cmu_mb.json").read_text())
    rig = rig.get("bones", rig)
    joints = {}
    for gi, g in enumerate(groups):
        if g.startswith("joint-"):
            sel = np.array([f for f, k in zip(faces, face_group) if k == gi]).ravel()
            joints[g] = sorted({int(x) for x in sel if x != 65535})
    bones = []
    for name, b in rig.items():
        def end(e):
            if e.get("strategy") == "CUBE" and e.get("cube_name") in joints:
                return {"verts": joints[e["cube_name"]]}
            if e.get("strategy") == "MEAN":
                return {"verts": e["vertex_indices"]}
            if e.get("strategy") == "VERTEX":
                return {"verts": [e["vertex_index"]]}
            return {"pos": e["default_position"]}
        bones.append({"name": name, "parent": b["parent"], "head": end(b["head"]), "tail": end(b["tail"])})
    weights = json.loads((DATA / "rigs/standard/weights.cmu_mb.json").read_text())["weights"]
    order = [b["name"] for b in bones]
    wi, wb, ww = [], [], []
    for bone, pairs in weights.items():
        for v, w in pairs:
            wi.append(v); wb.append(order.index(bone)); ww.append(w)
    out = OUT / "human"
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out / "human.npz", verts=np.array(verts, np.float32), uvs=np.array(uvs, np.float32),
        faces=np.array(faces, np.uint16), face_uv=np.array(face_uv, np.uint16),
        face_group=np.array(face_group, np.uint8), target_offsets=np.array(offsets, np.int32),
        target_idx=np.concatenate(all_i), target_vec=np.concatenate(all_v).astype(np.float16),
        w_vert=np.array(wi, np.uint16), w_bone=np.array(wb, np.uint8), w_val=np.array(ww, np.float16))
    (out / "human.json").write_text(json.dumps({"groups": groups, "targets": names, "bones": bones}, separators=(",", ":")))
    for tex in ("mpfb_lips.jpg", "mpfb_face.jpg", "mpfb_ears.jpg", "mpfb_fingernails.jpg"):
        shutil.copy(DATA / "textures" / tex, out / tex)
    shutil.copy(EXT / "mpfb/LICENSE.ASSETS.md", out / "LICENSE-CC0.md")
    print("human:", len(verts), "verts", len(names), "targets")


def parse_bvh(path: Path):
    tokens = path.read_text().split("MOTION")
    names, parents, offs, chans = [], [], [], []
    cur = -1
    in_end = False
    for line in tokens[0].splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] in ("ROOT", "JOINT"):
            names.append(p[1]); parents.append(cur); offs.append([0, 0, 0]); chans.append([])
            cur = len(names) - 1
        elif p[0] == "End":
            in_end = True
        elif p[0] == "OFFSET" and not in_end:
            offs[cur] = [float(x) for x in p[1:4]]
        elif p[0] == "CHANNELS":
            chans[cur] = p[2:]
        elif p[0] == "}":
            if in_end:
                in_end = False
            else:
                cur = parents[cur]
    body = tokens[1].strip().splitlines()
    dt = float(body[1].split()[-1])
    data = np.array([[float(x) for x in l.split()] for l in body[2:]], np.float64)
    return names, parents, np.array(offs), chans, dt, data


def euler_to_matrix(order, ang):
    m = np.tile(np.eye(3), (len(ang), 1, 1))
    for axis, a in zip(order, np.radians(ang).T):
        c, s = np.cos(a), np.sin(a)
        r = np.tile(np.eye(3), (len(a), 1, 1))
        i, j = {"X": (1, 2), "Y": (2, 0), "Z": (0, 1)}[axis]
        r[:, i, i] = c; r[:, j, j] = c; r[:, i, j] = -s; r[:, j, i] = s
        m = m @ r
    return m


def pack_mocap() -> None:
    out = OUT / "mocap"
    out.mkdir(parents=True, exist_ok=True)
    fps = 30
    meta = {}
    for clip, (trial, t0, t1, loop) in MOCAP.items():
        subject = trial.split("_")[0]
        names, parents, offs, chans, dt, data = parse_bvh(EXT / f"cmu/data/{int(subject):03d}/{trial}.bvh")
        col, local, root = 0, [], None
        for j in range(len(names)):
            n = len(chans[j])
            block = data[:, col:col + n]
            if n == 6:
                root = block[:, :3]; block = block[:, 3:]
                order = [c[0] for c in chans[j][3:]]
            else:
                order = [c[0] for c in chans[j]]
            local.append(euler_to_matrix(order, block)); col += n
        glob = []
        for j, p in enumerate(parents):
            glob.append(local[j] if p < 0 else glob[p] @ local[j])
        glob = np.stack(glob, 1)                       # frame, joint, 3, 3   (frame 0 is the T pose)
        rel = glob @ np.transpose(glob[0], (0, 2, 1))[None]
        step = 1.0 / fps / dt
        a = max(1, int(round(t0 / dt)) + 1)
        b = len(data) if t1 is None else min(len(data), int(round(t1 / dt)))
        pick = np.round(np.arange(a, b - 1, step)).astype(int)
        # T-pose joint positions give bone directions and leg length for retargeting.
        pos = np.zeros((len(names), 3))
        for j, p in enumerate(parents):
            pos[j] = offs[j] if p < 0 else pos[p] + glob[0, p] @ offs[j]
        leg = abs(pos[names.index("LeftUpLeg")][1] - pos[names.index("LeftFoot")][1])
        q = matrix_to_quat(rel[pick])
        for f in range(1, len(q)):
            flip = (q[f] * q[f - 1]).sum(-1) < 0
            q[f][flip] *= -1
        np.savez_compressed(out / f"{clip}.npz", quat=np.round(q * 32767).astype(np.int16),
                            root=(root[pick] / leg).astype(np.float32), tpose=(pos / leg).astype(np.float32))
        meta[clip] = {"trial": trial, "frames": int(len(pick)), "fps": fps, "loop": loop, "joints": names}
        print(f"mocap {clip:12s} {len(pick)/fps:6.1f}s")
    joints = next(iter(meta.values()))["joints"]
    assert all(m.pop("joints") == joints for m in meta.values())
    (out / "index.json").write_text(json.dumps({"joints": joints, "clips": meta}, indent=1))
    (out / "LICENSE-CMU.txt").write_text(
        "Motion data obtained from mocap.cs.cmu.edu (Carnegie Mellon University Graphics Lab).\n"
        "The database was created with funding from NSF EIA-0196217. BVH conversion by B. Hahne (cgspeed.com).\n"
        "Free to use, including inside commercial products; the motion data itself may not be resold,\n"
        "even in converted form.\n")


def matrix_to_quat(m):
    """Row-stable conversion, output (w, x, y, z)."""
    t = np.stack([1 + m[..., 0, 0] + m[..., 1, 1] + m[..., 2, 2], 1 + m[..., 0, 0] - m[..., 1, 1] - m[..., 2, 2],
                  1 - m[..., 0, 0] + m[..., 1, 1] - m[..., 2, 2], 1 - m[..., 0, 0] - m[..., 1, 1] + m[..., 2, 2]], -1)
    k = t.argmax(-1)
    a, b, c = m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0], m[..., 1, 0] - m[..., 0, 1]
    d, e, f = m[..., 0, 1] + m[..., 1, 0], m[..., 0, 2] + m[..., 2, 0], m[..., 1, 2] + m[..., 2, 1]
    q = np.stack([np.stack([t[..., 0], a, b, c], -1), np.stack([a, t[..., 1], d, e], -1),
                  np.stack([b, d, t[..., 2], f], -1), np.stack([c, e, f, t[..., 3]], -1)], -2)
    q = np.take_along_axis(q, k[..., None, None], -2)[..., 0, :]
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


pack_human()
pack_mocap()
