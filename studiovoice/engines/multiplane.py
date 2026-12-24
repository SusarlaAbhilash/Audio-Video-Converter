"""Conventional Cinema 2.5D: the owner's artwork on a multiplane camera.

Background, characters and atmosphere sit at different depths and move with true parallax. Characters
without uploaded art are acted by the built-in 3D cast on a transparent layer, lip-sync included. The
16:9 window is placed inside the full artwork so that taller or wider formats uncover more of the
original painting. If the artwork has nothing more to show, the job is refused, never stretched.
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

VERSION = 2


class ArtworkError(ValueError):
    retryable = False


def read(path):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise ArtworkError("That artwork could not be read. Upload a PNG, JPEG or WebP image.")
    if im.dtype != np.uint8:
        im = (im / 257).astype(np.uint8)
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    return im


def cutout(path) -> np.ndarray:
    """RGBA character layer from a transparent picture, or from one on a plain, even background."""
    im = read(path)
    if im.shape[2] == 4 and im[..., 3].min() < 250:
        rgba = im
    else:
        im = im[..., :3]; k = min(1, 900 / max(im.shape[:2])); s = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA); h, w = s.shape[:2]
        lab = cv2.cvtColor(cv2.GaussianBlur(s, (0, 0), 1).astype(np.float32) / 255, cv2.COLOR_BGR2Lab); m = max(2, w // 60)
        rim = np.concatenate([lab[:m].reshape(-1, 3), lab[:int(h * .7), :m].reshape(-1, 3), lab[:int(h * .7), -m:].reshape(-1, 3)]); tone = np.median(rim, 0)
        if (np.linalg.norm(rim - tone, axis=1) < 11).mean() < .93:
            raise ArtworkError("That character picture has a busy background, so the figure cannot be separated cleanly. Upload a PNG with a clear background, or remove the picture to use the built-in 3D character.")
        near = (np.linalg.norm(lab - tone, axis=2) < 13).astype(np.uint8); _, comp = cv2.connectedComponents(near, connectivity=4)      # only plain areas that touch the edge are background
        edge = np.unique(np.concatenate([comp[0], comp[:, 0], comp[:, -1]])); a = np.where(np.isin(comp, edge[edge > 0]), 0, 255).astype(np.uint8)
        a = cv2.GaussianBlur(cv2.erode(a, np.ones((3, 3))), (0, 0), 1.0); rgba = np.dstack([im, cv2.resize(a, (im.shape[1], im.shape[0]), interpolation=cv2.INTER_LINEAR)])
    ys, xs = np.nonzero(rgba[..., 3] > 40)
    if len(ys) < 100:
        raise ArtworkError("No figure could be found in that character picture. Upload a PNG with a clear background.")
    return rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def cropped(im) -> bool:
    """True for a bust or waist-up picture: the body runs off the bottom edge instead of standing on two feet."""
    row = im[-max(2, im.shape[0] // 60):, :, 3] > 40; return row.any(0).mean() > .5


def window(aw, ah, aspect) -> tuple[float, float, float]:
    """16:9 window width inside the artwork plus the requested gate's size in artwork pixels."""
    gw, gh = (aspect * 9 / 16, 1.0) if aspect >= 16 / 9 else (1.0, 16 / 9 / aspect) if aspect >= 1.2 else (aspect * 9 / 16, 1.0)     # relative to 16:9 width/height
    room = 1.10                                             # overscan for camera movement
    w169 = min(aw / (max(gw, 1) * room), ah * 16 / 9 / (max(gh, 1) * room)); return w169, w169 * gw, w169 * 9 / 16 * gh


def frames(spec: dict, folder: Path, resolve, on_frame=lambda d, t: None, cancelled=lambda: False) -> int:
    folder.mkdir(parents=True, exist_ok=True); W, H, fps = spec["width"], spec["height"], spec["fps"]; total = max(1, round(spec["seconds"] * fps)); shot = spec["shot"]
    if not spec.get("artwork_key"):
        raise ArtworkError("2.5D needs background artwork for this scene. Upload it on the storyboard, or switch the look to 3D or 2D.")
    bg = read(resolve(spec["artwork_key"]))[..., :3]; ah, aw = bg.shape[:2]; w169, gw, gh = window(aw, ah, spec["aspect"])
    if gw < W * .42:
        raise ArtworkError(f"The artwork is too small for {W}×{H}: this format would enlarge it {W / gw:.1f}×. Use artwork at least {int(W * .6 * aw / gw)} px wide or a lower resolution.")
    zoom = {"establishing": 1.0, "wide": 1.0, "full": 1.03, "medium_full": 1.10, "medium": 1.18, "medium_close": 1.30, "close_up": 1.45, "extreme_close": 1.65}[shot.get("size", "wide")]
    people = [(c, cutout(resolve(c["figure_key"]))) for c in spec["cast"] if c.get("figure_key")]; subj = next((i for i, (c, _) in enumerate(people) if c["name"] == shot.get("subject")), 0)
    size169 = H if spec["aspect"] >= 16 / 9 else W * 9 / 16; tall = {"wide": .62, "establishing": .5, "full": .84, "medium_full": 1.05, "medium": 1.35, "medium_close": 1.75, "close_up": 2.3, "extreme_close": 3.1}[shot.get("size", "wide")] * size169
    layers = []
    for i, (c, im) in enumerate(people):
        bust = cropped(im); want = max(tall * .45, H * .66) if bust else tall; k = want / im.shape[0]; im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LANCZOS4)
        a = cv2.GaussianBlur(im[..., 3], (0, 0), .7); prem = (im[..., :3].astype(np.uint16) * a[..., None] // 255).astype(np.uint8); layers.append((c, np.dstack([prem, a]), bust))
    if shot.get("size") in ("close_up", "medium_close", "extreme_close") and layers:
        layers = [layers[subj]]
    rng = np.random.default_rng(spec["shot"].get("seed", 1)); motes = rng.uniform(0, 1, (46, 4)); rain = rng.uniform(0, 1, (420, 3)); blur = {"close_up": 7, "medium_close": 5, "medium": 2.5, "extreme_close": 9}.get(shot.get("size"), 0) * H / 720
    if blur:
        bg = cv2.GaussianBlur(bg, (0, 0), blur * gw / W)
    yy, xx = np.mgrid[0:H, 0:W]; vig = np.clip(1.05 - .42 * (((xx / W - .5) * 1.5) ** 2 + ((yy / H - .5) * 1.5) ** 2), 0, 1); vig = cv2.merge([(vig * 255).astype(np.uint8)] * 3); move = shot.get("move", "static")
    acted = Path(spec["actors_dir"]) if spec.get("actors_dir") else None; bright = spec.get("time") in ("DAY", "MORNING")
    todo = [x - 1 for x in spec["frames"]] if spec.get("frames") else range(total)
    for f in todo:
        out = folder / f"f{f + 1:06d}.png"
        if out.exists():
            continue
        if cancelled():
            from .blender3d import Cancelled
            raise Cancelled()
        t = f / fps; e = f / max(1, total - 1); e = e * e * (3 - 2 * e); z = zoom * (1 + .07 * (e if move == "push_in" else 1 - e if move == "pull_out" else .15 * e)); px = {"track_right": e - .5, "pan_right": e - .5, "track_left": .5 - e, "pan_left": .5 - e, "orbit": e - .5}.get(move, .18 * (e - .5)); py = {"crane_up": .5 - e, "crane_down": e - .5, "tilt_up": .5 - e}.get(move, 0)
        cw, ch = gw / z, gh / z; cx = aw / 2 + px * w169 * .07; cy = ah / 2 + py * w169 * .05; cx = np.clip(cx, cw / 2, aw - cw / 2); cy = np.clip(cy, ch / 2, ah - ch / 2); s = W / cw
        fr = cv2.warpAffine(bg, np.float32([[s, 0, W / 2 - cx * s], [0, s, H / 2 - cy * s]]), (W, H), flags=cv2.INTER_AREA if s < .7 else cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        if acted:
            L = cv2.imread(str(acted / out.name), cv2.IMREAD_UNCHANGED); a = L[..., 3:]; fr = cv2.add(cv2.multiply(fr, cv2.merge([255 - L[..., 3]] * 3), scale=1 / 255), (L[..., :3].astype(np.uint16) * a // 255).astype(np.uint8))
        for i, (c, im, bust) in enumerate(layers):
            h, w = im.shape[:2]; n = len(layers); depth = 1.8; talk = any(a - .05 <= t <= b + .1 for a, b, v, k in c["act"].get("visemes", [])); br = 1 + .0045 * math.sin(t * 1.7 + i) + (.004 * math.sin(t * 11) if talk else 0)
            sway = .004 * math.sin(t * .8 + i * 2) + (.007 * math.sin(t * 3.1 + i) if talk else 0); x = W * (.5 + (i - (n - 1) / 2) * min(.42, 1.1 / max(1, n))) - px * W * .07 * depth; zz = 1 + (z / zoom - 1) * depth; sc = br * zz; foot = H + 6 if bust else H * .97 if h * zz < H * .9 else H * .09 + h * sc; ca, sa = math.cos(sway) * sc, math.sin(sway) * sc
            M = np.float32([[ca, sa, x - (w / 2 * ca + h * sa)], [-sa, ca, foot - (-w / 2 * sa + h * ca)]]); L = cv2.warpAffine(im, M, (W, H), flags=cv2.INTER_LINEAR); al = cv2.merge([255 - L[..., 3]] * 3); fr = cv2.add(cv2.multiply(fr, al, scale=1 / 255), L[..., :3])
        if spec.get("weather") == "rain":
            ov = np.zeros_like(fr)
            for a, b, d in rain:
                y = ((b + t * (1.6 + d)) % 1.1) * H; x0 = a * W; cv2.line(ov, (int(x0), int(y)), (int(x0 - 4 * H / 720), int(y + (18 + 30 * d) * H / 720)), (150, 140, 130), max(1, int(H / 900)), cv2.LINE_AA)
            fr = cv2.add(fr, cv2.convertScaleAbs(ov, alpha=.55))
        else:
            ov = np.zeros((H // 2, W // 2, 3), np.uint8)
            for a, b, d, q in motes:
                cv2.circle(ov, (int((a + .02 * math.sin(t * .5 + q * 9) + t * .006) % 1 * W / 2), int((b - t * .012 * (1 + d)) % 1 * H / 2)), max(1, int(d * 2.2 * H / 1080)), (16, 22, 26) if bright else (56, 76, 88), -1, cv2.LINE_AA)
            fr = cv2.add(fr, cv2.resize(cv2.GaussianBlur(ov, (0, 0), 1.6), (W, H)))
        cv2.imwrite(str(out), cv2.multiply(fr, vig, scale=1 / 255), [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if f % 12 == 0:
            on_frame(f + 1, total)
    on_frame(total, total); return total
