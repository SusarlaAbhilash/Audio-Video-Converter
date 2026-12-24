"""Pure-numpy character geometry: morphs, garments, hair strands and mocap retargeting.

No bpy import here so the maths can be unit-tested without Blender. Everything is returned in
Blender space (metres, Z up, character facing -Y).
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

ASSETS = Path(__file__).resolve().parents[2] / "assets"
CONV = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)      # Y-up (+Z facing) -> Z-up (-Y facing)

SKIN_TONES = {"fair": (0.62, 0.40, 0.29), "wheatish": (0.47, 0.275, 0.175), "tan": (0.36, 0.195, 0.115),
              "brown": (0.255, 0.128, 0.072), "dark": (0.13, 0.062, 0.036)}


def seed_of(*parts) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


@lru_cache(maxsize=1)
def load():
    z = np.load(ASSETS / "human/human.npz")
    meta = json.loads((ASSETS / "human/human.json").read_text())
    data = {k: z[k] for k in z.files}
    data["target_vec"] = data["target_vec"].astype(np.float32)
    data["index"] = {n: i for i, n in enumerate(meta["targets"])}
    data["groups"] = {g: i for i, g in enumerate(meta["groups"])}
    names = [b["name"] for b in meta["bones"]]
    ordered: list[dict] = []
    while len(ordered) < len(names):                        # parents before children
        done = {b["name"] for b in ordered} | {""}
        ordered += [b for b in meta["bones"] if b["name"] not in done and b["parent"] in done]
    data["bones"] = meta["bones"] = ordered
    n = len(data["verts"])
    w = np.zeros((n, len(names)), np.float32)
    slot = np.array([[b["name"] for b in ordered].index(x) for x in names])
    w[data["w_vert"], slot[data["w_bone"]]] = data["w_val"]
    data["weights"] = w / np.maximum(w.sum(1, keepdims=True), 1e-6)
    data["dominant"] = w.argmax(1)
    data["bone_id"] = {b["name"]: i for i, b in enumerate(meta["bones"])}
    return data


def add_target(v, name, amount):
    d = load()
    k = d["index"].get(name)
    if k is None or abs(amount) < 1e-4:
        return
    a, b = d["target_offsets"][k], d["target_offsets"][k + 1]
    v[d["target_idx"][a:b]] += d["target_vec"][a:b] * amount


def morph(spec: dict) -> np.ndarray:
    """Vertex positions (raw MakeHuman space) for a character specification."""
    d = load()
    v = d["verts"].astype(np.float32).copy()
    sex = "female" if spec["gender"] == "female" else "male"
    age = float(spec.get("age", 30))
    if age <= 25:
        t = np.clip((age - 9) / 16, 0, 1); ages = {"child": 1 - t, "young": t}
    else:
        t = np.clip((age - 25) / 55, 0, 1); ages = {"young": 1 - t, "old": t}
    race = {"caucasian": .52, "african": .20, "asian": .28}
    muscle, weight = float(spec.get("muscle", .5)), float(spec.get("weight", .5))

    def blend(x, lo, hi):
        return {lo: max(0, 1 - 2 * x), "average" + lo[3:]: 1 - abs(2 * x - 1), hi: max(0, 2 * x - 1)}
    mus, wei = blend(muscle, "minmuscle", "maxmuscle"), blend(weight, "minweight", "maxweight")
    for a, wa in ages.items():
        for r, wr in race.items():
            add_target(v, f"macro/{r}-{sex}-{a}", wa * wr)
        for m, wm in mus.items():
            for w, ww in wei.items():
                add_target(v, f"macro/universal-{sex}-{a}-{m}-{w}", wa * wm * ww)
        h = float(spec.get("height", .5)) * 2 - 1
        add_target(v, f"height/{sex}-{a}-averagemuscle-averageweight-{'max' if h > 0 else 'min'}height", wa * abs(h) * .8)
    # Stable individual face: the seed is the character id, so identity never drifts between shots.
    rng = np.random.default_rng(seed_of("face", spec.get("face_seed") or spec.get("id") or spec.get("name")))
    pairs = [("nose/nose-scale-horiz-", .5), ("nose/nose-scale-vert-", .45), ("nose/nose-hump-", .35),
             ("nose/nose-width2-", .45), ("nose/nose-volume-", .4), ("nose/nose-scale-depth-", .35),
             ("mouth/mouth-scale-horiz-", .4), ("mouth/mouth-upperlip-height-", .4), ("mouth/mouth-lowerlip-height-", .4),
             ("chin/chin-width-", .45), ("chin/chin-height-", .35), ("chin/chin-prominent-", .35),
             ("head/head-scale-horiz-", .3), ("head/head-fat-", .35), ("forehead/forehead-scale-vert-", .3),
             ("*eyes/eye-scale-", .35), ("*cheek/cheek-bones-", .4), ("*cheek/cheek-volume-", .4), ("*eyes/eye-height2-", .3)]
    for name, amp in pairs:
        x = float(np.clip(rng.normal(0, .5), -1, 1)) * amp
        suffix = "incr" if x > 0 else "decr"
        if name[0] == "*":
            folder, part = name[1:].split("/")
            for side in "lr":
                add_target(v, f"{folder}/{side}-{part}{suffix}", abs(x))
        else:
            add_target(v, name + suffix, abs(x))
    shape = ["head-oval", "head-round", "head-square", "head-rectangular", "head-diamond"][rng.integers(5)]
    add_target(v, "head/" + shape, .35)
    return v


def to_blender(v: np.ndarray, floor: float) -> np.ndarray:
    v = np.asarray(v, float) @ CONV.T * .1
    v[..., 2] -= floor
    return v


def normals(verts, faces):
    n = np.zeros_like(verts)
    tri = faces[:, :3]
    fn = np.cross(verts[tri[:, 1]] - verts[tri[:, 0]], verts[tri[:, 2]] - verts[tri[:, 0]])
    for c in range(faces.shape[1]):
        ok = faces[:, c] != 65535
        np.add.at(n, faces[ok, c], fn[ok])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)


class Body:
    """Resolved geometry for one character."""

    def __init__(self, spec: dict):
        d = load()
        self.spec, self.d = spec, d
        raw = morph(spec)
        self.floor = float(raw[:13380, 1].min() * .1)
        self.v = to_blender(raw, self.floor)
        self.group = d["face_group"]
        self.faces = d["faces"].astype(np.int64)
        self.joints = []
        for b in d["bones"]:
            ends = []
            for e in (b["head"], b["tail"]):
                p = raw[e["verts"]].mean(0) if "verts" in e else np.array(e["pos"]) * [1, 1, 1]
                ends.append(to_blender(p, self.floor))
            self.joints.append(ends)
        self.height = float(self.v[:13380, 2].max())
        self.n = normals(self.v, np.where(self.faces == 65535, self.faces[:, :1], self.faces))
        self.eye = {}
        for side in "lr":
            ids = self.verts_of(f"helper-{side}-eye")
            c = (self.v[ids].min(0) + self.v[ids].max(0)) / 2
            self.eye[side] = (c, float((self.v[ids].max(0) - self.v[ids].min(0)).max() / 2))

    def verts_of(self, group):
        f = self.faces[self.group == self.d["groups"][group]]
        return np.unique(f[f != 65535])

    def bone(self, name):
        return self.joints[self.d["bone_id"][name]]

    # ---- expression shape keys -------------------------------------------------------------
    def expression_delta(self, combo: dict[str, float]) -> np.ndarray:
        dv = np.zeros((len(self.v), 3), np.float32)
        for name, amount in combo.items():
            add_target(dv, name, amount)
        return dv @ CONV.T.astype(np.float32) * .1

    # ---- garments --------------------------------------------------------------------------
    def region(self, idx, bones, t_range=None):
        """Vertices (from idx) dominated by the given bones, optionally limited along the bone."""
        dom = self.d["dominant"][idx]
        keep = np.zeros(len(idx), bool)
        for name in bones:
            m = dom == self.d["bone_id"][name]
            if t_range and name in t_range:
                a, b = map(np.asarray, self.bone(name))
                t = ((self.v[idx] - a) @ (b - a)) / max(1e-9, (b - a) @ (b - a))
                m &= (t >= t_range[name][0]) & (t <= t_range[name][1])
            keep |= m
        return idx[keep]


TORSO = ["Hips", "LHipJoint", "RHipJoint", "LowerBack", "Spine", "Spine1", "Neck", "LeftShoulder", "RightShoulder"]
ARMS, FOREARMS = ["LeftArm", "RightArm"], ["LeftForeArm", "RightForeArm"]
LEGS = ["LHipJoint", "RHipJoint", "LeftUpLeg", "RightUpLeg", "LeftLeg", "RightLeg"]


def submesh(body: Body, keep_vert: np.ndarray, group: str, whole=True):
    """Faces of a helper group whose vertices are all (or any) kept; returns (vert ids, local faces)."""
    f = body.faces[body.group == body.d["groups"][group]]
    ok = np.zeros(len(body.v), bool); ok[keep_vert] = True
    inside = ok[np.where(f == 65535, f[:, :1], f)]
    f = f[inside.all(1) if whole else inside.any(1)]
    ids = np.unique(f[f != 65535])
    remap = np.full(65536, -1, np.int64); remap[ids] = np.arange(len(ids))
    return ids, remap[f]


def relax(p, faces, iters, pin=None):
    edges = np.concatenate([faces[:, [i, (i + 1) % 4]] for i in range(4)])
    edges = edges[(edges >= 0).all(1)]
    cnt = np.zeros(len(p)); np.add.at(cnt, edges.ravel(), 1)
    for _ in range(iters):
        acc = np.zeros_like(p)
        np.add.at(acc, edges[:, 0], p[edges[:, 1]]); np.add.at(acc, edges[:, 1], p[edges[:, 0]])
        q = acc / np.maximum(cnt, 1)[:, None]
        q = np.where(cnt[:, None] > 0, .5 * p + .5 * q, p)
        if pin is not None:
            q[pin] = p[pin]
        p = q
    return p


def rim_vertices(faces):
    e = np.concatenate([faces[:, [i, (i + 1) % 4]] for i in range(4)])
    e = np.sort(e[(e >= 0).all(1)], 1)
    key, count = np.unique(e, axis=0, return_counts=True)
    return key[count == 1]


def garment(body: Body, kind: str, looseness=.5, sleeve="full", length=.0):
    """Build one garment as dict(verts, faces, ids). ids map to base vertices for skin weights."""
    tights = body.verts_of("helper-tights")
    v, hem, cut = body.v, None, None
    hip_z = body.bone("LeftUpLeg")[0][2]
    waist_z = body.bone("Spine")[0][2]
    knee_z, ankle_z = body.bone("LeftLeg")[0][2], body.bone("LeftFoot")[0][2]
    sleeves = {"none": (ARMS, {n: (-1, .02) for n in ARMS}), "short": (ARMS, {n: (-1, .62) for n in ARMS}),
               "elbow": (ARMS, {}), "full": (ARMS + FOREARMS, {n: (-1, .93) for n in FOREARMS})}
    thick = .007 + .012 * looseness
    if kind in ("shirt", "tshirt", "blouse", "jacket"):
        arm_bones, lim = sleeves[sleeve]
        idx = body.region(tights, TORSO + ["LeftUpLeg", "RightUpLeg"] + arm_bones, lim)
        neck = body.bone("Neck")
        idx = idx[v[idx, 2] < neck[0][2] + (.028 if kind != "blouse" else -.02)]
        low = {"blouse": waist_z + .05, "jacket": hip_z - .11}.get(kind, hip_z - .06) if not length else hip_z - .07
        idx = idx[v[idx, 2] > low]
        hem = low
        if kind == "jacket":
            thick += .012
            top, bottom = neck[0][2], hip_z + .06
            half = np.interp(v[idx, 2], [bottom - .2, bottom, top], [.05, .012, .075])
            idx = idx[~((np.abs(v[idx, 0]) < half) & (body.n[idx, 1] < -.2))]
        ids, f = submesh(body, idx, "helper-tights")
    elif kind in ("trousers", "leggings", "shorts"):
        idx = body.region(tights, ["Hips", "LowerBack", "Spine"] + LEGS)
        idx = idx[(v[idx, 2] < waist_z - .005) & (v[idx, 2] > {"shorts": knee_z + .04}.get(kind, ankle_z - .035))]
        ids, f = submesh(body, idx, "helper-tights")
        thick = .004 if kind == "leggings" else thick
    elif kind in ("skirt", "kurta_skirt", "lungi"):
        idx = body.verts_of("helper-skirt")
        low = {"kurta_skirt": knee_z - .03, "lungi": ankle_z + .03}.get(kind, .015)
        idx = idx[(v[idx, 2] > low) & (v[idx, 2] < waist_z + .02)]
        ids, f = submesh(body, idx, "helper-skirt")
        thick = .030 if kind == "kurta_skirt" else .012
    elif kind == "pallu":                                   # sari end / dupatta: diagonal band over the left shoulder
        idx = body.region(tights, TORSO + ARMS + ["LeftUpLeg", "RightUpLeg"], {n: (-1, .05) for n in ARMS})
        sh = np.asarray(body.bone("LeftArm")[0])
        side = 1.0 if sh[0] > 0 else -1.0
        a, b = np.array([-side * .10, waist_z - .07]), np.array([side * .100, sh[2] + .03])
        p = v[idx][:, [0, 2]]; u = (b - a) / np.linalg.norm(b - a)
        dist = (p - a) @ np.array([-u[1], u[0]])
        width = np.interp((p - a) @ u, [0, np.linalg.norm(b - a)], [.27, .080])
        idx = idx[np.abs(dist) < width]
        cut = (a, u, np.linalg.norm(b - a))
        ids, f = submesh(body, idx, "helper-tights")
        thick = .031
    elif kind == "shoes":
        idx = body.region(tights, ["LeftFoot", "RightFoot", "LeftToeBase", "RightToeBase"])
        idx = idx[v[idx, 2] < ankle_z + .02]
        ids, f = submesh(body, idx, "helper-tights")
        thick = .006
    else:
        raise ValueError(f"unknown garment {kind}")
    base, n = v[ids], body.n[ids]
    # Radial normals can point inward at the armpit/crotch; smooth them before offsetting.
    ns = relax(n, f, 3); ns /= np.maximum(np.linalg.norm(ns, axis=1, keepdims=True), 1e-6)
    if kind == "blouse":
        thick = .002                                        # fitted: the source volume already clears the skin
    p = base + ns * thick
    if kind in ("shirt", "tshirt", "jacket") and not length:   # untucked shirts hang clear of the waistband
        p += ns * (np.clip((waist_z + .02 - base[:, 2]) / .14, 0, 1) * .017)[:, None]
    loose = int(2 + looseness * 8) if kind not in ("leggings", "shoes", "blouse") else 1
    p = relax(p, f, loose)
    gap = ((p - base) * ns).sum(1)                          # never let smoothing sink into the body
    p += ns * np.maximum(0, thick * .75 - gap)[:, None]
    if kind == "trousers":                                  # straight cut: give each leg a minimum radius
        for side in ("Left", "Right"):
            hip, knee, ank = (np.asarray(body.bone(n)[0]) for n in (f"{side}UpLeg", f"{side}Leg", f"{side}Foot"))
            m = (np.sign(p[:, 0]) == np.sign(hip[0])) & (p[:, 2] < hip[2] - .10)
            z = p[m, 2]; ax = np.stack([np.interp(z, [ank[2], knee[2], hip[2]], [ank[i], knee[i], hip[i]]) for i in (0, 1)], 1)
            d = p[m][:, :2] - ax; r = np.linalg.norm(d, axis=1)
            want = np.interp(z, [ank[2] - .05, knee[2], hip[2] - .10], [.066, .076, .088]) * (.86 + .28 * looseness)
            p[np.nonzero(m)[0][:, None], [0, 1]] = ax + d / r[:, None] * np.maximum(r, want)[:, None]
    edge = rim_vertices(f)
    rim = np.unique(edge)
    deg = np.zeros(len(p)); np.add.at(deg, edge.ravel(), 1)
    for it in range(24):                                    # iron out stair-steps (Taubin: no shrinkage)
        lam = .5 if it % 2 == 0 else -.53
        acc = np.zeros_like(p); np.add.at(acc, edge[:, 0], p[edge[:, 1]]); np.add.at(acc, edge[:, 1], p[edge[:, 0]])
        p[rim] += lam * (acc[rim] / deg[rim, None] - p[rim])
    if kind in ("shirt", "jacket"):                         # close the neckline up to the neck itself
        nb = np.asarray(body.bone("Neck")[0]); skin = body.verts_of("body")
        ringz = np.abs(v[skin, 2] - nb[2] - .015) < .02
        sk = v[skin[ringz]]; sk = sk[np.hypot(sk[:, 0], sk[:, 1] - nb[1]) < .10]
        nr = rim[(p[rim, 2] > nb[2] - .07) & (np.hypot(p[rim, 0], p[rim, 1] - nb[1]) < .16)]
        if len(sk) and len(nr) and kind == "shirt":
            c2 = sk[:, :2].mean(0); d = p[nr][:, :2] - c2; r = np.linalg.norm(d, axis=1, keepdims=True)
            sa = np.arctan2(sk[:, 0] - c2[0], -(sk[:, 1] - c2[1])); so = np.argsort(sa)
            want = np.interp(np.arctan2(d[:, 0], -d[:, 1]), sa[so], np.linalg.norm(sk[:, :2] - c2, axis=1)[so], period=2 * math.pi) + .012
            before = p.copy()
            p[nr, :2] = c2 + d / r * want[:, None]; p[nr, 2] = np.maximum(p[nr, 2], nb[2] - .012 - .022 * np.clip(-d[:, 1] / r[:, 0], 0, 1)) + .006
            near = np.linalg.norm(before[:, None, :] - before[nr][None], axis=2).min(1) < .075
            pin = ~near; pin[rim] = True
            p = relax(p, f, 10, pin=pin)
    if hem is not None:                                     # straight, level hem instead of a stair-stepped one
        r = rim[(p[rim, 2] < hem + .125) & (np.abs(p[rim, 0]) < .30)]
        p[r, 2] = hem
    if kind in ("trousers", "leggings"):
        r = rim[p[rim, 2] > waist_z - .08]; p[r, 2] = waist_z + .01
        r = rim[p[rim, 2] < ankle_z + .06]; p[r, 2] = ankle_z - .035
    if cut is not None:                                     # crisp diagonal edges for the sari end
        a, u, span = cut
        for _ in range(2):
            q = p[rim][:, [0, 2]] - a
            along = q @ u; d = q @ np.array([-u[1], u[0]])
            w = np.interp(along, [0, span], [.27, .080])
            ok = (along > .02) & (along < span + .02) & (np.abs(d) > w * .45)
            shift = (np.sign(d) * w - d)[:, None] * np.array([-u[1], u[0]])
            p[rim[ok], 0] += shift[ok, 0]; p[rim[ok], 2] += shift[ok, 1]
    if kind == "blouse":                                    # tailored close to the body, not to the helper volume
        from scipy.spatial import cKDTree
        skin = body.verts_of("body"); _, j = cKDTree(v[skin]).query(p)
        fit = v[skin[j]] + body.n[skin[j]] * .006
        p = relax(p * .25 + fit * .75, f, 2)
    if kind == "pallu":                                     # draped cloth bridges hollows instead of clinging
        q = p
        for _ in range(3):
            q = relax(q, f, 16); q += ns * np.maximum(0, ((p - q) * ns).sum(1) - .010)[:, None]
        p = relax(q, f, 2)
    if kind == "shoes":
        p[:, 2] = np.maximum(p[:, 2], .002)
    return {"kind": kind, "verts": p, "faces": f, "ids": ids}


def nearest_ids(body, p):
    from scipy.spatial import cKDTree
    t = body.verts_of("helper-tights")
    return t[cKDTree(body.v[t]).query(p)[1]]


def shirt_details(body: Body, shirt: dict, collar="shirt", placket=1.0) -> list[dict]:
    """Collar, button placket and buttons, fitted to the generated shirt surface."""
    out = []
    p, f = shirt["verts"], shirt["faces"]
    nb = np.asarray(body.bone("Neck")[0])
    rim = np.unique(rim_vertices(f))
    rim = rim[(p[rim, 2] > nb[2] - .06) & (np.hypot(p[rim, 0], p[rim, 1] - nb[1]) < .13)]
    c = np.array([0, p[rim, 1].mean()])
    ang = np.arctan2(p[rim, 0] - c[0], -(p[rim, 1] - c[1]))                   # 0 = front
    o = np.argsort(ang); ang, ring = ang[o], p[rim[o]]
    k = 41 if collar == "shirt" else 40
    grid = np.linspace(-math.pi + .001, math.pi - .001, k) if collar != "shirt" else np.linspace(.10, 2 * math.pi - .10, k)
    # A low-order Fourier fit keeps the collar line clean whatever the mesh underneath does.
    basis = lambda a: np.stack([np.ones_like(a), np.cos(a), np.sin(a), np.cos(2 * a), np.sin(2 * a)], 1)
    coef = np.linalg.lstsq(basis(ang), ring, rcond=None)[0]; ring = basis(ang) @ coef
    wrap = lambda a: (a + math.pi) % (2 * math.pi) - math.pi
    loop = np.stack([np.interp(wrap(grid), ang, ring[:, i], period=2 * math.pi) for i in range(3)], 1)
    rad = np.column_stack([loop[:, 0] - c[0], loop[:, 1] - c[1], np.zeros(k)])
    rad /= np.linalg.norm(rad, axis=1, keepdims=True)
    up = np.array([0, 0, 1.0])
    front = np.clip(np.cos(grid), 0, 1)[:, None]
    if collar == "shirt":
        tip = np.exp(-((np.minimum(grid, 2 * math.pi - grid) - .10) / .28) ** 2)[:, None]
        rows = [loop - up * .006, loop - rad * .010 + up * .016, loop - rad * .012 + up * .030,
                loop - rad * .004 + up * .031, loop + rad * .010 + up * (.010 - .004 * front),
                loop + rad * (.017 + .010 * tip) - up * (.006 + .026 * tip) + np.array([1, 0, 0]) * np.sign(loop[:, :1]) * .010 * tip]
    else:
        rows = [loop - up * .006, loop - rad * .008 + up * .012, loop - rad * .010 + up * .024]
    v = np.concatenate(rows); n = len(rows)
    faces = [[r * k + i, r * k + i + 1, (r + 1) * k + i + 1, (r + 1) * k + i] for r in range(n - 1) for i in range(k - 1)]
    out.append({"kind": "collar", "verts": v, "faces": np.array(faces), "ids": nearest_ids(body, v)})
    # Front strip follows the shirt's own centre line.
    low = p[:, 2].min(); top = ring[np.abs(ang).argmin(), 2]
    fr = p[(p[:, 1] < c[1]) & (np.abs(p[:, 0]) < .055)]
    zs = np.linspace(top - .004, top - (top - low) * placket + .004, 34)
    y = np.array([fr[np.argsort(np.abs(fr[:, 2] - z) + np.abs(fr[:, 0]))[:4], 1].mean() for z in zs])
    y = np.convolve(np.pad(y, 2, mode="edge"), np.ones(5) / 5, "valid") - .0062
    v = np.concatenate([np.column_stack([np.full(34, x), y + (.0015 if abs(x) > .01 else 0), zs]) for x in (-.0165, 0, .0165)])
    faces = [[r * 34 + i, (r + 1) * 34 + i, (r + 1) * 34 + i + 1, r * 34 + i + 1] for r in range(2) for i in range(33)]
    out.append({"kind": "placket", "verts": v, "faces": np.array(faces), "ids": nearest_ids(body, v)})
    bv, bf = [], []
    for z in np.arange(top - .035, zs[-1] + .02, -.085):
        yy = np.interp(-z, -zs, y) - .0052; base = len(bv)
        a = np.linspace(0, 2 * math.pi, 13)[:-1]
        bv += [[math.cos(t) * .0052, yy, z + math.sin(t) * .0052] for t in a] + [[math.cos(t) * .0052, yy + .004, z + math.sin(t) * .0052] for t in a]
        bf += [[base + i, base + (i + 1) % 12, base + 12 + (i + 1) % 12, base + 12 + i] for i in range(12)]
        bf += [[base, base + i, base + i + 1, base + i + 2] for i in range(1, 10, 2)]
    out.append({"kind": "buttons", "verts": np.array(bv), "faces": np.array(bf), "ids": nearest_ids(body, np.array(bv))})
    return out


def outfit(body: Body, style: str) -> list[dict]:
    loose = body.spec.get("looseness", .5)
    g = lambda kind, slot, **k: {**garment(body, kind, **{"looseness": loose, **k}), "slot": slot}
    def shirt(slot, collar="shirt", placket=1.0, **k):
        base = g("shirt", slot, **k)
        extra = [{**e, "slot": "button" if e["kind"] == "buttons" else slot} for e in shirt_details(body, base, collar, placket)]
        return [base] + extra
    if style == "saree":
        return [g("blouse", "accent", sleeve="short"), g("skirt", "top"), g("pallu", "top"), g("shoes", "shoes")]
    if style == "salwar":
        return [g("shirt", "top", sleeve="elbow", length=.02), g("kurta_skirt", "top"), g("leggings", "bottom"),
                g("pallu", "accent"), g("shoes", "shoes")]
    if style == "kurta":
        return shirt("top", "band", .36, sleeve="full", length=.02) + [g("kurta_skirt", "top"), g("trousers", "bottom"), g("shoes", "shoes")]
    if style == "lungi":
        return shirt("top", sleeve="short") + [g("lungi", "bottom"), g("shoes", "shoes")]
    if style == "suit":
        return shirt("accent", looseness=.15) + [g("trousers", "bottom"), g("jacket", "top"), g("shoes", "shoes")]
    if style == "tshirt":
        return [g("tshirt", "top", sleeve="short"), g("trousers", "bottom"), g("shoes", "shoes")]
    if style == "uniform":
        return shirt("top", sleeve="short", looseness=.3) + [g("trousers", "bottom", looseness=.3), g("shoes", "shoes")]
    return shirt("top") + [g("trousers", "bottom"), g("shoes", "shoes")]


def covered_faces(body: Body, garments: list[dict]) -> np.ndarray:
    """Body faces fully hidden by clothing (removing them prevents skin poking through)."""
    from scipy.spatial import cKDTree
    f = body.faces[body.group == body.d["groups"]["body"]]
    f = np.where(f == 65535, f[:, :1], f)
    c = body.v[f].mean(1)
    hide = np.zeros(len(f), bool)
    for g in garments:
        if g["kind"] in ("pallu", "collar", "placket", "buttons"):
            continue
        gf = g["faces"]
        edge = rim_vertices(gf)
        ts = np.linspace(0, 1, 7)[None, :, None]
        rim = (g["verts"][edge[:, 0]][:, None] * (1 - ts) + g["verts"][edge[:, 1]][:, None] * ts).reshape(-1, 3)
        quad = np.where(gf < 0, gf[:, :1], gf)
        cloth = np.concatenate([g["verts"], g["verts"][quad].mean(1)])
        dist, _ = cKDTree(cloth).query(c)
        rim_d, _ = cKDTree(rim).query(c)
        m = (dist < .034) & (rim_d > (.075 if g["kind"] in ("blouse", "tshirt") else .046))
        if g["kind"] in ("skirt", "kurta_skirt", "lungi"):
            z = g["verts"][:, 2]; m = (c[:, 2] < z.max() - .04) & (c[:, 2] > z.min() + .06) & (np.abs(c[:, 0]) < .3)
            dom = body.d["dominant"][f[:, 0]]
            m &= ~np.isin(dom, [body.d["bone_id"][n] for n in ARMS + FOREARMS + ["LeftHand", "RightHand", "LThumb", "RThumb",
                          "LeftFingerBase", "RightFingerBase", "LeftHandFinger1", "RightHandFinger1"]])
        hide |= m
    return hide


# ---- hair -----------------------------------------------------------------------------------
def head_frame(body: Body):
    ids = body.region(body.verts_of("body"), ["Head"])
    p = body.v[ids]
    ez = (body.eye["l"][0][2] + body.eye["r"][0][2]) / 2
    top, front, back = p[:, 2].max(), p[p[:, 2] > ez, 1].min(), p[:, 1].max()
    half = np.abs(p[(p[:, 2] > ez + .03)][:, 0]).max()
    c = np.array([0, (front + back) / 2, ez + (top - ez) * .30])
    return ids, c, np.array([half, (back - front) / 2, top - c[2]])


def scalp_mask(body: Body, p, c, r, receding=0.0):
    q = (p - c) / r                                         # -y is the face
    fwd, side, up = -q[:, 1], np.abs(q[:, 0]), q[:, 2]
    line = np.interp(fwd, [-1.0, -.55, -.12, .10, .28, .50, .72, .95], [-1.05, -.95, -.42, -.10, .10, .34, .50 + receding, .56 + receding])
    line = line - .10 * (side < .35) * (fwd > .5)
    return up > line


def scalp_weight(body: Body) -> np.ndarray:
    """Per-vertex hair-root shading so partings and thin areas never read as a bald cap."""
    w = np.zeros(len(body.v), np.float32)
    if body.spec.get("hair") == "bald":
        return w
    ids, c, r = head_frame(body)
    rec = .10 if body.spec["gender"] == "male" and body.spec.get("age", 30) > 50 else 0
    q = (body.v[ids] - c) / r
    ear = (np.abs(q[:, 0]) > .93) & (q[:, 2] < .12) & (np.abs(q[:, 1]) < .5)
    w[ids] = scalp_mask(body, body.v[ids], c, r, rec) & ~ear
    return w


def hair(body: Body, style: str, count: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Strand polylines (count, points, 3) and root radius. Directions follow a combed field."""
    rng = np.random.default_rng(seed)
    if style == "bald":
        return np.zeros((0, 2, 3)), np.zeros(0)
    ids, c, r = head_frame(body)
    receding = .10 if body.spec["gender"] == "male" and body.spec.get("age", 30) > 50 else 0
    f = body.faces[body.group == body.d["groups"]["body"]]
    f = np.where(f == 65535, f[:, :1], f)
    is_head = np.zeros(len(body.v), bool); is_head[ids] = True
    f = f[is_head[f].all(1)]
    cen = body.v[f].mean(1)
    q = (cen - c) / r
    ear = (np.abs(q[:, 0]) > .93) & (q[:, 2] < .12) & (np.abs(q[:, 1]) < .5)
    f = f[scalp_mask(body, cen, c, r, receding) & ~ear]
    tri = np.concatenate([f[:, [0, 1, 2]], f[:, [0, 2, 3]]])
    A, B, C = (body.v[tri[:, i]] for i in range(3))
    area = np.linalg.norm(np.cross(B - A, C - A), axis=1)
    pick = rng.choice(len(tri), count, p=area / area.sum())
    u, w = rng.random((2, count)); flip = u + w > 1; u[flip], w[flip] = 1 - u[flip], 1 - w[flip]
    root = A[pick] + (B - A)[pick] * u[:, None] + (C - A)[pick] * w[:, None]
    nrm = np.cross(B - A, C - A)[pick]; nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm *= np.sign((nrm * (root - c)).sum(1))[:, None]
    q = (root - c) / r
    long = style in ("long", "braid", "bun", "ponytail", "shoulder")
    part = .28 if style in ("side", "short") else 0.0
    sgn = np.where(q[:, 0] > part, 1.0, -1.0)
    comb = np.zeros_like(root)
    if style in ("short", "side"):
        front = np.clip(-q[:, 1], 0, 1)
        comb[:, 0] = np.where(q[:, 0] > part, .9, -.9) * (1 - .3 * front)
        comb[:, 1] = .75 - .45 * front
        comb[:, 2] = -.75 * (np.abs(q[:, 0]) > .6) - .55 * (q[:, 1] > .5)
        length = np.interp(q[:, 2], [-.4, .15, .6], [.012, .020, .046]) * rng.uniform(.85, 1.1, count)
        lift = np.interp(q[:, 2], [.1, .7], [.16, .42])
    elif style == "curly":
        comb = rng.normal(0, .5, root.shape); comb[:, 2] -= .1
        length = rng.uniform(.045, .07, count); lift = np.full(count, .9)
    elif style == "buzz":
        comb[:, 2] = -.5; comb[:, 1] = .3
        length = rng.uniform(.006, .010, count); lift = np.full(count, .9)
    else:
        comb[:, 0] = sgn * .95; comb[:, 1] = .75; comb[:, 2] = -.35
        length = {"long": .46, "shoulder": .27}.get(style, .17) * rng.uniform(.88, 1.06, count)
        lift = np.full(count, .34)
        if style in ("braid", "bun", "ponytail"):
            temple = np.clip((np.abs(q[:, 0]) - .30) / .5, 0, 1) * np.clip((.35 - q[:, 1]) / .8, 0, 1)
            comb[:, 0] *= 1 - .45 * temple; comb[:, 1] -= .30 * temple; comb[:, 2] -= .75 * temple
            length = length * (1 + .25 * temple); lift = lift + .10 * temple
    pts = 14 if long else 8
    out = np.zeros((count, pts, 3)); out[:, 0] = root - nrm * .002
    clump = rng.normal(0, 1, (400, 3)); cid = rng.integers(0, 400, count)
    direction = nrm * lift[:, None] + comb * .9 + clump[cid] * .07 + rng.normal(0, .04, root.shape)
    direction /= np.linalg.norm(direction, axis=1, keepdims=True)
    step = length / (pts - 1)
    shell = r * (1.09 if long else 1.06)
    target = c + np.array([0, r[1] * 1.12, -r[2] * (.12 if style == "bun" else .55)])
    for k in range(1, pts):
        s = k / (pts - 1)
        d2 = direction.copy()
        if style in ("braid", "bun", "ponytail"):
            to = target - out[:, k - 1]
            d2 = d2 * (1 - s) + to / np.maximum(np.linalg.norm(to, axis=1, keepdims=True), 1e-6) * (.35 + s)
        else:
            if not long and style != "curly":
                rad = (out[:, k - 1] - c) / r ** 2; rad /= np.linalg.norm(rad, axis=1, keepdims=True)
                d2 -= rad * np.maximum(0, (d2 * rad).sum(1) - .02)[:, None] * min(1, s * 1.9)      # lie along the skull
            d2[:, 2] -= (3.4 * min(1, s * 1.6) if long else .10 * s)
            if long:
                d2[:, 0] -= comb[:, 0] * 1.0 * min(1, s * 1.9); d2[:, 1] -= comb[:, 1] * .55 * min(1, s * 1.6)
            if style == "curly":
                a = k * 1.9 + cid
                d2 += np.stack([np.cos(a), np.sin(a), np.sin(a * .7)], 1) * .9
        d2 /= np.linalg.norm(d2, axis=1, keepdims=True)
        p = out[:, k - 1] + d2 * step[:, None]
        rel = (p - c) / shell                               # keep strands outside the skull
        dist = np.linalg.norm(rel, axis=1)
        above = p[:, 2] > c[2] - r[2] * .9
        push = (dist < 1) & above
        p[push] = c + rel[push] / dist[push, None] * shell
        if long:                                            # and in front of/behind the shoulders, off the neck
            low = ~above
            keep = np.maximum(np.hypot(p[:, 0], p[:, 1] - c[1]), 1e-6)
            k2 = low & (keep < .085)
            p[k2, 0] *= (.085 / keep[k2]); p[k2, 1] = c[1] + (p[k2, 1] - c[1]) * (.085 / keep[k2])
            back = p[:, 2] < c[2] - r[2] * 1.4
            p[back, 1] = np.maximum(p[back, 1], c[1] + r[1] * .55)
        out[:, k] = p
    if style in ("bun", "braid", "ponytail"):
        extra = bun_strands(target, style, rng, body)
        pad = np.linspace(0, extra.shape[1] - 1, pts)
        i0 = np.floor(pad).astype(int); i1 = np.minimum(i0 + 1, extra.shape[1] - 1); fr = (pad - i0)[None, :, None]
        out = np.concatenate([out, extra[:, i0] * (1 - fr) + extra[:, i1] * fr])
    return out, np.full(len(out), .00042 if long else .00036)


def bun_strands(c, style, rng, body):
    n = 2600
    if style == "bun":
        a0 = rng.uniform(0, 2 * math.pi, n); rad = rng.uniform(.6, 1, n) ** .5 * .036
        t = np.linspace(0, 1.6 * math.pi, 14)
        tilt = rng.normal(0, .5, n)
        a = a0[:, None] + t[None]
        x = np.cos(a) * rad[:, None]; z = np.sin(a) * rad[:, None]
        y = np.sin(a * 1.0 + tilt[:, None]) * .018 + .012
        return c + np.stack([x, y, z], -1)
    L = .42 if style == "braid" else .30
    t = np.linspace(0, 1, 22)
    phase = rng.integers(0, 3, n) * 2 * math.pi / 3
    off = rng.normal(0, 1, (n, 3)) * .0065
    amp = .013 if style == "braid" else .004
    w = t * L * 42
    x = np.sin(w[None] + phase[:, None]) * amp; y = np.sin(2 * (w[None] + phase[:, None])) * amp * .5
    taper = (1 - .55 * t)[None]
    y = y * taper + .012 + .035 * np.sin(t * 2.4)[None]
    z = -t[None] * L + 0 * x
    if style == "braid":                                    # worn forward over the right shoulder, resting on the chest
        path = braid_path(body, c)
        seg = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
        P = np.stack([np.interp(t * seg[-1], seg, path[:, i]) for i in range(3)], 1)
        T = np.gradient(P, axis=0); T /= np.linalg.norm(T, axis=1, keepdims=True)
        N = np.cross(T, [0, 1.0, 0.15]); N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-6)
        M = np.cross(T, N)
        w = t * seg[-1] * 46; thick = 1 - .5 * t ** 1.5
        a = np.sin(w[None] + phase[:, None]) * .015 * thick; b = np.sin(2 * (w[None] + phase[:, None])) * .0085 * thick
        o = (off * 1.15)[:, None] * thick[None, :, None]
        return P[None] + a[..., None] * N[None] + b[..., None] * M[None] + o
    if style == "ponytail":
        off = off * 1.9
    return c + np.stack([x * taper, y, z], -1) + off[:, None] * taper[..., None]


def braid_path(body: Body, start) -> np.ndarray:
    """Nape, round the side of the neck, over the shoulder and down the front, measured on this character's own body."""
    v = body.v[body.verts_of("body")]
    dom = body.d["dominant"][body.verts_of("body")]
    v = v[~np.isin(dom, [body.d["bone_id"][n] for n in [*ARMS, *FOREARMS, "Head", "LeftHand", "RightHand"]])]
    x = -.088
    near = v[(np.abs(v[:, 0] - x) < .022) & (v[:, 2] > start[2] - .25)]
    top = near[near[:, 2].argmax()]

    def front(px, z):
        g = v[(np.abs(v[:, 0] - px) < .025) & (np.abs(v[:, 2] - z) < .025)]
        return g[:, 1].min() if len(g) else top[1] - .06
    pts = [start, [x * .62, start[1] - .012, (start[2] + top[2]) / 2 + .012], [x * .98, top[1] + .012, top[2] + .024]]
    lo = 0.0
    for i, z in enumerate(np.linspace(top[2] - .035, top[2] - .30, 9)):
        px = x - .012 * math.sin(i / 8 * math.pi)
        y = front(px, z) - .026 - .022 * min(1, i / 4)
        lo = min(lo, y) if i else y                         # hangs from the fullest point instead of following every curve
        pts.append([px, min(y, lo + .004), z])
    pts = np.array(pts)
    u = np.linspace(0, len(pts) - 1, 60)
    path = np.stack([np.interp(u, np.arange(len(pts)), pts[:, i]) for i in range(3)], 1)
    k = np.ones(9) / 9
    pad = np.concatenate([np.repeat(path[:1], 4, 0), path, np.repeat(path[-1:], 4, 0)])
    return np.stack([np.convolve(pad[:, i], k, "valid") for i in range(3)], 1)


def face_strands(body: Body, kind: str, count: int, seed: int) -> np.ndarray:
    """Eyebrows, moustache and beard, rooted on the actual face surface."""
    rng = np.random.default_rng(seed)
    f = body.faces[body.group == body.d["groups"]["body"]]
    f = np.where(f == 65535, f[:, :1], f)
    head = np.zeros(len(body.v), bool); head[body.region(body.verts_of("body"), ["Head"])] = True
    f = f[head[f].all(1)]
    cen = body.v[f].mean(1)
    el = body.eye["l"][0]
    ex, ez = abs(el[0]), el[2]
    mouth_z = body.v[body.verts_of("helper-upper-teeth")][:, 2].min()

    def scatter(mask, n, direction, length, curve=.0):
        g = f[mask]
        if not len(g):
            return
        tri = np.concatenate([g[:, [0, 1, 2]], g[:, [0, 2, 3]]])
        A, B, C = (body.v[tri[:, i]] for i in range(3))
        nn = np.cross(B - A, C - A); area = np.linalg.norm(nn, axis=1)
        k = rng.choice(len(tri), n, p=area / area.sum())
        u, w = rng.random((2, n)); fl = u + w > 1; u[fl], w[fl] = 1 - u[fl], 1 - w[fl]
        root = A[k] + (B - A)[k] * u[:, None] + (C - A)[k] * w[:, None]
        nn = nn[k] / np.maximum(area[k, None], 1e-12)
        nn *= np.sign((nn * (root - (body.eye["l"][0] + body.eye["r"][0]) / 2 - [0, .08, 0])).sum(1))[:, None]
        return root, nn
    front = body.n[f].mean(1)[:, 1] < -.1
    if kind == "brows":
        x = np.abs(cen[:, 0])
        base = ez + np.interp(x, [ex * .35, ex * 1.05, ex * 1.8], [.0205, .0265, .0175])
        res = scatter(front & (np.abs(cen[:, 2] - base) < .010) & (x > ex * .22) & (x < ex * 1.95), count * 5, None, None)
        root, nn = res
        x = np.abs(root[:, 0]); base = ez + np.interp(x, [ex * .35, ex * 1.05, ex * 1.8], [.0205, .0265, .0175])
        half = np.interp(x, [ex * .3, ex * .7, ex * 1.8], [.0056, .0056, .0018]) * (1.2 if body.spec["gender"] == "male" else .62)
        ok = (np.abs(root[:, 2] - base) < half) & (x > ex * .34) & (x < ex * 1.8)
        root, nn = root[ok][:count], nn[ok][:count]
        d = np.zeros_like(root); d[:, 0] = np.sign(root[:, 0]); d[:, 2] = np.interp(np.abs(root[:, 0]), [ex * .3, ex * 1.2, ex * 1.8], [.9, .1, -.45])
        L = .0075
    elif kind == "moustache":
        res = scatter(front & (np.abs(cen[:, 0]) < .030) & (cen[:, 2] > mouth_z - .012) & (cen[:, 2] < mouth_z + .03), count * 6, None, None)
        root, nn = res
        x = np.abs(root[:, 0]); lipz = mouth_z + .0105 - x * .16
        ok = (root[:, 2] > lipz) & (root[:, 2] < lipz + np.interp(x, [0, .012, .03], [.0065, .0115, .004])) & (x < .0255)
        root, nn = root[ok][:count], nn[ok][:count]
        d = np.zeros_like(root); d[:, 0] = np.sign(root[:, 0]) * .8; d[:, 2] = -.8
        L = .0062
    else:                                                   # beard
        q = (np.abs(cen[:, 0]) > .024) | (cen[:, 2] < mouth_z - .018)
        res = scatter(q & (cen[:, 2] < ez - .050) & (cen[:, 1] < body.eye["l"][0][1] + .085) & (cen[:, 2] > mouth_z - .075), count, None, None)
        root, nn = res
        d = np.zeros_like(root); d[:, 2] = -1.0; d[:, 0] = np.sign(root[:, 0]) * .1
        L = {"stubble": .003}.get(kind, .012)
    d = d / np.linalg.norm(d, axis=1, keepdims=True)
    L = L * rng.uniform(.7, 1.1, len(root))
    s = np.linspace(0, 1, 4)[None, :, None]
    dirs = nn * (.12 if kind == "moustache" else .45) + d + rng.normal(0, .12, root.shape)
    dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
    bend = d - nn * .25
    return root[:, None] - nn[:, None] * .0008 + dirs[:, None] * (L[:, None, None] * s) + bend[:, None] * (L[:, None, None] * s ** 2 * .4)


# ---- motion ---------------------------------------------------------------------------------
def quat_to_matrix(q):
    w, x, y, z = np.moveaxis(q, -1, 0)
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
                     2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
                     2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1).reshape(q.shape[:-1] + (3, 3))


def matrix_to_quat(m):
    t = np.stack([1 + m[..., 0, 0] + m[..., 1, 1] + m[..., 2, 2], 1 + m[..., 0, 0] - m[..., 1, 1] - m[..., 2, 2],
                  1 - m[..., 0, 0] + m[..., 1, 1] - m[..., 2, 2], 1 - m[..., 0, 0] - m[..., 1, 1] + m[..., 2, 2]], -1)
    k = t.argmax(-1)
    a, b, c = m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0], m[..., 1, 0] - m[..., 0, 1]
    d, e, f = m[..., 0, 1] + m[..., 1, 0], m[..., 0, 2] + m[..., 2, 0], m[..., 1, 2] + m[..., 2, 1]
    q = np.stack([np.stack([t[..., 0], a, b, c], -1), np.stack([a, t[..., 1], d, e], -1),
                  np.stack([b, d, t[..., 2], f], -1), np.stack([c, e, f, t[..., 3]], -1)], -2)
    q = np.take_along_axis(q, k[..., None, None], -2)[..., 0, :]
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def rot_between(a, b):
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(a @ b)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c) if c > -.9999 else np.diag([1., -1., -1.])


def rot_z(a):
    c, s = np.cos(a), np.sin(a)
    o, i = np.zeros_like(c), np.ones_like(c)
    return np.stack([c, -s, o, s, c, o, o, o, i], -1).reshape(np.shape(a) + (3, 3))


@lru_cache(maxsize=None)
def clip(name):
    z = np.load(ASSETS / f"mocap/{name}.npz")
    q = z["quat"].astype(np.float32) / 32767
    return q / np.linalg.norm(q, axis=-1, keepdims=True), z["root"].astype(float), z["tpose"].astype(float)


@lru_cache(maxsize=1)
def clip_index():
    return json.loads((ASSETS / "mocap/index.json").read_text())


def _slerp(a, b, t):
    dot = (a * b).sum(-1, keepdims=True); b = np.where(dot < 0, -b, b)
    q = a * (1 - t) + b * t
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def sample_clip(name, seconds, fps, seed=0, speed=1.0):
    """Continuous (frames, joints, 4) quaternions and root motion of any requested duration."""
    q, root, _ = clip(name)
    src = clip_index()["clips"][name]
    n_out = max(2, int(math.ceil(seconds * fps)) + 1)
    need = seconds * speed * 30
    if src["loop"]:
        feat = q[:, :, 1:].reshape(len(q), -1)
        lo = min(int(len(q) * .45), 40)
        best, a, b = 1e9, 0, len(q) - 1
        for i in range(0, max(1, len(q) - lo - 2), 1):
            j = np.arange(i + lo, len(q) - 1)
            if len(j) == 0:
                break
            e = np.abs(feat[j] - feat[i]).mean(1) + np.abs(feat[j + 1] - feat[i + 1]).mean(1)
            if e.min() < best:
                best, a, b = e.min(), i, int(j[e.argmin()])
        period, blend = b - a, min(6, a) if a else 0
        seg_q, seg_r = q[a:b].copy(), root[a:b].copy()
        for k in range(blend):                              # ease the end of the cycle into its start
            t = (k + 1) / (blend + 1); idx = period - blend + k
            seg_q[idx] = _slerp(seg_q[idx], q[a - blend + k], t)
        delta = root[b] - root[a]; delta[1] = 0
        reps = int(need // period) + 2
        Q = np.concatenate([seg_q] * reps); R = np.concatenate([seg_r + delta * i for i in range(reps)])
        start = seed % period
    else:
        Q, R = q, root
        if need + 2 > len(Q):                               # ping-pong keeps long takes free of cuts
            reps = int((need + 2) // len(Q)) + 1
            Q = np.concatenate([q[::-1] if i % 2 else q for i in range(reps + 1)])
            R = np.concatenate([root[::-1] if i % 2 else root for i in range(reps + 1)])
            start = 0
        else:
            room = int(len(Q) - need - 2)
            if room > 0:                                    # start where the actor drifts least
                span = max(2, int(need))
                cand = np.unique(np.linspace(0, room, 24).astype(int))
                drift = [np.linalg.norm(np.ptp(R[c:c + span][:, [0, 2]], axis=0)) for c in cand]
                order = np.argsort(drift); start = int(cand[order[seed % max(1, min(3, len(order)))]])
            else:
                start = 0
    t = start + np.arange(n_out) / fps * 30 * speed
    i = np.clip(t.astype(int), 0, len(Q) - 2); fr = (t - i)[:, None]
    return _slerp(Q[i], Q[i + 1], fr[..., None]), R[i] * (1 - fr) + R[i + 1] * fr


def retarget(body: Body, name, seconds, fps, seed=0, speed=1.0, face=0.0, position=(0, 0), path=None, look=None):
    """Return per-frame local bone quaternions (w,x,y,z), hips translation and world head position."""
    bones = body.d["bones"]
    order = {b["name"]: i for i, b in enumerate(bones)}
    cj = clip_index()["joints"]
    cid = {n: i for i, n in enumerate(cj)}
    q, root = sample_clip(name, seconds, fps, seed, speed)
    _, _, tpose = clip(name)
    D = quat_to_matrix(q)
    D = CONV @ D @ CONV.T
    root = root @ CONV.T; tpose = tpose @ CONV.T
    F = len(D)
    # Facing: strip the clip's own heading, then point the actor where the blocking wants.
    hips = D[:, cid["Hips"]]
    fwd = hips @ np.array([0, -1., 0])
    travel = root[-1, :2] - root[0, :2]
    looping = clip_index()["clips"][name]["loop"]
    v0 = travel if looping and np.linalg.norm(travel) > .2 else fwd[:, :2].mean(0)
    yaw0 = math.atan2(v0[0], -v0[1])                       # 0 = facing -Y
    R0 = rot_z(np.array(face - yaw0))
    D = R0 @ D; root = root @ R0.T
    leg = abs(body.bone("LeftUpLeg")[0][2] - body.bone("LeftFoot")[0][2])
    root = root * leg
    xy = root[:, :2] - root[0, :2]
    if looping:
        side = np.array([math.cos(face), math.sin(face)])
        xy = xy - np.outer((xy @ side), side) * .6
        if path == "in_place":
            xy = xy * 0
        elif path is not None:                              # centre the travel on the mark
            xy = xy - xy[-1] * float(path)
    head_rest = [np.asarray(j[0]) for j in body.joints]
    align = {}
    chain = {"LeftArm": "LeftForeArm", "LeftForeArm": "LeftHand", "RightArm": "RightForeArm", "RightForeArm": "RightHand",
             "LeftUpLeg": "LeftLeg", "LeftLeg": "LeftFoot", "RightUpLeg": "RightLeg", "RightLeg": "RightFoot"}
    for a, b in chain.items():
        align[a] = rot_between(head_rest[order[b]] - head_rest[order[a]], tpose[cid[b]] - tpose[cid[a]])
    for side in ("Left", "Right"):
        for n in (f"{side}Hand", f"{side}FingerBase", f"{side}HandFinger1", f"{side[0]}Thumb"):
            align[n] = align[f"{side}ForeArm"]
    G = np.zeros((F, len(bones), 3, 3))
    for b in bones:
        src = b["name"] if b["name"] in cid else {"L": "LeftHand", "R": "RightHand"}[b["name"][0]]
        G[:, order[b["name"]]] = D[:, cid[src]] @ align.get(b["name"], np.eye(3))
    # Natural finger curl; the CMU set has no finger capture.
    for side, s in (("Left", 1), ("Right", -1)):
        i, p = order[f"{side}HandFinger1"], order[f"{side}FingerBase"]
        ax = np.asarray(body.bone(f"{side}HandFinger1")[1]) - body.bone(f"{side}HandFinger1")[0]
        across = np.cross(ax, np.asarray(body.bone(f"{side[0]}Thumb")[1]) - body.bone(f"{side}Hand")[0])
        across = np.cross(ax, across); across /= np.linalg.norm(across)
        for ang, j in ((.22, p), (.55, i)):
            k = np.array([[0, -across[2], across[1]], [across[2], 0, -across[0]], [-across[1], across[0], 0]])
            C1 = np.eye(3) + math.sin(ang) * k + (1 - math.cos(ang)) * k @ k
            G[:, j] = G[:, order[f"{side}Hand"]] @ (C1 if j == p else C1 @ (np.eye(3) + math.sin(.22) * k + (1 - math.cos(.22)) * k @ k))
    if look is not None:                                    # share an eyeline between neck and head
        h = order["Head"]
        cur = np.einsum("fij,j->fi", G[:, h], np.array([0, -1., 0]))
        want = np.broadcast_to(np.asarray(look, float), cur.shape)
        yaw = np.arctan2(want[:, 0], -want[:, 1]) - np.arctan2(cur[:, 0], -cur[:, 1])
        yaw = (yaw + math.pi) % (2 * math.pi) - math.pi
        pitch = np.arcsin(np.clip(want[:, 2], -1, 1)) - np.arcsin(np.clip(cur[:, 2], -1, 1))
        yaw = np.clip(yaw, -1.05, 1.05) * .85; pitch = np.clip(pitch, -.5, .5) * .75
        for n, s in (("Neck", .25), ("Neck1", .3), ("Head", 1.0)):
            i = order[n]; Y = rot_z(yaw * s)
            f2 = np.einsum("fij,j->fi", Y @ G[:, i], np.array([1., 0, 0]))
            c, sn = np.cos(-pitch * s), np.sin(-pitch * s)
            K = np.zeros((F, 3, 3)); K[:, 0, 1], K[:, 0, 2], K[:, 1, 0] = -f2[:, 2], f2[:, 1], f2[:, 2]
            K[:, 1, 2], K[:, 2, 0], K[:, 2, 1] = -f2[:, 0], -f2[:, 1], f2[:, 0]
            P = np.eye(3)[None] + sn[:, None, None] * K + (1 - c)[:, None, None] * (K @ K)
            G[:, i] = P @ Y @ G[:, i]
    # Forward kinematics to ground the feet, then place on the mark.
    pos = np.zeros((F, len(bones), 3))
    for b in bones:
        i = order[b["name"]]
        if b["parent"]:
            p = order[b["parent"]]
            pos[:, i] = pos[:, p] + np.einsum("fij,j->fi", G[:, p], head_rest[i] - head_rest[p])
    foot = np.minimum.reduce([pos[:, order[n], 2] - head_rest[order[n]][2] for n in ("LeftFoot", "RightFoot", "LeftToeBase", "RightToeBase")])
    h = -foot
    if name == "run":                                       # keep the flight phase
        h = np.full(F, np.percentile(-foot, 20))
    k = np.ones(5) / 5
    h = np.convolve(np.pad(h, 2, mode="edge"), k, "valid")
    hips_pos = np.column_stack([xy + np.asarray(position, float), h])
    world = pos + hips_pos[:, None]
    return {"global": G, "hips": hips_pos, "bones": world, "order": order}
