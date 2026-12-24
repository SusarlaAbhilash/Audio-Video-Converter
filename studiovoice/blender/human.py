"""Builds rigged, animated Blender characters from numpy geometry."""
from __future__ import annotations

import math

import bpy
import numpy as np
from mathutils import Matrix

from . import body as B
from .shading import cel, fabric, hair_material, mat, principled, skin_material

# Visemes as combinations of the CC0 facial-action targets. Jaw opening is "mouth-open".
VISEMES = {
    "REST": {}, "PP": {"mouth-compression": .75, "mouth-pursing": .10}, "FF": {"mouth-open": .10, "mouth-upward-retraction": .30, "mouth-elevation": .25},
    "TH": {"mouth-open": .24, "mouth-part-later": .35}, "DD": {"mouth-open": .22, "mouth-part-later": .40, "mouth-retraction": .12},
    "KK": {"mouth-open": .30, "mouth-part-later": .30}, "CH": {"mouth-open": .22, "mouth-protusion": .55, "mouth-part-later": .3},
    "SS": {"mouth-open": .10, "mouth-retraction": .40, "mouth-part-later": .45}, "NN": {"mouth-open": .20, "mouth-part-later": .35},
    "RR": {"mouth-open": .25, "mouth-pursing": .25, "mouth-protusion": .2}, "AA": {"mouth-open": .50, "mouth-part-later": .30},
    "EE": {"mouth-open": .26, "mouth-retraction": .50, "mouth-part-later": .3}, "II": {"mouth-open": .20, "mouth-retraction": .60, "mouth-part-later": .35},
    "OO": {"mouth-open": .36, "mouth-pursing": .55, "mouth-protusion": .35}, "UU": {"mouth-open": .24, "mouth-pursing": .85, "mouth-protusion": .55},
}
EMOTIONS = {
    "neutral": {}, "happy": {"mouth-corner-puller": .55, "eye-left-slit": .18, "eye-right-slit": .18},
    "laugh": {"mouth-corner-puller": .9, "mouth-open": .45, "eye-left-slit": .45, "eye-right-slit": .45},
    "sad": {"eyebrows-left-inner-up": .85, "eyebrows-right-inner-up": .85, "mouth-depression": .55, "eye-left-slit": .2, "eye-right-slit": .2},
    "cry": {"eyebrows-left-inner-up": 1, "eyebrows-right-inner-up": 1, "mouth-depression": .8, "eye-left-slit": .5, "eye-right-slit": .5, "mouth-open": .15},
    "angry": {"eyebrows-left-down": .95, "eyebrows-right-down": .95, "nose-compression": .35, "mouth-compression": .25, "eye-left-slit": .2, "eye-right-slit": .2},
    "fear": {"eyebrows-left-up": .7, "eyebrows-right-up": .7, "eyebrows-left-inner-up": .6, "eyebrows-right-inner-up": .6, "eye-left-opened-up": .7, "eye-right-opened-up": .7, "mouth-open": .12},
    "surprise": {"eyebrows-left-up": 1, "eyebrows-right-up": 1, "eye-left-opened-up": .8, "eye-right-opened-up": .8, "mouth-open": .28},
    "disgust": {"nose-compression": .8, "nose-left-elevation": .6, "nose-right-elevation": .6, "eyebrows-left-down": .4, "eyebrows-right-down": .4},
    "thoughtful": {"eyebrows-left-inner-up": .25, "eyebrows-right-down": .25, "eye-left-slit": .15, "eye-right-slit": .15},
}
BLINK = {"eye-left-closure": 1.0, "eye-right-closure": 1.0}
SMOOTH = "smooth"


def new_mesh(name, verts, faces, uvs=None, collection=None):
    me = bpy.data.meshes.new(name)
    clean = [tuple(int(i) for i in f if 0 <= i < 65535) for f in faces]
    me.from_pydata(np.asarray(verts, float).tolist(), [], clean)
    if uvs is not None:
        layer = me.uv_layers.new(name="UVMap")
        layer.data.foreach_set("uv", np.concatenate([u[[k for k, i in enumerate(f) if 0 <= i < 65535]] for u, f in zip(uvs, faces)]).astype(np.float32).ravel())
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
    me.update()
    ob = bpy.data.objects.new(name, me)
    (collection or bpy.context.scene.collection).objects.link(ob)
    return ob


def fcurve(ob, path, index=0):
    if not ob.animation_data:
        ob.animation_data_create()
    if not ob.animation_data.action:
        ob.animation_data.action = bpy.data.actions.new(ob.name)
    return ob.animation_data.action.fcurve_ensure_for_datablock(ob, path, index=index)


def write_curve(fc, values, start=1):
    values = np.asarray(values, float)
    n = len(values)
    fc.keyframe_points.clear()
    fc.keyframe_points.add(n)
    co = np.empty(2 * n); co[0::2] = np.arange(start, start + n); co[1::2] = values
    fc.keyframe_points.foreach_set("co", co)
    fc.keyframe_points.foreach_set("interpolation", np.full(n, 1, np.int32))       # linear between sampled frames
    fc.update()


class Actor:
    """A character: body mesh with shape keys, eyes, hair, clothes and a CMU-named armature."""

    def __init__(self, spec: dict, look: str = "realistic"):
        self.spec, self.look, self.name = spec, look, spec["name"]
        self.body = b = B.Body(spec)
        self.collection = bpy.data.collections.new(self.name)
        bpy.context.scene.collection.children.link(self.collection)
        self.parts = []
        self._armature()
        clothes = B.outfit(b, spec.get("outfit", "shirt"))
        self._skin(B.covered_faces(b, clothes))
        self._eyes()
        self._clothes(clothes)
        self._hair()

    # -- construction --------------------------------------------------------------------------
    def _armature(self):
        data = bpy.data.armatures.new(self.name + " rig")
        self.rig = bpy.data.objects.new(self.name + " rig", data)
        self.collection.objects.link(self.rig)
        self.rig.hide_render = True
        bpy.context.view_layer.objects.active = self.rig
        bpy.ops.object.mode_set(mode="EDIT")
        for bone, (head, tail) in zip(self.body.d["bones"], self.body.joints):
            e = data.edit_bones.new(bone["name"])
            e.head = head
            e.tail = tail if np.linalg.norm(np.subtract(tail, head)) > .004 else np.add(head, (0, 0, .02))
            if bone["parent"]:
                e.parent = data.edit_bones[bone["parent"]]
        bpy.ops.object.mode_set(mode="OBJECT")
        self.rest = {bn.name: np.array(bn.matrix_local.to_3x3()) for bn in data.bones}

    def _bind(self, ob, ids):
        w = self.body.d["weights"][ids]
        for j, bone in enumerate(self.body.d["bones"]):
            col = w[:, j]
            nz = np.nonzero(col > .002)[0]
            if len(nz):
                vg = ob.vertex_groups.new(name=bone["name"])
                for q in np.unique(np.round(col[nz], 2)):
                    vg.add(nz[np.round(col[nz], 2) == q].tolist(), float(q), "REPLACE")
        ob.parent = self.rig
        m = ob.modifiers.new("rig", "ARMATURE"); m.object = self.rig
        self.parts.append(ob)

    def _skin(self, hidden):
        b, d = self.body, self.body.d
        gid = d["groups"]
        order = [("body", 0), ("helper-tongue", 1), ("helper-upper-teeth", 2), ("helper-lower-teeth", 2)]
        faces, fuv, midx = [], [], []
        for g, m in order:
            sel = b.group == gid[g]
            f, u = b.faces[sel], d["face_uv"][sel].astype(int)
            if g == "body":
                f, u = f[~hidden], u[~hidden]
            faces.append(f); fuv.append(u); midx.append(np.full(len(f), m))
        faces, fuv, midx = np.concatenate(faces), np.concatenate(fuv), np.concatenate(midx)
        ids = np.unique(faces[faces != 65535])
        remap = np.full(65536, 65535, np.int64); remap[ids] = np.arange(len(ids))
        ob = new_mesh(self.name + " skin", b.v[ids], remap[faces], d["uvs"][fuv], self.collection)
        self.skin = ob
        tone = self.spec.get("skin_rgb") or B.SKIN_TONES.get(self.spec.get("skin", "wheatish"), B.SKIN_TONES["wheatish"])
        age = self.spec.get("age", 30)
        beard = {"beard": .55, "stubble": .32}.get(self.spec.get("facial_hair"), 0)
        ob.data.materials.append(skin_material(self.name, tone, age, self.spec["gender"], beard, b, self.look,
                                              self.spec.get("hair_rgb", (.012, .008, .006))))
        ob.data.materials.append(cel("tongue", (.55, .16, .15)) if self.look == "2d" else mat("tongue", (.42, .10, .09), .45))
        ob.data.materials.append(cel("teeth", (.95, .93, .88)) if self.look == "2d" else mat("teeth", (.78, .73, .62), .22))
        at = ob.data.attributes.new("scalp", "FLOAT", "POINT"); at.data.foreach_set("value", B.scalp_weight(b)[ids])
        ob.data.polygons.foreach_set("material_index", midx.astype(np.int32)); ob.data.update()
        ob.shape_key_add(name="Basis")
        keys = {**{"v_" + k: v for k, v in VISEMES.items() if v}, **{"e_" + k: v for k, v in EMOTIONS.items() if v}, "blink": BLINK}
        self.keys = {}
        base = b.v[ids]
        for name, combo in keys.items():
            delta = b.expression_delta({"expr/" + k: v for k, v in combo.items()})[ids]
            kb = ob.shape_key_add(name=name, from_mix=False); kb.value = 0; kb.slider_max = 1.5
            kb.data.foreach_set("co", (base + delta).astype(np.float32).ravel())
            self.keys[name] = kb
        self._bind(ob, ids)
        sub = ob.modifiers.new("smooth", "SUBSURF"); sub.levels = 0; sub.render_levels = 1

    def _eyes(self):
        self.eyes = {}
        for side, (c, r) in self.body.eye.items():
            me = bpy.data.meshes.new(f"{self.name} eye {side}")
            import bmesh
            bm = bmesh.new(); bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=28, radius=r * .985)
            for f in bm.faces:
                f.smooth = True
            bm.to_mesh(me); bm.free()
            ob = bpy.data.objects.new(me.name, me); self.collection.objects.link(ob)
            ob.data.materials.append(self._eye_material(r))
            ob.parent = self.rig; ob.parent_type = "BONE"; ob.parent_bone = "Head"
            # Bone parenting is relative to the bone tail; undo it so the eye sits in the socket.
            bone = self.rig.data.bones["Head"]
            ob.matrix_parent_inverse = (bone.matrix_local @ Matrix.Translation((0, bone.length, 0))).inverted()
            ob.location = c
            self.eyes[side] = ob

    def _eye_material(self, r):
        m = bpy.data.materials.new(self.name + " eye"); m.use_nodes = True
        nt = m.node_tree; N, L = nt.nodes, nt.links
        tc = N.new("ShaderNodeTexCoord"); sep = N.new("ShaderNodeSeparateXYZ"); L.new(tc.outputs["Object"], sep.inputs[0])
        comb = N.new("ShaderNodeCombineXYZ"); L.new(sep.outputs[0], comb.inputs[0]); L.new(sep.outputs[2], comb.inputs[1])
        ln = N.new("ShaderNodeVectorMath"); ln.operation = "LENGTH"; L.new(comb.outputs[0], ln.inputs[0])
        front = N.new("ShaderNodeMath"); front.operation = "LESS_THAN"; front.inputs[1].default_value = 0; L.new(sep.outputs[1], front.inputs[0])
        ramp = N.new("ShaderNodeValToRGB"); mr = N.new("ShaderNodeMapRange"); mr.inputs[2].default_value = r
        L.new(ln.outputs["Value"], mr.inputs[0]); L.new(mr.outputs[0], ramp.inputs[0])
        iris = {"brown": (.060, .024, .010), "black": (.018, .009, .006), "hazel": (.12, .07, .02), "green": (.05, .10, .04), "blue": (.05, .12, .24)}[self.spec.get("eyes", "brown")]
        el = ramp.color_ramp.elements
        el[0].position, el[0].color = 0, (.002, .002, .002, 1)
        el[1].position, el[1].color = 1, (.62, .52, .47, 1)
        for p, c in ((.165, (.002, .002, .002)), (.185, tuple(x * 1.9 for x in iris)), (.33, iris), (.405, tuple(x * .3 for x in iris)), (.45, (.70, .66, .62)), (.75, (.68, .62, .58))):
            e = el.new(p); e.color = (*c, 1)
        mix = N.new("ShaderNodeMix"); mix.data_type = "RGBA"; L.new(front.outputs[0], mix.inputs[0])
        mix.inputs[6].default_value = (.6, .5, .46, 1); L.new(ramp.outputs[0], mix.inputs[7])
        if self.look == "2d":
            em = N.new("ShaderNodeEmission"); L.new(mix.outputs[2], em.inputs[0]); L.new(em.outputs[0], N["Material Output"].inputs[0]); em.inputs[1].default_value = 1.2
            return m
        p = principled(m); L.new(mix.outputs[2], p.inputs["Base Color"])
        p.inputs["Roughness"].default_value = .12; p.inputs["Coat Weight"].default_value = 1; p.inputs["Coat Roughness"].default_value = .02
        return m

    def _clothes(self, clothes):
        s = self.spec
        colors = {"top": s.get("top_rgb", (.10, .17, .30)), "bottom": s.get("bottom_rgb", (.05, .055, .07)),
                  "accent": s.get("accent_rgb", (.55, .50, .42)), "shoes": s.get("shoe_rgb", (.03, .022, .018)),
                  "button": (.6, .58, .52)}
        for g in clothes:
            ob = new_mesh(f"{self.name} {g['kind']}", g["verts"], g["faces"], collection=self.collection)
            weave = {"shirt": "cotton", "tshirt": "jersey", "jacket": "wool", "trousers": "twill", "shoes": "leather",
                     "blouse": "silk", "skirt": "silk", "pallu": "silk", "kurta_skirt": "cotton", "lungi": "cotton", "leggings": "jersey", "collar": "cotton", "placket": "cotton", "buttons": "leather"}[g["kind"]]
            m = cel(ob.name, colors[g["slot"]]) if self.look == "2d" else fabric(ob.name, colors[g["slot"]], weave,
                border=s.get("accent_rgb") if weave == "silk" and g["kind"] != "blouse" else None)
            ob.data.materials.append(m)
            self._bind(ob, g["ids"])
            if g["kind"] == "buttons":
                continue
            sub = ob.modifiers.new("smooth", "SUBSURF"); sub.levels = 0; sub.render_levels = 1 if g["kind"] in ("shoes", "collar", "placket") else 2
            sol = ob.modifiers.new("cloth", "SOLIDIFY"); sol.thickness = .0035 if g["kind"] != "collar" else .0025; sol.offset = 1

    def _hair(self):
        s = self.spec
        seed = B.seed_of("hair", s.get("id", self.name))
        female = s["gender"] == "female"
        style = s.get("hair", "braid" if female else "short")
        age = s.get("age", 30)
        grey = s.get("grey", max(0, min(1, (age - 42) / 30)))
        if style != "bald":
            strands, radius = B.hair(self.body, style, 11000 if self.look != "2d" else 9000, seed)
            self._curves("hair", strands, radius[0] * (1 if self.look != "2d" else 2.2), grey)
        n = 900 if female else 1300
        self._curves("brows", B.face_strands(self.body, "brows", n, seed + 1), .00021 if self.look != "2d" else .0004, grey * .6)
        fh = s.get("facial_hair", "none")
        if fh in ("moustache", "beard"):
            self._curves("moustache", B.face_strands(self.body, "moustache", 1500, seed + 2), .00015, grey)
        if fh in ("beard", "stubble"):
            self._curves(fh, B.face_strands(self.body, fh, 6500, seed + 3), .00013, grey)

    def _curves(self, name, strands, radius, grey):
        n, k, _ = strands.shape
        cu = bpy.data.hair_curves.new(f"{self.name} {name}")
        cu.add_curves([k] * n)
        cu.attributes["position"].data.foreach_set("vector", strands.astype(np.float32).ravel())
        rad = cu.attributes.get("radius") or cu.attributes.new("radius", "FLOAT", "POINT")
        taper = np.tile(np.linspace(1, .25, k), n) * radius
        rad.data.foreach_set("value", taper.astype(np.float32))
        cu.materials.append(hair_material(f"{self.name} {name}", self.spec.get("hair_rgb", (.012, .008, .006)), grey, self.look))
        ob = bpy.data.objects.new(cu.name, cu); self.collection.objects.link(ob)
        ob.parent = self.rig; ob.parent_type = "BONE"; ob.parent_bone = "Head"
        bone = self.rig.data.bones["Head"]
        ob.matrix_parent_inverse = (bone.matrix_local @ Matrix.Translation((0, bone.length, 0))).inverted()

    # -- performance ---------------------------------------------------------------------------
    def perform(self, act: dict, seconds: float, fps: int, hold: int = 1):
        """Body motion, eyeline, visemes, emotion and blinks. hold=2 animates "on twos" for the 2D look."""
        F = int(math.ceil(seconds * fps)) + 1
        m = B.retarget(self.body, act.get("clip", "idle"), seconds, fps, act.get("seed", 0), act.get("speed", 1.0),
                       act.get("face", 0.0), act.get("position", (0, 0)), act.get("path"), act.get("look"))
        pick = (np.arange(F) // hold) * hold
        G = m["global"][pick]; hips = m["hips"][pick]
        self.motion = m
        z0 = m["floor"] = act.get("floor", 0.0)
        for bone in self.body.d["bones"]:
            n, p = bone["name"], bone["parent"]
            i = m["order"][n]
            pose = G[:, i] @ self.rest[n]
            if p:
                parent = G[:, m["order"][p]] @ self.rest[p]
                local = np.transpose(parent @ (self.rest[p].T @ self.rest[n]), (0, 2, 1)) @ pose
            else:
                local = self.rest[n].T[None] @ pose
            q = B.matrix_to_quat(local)
            for f in range(1, F):
                if (q[f] * q[f - 1]).sum() < 0:
                    q[f] = -q[f]
            self.rig.pose.bones[n].rotation_mode = "QUATERNION"
            for c in range(4):
                write_curve(fcurve(self.rig, f'pose.bones["{n}"].rotation_quaternion', c), q[:, c])
        rest_hip = np.asarray(self.body.joints[m["order"]["Hips"]][0])
        world = hips + [0, 0, z0]
        local = (world - rest_hip) @ self.rest["Hips"]
        for c in range(3):
            write_curve(fcurve(self.rig, 'pose.bones["Hips"].location', c), local[:, c])
        self._face(act, F, fps, pick, seconds)
        return m

    def head_at(self, frame, height=0.0):
        """World position of the point between the eyes (used by camera framing)."""
        m = self.motion; i = m["order"]["Head"]
        frame = min(frame, len(m["bones"]) - 1)
        eye = (self.body.eye["l"][0] + self.body.eye["r"][0]) / 2 + np.array([0, .03, height])
        rest = np.asarray(self.body.joints[i][0])
        return m["bones"][frame, i] + [0, 0, m.get("floor", 0)] + m["global"][frame, i] @ (eye - rest)

    def _face(self, act, F, fps, pick, seconds):
        key = self.skin.data.shape_keys
        tracks = {k: np.zeros(F) for k in self.keys}
        t = np.arange(F) / fps
        for cue in act.get("visemes") or []:                # [start, end, viseme, strength]
            k = "v_" + cue[2]
            if k not in tracks:
                continue
            a, z, s = cue[0], cue[1], cue[3] if len(cue) > 3 else 1.0
            lead, tail = .055, .070                          # co-articulation: mouths move before the sound
            env = np.clip(np.minimum((t - (a - lead)) / lead, ((z + tail * .4) - t) / tail), 0, 1)
            env = env * env * (3 - 2 * env) * s
            tracks[k] = np.maximum(tracks[k], env)
        total = sum(v for k, v in tracks.items() if k.startswith("v_"))
        over = np.maximum(total, 1)
        for k in tracks:
            if k.startswith("v_"):
                tracks[k] = tracks[k] / over
        talking = np.clip(np.convolve(np.clip(total, 0, 1), np.ones(9) / 9, "full")[4:4 + F] * 1.5, 0, 1)
        emo, amount = act.get("emotion", "neutral"), float(act.get("intensity", .7))
        if "e_" + emo in tracks:
            ease = np.clip(t / .45 + .55, 0, 1)
            tracks["e_" + emo] = amount * ease * (1 - .35 * talking) * (1 + .06 * np.sin(t * 1.7))
        if talking.any():                                    # brows accent stressed syllables
            tracks["e_surprise"] = np.maximum(tracks.get("e_surprise", 0), .13 * talking * (np.sin(t * 2.3 + act.get("seed", 0)) > .4))
        rng = np.random.default_rng(B.seed_of(self.name, act.get("seed", 0), "blink"))
        at = rng.uniform(.4, 2.2)
        while at < seconds:
            env = np.clip(1 - np.abs(t - at - .07) / .085, 0, 1)
            tracks["blink"] = np.maximum(tracks["blink"], env); at += rng.uniform(1.8, 4.8)
        for k, v in tracks.items():
            if v.max() > 1e-4:
                write_curve(fcurve(key, f'key_blocks["{k}"].value'), v[pick])
        # Eyes: hold the eyeline with small saccades.
        yaw, pitch, cur = np.zeros(F), np.zeros(F), [0., 0.]
        nxt = 0.0
        for f in range(F):
            if t[f] >= nxt:
                cur = [rng.normal(0, .045), rng.normal(0, .028)]; nxt = t[f] + rng.uniform(.5, 1.9)
            yaw[f], pitch[f] = cur
        for eye in self.eyes.values():
            write_curve(fcurve(eye, "rotation_euler", 2), (yaw + act.get("eye_yaw", 0))[pick])
            write_curve(fcurve(eye, "rotation_euler", 0), (pitch + act.get("eye_pitch", 0))[pick])
