"""Physically based and cel materials."""
from __future__ import annotations

import bpy

from .body import ASSETS


def principled(m):
    return next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def mat(name, rgb, rough=.6, metal=0.0, emit=None, strength=0.0, alpha=1.0, transmission=0.0, coat=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    m.diffuse_color = (*rgb, 1)
    p = principled(m)
    p.inputs["Base Color"].default_value = (*rgb, 1); p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metal; p.inputs["Alpha"].default_value = alpha
    p.inputs["Transmission Weight"].default_value = transmission; p.inputs["Coat Weight"].default_value = coat
    if emit:
        p.inputs["Emission Color"].default_value = (*emit, 1); p.inputs["Emission Strength"].default_value = strength
    return m


def noise_mix(m, a, b, scale=6.0, detail=6, socket="Base Color", lo=.35, hi=.65, stretch=None, bump=0.0, bump_scale=None, distortion=0.0):
    """Blend two colours with object-space noise and optionally add matching bump."""
    nt = m.node_tree; N, L = nt.nodes, nt.links
    tc = N.new("ShaderNodeTexCoord"); src = tc.outputs["Object"]
    if stretch:
        mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = stretch; L.new(src, mp.inputs[0]); src = mp.outputs[0]
    nz = N.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = scale; nz.inputs["Detail"].default_value = detail
    nz.inputs["Distortion"].default_value = distortion; L.new(src, nz.inputs["Vector"])
    r = N.new("ShaderNodeValToRGB"); r.color_ramp.elements[0].position, r.color_ramp.elements[1].position = lo, hi
    r.color_ramp.elements[0].color, r.color_ramp.elements[1].color = (*a, 1), (*b, 1)
    L.new(nz.outputs[0], r.inputs[0]); L.new(r.outputs[0], principled(m).inputs[socket])
    if bump:
        add_bump(m, bump_scale or scale * 4, bump, stretch)
    return r


def add_bump(m, scale, strength, stretch=None, kind="noise", distance=.01):
    nt = m.node_tree; N, L = nt.nodes, nt.links
    tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping"); L.new(tc.outputs["Object"], mp.inputs[0])
    if stretch:
        mp.inputs["Scale"].default_value = stretch
    if kind == "noise":
        t = N.new("ShaderNodeTexNoise"); t.inputs["Detail"].default_value = 8
    elif kind == "voronoi":
        t = N.new("ShaderNodeTexVoronoi")
    else:
        t = N.new("ShaderNodeTexWave"); t.wave_type = "BANDS"; t.bands_direction = "DIAGONAL"; t.inputs["Distortion"].default_value = 1
    t.inputs["Scale"].default_value = scale; L.new(mp.outputs[0], t.inputs["Vector"])
    b = N.new("ShaderNodeBump"); b.inputs["Strength"].default_value = strength; b.inputs["Distance"].default_value = distance
    L.new(t.outputs[0], b.inputs["Height"])
    p = principled(m); prev = p.inputs["Normal"].links
    if prev:
        L.new(prev[0].from_socket, b.inputs["Normal"])
    L.new(b.outputs[0], p.inputs["Normal"])
    return b


def cel(name, rgb, shadow=.52, lift=1.0):
    """Two-tone ink-and-paint shader: noise-free, so the 2D look renders at very low sample counts."""
    m = bpy.data.materials.new(name); m.use_nodes = True
    m.diffuse_color = (*rgb, 1)
    nt = m.node_tree; N, L = nt.nodes, nt.links
    N.remove(principled(m))
    geo = N.new("ShaderNodeNewGeometry"); dot = N.new("ShaderNodeVectorMath"); dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = (-.45, -.62, .64); L.new(geo.outputs["Normal"], dot.inputs[0])
    r = N.new("ShaderNodeValToRGB"); r.color_ramp.interpolation = "CONSTANT"
    c = [min(1, x * lift) for x in rgb]
    r.color_ramp.elements[0].color = (c[0] * shadow * .86, c[1] * shadow * .84, min(1, c[2] * shadow * 1.18), 1)
    r.color_ramp.elements[1].position, r.color_ramp.elements[1].color = .12, (*c, 1)
    e = N.new("ShaderNodeEmission"); L.new(dot.outputs["Value"], r.inputs[0]); L.new(r.outputs[0], e.inputs[0])
    L.new(e.outputs[0], N["Material Output"].inputs[0])
    m["cel"] = True
    return m


def image(name):
    path = str(ASSETS / "human" / name)
    img = bpy.data.images.load(path, check_existing=True); img.colorspace_settings.name = "Non-Color"
    return img


def skin_material(name, tone, age, gender, beard, body, look, hair_rgb=(.012, .008, .006)):
    lips = {"female": (.36, .085, .080), "male": (.30, .12, .10)}[gender if gender in ("female", "male") else "male"]
    lips = tuple(l * .45 + t * .62 * (1.25 if i == 0 else .72) for i, (l, t) in enumerate(zip(lips, tone)))
    if look == "2d":
        m = cel(name + " skin", tuple(min(1, x * 1.55) for x in tone), shadow=.66)
        nt = m.node_tree; N, L = nt.nodes, nt.links
        tx = N.new("ShaderNodeTexImage"); tx.image = image("mpfb_lips.jpg")
        mix = N.new("ShaderNodeMix"); mix.data_type = "RGBA"
        em = next(n for n in N if n.type == "EMISSION"); src = em.inputs[0].links[0].from_socket
        L.new(tx.outputs[0], mix.inputs[0]); L.new(src, mix.inputs[6]); mix.inputs[7].default_value = (*(min(1, x * 1.6) for x in lips), 1); at = N.new("ShaderNodeAttribute"); at.attribute_name = "scalp"
        mix2 = N.new("ShaderNodeMix"); mix2.data_type = "RGBA"; L.new(at.outputs["Fac"], mix2.inputs[0]); L.new(mix.outputs[2], mix2.inputs[6])
        mix2.inputs[7].default_value = (*(max(.03, h * 2.2) for h in hair_rgb), 1); L.new(mix2.outputs[2], em.inputs[0])
        return m
    m = bpy.data.materials.new(name + " skin"); m.use_nodes = True
    nt = m.node_tree; N, L = nt.nodes, nt.links; p = principled(m)
    p.inputs["Subsurface Weight"].default_value = .22; p.inputs["Subsurface Scale"].default_value = .012
    p.inputs["Subsurface Radius"].default_value = (1.0, .32, .16)
    p.inputs["Specular IOR Level"].default_value = .42
    tc = N.new("ShaderNodeTexCoord")
    n1 = N.new("ShaderNodeTexNoise"); n1.inputs["Scale"].default_value = 13; n1.inputs["Detail"].default_value = 5; L.new(tc.outputs["Object"], n1.inputs["Vector"])
    ramp = N.new("ShaderNodeValToRGB"); L.new(n1.outputs[0], ramp.inputs[0])
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = .3, .72
    ramp.color_ramp.elements[0].color = (tone[0] * .90, tone[1] * .84, tone[2] * .80, 1); ramp.color_ramp.elements[1].color = (min(1, tone[0] * 1.08), tone[1] * 1.05, tone[2] * 1.02, 1)
    color = ramp.outputs[0]

    def layer(col, fac_socket, rgb):
        mix = N.new("ShaderNodeMix"); mix.data_type = "RGBA"; L.new(fac_socket, mix.inputs[0]); L.new(col, mix.inputs[6]); mix.inputs[7].default_value = (*rgb, 1)
        return mix.outputs[2]

    def blob(center, radius, amount):
        d = N.new("ShaderNodeVectorMath"); d.operation = "DISTANCE"; L.new(tc.outputs["Object"], d.inputs[0]); d.inputs[1].default_value = center
        mr = N.new("ShaderNodeMapRange"); mr.interpolation_type = "SMOOTHERSTEP"; L.new(d.outputs["Value"], mr.inputs[0])
        mr.inputs[1].default_value, mr.inputs[2].default_value, mr.inputs[3].default_value, mr.inputs[4].default_value = 0, radius, amount, 0
        return mr.outputs[0]
    for side in "lr":                                       # cheek flush and the darker skin around the eyes
        ex, ey, ez = body.eye[side][0]
        color = layer(color, blob((ex * 1.35, ey, ez - .038), .034, .30), (min(1, tone[0] * 1.12), tone[1] * .78, tone[2] * .72))
        color = layer(color, blob((ex, ey - .006, ez - .004), .025, .42), (tone[0] * .60, tone[1] * .52, tone[2] * .52))
    if beard:
        sep = N.new("ShaderNodeSeparateXYZ"); L.new(tc.outputs["Object"], sep.inputs[0])
        ez = body.eye["l"][0][2]
        mr = N.new("ShaderNodeMapRange"); L.new(sep.outputs[2], mr.inputs[0]); mr.interpolation_type = "SMOOTHSTEP"
        mr.inputs[1].default_value, mr.inputs[2].default_value, mr.inputs[3].default_value, mr.inputs[4].default_value = ez - .085, ez - .045, beard, 0
        mr2 = N.new("ShaderNodeMapRange"); L.new(sep.outputs[2], mr2.inputs[0]); mr2.interpolation_type = "SMOOTHSTEP"
        mr2.inputs[1].default_value, mr2.inputs[2].default_value = ez - .150, ez - .125
        mul = N.new("ShaderNodeMath"); mul.operation = "MULTIPLY"; L.new(mr.outputs[0], mul.inputs[0]); L.new(mr2.outputs[0], mul.inputs[1])
        color = layer(color, mul.outputs[0], (tone[0] * .40, tone[1] * .38, tone[2] * .40))
    tx = N.new("ShaderNodeTexImage"); tx.image = image("mpfb_lips.jpg")
    color = layer(color, tx.outputs[0], lips)
    at = N.new("ShaderNodeAttribute"); at.attribute_name = "scalp"
    color = layer(color, at.outputs["Fac"], tuple(h * .8 + t * .10 for h, t in zip(hair_rgb, tone)))
    L.new(color, p.inputs["Base Color"])
    rr = N.new("ShaderNodeMapRange"); L.new(tx.outputs[0], rr.inputs[0]); rr.inputs[3].default_value, rr.inputs[4].default_value = .50, .34
    L.new(rr.outputs[0], p.inputs["Roughness"])
    add_bump(m, 950, .10, kind="voronoi", distance=.0006)   # pores
    add_bump(m, 60, .10 + max(0, age - 35) * .010, stretch=(1, 1, 2.2), distance=.0022)
    return m


def fabric(name, rgb, weave, border=None):
    rough = {"silk": .50, "leather": .34, "wool": .92, "jersey": .88}.get(weave, .80)
    m = mat(name, rgb, rough)
    p = principled(m)
    noise_mix(m, tuple(c * .80 for c in rgb), tuple(min(1, c * 1.14) for c in rgb), scale=5, detail=8)
    p.inputs["Sheen Weight"].default_value = {"wool": .35, "silk": .15, "leather": 0}.get(weave, .12)
    if weave == "leather":
        p.inputs["Coat Weight"].default_value = .35
        return m
    add_bump(m, 7, .42 if weave != "silk" else .60, stretch=(1.6, 1.6, .55), distance=.022)         # folds
    add_bump(m, 520 if weave != "twill" else 300, .10, kind="wave", distance=.0008)                  # weave
    if "skirt" in name or "lungi" in name:                  # hanging pleats
        add_bump(m, 9, .30, stretch=(1, .25, .04), kind="wave", distance=.022)
        for n in m.node_tree.nodes:
            if n.type == "TEX_WAVE" and n.inputs["Scale"].default_value == 9:
                n.bands_direction = "X"; n.inputs["Distortion"].default_value = 2.5; n.inputs["Detail Scale"].default_value = .6
    if border:                                              # woven gold border for silk
        nt = m.node_tree; N, L = nt.nodes, nt.links
        src = p.inputs["Base Color"].links[0].from_socket
        tc = N.new("ShaderNodeTexCoord"); sep = N.new("ShaderNodeSeparateXYZ"); L.new(tc.outputs["Object"], sep.inputs[0])
        lt = N.new("ShaderNodeMath"); lt.operation = "LESS_THAN"; lt.inputs[1].default_value = .17; L.new(sep.outputs[2], lt.inputs[0])
        mix = N.new("ShaderNodeMix"); mix.data_type = "RGBA"; L.new(lt.outputs[0], mix.inputs[0]); L.new(src, mix.inputs[6]); mix.inputs[7].default_value = (*border, 1)
        L.new(mix.outputs[2], p.inputs["Base Color"])
    return m


def hair_material(name, rgb, grey, look):
    if look == "2d":
        return cel(name, tuple(max(.03, c * 2.2) * (1 - grey) + .6 * grey for c in rgb), shadow=.5)
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; N, L = nt.nodes, nt.links
    N.remove(principled(m))
    h = N.new("ShaderNodeBsdfHairPrincipled"); h.parametrization = "COLOR"
    h.inputs["Roughness"].default_value = .32; h.inputs["Radial Roughness"].default_value = .42; h.inputs["Random Roughness"].default_value = .25
    info = N.new("ShaderNodeHairInfo") if hasattr(bpy.types, "ShaderNodeHairInfo") else N.new("ShaderNodeObjectInfo")
    ramp = N.new("ShaderNodeValToRGB"); ramp.color_ramp.interpolation = "LINEAR"
    ramp.color_ramp.elements[0].color = (*(c * .8 for c in rgb), 1); ramp.color_ramp.elements[1].color = (*(c * 1.6 + .003 for c in rgb), 1)
    if grey > .02:
        e = ramp.color_ramp.elements.new(max(.01, 1 - grey)); e.color = (.42, .40, .37, 1); ramp.color_ramp.elements[-1].color = (.58, .56, .52, 1)
        ramp.color_ramp.interpolation = "CONSTANT"
    L.new(info.outputs["Random"], ramp.inputs[0]); L.new(ramp.outputs[0], h.inputs["Color"])
    L.new(h.outputs[0], N["Material Output"].inputs[0])
    return m
