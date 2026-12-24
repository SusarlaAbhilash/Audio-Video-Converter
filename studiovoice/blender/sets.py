"""Procedural locations. Every set extends well past a 16:9 frame so that taller and wider
camera gates reveal real geometry (ceilings, sky, side walls, street) instead of padding.

Coordinates: action happens around the origin on the floor; the main axis faces -Y (camera side).
"""
from __future__ import annotations

import math

import bpy
import numpy as np
from mathutils import Vector

from ..screenplay.catalog import LOCATIONS as CATALOG
from .shading import add_bump, cel, mat, noise_mix, principled


class Kit:
    """Small modelling vocabulary shared by all sets."""

    def __init__(self, look, seed):
        self.look, self.rng = look, np.random.default_rng(seed)
        self.col = bpy.data.collections.new("Set"); bpy.context.scene.collection.children.link(self.col)
        self.cache, self.lights = {}, []

    # materials
    def m(self, name, rgb, rough=.7, metal=0.0, **k):
        if name not in self.cache:
            if self.look == "2d" and not k.get("emit") and not k.get("transmission"):
                self.cache[name] = cel(name, tuple(min(1, c * 1.35) for c in rgb), shadow=.6)
            else:
                self.cache[name] = mat(name, rgb, rough, metal, **k)
        return self.cache[name]

    def tex(self, name, a, b, scale=6, rough=.7, bump=0.0, stretch=None, metal=0.0, **k):
        if name not in self.cache:
            if self.look == "2d":
                return self.m(name, tuple((x + y) / 2 for x, y in zip(a, b)))
            m = mat(name, a, rough, metal)
            noise_mix(m, a, b, scale, bump=bump, stretch=stretch, **k)
            self.cache[name] = m
        return self.cache[name]

    def wood(self, name="wood", a=(.10, .045, .018), b=(.23, .115, .050), rough=.42):
        return self.tex(name, a, b, 2.4, rough, bump=.12, stretch=(1, 14, 14), distortion=1.2, bump_scale=20)

    def tiles(self, name, a, b, grout, size=.6, rough=.25):
        if name in self.cache:
            return self.cache[name]
        if self.look == "2d":
            return self.m(name, a)
        m = mat(name, a, rough); nt = m.node_tree; N, L = nt.nodes, nt.links
        tc = N.new("ShaderNodeTexCoord"); br = N.new("ShaderNodeTexBrick"); L.new(tc.outputs["Object"], br.inputs[0])
        br.offset = 0; br.inputs["Color1"].default_value = (*a, 1); br.inputs["Color2"].default_value = (*b, 1); br.inputs["Mortar"].default_value = (*grout, 1)
        br.inputs["Scale"].default_value = 1; br.inputs["Mortar Size"].default_value = .004; br.inputs["Brick Width"].default_value = size; br.inputs["Row Height"].default_value = size
        L.new(br.outputs[0], principled(m).inputs["Base Color"])
        bp = N.new("ShaderNodeBump"); bp.inputs["Strength"].default_value = .25; bp.inputs["Distance"].default_value = .004; bp.invert = True
        L.new(br.outputs["Fac"], bp.inputs["Height"]); L.new(bp.outputs[0], principled(m).inputs["Normal"])
        self.cache[name] = m
        return m

    # geometry
    def add(self, name, verts, faces, m, smooth=False, bevel=0.0, loc=(0, 0, 0), rot=0.0):
        me = bpy.data.meshes.new(name); me.from_pydata([tuple(map(float, v)) for v in verts], [], [tuple(int(i) for i in f) for f in faces])
        if smooth:
            me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
        me.materials.append(m); me.update()
        ob = bpy.data.objects.new(name, me); self.col.objects.link(ob); ob.location = loc; ob.rotation_euler[2] = rot
        if bevel and self.look != "2d":
            b = ob.modifiers.new("bevel", "BEVEL"); b.width = bevel; b.segments = 2; b.limit_method = "ANGLE"
        return ob

    def box(self, name, c, s, m, bevel=.008, rot=0.0, tilt=None):
        x, y, z = (a / 2 for a in s)
        v = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
        f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        ob = self.add(name, v, f, m, bevel=min(bevel, min(s) * .3), loc=c, rot=rot)
        if tilt:
            ob.rotation_euler[0], ob.rotation_euler[1] = tilt
        return ob

    def lathe(self, name, profile, m, c=(0, 0, 0), seg=28, smooth=True):
        a = np.linspace(0, 2 * math.pi, seg, endpoint=False); n = len(profile)
        v = [(r * math.cos(t), r * math.sin(t), z) for r, z in profile for t in a]
        f = [(i * seg + j, i * seg + (j + 1) % seg, (i + 1) * seg + (j + 1) % seg, (i + 1) * seg + j) for i in range(n - 1) for j in range(seg)]
        return self.add(name, v, f, m, smooth=smooth, loc=c)

    def tube(self, name, pts, r, m, seg=10):
        cu = bpy.data.curves.new(name, "CURVE"); cu.dimensions = "3D"; cu.bevel_depth = r; cu.bevel_resolution = 3; cu.use_fill_caps = True
        sp = cu.splines.new("POLY"); sp.points.add(len(pts) - 1)
        for p, q in zip(sp.points, pts):
            p.co = (*q, 1)
        cu.materials.append(m); ob = bpy.data.objects.new(name, cu); self.col.objects.link(ob)
        return ob

    def plane(self, name, c, s, m, rot=(0, 0, 0)):
        ob = self.add(name, [(-s[0] / 2, -s[1] / 2, 0), (s[0] / 2, -s[1] / 2, 0), (s[0] / 2, s[1] / 2, 0), (-s[0] / 2, s[1] / 2, 0)], [(0, 1, 2, 3)], m, loc=c)
        ob.rotation_euler = rot
        return ob

    def cloth(self, name, c, w, h, m, folds=9, depth=.05, rot=0.0):
        nx, nz = folds * 8, 12
        xs, zs = np.linspace(-w / 2, w / 2, nx), np.linspace(0, h, nz)
        ph = self.rng.uniform(0, 6)
        v = [(x, depth * math.sin(x / w * folds * 2 * math.pi + ph + .3 * math.sin(z * 2)) * (.6 + .4 * (1 - z / h)), z) for z in zs for x in xs]
        f = [(j * nx + i, j * nx + i + 1, (j + 1) * nx + i + 1, (j + 1) * nx + i) for j in range(nz - 1) for i in range(nx - 1)]
        return self.add(name, v, f, m, smooth=True, loc=c, rot=rot)

    def scatter(self, name, meshes, points, scales, rots, align=None):
        """Linked duplicates: thousands of plants for the memory of a few."""
        for i, (p, s, r) in enumerate(zip(points, scales, rots)):
            src = meshes[i % len(meshes)]
            ob = bpy.data.objects.new(name, src.data); self.col.objects.link(ob)
            ob.location = p; ob.scale = (s, s, s); ob.rotation_euler = (0, 0, r)

    # lights
    def light(self, kind, loc, energy, color=(1, 1, 1), size=1.0, target=None, spread=None, size_y=None):
        l = bpy.data.lights.new(kind, kind); l.energy = energy; l.color = color
        if kind == "AREA":
            l.size = size
            if size_y:
                l.shape = "RECTANGLE"; l.size_y = size_y
            if spread:
                l.spread = spread
        elif kind == "SUN":
            l.angle = size
        else:
            l.shadow_soft_size = size
        ob = bpy.data.objects.new(kind, l); self.col.objects.link(ob); ob.location = loc
        if target is not None:
            ob.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        self.lights.append(ob)
        return ob

    def leaf_card(self, name, m, n=420, r=1.0, leaf=.13, squash=.8):
        d = self.rng.normal(size=(n, 3)); d /= np.linalg.norm(d, axis=1, keepdims=True)
        c = d * (self.rng.uniform(.45, 1, (n, 1)) ** .5) * r * np.array([1, 1, squash])
        u = self.rng.normal(size=(n, 3)); u /= np.linalg.norm(u, axis=1, keepdims=True); w = np.cross(u, d); w /= np.maximum(np.linalg.norm(w, axis=1, keepdims=True), 1e-6)
        s = leaf * self.rng.uniform(.6, 1.3, (n, 1))
        v = np.stack([c - u * s, c - w * s * .42, c + u * s, c + w * s * .42], 1).reshape(-1, 3)
        return self.add(name, v, np.arange(4 * n).reshape(-1, 4), m)


# ---- props -----------------------------------------------------------------------------------
def chair(k, x, y, rot=0.0, m=None):
    w = m or k.wood()
    g = []
    for dx in (-.2, .2):
        for dy in (-.2, .2):
            g.append(k.box("leg", (dx, dy, .22), (.04, .04, .44), w))
    g.append(k.box("seat", (0, 0, .46), (.46, .46, .045), w, .015))
    for dx in (-.2, .2):
        g.append(k.box("post", (dx, .21, .74), (.036, .036, .54), w))
    for z in (.66, .80, .95):
        g.append(k.box("slat", (0, .21, z), (.38, .018, .07), w))
    group(k, g, (x, y, 0), rot)


def table(k, x, y, sx=1.4, sy=.8, h=.75, m=None, rot=0.0):
    w = m or k.wood()
    g = [k.box("top", (0, 0, h), (sx, sy, .04), w, .01)]
    for dx in (-sx / 2 + .07, sx / 2 - .07):
        for dy in (-sy / 2 + .07, sy / 2 - .07):
            g.append(k.box("leg", (dx, dy, h / 2), (.055, .055, h), w))
    g.append(k.box("apron", (0, -sy / 2 + .06, h - .07), (sx - .14, .02, .09), w)); g.append(k.box("apron", (0, sy / 2 - .06, h - .07), (sx - .14, .02, .09), w))
    group(k, g, (x, y, 0), rot)


def sofa(k, x, y, rot=0.0, rgb=(.24, .11, .07), width=1.9):
    f = k.tex("sofa", rgb, tuple(c * 1.35 for c in rgb), 30, .85, bump=.12)
    g = [k.box("base", (0, .01, .22), (width - .06, .76, .25), f, .04), k.box("back", (0, .33, .56), (width - .10, .19, .58), f, .07)]
    for s in (-1, 1):
        g.append(k.box("arm", (s * (width / 2 - .09), 0, .37), (.18, .84, .54), f, .06))
    n = 2 if width < 2.2 else 3
    for i in range(n):
        w = (width - .38) / n
        g.append(k.box("cushion", (-width / 2 + .19 + w * (i + .5), -.05, .42), (w - .02, .66, .17), f, .05))
    c = k.tex("throw pillow", (.42, .20, .05), (.55, .30, .08), 18, .8, bump=.1)
    g.append(k.box("pillow", (-width / 2 + .38, .12, .62), (.38, .12, .36), c, .06, tilt=(-.3, .15)))
    group(k, g, (x, y, 0), rot)


def group(k, objs, loc, rot=0.0):
    e = bpy.data.objects.new("group", None); k.col.objects.link(e); e.location = loc; e.rotation_euler[2] = rot
    for o in objs:
        o.parent = e
    return e


def plant(k, x, y, h=1.1, pot=(.35, .13, .07)):
    p = k.tex("terracotta", pot, tuple(c * .7 for c in pot), 12, .85, bump=.05)
    k.lathe("pot", [(0, 0), (.13, 0), (.18, .30), (.20, .30), (.20, .34), (.17, .34), (.16, .28), (0, .28)], p, (x, y, 0))
    g = k.tex("leaf", (.018, .075, .016), (.05, .16, .03), 9, .45)
    v, f = [], []
    for i in range(24):
        a = k.rng.uniform(0, 6.28); lean = k.rng.uniform(.25, .95); L = h * k.rng.uniform(.6, 1.0)
        t = np.linspace(0, 1, 9); w = .055 * np.sin(np.pi * np.clip(t * .92 + .06, 0, 1)) ** .7
        px = lean * L * t ** 1.5 * .8; pz = .28 + L * (t - .42 * lean * t ** 2.4)
        b = len(v)
        for q in range(9):
            for s in (-1, 1):
                v.append((x + math.cos(a) * px[q] - math.sin(a) * w[q] * s, y + math.sin(a) * px[q] + math.cos(a) * w[q] * s, pz[q]))
        f += [(b + 2 * q, b + 2 * q + 1, b + 2 * q + 3, b + 2 * q + 2) for q in range(8)]
    k.add("plant", v, f, g, smooth=True)


def frame(k, x, y, z, w=.6, h=.8, rot=0.0, art=None):
    k_art = k.rng.integers(1e6)
    a, b = [tuple(k.rng.uniform(.03, .45, 3)) for _ in range(2)] if art is None else art
    g = [k.box("frame", (0, 0, 0), (w + .07, .035, h + .07), k.wood("frame wood", (.05, .025, .012), (.12, .06, .03)), .006),
         k.box("art", (0, -.02, 0), (w, .008, h), k.tex(f"art{k_art}", a, b, 3, .7, distortion=2.5), .001)]
    group(k, g, (x, y, z), rot)


def lamp(k, x, y, z=0.0, h=1.5, warm=(1, .62, .30), energy=26):
    brass = k.m("brass", (.55, .36, .12), .3, 1.0)
    k.lathe("lamp base", [(0, 0), (.13, 0), (.13, .02), (.014, .035), (.011, h - .18), (0, h - .18)], brass, (x, y, z))
    shade = k.m("lampshade", (.85, .70, .48), .9, emit=(1, .62, .32), strength=1.5)
    k.lathe("shade", [(.20, h - .28), (.13, h)], shade, (x, y, z))
    k.light("POINT", (x, y, z + h - .14), energy, warm, .08)


def book_row(k, x, y, z, width, rot=0.0):
    g, at = [], -width / 2
    while at < width / 2 - .03:
        w, h = k.rng.uniform(.018, .045), k.rng.uniform(.17, .27)
        c = tuple(k.rng.choice([.03, .08, .16, .30], 3))
        g.append(k.box("book", (at + w / 2, 0, h / 2), (w, .15, h), k.m(f"book{c}", c, .7), .002)); at += w + .002
    group(k, g, (x, y, z), rot)


def shelf(k, x, y, w=1.2, h=1.9, rot=0.0, rows=5):
    m = k.wood()
    g = [k.box("side", (s * w / 2, 0, h / 2), (.03, .30, h), m) for s in (-1, 1)] + [k.box("back", (0, .14, h / 2), (w, .012, h), m)]
    for i in range(rows + 1):
        g.append(k.box("shelf", (0, 0, .03 + i * (h - .05) / rows), (w, .29, .025), m))
    group(k, g, (x, y, 0), rot)
    for i in range(rows):
        z = .045 + i * (h - .05) / rows
        if k.rng.random() < .8:
            book_row(k, x, y, z, (w - .1) * k.rng.uniform(.5, 1), rot)
        else:
            k.lathe("vase", [(0, 0), (.05, 0), (.08, .09), (.035, .2), (.045, .24)], k.m("ceramic", (.45, .44, .40), .25), (x, y, z))


def window(k, x, z, y, w, h, outside, frame_m, rot=0.0, curtains=None):
    g = [k.box("jamb", (0, 0, s * h / 2), (w + .12, .14, .07), frame_m) for s in (-1, 1)] + [k.box("jamb", (s * w / 2, 0, 0), (.07, .14, h + .07), frame_m) for s in (-1, 1)]
    g += [k.box("mullion", (0, 0, 0), (.035, .05, h), frame_m), k.box("mullion", (0, 0, h * .18), (w, .05, .035), frame_m)]
    g.append(k.box("sill", (0, -.09, -h / 2 - .05), (w + .24, .2, .035), frame_m))
    g.append(k.plane("sky card", (0, .35, 0), (w * 2.2, h * 2.0), outside, (math.pi / 2, 0, 0)))
    group(k, g, (x, y, z), rot)
    if curtains:
        for s in (-1, 1):
            k.cloth("curtain", (x + s * (w / 2 + .12), y - .13, z - h / 2 - .45), .55, h + .72, curtains, 6, .035, rot)
        k.tube("rod", [(x - w / 2 - .5, y - .14, z + h / 2 + .27), (x + w / 2 + .5, y - .14, z + h / 2 + .27)], .013, k.m("brass", (.55, .36, .12), .3, 1.0))


def tree_mesh(k, name, h=6.0, crown=2.0, leaf=(.035, .11, .02)):
    bark = k.tex("bark", (.09, .055, .03), (.17, .115, .07), 5, .95, bump=.6, stretch=(1, 1, .25))
    r0 = .035 * h
    seg, rings = 9, 7
    v, f = [], []
    wob = k.rng.normal(0, .10, (rings, 2)).cumsum(0) * .5; wob[0] = 0
    for i in range(rings):
        t = i / (rings - 1); r = r0 * (1.25 - t) if i else r0 * 1.7
        for a in np.linspace(0, 6.283, seg, endpoint=False):
            v.append((wob[i, 0] + math.cos(a) * r, wob[i, 1] + math.sin(a) * r, t * h * .62))
    f = [(i * seg + j, i * seg + (j + 1) % seg, (i + 1) * seg + (j + 1) % seg, (i + 1) * seg + j) for i in range(rings - 1) for j in range(seg)]
    trunk = k.add(name, v, f, bark, smooth=True)
    lm = k.tex("foliage", leaf, tuple(min(1, c * 2.0) for c in leaf), 1.3, .55)
    if k.look != "2d":
        principled(lm).inputs["Transmission Weight"].default_value = 0
        principled(lm).inputs["Subsurface Weight"].default_value = 0
    c = k.leaf_card(name + " crown", lm, 2600, crown, .15, .72); c.location = (wob[-1, 0], wob[-1, 1], h * .74); c.parent = trunk
    return trunk, c


def place_tree(k, x, y, h, crown, leaf=(.035, .11, .02)):
    t, _ = tree_mesh(k, "tree", h, crown, leaf); t.location = (x, y, 0); t.rotation_euler[2] = k.rng.uniform(0, 6)


def palm(k, x, y, h=6.5):
    bark = k.tex("palm bark", (.16, .11, .07), (.27, .20, .13), 4, .95, bump=.7, stretch=(1, 1, 5))
    lean = k.rng.uniform(-.7, .7); t = np.linspace(0, 1, 12)
    pts = [(x + lean * q ** 2, y, q * h) for q in t]
    k.tube("palm trunk", pts, .13, bark)
    g = k.tex("palm leaf", (.03, .11, .025), (.075, .21, .04), 3, .5)
    v, f = [], []
    top = np.array(pts[-1])
    for a in np.linspace(0, 6.28, 17, endpoint=False) + k.rng.uniform(0, 1):
        droop = k.rng.uniform(.5, 1.1); L = k.rng.uniform(2.6, 3.5)
        for q in np.linspace(.10, 1, 34):
            base = top + np.array([math.cos(a) * q * L, math.sin(a) * q * L, (.55 * q - droop * 1.25 * q * q) * L * .62])
            for s in (-1, 1):
                l = .52 * math.sin(math.pi * min(1, q * .9 + .12)) + .05
                tip = base + np.array([-math.sin(a) * s * l + math.cos(a) * .2, math.cos(a) * s * l + math.sin(a) * .2, -.32 * l])
                b = len(v); w = np.array([math.cos(a), math.sin(a), 0]) * .028
                v += [base - w, base + w, tip]; f.append((b, b + 1, b + 2))
    k.add("fronds", v, f, g)


def grass(k, area, count, h=.16, rgb=(.06, .15, .025), clear=.0):
    m = k.tex("grass", rgb, tuple(min(1, c * 1.9) for c in rgb), .8, .6)
    patches = []
    for _ in range(4):
        n = 260; p = k.rng.uniform(-.5, .5, (n, 2)); a = k.rng.uniform(0, 6.28, n); hh = h * k.rng.uniform(.5, 1.25, n)
        d = np.stack([np.cos(a), np.sin(a)], 1); w = d * .006; tip = p + k.rng.normal(0, .35, (n, 2)) * hh[:, None]
        v = np.zeros((n, 3, 3)); v[:, 0, :2], v[:, 1, :2], v[:, 2, :2], v[:, 2, 2] = p - w, p + w, tip, hh
        ob = k.add("grass", v.reshape(-1, 3), np.arange(3 * n).reshape(-1, 3), m); ob.location = (0, 0, -50); patches.append(ob)
    x0, x1, y0, y1 = area
    pts = np.column_stack([k.rng.uniform(x0, x1, count), k.rng.uniform(y0, y1, count), np.zeros(count)])
    if clear:
        pts = pts[np.abs(pts[:, 0]) > clear]
    k.scatter("grass", patches, pts, k.rng.uniform(.8, 1.4, len(pts)), k.rng.uniform(0, 6.28, len(pts)))


def building(k, x, y, w, d, h, face=1, rgb=None, shop=None, night=False):
    """Facade with recessed windows, balconies, sunshades and optional shopfront. face=±1 looks along ±X."""
    pal = [(.55, .42, .27), (.45, .50, .48), (.56, .30, .22), (.60, .55, .42), (.30, .40, .46), (.58, .50, .20)]
    rgb = rgb or pal[int(k.rng.integers(len(pal)))]
    wall = k.tex(f"wall{rgb}", rgb, tuple(c * .72 for c in rgb), .9, .92, bump=.12, bump_scale=30)
    trim = k.m("trim", (.50, .48, .43), .8); dark = k.m("recess", (.02, .025, .03), .12)
    lit = [k.m(f"lit{i}", (.2, .15, .08), .5, emit=c, strength=s) for i, (c, s) in enumerate((((1, .60, .25), .55), ((1, .66, .34), .16), ((.60, .78, 1), .30)))]
    k.box("building", (x, y, h / 2), (w, d, h), wall, .03)
    fx = x + face * w / 2
    k.box("parapet", (x, y, h + .22), (w + .16, d + .16, .44), trim, .02)
    floors = max(1, int((h - .6) // 3.1))
    for fl in range(floors):
        z0 = fl * 3.1
        if fl == 0 and shop:
            k.box("shop recess", (fx, y, 1.35), (.30, d - .8, 2.5), dark if not night else lit[1], .01)
            for q in range(4):                              # stocked shelves behind the counter
                at = y - d / 2 + .6
                while at < y + d / 2 - .7:
                    ww = k.rng.uniform(.14, .42); c = [(.42, .05, .03), (.45, .26, .03), (.06, .20, .10), (.06, .13, .30), (.42, .38, .30)][int(k.rng.integers(5))]
                    k.box("stock", (fx + face * .16, at + ww / 2, .45 + q * .52), (.05, ww - .03, k.rng.uniform(.16, .36)), k.m(f"stock{c}", c, .5, emit=c, strength=.10 if night else 0), 0); at += ww
            k.box("counter", (fx + face * .45, y, .5), (.5, d - 1.6, 1.0), k.wood(), .01)
            k.box("sign", (fx + face * .16, y, 2.95), (.10, d - .5, .62), k.m(f"sign{shop}", shop, .5, emit=shop, strength=.8 if night else .06), .02)
            aw = k.m(f"awning{shop}", tuple(min(1, c * .8 + .06) for c in shop), .85)
            k.box("awning", (fx + face * .62, y, 2.48), (1.1, d - .7, .04), aw, .004, tilt=(0, face * .22))
            continue
        n = max(1, int(d // 2.1))
        for i in range(n):
            wy = y - d / 2 + (i + .5) * d / n
            on = night and k.rng.random() < .55
            k.box("window", (fx, wy, z0 + 1.65), (.10, 1.05, 1.35), lit[int(k.rng.integers(3))] if on else dark, .004)
            for s in (-1, 1):
                k.box("wframe", (fx + face * .05, wy + s * .55, z0 + 1.65), (.09, .07, 1.5), trim, .004)
            k.box("mull", (fx + face * .055, wy, z0 + 1.65), (.04, .04, 1.35), trim, .002)
            k.box("sunshade", (fx + face * .28, wy, z0 + 2.45), (.55, 1.5, .06), trim, .006)
            if k.rng.random() < .35 and fl:
                k.box("balcony", (fx + face * .45, wy, z0 + .55), (.9, 1.7, .08), trim, .01)
                rail = k.m("rail", (.05, .05, .055), .5, .7)
                for zz in (.75, 1.45):
                    k.box("rail", (fx + face * .88, wy, z0 + zz), (.03, 1.7, .03), rail, 0)
                for q in np.linspace(-.82, .82, 11):
                    k.box("baluster", (fx + face * .88, wy + q, z0 + 1.02), (.016, .016, .86), rail, 0)


# ---- locations ---------------------------------------------------------------------------------
def room(k, tod, wall=((.52, .47, .38), (.46, .41, .33)), floor="tile", w=8.0, d=7.0, h=3.1, windows=((-1.7, 1.75), (1.9, 1.75)), curtain=(.45, .22, .10), ceiling_fan=True):
    """Four-walled room; the camera-side wall is far enough back that no gate ever sees past it."""
    y0, y1 = -5.2, d - 4.2
    wm = k.tex("plaster", *wall, 1.2, .9, bump=.05, bump_scale=60)
    fm = k.wood("floorboards", (.10, .05, .022), (.20, .105, .048), .35) if floor == "wood" else k.tiles("floor tiles", (.36, .32, .27), (.33, .29, .245), (.16, .14, .12), .6, .16) if floor == "tile" else k.tex("mud floor", (.27, .17, .10), (.34, .22, .13), 3, .95, bump=.2)
    trim = k.m("skirting", (.36, .30, .23), .5)
    cy, cl = (y0 + y1) / 2, y1 - y0
    k.box("floor", (0, cy, -.05), (w, cl, .1), fm, 0)
    k.box("ceiling", (0, cy, h + .05), (w, cl, .1), k.m("ceiling", (.62, .60, .55), .95), 0)
    for s in (-1, 1):
        k.box("side wall", (s * (w / 2 + .05), cy, h / 2), (.1, cl, h), wm, 0); k.box("skirting", (s * (w / 2 - .01), cy, .06), (.02, cl, .12), trim, .003)
    k.box("near wall", (0, y0 - .05, h / 2), (w, .1, h), wm, 0)
    ww, wh = 1.25, 1.35
    xs = sorted(windows) if windows else []
    edges = [-w / 2] + [e for x, _ in xs for e in (x - ww / 2, x + ww / 2)] + [w / 2]
    for a, b in zip(edges[::2], edges[1::2]):
        k.box("back wall", ((a + b) / 2, y1 + .06, h / 2), (b - a, .12, h), wm, 0)
    day = {"DAY": ((.62, .80, 1), 2.6), "MORNING": ((1, .80, .55), 2.3), "EVENING": ((1, .46, .20), 1.5), "NIGHT": ((.05, .09, .20), .5)}[tod]
    out = k.m("outside", (0, 0, 0), 1, emit=day[0], strength=day[1])
    cm = k.tex("curtain", curtain, tuple(c * 1.3 for c in curtain), 20, .9, bump=.05) if curtain else None
    for x, z in xs:
        k.box("under window", (x, y1 + .06, (z - wh / 2) / 2), (ww, .12, z - wh / 2), wm, 0)
        k.box("over window", (x, y1 + .06, (h + z + wh / 2) / 2), (ww, .12, h - z - wh / 2), wm, 0)
        window(k, x, z, y1 + .03, ww, wh, out, k.m("window frame", (.40, .36, .30), .5), curtains=cm)
        e, c = {"DAY": (62, (.80, .90, 1)), "MORNING": (74, (1, .80, .58)), "EVENING": (46, (1, .55, .28)), "NIGHT": (10, (.35, .5, 1))}[tod]
        k.light("AREA", (x, y1 - .12, z), e, c, ww, (x * .4, 0, .4), size_y=wh)
    k.box("skirting", (0, y1 - .01, .06), (w, .02, .12), trim, .003)
    if ceiling_fan:
        fan = k.m("fan", (.30, .24, .17), .4)
        k.tube("fan rod", [(0, .8, h), (0, .8, h - .35)], .015, fan)
        k.lathe("fan hub", [(0, -.05), (.09, -.05), (.10, .03), (0, .05)], fan, (0, .8, h - .38))
        for a in (0.4, 2.5, 4.6):
            b = k.box("fan blade", (math.cos(a) * .36, .8 + math.sin(a) * .36, h - .38), (.56, .12, .012), fan, .003, rot=a)
    return y1, h


def living_room(k, tod, detail=""):
    y1, h = room(k, tod)
    rug = k.tex("rug", (.24, .045, .035), (.34, .10, .05), 9, .98, bump=.3)
    k.box("rug", (0, .2, .008), (3.4, 2.4, .016), rug, .004)
    sofa(k, -.1, y1 - .75, 0, (.12, .15, .14), 2.1)
    shelf(k, 3.0, y1 - .22); lamp(k, 2.0, y1 - .5, h=1.55); plant(k, -3.1, y1 - .55, 1.3)
    frame(k, 0.1, y1 - .02, 2.0, .9, .62)
    table(k, -2.95, .4, .5, .5, .55); k.lathe("brass lamp", [(0, 0), (.06, 0), (.02, .05), (.02, .2), (.07, .24), (.06, .25)], k.m("brass", (.55, .36, .12), .3, 1), (-2.95, .4, .57))
    sofa(k, 3.0, .3, -math.pi / 2, (.12, .15, .14), 1.0)
    frame(k, -3.98, .9, 1.75, .55, .75, math.pi / 2); frame(k, -3.98, 1.75, 1.75, .55, .75, math.pi / 2)


def bedroom(k, tod, detail=""):
    y1, h = room(k, tod, ((.40, .44, .45), (.35, .39, .40)), "wood", windows=((2.3, 1.75),), curtain=(.30, .33, .36))
    w = k.wood()
    k.box("bed base", (-.6, y1 - 1.05, .22), (1.7, 2.0, .3), w, .02); k.box("headboard", (-.6, y1 - .07, .65), (1.75, .08, 1.0), w, .02)
    sheet = k.tex("sheet", (.58, .55, .50), (.66, .63, .58), 4, .9, bump=.35, bump_scale=6)
    k.box("mattress", (-.6, y1 - 1.05, .47), (1.64, 1.94, .22), sheet, .06); k.box("blanket", (-.6, y1 - 1.45, .575), (1.72, 1.2, .07), k.tex("blanket", (.13, .20, .27), (.19, .28, .36), 8, .95, bump=.4), .03)
    for x in (-1.0, -.2):
        k.box("pillow", (x, y1 - .38, .66), (.66, .40, .15), sheet, .06)
    for x in (-1.85, .65):
        table(k, x, y1 - .3, .45, .4, .5); lamp(k, x, y1 - .3, .52, .5, energy=14)
    shelf(k, 3.6, .8, 1.4, 2.2, -math.pi / 2); frame(k, -.6, y1 - .02, 1.95, .9, .55)


def kitchen(k, tod, detail=""):
    y1, h = room(k, tod, ((.50, .52, .46), (.44, .46, .40)), "tile", windows=((.2, 1.8),), curtain=None)
    cab = k.wood("cabinet", (.16, .08, .035), (.26, .14, .06)); top = k.tex("granite", (.035, .035, .04), (.13, .12, .12), 60, .18)
    k.box("counter", (0, y1 - .32, .42), (7.6, .6, .84), cab, .01); k.box("worktop", (0, y1 - .33, .87), (7.7, .66, .045), top, .006)
    k.box("splash", (0, y1 - .012, 1.25), (7.6, .02, .7), k.tiles("splash", (.55, .56, .52), (.50, .51, .47), (.3, .3, .28), .15), 0)
    for x in np.arange(-3.4, 3.8, .85):
        k.box("door", (x, y1 - .63, .42), (.78, .02, .70), cab, .012); k.box("handle", (x + .28, y1 - .65, .62), (.02, .02, .12), k.m("steel", (.5, .5, .5), .25, 1))
        if abs(x - .2) > 1.0:
            k.box("wall unit", (x, y1 - .18, 2.05), (.82, .34, .72), cab, .012)
    steel = k.m("steel", (.5, .5, .5), .25, 1)
    for x, s in ((-1.9, 1), (-1.5, .8), (2.1, 1.1)):
        k.lathe("vessel", [(0, 0), (.11 * s, 0), (.15 * s, .09 * s), (.12 * s, .19 * s), (.14 * s, .21 * s)], steel, (x, y1 - .35, .895))
    for i, x in enumerate(np.linspace(1.0, 1.7, 5)):
        k.lathe("spice jar", [(0, 0), (.035, 0), (.035, .09), (.03, .11), (0, .11)], k.m(f"spice{i}", [(.5, .06, .02), (.6, .35, .02), (.20, .10, .03), (.12, .2, .04), (.5, .4, .25)][i], .4), (x, y1 - .3, .895))
    table(k, 2.3, .6, 1.3, .8); chair(k, 1.5, .4, 1.4); chair(k, 2.6, 1.4, 0); lamp(k, -3.3, .5)


def office(k, tod, detail=""):
    y1, h = room(k, tod, ((.44, .46, .47), (.39, .41, .42)), "wood", windows=((-2.0, 1.8), (0.4, 1.8), (2.6, 1.8)), curtain=None, ceiling_fan=False)
    table(k, 1.7, 1.2, 1.7, .8); blk = k.m("black plastic", (.02, .02, .022), .35)
    k.box("monitor", (1.7, 1.4, 1.18), (.62, .03, .37), blk, .008); k.box("stand", (1.7, 1.42, .88), (.05, .05, .25), blk)
    k.box("screen", (1.7, 1.383, 1.18), (.59, .004, .34), k.m("screen", (.1, .2, .3), .2, emit=(.30, .55, .85), strength=1.6), 0)
    chair(k, 1.7, 2.0, 0, blk); shelf(k, -3.0, y1 - .22, 1.5, 2.0); shelf(k, 3.75, .8, 1.5, 2.0, -math.pi / 2); plant(k, -1.5, y1 - .5, 1.2)
    for x in (-2, 1.6):
        k.box("ceiling panel", (x, .6, h - .01), (1.2, .5, .03), k.m("panel", (.9, .9, .9), .5, emit=(.95, .97, 1), strength=5), .003); k.light("AREA", (x, .6, h - .06), 55, (.93, .97, 1), 1.1, (x, .6, 0), size_y=.5)


def police_station(k, tod, detail=""):
    office(k, tod); k.box("notice board", (-.8, 2.76, 1.7), (1.2, .03, .8), k.tex("cork", (.30, .18, .09), (.38, .24, .13), 90, .95), .01)
    for i in range(9):
        k.box("paper", (-1.25 + (i % 5) * .22, 2.735, 1.5 + (i // 5) * .34), (.15, .004, .21), k.m("paper", (.68, .66, .60), .9), 0, tilt=(0, k.rng.normal(0, .05)))
    bar = k.m("bars", (.05, .05, .055), .4, .8)
    for x in np.arange(-3.95, -2.2, .13):
        k.tube("bar", [(x, 1.1, 0), (x, 1.1, 2.6)], .012, bar)
    k.box("bar rail", (-3.1, 1.1, 2.6), (1.8, .05, .06), bar)


def hospital(k, tod, detail=""):
    y1, h = room(k, tod, ((.50, .56, .55), (.46, .52, .51)), "tile", windows=((2.2, 1.8),), curtain=(.30, .42, .42), ceiling_fan=False)
    st = k.m("white metal", (.62, .64, .64), .3, .2); sheet = k.tex("sheet", (.60, .63, .64), (.68, .70, .70), 4, .9, bump=.35, bump_scale=6)
    k.box("bed frame", (-.4, y1 - 1.1, .45), (.95, 2.0, .06), st); k.box("mattress", (-.4, y1 - 1.1, .56), (.9, 1.95, .15), sheet, .04); k.box("pillow", (-.4, y1 - .35, .70), (.6, .36, .13), sheet, .05)
    for z in (.72, .92):
        for s in (-1, 1):
            k.tube("rail", [(-.4 + s * .49, y1 - 1.9, z), (-.4 + s * .49, y1 - .4, z)], .012, st)
    k.tube("iv pole", [(.45, y1 - .5, 0), (.45, y1 - .5, 1.95)], .012, st); k.box("iv bag", (.45, y1 - .5, 1.78), (.12, .04, .2), k.m("saline", (.6, .7, .75), .1), .02)
    k.box("monitor", (-1.35, y1 - .3, 1.45), (.42, .10, .32), k.m("black plastic", (.02, .02, .022), .35)); k.box("trace", (-1.35, y1 - .355, 1.45), (.37, .004, .26), k.m("trace", (0, .1, .05), .3, emit=(.08, .75, .35), strength=1.4), 0)
    for x in (-2, 1.4):
        k.box("ceiling panel", (x, .4, h - .01), (1.2, .6, .03), k.m("panel", (.9, .9, .9), .5, emit=(.92, .98, 1), strength=5), .003); k.light("AREA", (x, .4, h - .06), 65, (.92, .98, 1), 1.1, (x, .4, 0), size_y=.6)


def cafe(k, tod, detail=""):
    y1, h = room(k, tod, ((.28, .16, .10), (.22, .125, .08)), "wood", windows=((-2.3, 1.75), (2.3, 1.75)), curtain=None)
    w = k.wood()
    k.box("counter", (0, y1 - .7, .52), (2.6, .6, 1.04), w, .02); k.box("counter top", (0, y1 - .7, 1.06), (2.8, .72, .05), k.tex("granite", (.035, .035, .04), (.13, .12, .12), 60, .18))
    for z in (1.6, 2.05):
        k.box("wall shelf", (0, y1 - .14, z), (2.4, .22, .03), w)
        for x in np.arange(-1.1, 1.15, .17):
            c = [(.5, .06, .02), (.6, .35, .02), (.12, .2, .04), (.5, .44, .35)][int(k.rng.integers(4))]
            k.lathe("jar", [(0, 0), (.05, 0), (.052, .13), (.035, .16), (.04, .18), (0, .18)], k.m(f"jar{c}", c, .2), (x, y1 - .14, z + .016))
    for x, y in ((-2.3, 1.2), (2.4, .9)):
        k.lathe("cafe table", [(0, 0), (.22, 0), (.22, .02), (.03, .04), (.03, .71), (.36, .72), (.36, .75), (0, .75)], w, (x, y, 0)); chair(k, x - .55, y, 1.57); chair(k, x + .55, y, -1.57)
    for x in (-2.2, 0, 2.2):
        k.tube("cord", [(x, .9, h), (x, .9, 2.25)], .004, k.m("cord", (.02, .02, .02), .6)); k.lathe("pendant", [(.03, .16), (.16, 0)], k.m("copper", (.55, .22, .10), .3, 1), (x, .9, 2.1))
        k.lathe("bulb", [(0, -.035), (.03, -.02), (.035, 0), (.02, .035)], k.m("bulb", (1, .8, .5), .5, emit=(1, .60, .26), strength=22), (x, .9, 2.12)); k.light("POINT", (x, .9, 2.06), 34, (1, .66, .36), .05)


def sky(k, tod, clouds=.45, strength=None):
    """Physical sky on the world plus a matching sun."""
    sc = bpy.context.scene
    w = sc.world or bpy.data.worlds.new("world"); sc.world = w
    if not w.node_tree:
        w.use_nodes = True
    nt = w.node_tree; N, L = nt.nodes, nt.links
    bg = next(n for n in N if n.type == "BACKGROUND")
    elev, energy, col = {"DAY": (46, 3.4, (1, .94, .86)), "MORNING": (14, 2.7, (1, .78, .52)), "EVENING": (5, 2.3, (1, .50, .22)), "NIGHT": (38, .16, (.55, .70, 1))}[tod]
    tc = N.new("ShaderNodeTexCoord"); sep = N.new("ShaderNodeSeparateXYZ"); L.new(tc.outputs["Generated"], sep.inputs[0])
    ramp = N.new("ShaderNodeValToRGB"); L.new(sep.outputs[2], ramp.inputs[0])
    grads = {"DAY": [(0, (.62, .72, .80)), (.12, (.42, .60, .82)), (.6, (.10, .26, .62))],
             "MORNING": [(0, (1.0, .66, .40)), (.10, (.95, .70, .52)), (.30, (.50, .60, .74)), (.8, (.17, .32, .60))],
             "EVENING": [(0, (1.0, .34, .10)), (.08, (.95, .40, .20)), (.25, (.52, .30, .38)), (.7, (.10, .12, .30))],
             "NIGHT": [(0, (.030, .042, .085)), (.15, (.014, .024, .062)), (.7, (.004, .008, .028))]}[tod]
    cr = ramp.color_ramp
    cr.elements[0].position, cr.elements[0].color = 0, (*grads[0][1], 1); cr.elements[1].position, cr.elements[1].color = grads[-1][0], (*grads[-1][1], 1)
    for p, c in grads[1:-1]:
        cr.elements.new(p).color = (*c, 1)
    color = ramp.outputs[0]
    if clouds:
        mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (1.1, 1.1, 4.2); mp.inputs["Location"].default_value = (*k.rng.uniform(0, 9, 2), 0); L.new(tc.outputs["Generated"], mp.inputs[0])
        nz = N.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 2.1; nz.inputs["Detail"].default_value = 9; nz.inputs["Roughness"].default_value = .6; L.new(mp.outputs[0], nz.inputs["Vector"])
        cl = N.new("ShaderNodeMapRange"); cl.interpolation_type = "SMOOTHSTEP"; L.new(nz.outputs[0], cl.inputs[0]); cl.inputs[1].default_value, cl.inputs[2].default_value, cl.inputs[4].default_value = .62 - clouds * .25, .86 - clouds * .15, .85
        mix = N.new("ShaderNodeMix"); mix.data_type = "RGBA"; L.new(cl.outputs[0], mix.inputs[0]); L.new(color, mix.inputs[6])
        mix.inputs[7].default_value = {"DAY": (.92, .93, .95, 1), "MORNING": (1, .80, .64, 1), "EVENING": (.85, .36, .26, 1), "NIGHT": (.035, .045, .075, 1)}[tod]; color = mix.outputs[2]
    if tod == "NIGHT":
        st = N.new("ShaderNodeTexVoronoi"); st.inputs["Scale"].default_value = 260; L.new(tc.outputs["Generated"], st.inputs["Vector"])
        lt = N.new("ShaderNodeMapRange"); L.new(st.outputs["Distance"], lt.inputs[0]); lt.inputs[1].default_value, lt.inputs[2].default_value, lt.inputs[3].default_value, lt.inputs[4].default_value = 0, .055, .9, 0
        ad = N.new("ShaderNodeMix"); ad.data_type = "RGBA"; ad.blend_type = "ADD"; ad.inputs[0].default_value = 1; L.new(color, ad.inputs[6]); L.new(lt.outputs[0], ad.inputs[7]); color = ad.outputs[2]
    L.new(color, bg.inputs[0]); bg.inputs[1].default_value = strength or {"DAY": .85, "MORNING": .75, "EVENING": .70, "NIGHT": 1.1}[tod]
    az = {"DAY": -.7, "MORNING": -1.05, "EVENING": .95, "NIGHT": -.6}[tod]; e = math.radians(elev)
    d = Vector((math.sin(az) * math.cos(e), -math.cos(az) * math.cos(e) * (1 if tod != "EVENING" else -.55), math.sin(e)))
    s = k.light("SUN", d * 20, energy, col, math.radians(.6 if tod != "NIGHT" else 2), (0, 0, 0)); s["sun"] = True


def ground(k, m, size=160, z=0.0):
    return k.plane("ground", (0, 40, z), (size, size), m)


def street(k, tod, detail=""):
    night = tod in ("NIGHT", "EVENING")
    sky(k, tod, .5)
    ground(k, k.tex("dirt", (.20, .155, .11), (.28, .22, .16), 1.5, .95, bump=.2))
    road = k.tex("asphalt", (.035, .036, .04), (.075, .075, .078), 1.1, .42 if "rain" in detail else .82, bump=.35, bump_scale=140)
    k.box("road", (0, 24, .0), (7.4, 90, .06), road, 0)
    paint = k.m("road paint", (.60, .58, .50), .7)
    for y in np.arange(-16, 66, 4.5):
        k.box("dash", (0, y, .032), (.13, 2.1, .006), paint, 0)
    pave = k.tiles("paving", (.30, .285, .26), (.26, .245, .225), (.12, .11, .10), .45, .8)
    for s in (-1, 1):
        k.box("pavement", (s * 5.0, 24, .07), (2.7, 90, .14), pave, .01); k.box("kerb", (s * 3.68, 24, .08), (.16, 90, .17), k.m("kerb", (.42, .40, .36), .9), .02)
        y = -14.0
        while y < 58:
            d = k.rng.uniform(5.5, 9); h = k.rng.uniform(6.5, 16) if y > 4 else k.rng.uniform(6, 10)
            shop = [(.50, .05, .03), (.55, .28, .02), (.03, .22, .12), (.04, .13, .36), (.35, .05, .12), (.05, .26, .30)][int(k.rng.integers(6))] if k.rng.random() < .8 else None
            building(k, s * (6.4 + 3.2), y + d / 2, 6.4, d - .15, h, -s, None, shop, night); y += d
        for y in np.arange(-6, 50, 13):
            pole = k.m("pole", (.10, .10, .105), .5, .6); x = s * 3.95; yy = y + (4 if s > 0 else 0)
            k.tube("pole", [(x, yy, 0), (x, yy, 5.6), (x - s * .5, yy, 6.05), (x - s * 1.4, yy, 6.12)], .055, pole)
            head = k.m("lamp head", (.9, .8, .6), .5, emit=(1, .62, .28), strength=30 if night else 0); k.box("lamp", (x - s * 1.45, yy, 6.07), (.5, .2, .07), head, .02)
            if night and y < 30:
                k.light("SPOT", (x - s * 1.45, yy, 5.98), 900, (1, .66, .34), .12, (x - s * 1.45, yy, 0)).data.spot_size = 2.3
    for q in range(5):
        z = 7.2 + q * .16
        pts = [(s_, 3 + 13 * i, z - .55 * math.sin(math.pi * t)) for i in range(1) for t in np.linspace(0, 1, 12) for s_ in (-3.95 + 7.9 * t,)]
        k.tube("cable", pts, .012, k.m("cable", (.015, .015, .015), .6))
    place_tree(k, 5.1, 9.5, 5.6, 1.9); place_tree(k, -5.1, 17, 6.2, 2.1)
    car(k, 2.5, 11.5, 0, (.35, .02, .02)); car(k, -2.4, 19, math.pi, (.50, .50, .48)); auto(k, -2.6, 6.8, math.pi)


def car(k, x, y, rot, rgb):
    paint = k.m(f"paint{rgb}", rgb, .25, .3, coat=1.0); glass = k.m("car glass", (.012, .016, .02), .04, .0); tyre = k.m("tyre", (.015, .015, .016), .9); chrome = k.m("chrome", (.7, .7, .7), .12, 1)
    prof = [(-2.05, .42), (-2.08, .70), (-1.95, .86), (-1.15, .96), (-.55, 1.40), (.75, 1.42), (1.45, 1.00), (2.02, .92), (2.10, .66), (2.05, .40)]
    v = [(s * (.84 if z < 1.05 else .66), yy, z) for s in (-1, 1) for yy, z in prof]; n = len(prof)
    f = [(i, i + 1, n + i + 1, n + i) for i in range(n - 1)] + [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n)), (0, n, 2 * n - 1, n - 1)]
    g = [k.add("car body", v, f, paint, bevel=.07)]
    for s in (-1, 1):
        g.append(k.add("side glass", [(s * .80, -1.0, 1.0), (s * .69, -.52, 1.33), (s * .69, .70, 1.35), (s * .80, 1.22, 1.02)], [(0, 1, 2, 3)], glass))
        for yy in (-1.3, 1.32):
            w = k.lathe("wheel", [(0, -.11), (.20, -.11), (.32, -.10), (.33, 0), (.32, .10), (.20, .11), (0, .11)], tyre, (s * .78, yy, .33)); w.rotation_euler = (0, math.pi / 2, 0); g.append(w)
            r = k.lathe("rim", [(0, -.115), (.19, -.115), (.19, .115), (0, .115)], chrome, (s * .782, yy, .33)); r.rotation_euler = (0, math.pi / 2, 0); g.append(r)
        g.append(k.box("headlamp", (s * .62, -2.05, .70), (.34, .08, .14), k.m("lens", (.8, .8, .8), .08), .03)); g.append(k.box("tail lamp", (s * .66, 2.07, .74), (.28, .06, .13), k.m("tail", (.5, .01, .01), .2, emit=(1, .02, .01), strength=.6), .02))
    g.append(k.add("windscreen", [(-.74, -1.17, .985), (.74, -1.17, .985), (.62, -.58, 1.385), (-.62, -.58, 1.385)], [(0, 1, 2, 3)], glass)); g.append(k.box("plate", (0, -2.09, .48), (.5, .02, .11), k.m("plate", (.7, .7, .66), .5)))
    group(k, g, (x, y, .03), rot)


def auto(k, x, y, rot):
    yel, blk = k.m("auto yellow", (.62, .38, .02), .4, coat=.6), k.m("auto black", (.02, .02, .02), .6); tyre = k.m("tyre", (.015, .015, .016), .9)
    g = [k.box("auto body", (0, .35, .62), (1.25, 1.7, .72), yel, .12), k.box("hood", (0, -.85, .62), (.72, .72, .62), yel, .16), k.box("roof", (0, .15, 1.68), (1.28, 2.0, .10), blk, .05), k.box("rear", (0, 1.15, 1.3), (1.24, .08, .72), blk, .03)]
    for s in (-1, 1):
        g += [k.box("pillar", (s * .58, -.75, 1.3), (.05, .06, .75), blk), k.box("pillar", (s * .60, .45, 1.3), (.05, .06, .75), blk)]
        w = k.lathe("wheel", [(0, -.06), (.2, -.06), (.2, .06), (0, .06)], tyre, (s * .56, .95, .2)); w.rotation_euler = (0, math.pi / 2, 0); g.append(w)
    w = k.lathe("wheel", [(0, -.06), (.2, -.06), (.2, .06), (0, .06)], tyre, (0, -1.05, .2)); w.rotation_euler = (0, math.pi / 2, 0); g.append(w)
    g.append(k.add("screen", [(-.55, -.84, 1.0), (.55, -.84, 1.0), (.55, -.76, 1.62), (-.55, -.76, 1.62)], [(0, 1, 2, 3)], k.m("car glass", (.012, .016, .02), .04)))
    group(k, g, (x, y, .03), rot)


def village(k, tod, detail=""):
    sky(k, tod, .4)
    ground(k, k.tex("red earth", (.27, .125, .065), (.38, .20, .11), .8, .96, bump=.3, bump_scale=8))
    mud = k.tex("mud wall", (.46, .30, .18), (.56, .39, .25), 1.6, .95, bump=.25); lime = k.tex("limewash", (.60, .56, .48), (.52, .48, .40), 1.5, .95, bump=.15)
    thatch = k.tex("thatch", (.24, .16, .075), (.38, .27, .13), 7, .98, bump=.9, stretch=(6, 1, 1))
    for x, y, w, d, m in ((-4.6, 8.5, 5.2, 4.2, mud), (4.9, 10, 5.4, 4.6, lime), (-10.5, 15, 5, 4, lime), (11, 18, 5, 4, mud)):
        k.box("hut", (x, y, 1.35), (w, d, 2.7), m, .05); hw, hd = w / 2 + .75, d / 2 + .75
        k.add("roof", [(x - hw, y - hd, 2.45), (x + hw, y - hd, 2.45), (x + hw, y + hd, 2.45), (x - hw, y + hd, 2.45), (x - w * .22, y, 4.5), (x + w * .22, y, 4.5)], [(0, 1, 5, 4), (1, 2, 5), (2, 3, 4, 5), (3, 0, 4)], thatch).modifiers.new("t", "SOLIDIFY").thickness = .22
        k.box("door", (x + .4, y - d / 2 - .02, 1.0), (.95, .08, 2.0), k.wood(), .01); k.box("door frame", (x + .4, y - d / 2 - .01, 1.03), (1.15, .06, 2.1), k.m("painted frame", (.05, .22, .30), .7), .01)
        k.box("window", (x - w * .28, y - d / 2 - .02, 1.5), (.7, .06, .7), k.m("recess", (.02, .025, .03), .12), .01); k.box("plinth", (x, y - d / 2 - .5, .18), (w + .5, 1.0, .36), m, .04)
        for q in (-1, 1):
            k.tube("post", [(x + q * w * .42, y - d / 2 - .85, .3), (x + q * w * .42, y - d / 2 - .85, 2.6)], .06, k.wood())
    st = k.tex("stone", (.25, .235, .21), (.36, .34, .30), 4, .92, bump=.5)
    k.lathe("well", [(.75, 0), (.78, .72), (.62, .74), (.60, .2)], st, (2.4, 4.6, 0)); clay = k.tex("clay", (.38, .16, .08), (.28, .11, .055), 6, .8, bump=.05)
    for x, y, s in ((-1.9, 5.4, 1), (-2.4, 5.7, .8), (1.5, 4.0, .7), (-3.4, 5.5, 1.1)):
        k.lathe("pot", [(0, 0), (.12 * s, .01), (.24 * s, .18 * s), (.22 * s, .30 * s), (.10 * s, .40 * s), (.13 * s, .44 * s)], clay, (x, y, .0))
    for x, y, h in ((-7.2, 6, 7), (8.2, 7.5, 7.8), (-1.4, 17, 8), (3.2, 20, 7.5), (13, 13, 8)):
        palm(k, x, y, h)
    place_tree(k, 0.6, 13.5, 7.5, 3.2); place_tree(k, -13, 9, 6, 2.6)
    grass(k, (-14, 14, 5, 24), 260, .13, (.11, .15, .03))


def nature(k, tod, detail="", dense=False):
    sky(k, tod, .4)
    ground(k, k.tex("soil", (.055, .075, .022), (.13, .12, .05), .9, .97, bump=.4, bump_scale=10))
    n = 34 if dense else 9
    for i in range(n):
        a = k.rng.uniform(-1, 1); y = k.rng.uniform(4.5, 30 if dense else 40); x = a * (3.5 + y * .75)
        if abs(x) < 1.8 and y < 10:
            x += 3.4 * (1 if x >= 0 else -1)
        place_tree(k, x, y, k.rng.uniform(6, 11), k.rng.uniform(2, 3.3), (.028, .085, .018) if dense else (.045, .12, .02))
    path = k.tex("path", (.23, .15, .085), (.31, .21, .125), 2, .96, bump=.3)
    ys = np.linspace(-10, 40, 40); c = np.sin(ys * .22) * 1.1
    k.add("path", np.concatenate([np.column_stack([c - 1.2, ys, np.full(40, .012)]), np.column_stack([c + 1.2, ys, np.full(40, .012)])]), [(i, 40 + i, 41 + i, i + 1) for i in range(39)], path, smooth=True)
    grass(k, (-15, 15, -4, 22), 1500, .20, (.05, .13, .02), clear=1.7)
    rock = k.tex("stone", (.25, .235, .21), (.36, .34, .30), 4, .92, bump=.5)
    for _ in range(9):
        x, y = k.rng.uniform(-9, 9), k.rng.uniform(3, 16)
        if abs(x) > 1.8:
            o = k.lathe("rock", [(0, 0), (.45, .05), (.5, .25), (.28, .45), (0, .5)], rock, (x, y, -.05), 9); o.scale = (k.rng.uniform(.6, 1.7), k.rng.uniform(.6, 1.3), k.rng.uniform(.5, 1.2))


def forest(k, tod, detail=""):
    nature(k, tod, detail, True)


def field(k, tod, detail=""):
    sky(k, tod, .45); ground(k, k.tex("paddy soil", (.10, .13, .03), (.17, .19, .05), .7, .95))
    grass(k, (-18, 18, 1.6, 30), 2600, .38, (.10, .20, .025))
    k.box("bund", (0, .2, .03), (60, 2.6, .12), k.tex("path", (.23, .15, .085), (.31, .21, .125), 2, .96, bump=.3), .04)
    for x, y, h in ((-9, 17, 8), (-6.5, 26, 8.5), (7.5, 21, 8), (12, 29, 8.4), (2.5, 34, 8)):
        palm(k, x, y, h)
    place_tree(k, -14, 24, 8, 3.4); place_tree(k, 15, 18, 7, 3)


def boat(k, x, y, rot, colour, name):
    """Open wooden fishing boat with a painted gunwale and thwarts."""
    n = 13; u = np.linspace(-1, 1, n); half = .72 * (1 - np.abs(u) ** 2.6) + .02; keel = .02 + .62 * np.abs(u) ** 3; rim = .72 + .42 * np.abs(u) ** 2.2; V, F = [], []
    for i in range(n):
        for side, up in ((-1, 1), (-.82, .45), (0, 0), (.82, .45), (1, 1)):
            V.append((u[i] * 2.7, side * half[i], keel[i] + (rim[i] - keel[i]) * up))
    for i in range(n - 1):
        F += [(i * 5 + j, i * 5 + j + 1, i * 5 + j + 6, i * 5 + j + 5) for j in range(4)]
    k.add("boat", V, F, k.m(name, colour, .6), loc=(x, y, -.10), rot=rot)
    c, s = math.cos(rot), math.sin(rot); at = lambda p: (x + p[0] * c - p[1] * s, y + p[0] * s + p[1] * c, p[2] - .10)
    for side in (-1, 1):
        k.tube("gunwale", [at((u[i] * 2.7, side * half[i], rim[i])) for i in range(n)], .035, k.m("gunwale", (.55, .42, .22), .6))
    for q in (-1.2, 0, 1.2):
        k.box("thwart", at((q, 0, .58)), (.24, 1.1, .05), k.m("thwart", (.20, .14, .08), .8), .01, rot)


def beach(k, tod, detail=""):
    sky(k, tod, .5)
    sand = k.tex("sand", (.50, .37, .22), (.60, .46, .29), 1.2, .95, bump=.45, bump_scale=9); ground(k, sand)
    w = k.tex("sea", (.012, .07, .095), (.02, .12, .14), .15, .07); k.plane("sea", (0, 92, .02), (300, 160), w)
    if k.look != "2d":
        add_bump(w, .55, .9, stretch=(.35, 1.6, 1), distance=.5); add_bump(w, 5, .25, stretch=(.5, 1.6, 1), distance=.06)
    foam = k.m("foam", (.75, .78, .78), .9)
    for i, y in enumerate((12.0, 13.6, 16.5, 21)):
        xs = np.linspace(-60, 60, 120); wob = np.sin(xs * .35 + i * 2) * .5 + np.sin(xs * .9 + i) * .22; t = .22 / (i * .4 + 1)
        k.add("foam", np.concatenate([np.column_stack([xs, y + wob, np.full(120, .04)]), np.column_stack([xs, y + wob + t + .12 * np.sin(xs * 2.3), np.full(120, .045)])]), [(j, 120 + j, 121 + j, j + 1) for j in range(119)], foam)
    for x, y, h in ((-6.5, 5.5, 7), (-8.8, 8, 8), (7.4, 6.5, 7.6)):
        palm(k, x, y, h)
    wet = k.tex("wet sand", (.20, .145, .09), (.27, .20, .13), 1.2, .16, bump=.08, bump_scale=6); k.plane("wet", (0, 10.6, .012), (300, 4.6), wet)
    for i, (x, y, r, c) in enumerate(((3.6, 7.2, .5, (.05, .22, .34)), (6.9, 9.6, -.25, (.36, .10, .05)), (-3.4, 11.2, 2.8, (.06, .26, .20)))):
        boat(k, x, y, r, c, f"boat paint {i}")
    wood = k.tex("weathered", (.10, .075, .05), (.20, .15, .10), 6, .9, bump=.4, stretch=(6, 1, 1)); thatch = k.tex("thatch", (.24, .16, .075), (.38, .27, .13), 7, .98, bump=.9, stretch=(6, 1, 1))
    for px, py in ((-7.4, 3.6), (-4.6, 3.6), (-7.4, 6.4), (-4.6, 6.4)):                          # open fishing hut
        k.box("post", (px, py, 1.15), (.12, .12, 2.3), wood, .02)
    k.box("back wall", (-7.4, 5, 1.0), (.06, 2.8, 2.0), wood, .01); k.box("counter", (-6, 3.7, .45), (2.6, .5, .9), wood, .02); k.add("hut roof", [(-8.1, 2.9, 2.2), (-3.9, 2.9, 2.2), (-3.9, 7.1, 2.2), (-8.1, 7.1, 2.2), (-8.1, 5, 3.3), (-3.9, 5, 3.3)], [(0, 1, 5, 4), (2, 3, 4, 5), (0, 4, 3), (1, 2, 5)], thatch)
    for x, y, z in ((-5.3, 3.1, .22), (-4.85, 3.2, .18), (-5.1, 2.8, .15)):
        k.box("crate", (x, y, z), (.42, .36, z * 2), k.m("crate", (.05, .16, .19), .8), .02)
    if tod in ("EVENING", "NIGHT"):
        k.lathe("lantern", [(0, 0), (.09, 0), (.10, .20), (.05, .27), (0, .28)], k.m("lantern", (.9, .55, .2), .4, emit=(1, .55, .18), strength=14), (-4.75, 3.35, 1.62))
    rock = k.tex("rock", (.07, .062, .052), (.15, .13, .10), 1.4, .95, bump=.9, bump_scale=4)
    for x, y, r, h in ((26, 62, 13, 5.5), (17, 60, 8, 2.6), (37, 64, 11, 3.4)):                    # headland
        k.lathe("headland", [(0, h), (r * .35, h * .93), (r * .62, h * .62), (r * .85, h * .3), (r, 0)], rock, (x, y, -.1))
    white, red = k.m("lighthouse white", (.72, .70, .66), .7), k.m("lighthouse red", (.42, .035, .03), .7)
    for i in range(6):
        z = 5.2 + i * 1.9; a, b = 1.75 - i * .13, 1.75 - (i + 1) * .13; k.lathe("tower", [(a, 0), (b, 1.9)], red if i % 2 == 0 else white, (26, 62, z))
    k.lathe("gallery", [(0, 0), (1.5, 0), (1.5, .16), (.8, .16), (.8, 1.5), (0, 2.3)], k.m("lamp room", (.05, .05, .055), .4, emit=(1, .75, .4) if tod in ("EVENING", "NIGHT") else None, strength=3 if tod in ("EVENING", "NIGHT") else 0), (26, 62, 16.6))


def rooftop(k, tod, detail=""):
    night = tod in ("NIGHT", "EVENING"); sky(k, tod, .5)
    conc = k.tex("concrete", (.27, .26, .245), (.37, .355, .33), 1.3, .92, bump=.2); k.box("roof", (0, 0, -.1), (16, 13, .2), conc, 0)
    for x, y, sx, sy in ((0, 5.4, 16, .22), (-8, 0, .22, 13), (8, 0, .22, 13)):
        k.box("parapet", (x, y, .5), (sx, sy, 1.0), k.tex("limewash", (.60, .56, .48), (.52, .48, .40), 1.5, .95, bump=.15), .02)
    k.lathe("tank", [(0, 0), (.8, 0), (.82, 1.3), (.6, 1.55), (.25, 1.6), (.25, 1.7), (0, 1.7)], k.m("tank", (.03, .03, .032), .6), (5.2, 3.6, .4)); plant(k, -5.5, 4.6); plant(k, -4.8, 4.8, .8)
    line = [(-6.5, 2.8, 2.0), (-2.5, 4.4, 2.0)]; k.tube("line", line, .006, k.m("cord", (.02, .02, .02), .6))
    for i, c in enumerate(((.5, .07, .04), (.10, .25, .36), (.6, .52, .36))):
        t = .2 + i * .28; k.cloth("washing", (-6.5 + 4 * t, 2.8 + 1.6 * t, .85), .8, 1.12, k.tex(f"wash{i}", c, tuple(q * 1.2 for q in c), 9, .9), 3, .03, .38)
    for i in range(34):
        x, y = k.rng.uniform(-42, 42), k.rng.uniform(13, 70); h = k.rng.uniform(4, 15); building(k, x, y, k.rng.uniform(5, 9), k.rng.uniform(5, 9), h, int(k.rng.choice([-1, 1])), None, None, night)
        for _ in range(4 if night else 0):
            k.box("lit", (x + k.rng.uniform(-2, 2), y - 4.52, k.rng.uniform(1, h - 1) - 3), (.8, .05, 1), k.m(f"lit{int(k.rng.integers(3))}", (.2, .15, .08), .5, emit=(1, .7, .35), strength=2.4), 0)
    for o in k.col.objects:
        if o.location.y > 10 and not o.parent:
            o.location.z -= 5


def temple(k, tod, detail=""):
    sky(k, tod, .4)
    st = k.tex("granite blocks", (.27, .24, .20), (.37, .335, .28), 2.2, .9, bump=.45); ground(k, k.tiles("flagstones", (.33, .30, .26), (.29, .26, .225), (.12, .11, .095), .9, .8))
    for s in (-1, 1):
        for y in np.arange(2.5, 13, 2.6):
            x = s * 3.4
            k.box("base", (x, y, .22), (.86, .86, .44), st, .03); k.box("shaft", (x, y, 1.6), (.52, .52, 2.4), st, .05); k.box("block", (x, y, 1.6), (.60, .60, .42), st, .04)
            k.box("capital", (x, y, 2.95), (.82, .82, .3), st, .05); k.box("bracket", (x, y, 3.2), (1.4, .5, .22), st, .06)
            k.lathe("diya", [(0, 0), (.05, .005), (.065, .035)], k.m("clay", (.38, .16, .08), .8), (x - s * .30, y - .30, .44), 14)
            if tod in ("NIGHT", "EVENING"):
                k.lathe("flame", [(0, 0), (.011, .015), (0, .05)], k.m("flame", (1, .5, .1), .5, emit=(1, .45, .10), strength=40), (x - s * .30, y - .30, .475), 8); k.light("POINT", (x - s * .30, y - .32, .56), 14, (1, .52, .18), .03)
        k.box("beam", (s * 3.4, 7.7, 3.5), (.9, 13, .4), st, .04); k.box("roof slab", (s * 4.6, 7.7, 3.82), (3.6, 13.4, .24), st, .03)
    cols = [(.55, .28, .10), (.16, .32, .36), (.58, .42, .14), (.45, .12, .09), (.52, .48, .40)]
    for i in range(7):                                       # gopuram tiers
        w, z = 8.2 - i * .92, 4.6 + (i - 1) * 1.45 if i else 2.3
        hh = 4.6 if i == 0 else 1.45
        k.box("tier", (0, 19, z + (0 if i == 0 else .72)), (w, 4.2 - i * .4, hh), st if i == 0 else k.tex(f"tier{i}", cols[i % 5], tuple(c * .75 for c in cols[i % 5]), 3, .85, bump=.3), .06)
        if i:
            for x in np.linspace(-w / 2 + .35, w / 2 - .35, max(3, 11 - i)):
                c = cols[int(k.rng.integers(5))]; k.lathe("figure", [(0, 0), (.17, .03), (.20, .3), (.11, .62), (.13, .75), (.08, .95), (0, 1.05)], k.m(f"fig{c}", c, .8), (x, 19 - 2.15 + i * .2, z), 10)
            k.box("ledge", (0, 19, z), (w + .3, 4.5 - i * .4, .14), k.m("trim", (.50, .48, .43), .8), .03)
    k.box("gate", (0, 16.88, 1.9), (2.4, .1, 3.8), k.wood("temple door", (.07, .03, .012), (.15, .07, .03)), .02)
    for x in np.linspace(-1.2, 1.2, 4):
        k.lathe("kalasam", [(0, 0), (.16, .05), (.20, .22), (.07, .42), (.03, .7), (0, .8)], k.m("gold", (.75, .47, .10), .25, 1), (x, 19, 13.3), 16)


def studio(k, tod, detail=""):
    b = k.tex("backdrop", (.13, .15, .18), (.17, .19, .22), 1, .95)
    ys = [(-9, 0), (3.2, 0), (4.0, .1), (4.7, .45), (5.1, 1.1), (5.3, 2), (5.4, 7)]
    v = [(x, y, z) for y, z in ys for x in (-12, 12)]
    k.add("cyclorama", v, [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(ys) - 1)], b, smooth=True)


def corridor(k, tod, detail=""):
    y1, h = room(k, tod, ((.42, .43, .38), (.36, .37, .33)), "tile", w=3.4, d=14, windows=(), curtain=None, ceiling_fan=False)
    for y in (1.5, 4.5, 7.5):
        for s in (-1, 1):
            k.box("door", (s * 1.68, y, 1.05), (.05, .95, 2.1), k.wood(), .01); k.box("frame", (s * 1.685, y, 1.08), (.04, 1.13, 2.2), k.m("skirting", (.36, .30, .23), .5), .01)
        k.box("ceiling panel", (0, y - 1.5, h - .01), (.3, 1.1, .03), k.m("panel", (.9, .9, .9), .5, emit=(.95, .97, 1), strength=4), .003); k.light("AREA", (0, y - 1.5, h - .05), 32, (.95, .97, 1), .3, (0, y - 1.5, 0), size_y=1.1)


BUILDERS = {"living_room": living_room, "bedroom": bedroom, "kitchen": kitchen, "office": office, "police_station": police_station, "hospital": hospital, "cafe": cafe, "corridor": corridor, "street": street, "village": village, "forest": forest, "park": nature, "field": field, "beach": beach, "rooftop": rooftop, "temple": temple, "studio": studio}
LOCATIONS = {k: (BUILDERS[k], CATALOG[k][1], CATALOG[k][2]) for k in CATALOG}


def backdrop(k, path: str, interior: bool):
    """Curved background plate made from the owner's own artwork."""
    img = bpy.data.images.load(path); ratio = img.size[0] / max(1, img.size[1])
    m = bpy.data.materials.new("artwork"); m.use_nodes = True; nt = m.node_tree; N, L = nt.nodes, nt.links
    for n in list(N):
        if n.type == "BSDF_PRINCIPLED":
            N.remove(n)
    tx = N.new("ShaderNodeTexImage"); tx.image = img; e = N.new("ShaderNodeEmission"); L.new(tx.outputs[0], e.inputs[0]); L.new(e.outputs[0], N["Material Output"].inputs[0])
    w = 22.0; h = w / ratio
    ob = k.plane("artwork plate", (0, 9, h / 2 - h * .30), (w, h), m, (math.pi / 2, 0, 0))
    uv = ob.data.uv_layers.new(name="UVMap")
    for i, c in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[i].uv = c
    return ob
