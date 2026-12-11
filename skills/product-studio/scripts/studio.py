# /// script
# requires-python = ">=3.11"
# dependencies = ["embreex", "numpy", "opencv-python-headless", "pillow", "scipy", "trimesh"]
# ///
"""Turns a photo of a product on a white background into studio shots and animations.

  uv run studio.py measure shot.json   photo with a grid, the cutout and the fitted 3D model drawn over it
  uv run studio.py still shot.json     one picture per theme
  uv run studio.py animate shot.json   one looping WebP per theme

--draft renders small and rough, for checking. All settings of shot.json are explained in SKILL.md.

The product is never warped. The photo is projected onto the 3D model, the model moves as a solid body and is seen
through the same camera again. So every move needs a model, without one only the light can change.
"""
import argparse
import base64
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
import trimesh
from embreex.mesh_construction import TriangleMesh
from embreex.rtcore_scene import EmbreeScene
from PIL import Image, ImageColor, ImageOps
from scipy.optimize import least_squares
from scipy.spatial import ConvexHull, cKDTree

UNITS = 1000                # all photo coordinates are in pixels of the upright photo scaled to this width
OVERSAMPLE = 2              # the product is rendered this much larger, for smooth edges
GRAIN = 1.2                 # 8-bit steps, film grain that hides the banding in dark gradients
WEBP_QUALITY = 92           # below ~90 the encoder turns dark gradients into visible blocks
THEMES = {
    'light': dict(edge=(.56, .55, .54), pool=(.46, .42, .37), key=.022, rim=.025, shadow=.85, glow=1.0),
    'dark': dict(edge=(.006, .006, .007), pool=(.075, .072, .07), key=.018, rim=.06, shadow=.95, glow=1.4),
}
DEFAULTS = {
    'out': '.', 'name': 'hero', 'themes': ['light', 'dark'], 'level': 0, 'fill': .68, 'retouch': [],
    'exposure': 1, 'saturation': 1, 'black': 0, 'softbox': 1, 'rolloff': None, 'adjust': {},
    'model': None, 'skip': [], 'points': [], 'lights': [], 'pose': {}, 'animation': {},
    'still_width': 2400, 'animation_width': 1600, 'aspect': 1.6,
}


def to_linear(c):
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)


def blur(img, sigma):
    return cv2.GaussianBlur(img, (0, 0), max(sigma, .01))


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def bell(x, sigma):
    return np.exp(-(x / sigma) ** 2 / 2).astype(np.float32)


def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def read_shot(path):
    path = Path(path).resolve()
    given = json.loads(path.read_text())
    unknown = set(given) - set(DEFAULTS) - {'photo'}
    if unknown or 'photo' not in given:
        sys.exit(f'{path.name}: ' + (f'unknown settings {sorted(unknown)}' if unknown else '"photo" is missing'))
    shot = DEFAULTS | given
    shot['photo'], shot['out'] = path.parent / Path(shot['photo']).expanduser(), path.parent / Path(shot['out']).expanduser()
    if isinstance(shot['model'], str):
        shot['model'] = path.parent / Path(shot['model']).expanduser()
    for key in ('photo', 'model'):
        if isinstance(shot[key], Path) and not shot[key].exists():
            sys.exit(f'{key} not found: {shot[key]}')
    return shot


# --- photo ---------------------------------------------------------------------------------------------------------

class Photo:
    """The upright photo in linear light, white balanced on its background, and the outline of the product."""

    def __init__(self, shot):
        with tempfile.TemporaryDirectory() as tmp:
            png, mask = Path(tmp) / 'photo.png', Path(tmp) / 'mask.png'
            # phones shoot in Display P3, the web is sRGB
            subprocess.run(['sips', '-s', 'format', 'png', '-m', '/System/Library/ColorSync/Profiles/sRGB Profile.icc', shot['photo'], '--out', png],
                           check=True, stdout=subprocess.DEVNULL)
            subprocess.run(['swift', Path(__file__).parent / 'cutout.swift', shot['photo'], mask], check=True)
            img = Image.open(png)
            focal = img.getexif().get_ifd(0x8769).get(0xA405)  # 35 mm equivalent
            rgb = np.array(ImageOps.exif_transpose(img).convert('RGB'))
            found = np.array(Image.open(mask).convert('L'))
        h, w = rgb.shape[:2]
        assert found.shape == (h, w), 'the photo and its mask are rotated differently'
        self.scale = w / UNITS
        self.height = h / self.scale
        self.focal = focal * np.hypot(UNITS, self.height) / 43.27 if focal else None
        small = cv2.resize(rgb, (UNITS, round(self.height)), interpolation=cv2.INTER_AREA)
        self.soft = self.cut_out(small, cv2.resize(found, small.shape[1::-1], interpolation=cv2.INTER_AREA) > 127)
        self.mask = (self.soft > .5).astype(np.uint8)
        self.outline = max(cv2.findContours(self.mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=len)[:, 0].astype(float)

        if self.outline.min() < 2 or (self.outline > [UNITS - 3, self.height - 3]).any():
            print('WARNING: the product touches the edge of the photo, something may be cut off')

        spots = np.zeros((h, w), np.uint8)
        for x, y, radius in shot['retouch']:
            cv2.circle(spots, (round(x * self.scale), round(y * self.scale)), round(radius * self.scale), 255, -1)
        if spots.any():
            rgb = cv2.inpaint(rgb, spots, 5, cv2.INPAINT_TELEA)
        self.preview = small
        self.rgb = to_linear(rgb.astype(np.float32) / 255)
        around = cv2.dilate(self.mask, np.ones((3, 3)), iterations=60) == 0
        paper = to_linear(small[around if around.any() else self.mask == 0].astype(np.float32) / 255)
        self.white = np.median(paper, 0)
        if self.white.min() < .12 or self.white.min() / self.white.max() < .6:
            print('WARNING: the background is not white. Colours may be off, reshoot on white paper if you can')
        self.rgb *= .85 / self.white

    @staticmethod
    def cut_out(img, found):
        """The system cutout tends to lose parts in the shade, so it is completed by colour against the plain background."""
        if not found.any():
            sys.exit('no product found in the photo')
        hull = cv2.fillPoly(np.zeros(found.shape, np.uint8), [cv2.convexHull(np.argwhere(found)[:, ::-1].astype(np.int32))], 1)
        kernel = np.ones((3, 3), np.uint8)
        guess = np.where(cv2.dilate(hull, kernel, iterations=60) > 0, cv2.GC_PR_BGD, cv2.GC_BGD).astype(np.uint8)
        frame = np.concatenate([img[:20].reshape(-1, 3), img[:, :20].reshape(-1, 3), img[:, -20:].reshape(-1, 3)])
        # a shadow is darker paper of the same hue, everything else that far from the paper belongs to the product
        ratio = img / np.maximum(np.median(frame, 0), 1)
        unlike_paper = (ratio.max(-1) < .3) | (np.ptp(ratio, axis=-1) > .3)
        guess[(hull > 0) | unlike_paper] = cv2.GC_PR_FGD
        guess[cv2.erode(found.astype(np.uint8), kernel, iterations=8) > 0] = cv2.GC_FGD
        cv2.setRNGSeed(0)
        cv2.grabCut(img, guess, None, np.zeros((1, 65)), np.zeros((1, 65)), 6, cv2.GC_INIT_WITH_MASK)
        count, labels, stats, _ = cv2.connectedComponentsWithStats((guess % 2).astype(np.uint8))
        biggest = labels == 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])
        return blur(biggest.astype(np.float32), 2.5)


# --- 3D model ------------------------------------------------------------------------------------------------------

class Solid:
    """All parts of the model in one ray tracing scene. z is up, z = 0 is the table."""

    def __init__(self, source, skip=()):
        self.leds = []
        self.guessed = isinstance(source, dict)
        parts = {name: mesh for name, mesh in self.read(source).items() if name not in skip}
        if not parts:
            sys.exit(f'no 3D parts in {source}')
        # LEDs are the only thing on top of the parts that 3d-enclosure keeps apart from them
        for i, led in enumerate(self.leds):
            size = led['size']
            box = trimesh.creation.box(size)
            box.apply_translation([0, 0, size[2] / 2])
            box.apply_transform(trimesh.transformations.rotation_matrix(np.radians(led['turn']), [0, 0, 1]))
            box.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], led['dir']) if not np.allclose(led['dir'], [0, 0, 1]) else np.eye(4))
            box.apply_translation(led['at'])
            parts[f'led{i}'] = box
        self.names = list(parts)
        self.meshes = parts
        self.triangles = np.concatenate([m.triangles for m in parts.values()]).astype(np.float64)
        lift = self.triangles[..., 2].min()
        if abs(lift) > .01:
            print(f'the model starts at z = {lift:.2f}, moved onto the table. Use z = 0 for the table in "points"')
            self.triangles[..., 2] -= lift
            for led in self.leds:
                led['at'] = led['at'] - [0, 0, lift]
        self.lift = lift
        self.part = np.concatenate([np.full(len(m.faces), i) for i, m in enumerate(parts.values())])
        self.normals = np.concatenate([m.face_normals for m in parts.values()])
        points = self.triangles.reshape(-1, 3)
        self.hull = points[ConvexHull(points).vertices]
        self.center = (points.min(0) + points.max(0)) / 2
        self.size = np.ptp(points, 0).max()
        feet = points[points[:, 2] < .01 * self.size][:, :2]
        self.feet = feet[ConvexHull(feet).vertices] if len(feet) > 2 else feet
        self.middle = np.append((self.feet.min(0) + self.feet.max(0)) / 2, 0)
        self.build()

    def build(self):
        self.scene = EmbreeScene()
        self.embree = TriangleMesh(self.scene, self.triangles.astype(np.float32))

    def snap_leds(self, cam, lights):
        """Real LEDs sit a bit off their place in the model. Moves each one to where the photo shows it."""
        for light in lights:
            led = self.leds[light['led']]
            top = led['at'] + led['dir'] * led['size'][2]
            ray = cam.rays(np.array(light['px'], float))
            off = cam.position + ray * ((top - cam.position) @ led['dir'] / (ray @ led['dir'])) - top
            if np.linalg.norm(off) > max(led['size'][:2]):
                sys.exit(f'LED {light["led"]} is {np.linalg.norm(off):.1f} mm away from its place in the model, is it the right one?')
            led['at'] = led['at'] + off
            self.triangles[self.part == self.names.index(f'led{light["led"]}')] += off
        self.build()

    def read(self, source):
        if isinstance(source, dict):        # a guessed shape
            (shape, value), = source.items()
            if shape == 'revolve':          # outline as [radius, height] from the bottom to the top
                return {'guess': trimesh.creation.revolve(np.array(value, float), sections=180)}
            if shape == 'box':              # width, depth, height
                return {'guess': trimesh.creation.box(value, trimesh.transformations.translation_matrix([0, 0, value[2] / 2]))}
            sys.exit(f'unknown guessed shape "{shape}", use "revolve" or "box"')
        if source.suffix == '.js':          # preview-data.js of the 3d-enclosure skill
            text = source.read_text()
            model = json.loads(text[text.index('{'):text.rindex('}') + 1])
            self.leds = [dict(at=np.array(l['at'], float), dir=np.array(l.get('dir', [0, 0, 1]), float),
                              turn=l.get('turn', 0), size=l.get('size', [5, 5, 1.6])) for l in model.get('leds', [])]
            return {p['name']: trimesh.load(io.BytesIO(base64.b64decode(p['stl'])), file_type='stl') for p in model['parts']}
        files = sorted(source.glob('*.stl')) if source.is_dir() else [source]
        return {f.stem: trimesh.load(f, force='mesh') for f in files}

    def trace(self, origin, rays):
        """Distance, triangle (-1 = nothing) for rays of the shape (n, 3)."""
        origins = np.array(np.broadcast_to(origin, rays.shape), np.float32)
        hit = self.scene.run(origins, np.array(rays, np.float32), query='INTERSECT', output=True)
        return hit['tfar'], hit['primID']

    def from_below(self, start, rot, move):
        """Straight up from points below the moved model."""
        return self.trace((start - move) @ rot, np.broadcast_to(np.array([0., 0, 1]) @ rot, start.shape))


class Camera:
    """Pinhole camera that took the photo. Where it stands (azimuth, elevation, distance), where it looks, focal length."""

    def __init__(self, p, solid, height):
        log_f, log_dist, azimuth, elevation, pan, tilt, roll = p
        self.f = np.exp(log_f)
        self.middle = np.array([UNITS / 2, height / 2])
        out = np.array([np.cos(elevation) * np.cos(azimuth), np.cos(elevation) * np.sin(azimuth), np.sin(elevation)])
        self.position = solid.center + out * np.exp(log_dist)
        right = np.array([-np.sin(azimuth), np.cos(azimuth), 0])
        look = np.stack([right, np.cross(-out, right), -out])
        self.axes = cv2.Rodrigues(np.array([0, 0, roll]))[0] @ cv2.Rodrigues(np.array([tilt, pan, 0.]))[0] @ look
        self.right, self.front = right, unit(np.array([out[0], out[1], 0]))

    def project(self, points):
        q = (points - self.position) @ self.axes.T
        return q[..., :2] / q[..., 2:] * self.f + self.middle

    def rays(self, xy):
        d = np.concatenate([(xy - self.middle) / self.f, np.ones(xy.shape[:-1] + (1,))], -1) @ self.axes
        return unit(d)


def fit_camera(solid, outline, height, points, focal):
    """Finds the camera from the outline of the product and, if given, known points. Returns it with the error in units."""
    angles = np.radians(np.arange(0, 360, 5))
    directions = np.stack([np.cos(angles), np.sin(angles)])
    reach = (outline @ directions).max(0)   # how far the outline goes in every direction
    px = np.array([p['px'] for p in points], float).reshape(-1, 2)
    mm = np.array([solid.leds[p['led']]['at'] + solid.leds[p['led']]['dir'] * solid.leds[p['led']]['size'][2] if 'led' in p
                   else p['mm'] for p in points], float).reshape(-1, 3)
    middle = (outline.min(0) + outline.max(0)) / 2
    f0 = focal or 2 * UNITS

    def parts(p):
        cam = Camera(p, solid, height)
        return (cam.project(mm) - px), (cam.project(solid.hull) @ directions).max(0) - reach

    def errors(p):
        at, edge = parts(p)
        prior = (p[0] - np.log(f0)) / (.06 if focal else .5)  # zoom and distance look alike, so stay near the lens data
        return np.concatenate([at.ravel() * np.sqrt(len(angles) / max(len(points), 1) / 8), edge, [prior * 3, p[6] * 10]])

    best = None
    dist = f0 * np.ptp(solid.hull, 0).max() / np.ptp(outline, 0).max()
    pan, tilt = -(middle[0] - UNITS / 2) / f0, (middle[1] - height / 2) / f0
    for azimuth in np.radians(np.arange(-90, 270, 30)):
        for elevation in np.radians([15, 40, 65]):
            start = [np.log(f0), np.log(dist), azimuth, elevation, pan, tilt, 0]
            fit = least_squares(errors, start, loss='soft_l1', f_scale=3, max_nfev=60)
            if best is None or fit.cost < best.cost:
                best = fit
    at, edge = parts(best.x)
    return Camera(best.x, solid, height), np.linalg.norm(at, axis=-1), np.abs(edge)


# --- movement ------------------------------------------------------------------------------------------------------

def tipped(solid, out, tilt):
    """Solid motion x -> rot @ x + move: tipped over the edge of its footprint towards the direction `out`."""
    rot = cv2.Rodrigues(np.cross([0, 0, 1], out) * tilt)[0]
    edge = solid.middle + out * ((solid.feet - solid.middle[:2]) @ out[:2]).max()
    move = edge - rot @ edge
    move[2] -= (solid.hull @ rot.T + move)[:, 2].min()  # exactly onto the table, also with a rounded bottom
    return rot, move


def turned(solid, angle):
    rot = cv2.Rodrigues(np.array([0, 0, float(angle)]))[0]
    return rot, solid.middle - rot @ solid.middle


STAY = np.eye(3), np.zeros(3)


# --- studio --------------------------------------------------------------------------------------------------------

class Studio:
    def __init__(self, shot, photo, width, solid=None, cam=None):
        self.shot, self.solid, self.cam = shot, solid, cam
        self.size = width, round(width / shot['aspect'])
        # framing: level the photo, then fit the product into the canvas. All in the plane of the photo, so the perspective stays
        angle = -np.radians(shot['level'])
        if solid:
            foot, top = cam.project(np.stack([solid.center, solid.center + [0, 0, solid.size * .2]]))
            angle = np.arctan2(*(top - foot) * [1, -1])
        turn = np.array([[np.cos(angle), np.sin(angle)], [-np.sin(angle), np.cos(angle)]])
        leveled = photo.outline @ turn.T
        low, high = leveled.min(0), leveled.max(0)
        self.k = min(self.size[1] * shot['fill'] / (high - low)[1], self.size[0] * .62 / (high - low)[0])
        shift = np.array(self.size) * [.5, .51] - (low + high) / 2 * self.k
        self.to_canvas = np.column_stack([turn * self.k, shift])
        self.y, self.x = np.mgrid[:self.size[1], :self.size[0]].astype(np.float32)
        self.bottom = np.array([(low + high)[0] / 2, high[1]]) * self.k + shift
        self.extent = (high - low) * self.k

        # the part of the photo around the product, never larger than needed
        self.tk = min(photo.scale, self.k * OVERSAMPLE)
        margin = .06 * np.ptp(photo.outline, 0).max()
        self.corner = np.maximum(photo.outline.min(0) - margin, 0)
        self.span = np.minimum(photo.outline.max(0) + margin, [UNITS, photo.height]) - self.corner
        w, h = (self.span * self.tk).astype(int)
        u, v = np.meshgrid((np.arange(w) + .5) / self.tk, (np.arange(h) + .5) / self.tk)
        self.uv = np.stack([u, v], -1) + self.corner
        source = photo.rgb
        if self.tk < photo.scale * .6:
            source = cv2.resize(source, None, fx=self.tk / photo.scale, fy=self.tk / photo.scale, interpolation=cv2.INTER_AREA)
        k = source.shape[1] / UNITS
        maps = (self.uv * k - .5).astype(np.float32)
        self.photo = cv2.remap(source, maps[..., 0], maps[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        maps = (self.uv - .5).astype(np.float32)
        soft = cv2.remap(photo.soft, maps[..., 0], maps[..., 1], cv2.INTER_CUBIC)
        self.mask = smoothstep(.58, .74, soft)    # slightly inside of the outline, so no paper shows around the product
        # the paper also shines into the last pixels of the product, so those continue the colour further inside
        sure = smoothstep(.80, .92, soft)[..., None]
        inner = blur(self.photo * sure, 2.5 * self.tk) / np.maximum(blur(sure, 2.5 * self.tk), 1e-3)[..., None]
        self.photo = np.where(soft[..., None] > .3, self.photo * sure + inner * (1 - sure), self.photo)
        if solid:
            self.survey()
        self.place_lights()
        self.textures = {theme: self.relight(THEMES[theme]) for theme in shot['themes']}

    def survey(self):
        """For every pixel of the photo: which spot of the model it shows, and whether it shows it well."""
        shape = self.uv.shape[:2]
        rays = self.cam.rays(self.uv).reshape(-1, 3)
        t, triangle = self.solid.trace(self.cam.position, rays)
        hit = triangle >= 0
        self.spot = np.where(hit[:, None], self.cam.position + rays * t[:, None], 1e9).reshape(shape + (3,)).astype(np.float32)
        self.part = np.where(hit, self.solid.part[triangle], -1).reshape(shape)
        normal = np.where(hit[:, None], self.solid.normals[triangle], 0)
        facing = np.abs((normal * rays).sum(1)).reshape(shape)
        self.normal = normal.reshape(shape + (3,)).astype(np.float32)
        # edges in depth: the photo and the model never agree to the pixel there
        depth = np.where(hit, t, t[hit].max() * 2).reshape(shape).astype(np.float32)
        slope = self.solid.size * .012
        kernel = np.ones((3, 3), np.uint8)
        jump = cv2.dilate(depth, kernel) - cv2.erode(depth, kernel) > slope + .02 * self.solid.size / np.maximum(facing, .1) / self.tk
        jump = cv2.dilate(jump.astype(np.uint8), kernel, iterations=max(1, round(1.2 * self.tk)))
        # what is close behind something in front of it may still show that, so it needs a wider margin
        reach = round(3.5 * self.tk)
        in_front = cv2.erode(depth, np.ones((2 * reach + 1, 2 * reach + 1), np.uint8))
        step = np.median(depth[hit.reshape(shape)]) / self.cam.f / self.tk
        self.behind = depth - in_front > slope / 2 + 1.5 * reach * step / np.maximum(facing, .1)
        jump |= self.behind.astype(np.uint8)
        inside = cv2.erode((self.mask > .9).astype(np.uint8), kernel, iterations=max(1, round(1.2 * self.tk)))
        self.good = hit.reshape(shape) & (jump == 0) & (inside > 0) & (facing > .1)
        rows, cols = np.where(self.good)
        keep = slice(None, None, max(1, len(rows) // 250_000))
        self.good_uv = self.uv[rows, cols][keep]
        self.tree = cKDTree(self.features(self.spot[rows, cols][keep], self.normal[rows, cols][keep]))

    def features(self, spot, normal):
        # what a hidden spot most likely looks like: its neighbour at the same height that faces the same way.
        # Seams and layer lines run around a product, so they stay straight
        return np.concatenate([spot * [1, 1, 4], normal * .15 * self.solid.size], -1)

    def place_lights(self):
        self.lights = []
        for light in self.shot['lights']:
            px = np.array(light['px'], float)
            size = light.get('size')
            if self.solid:
                ray = self.cam.rays(px[None])
                t, triangle = self.solid.trace(self.cam.position, ray)
                if triangle[0] < 0:
                    sys.exit(f'the light at {light["px"]} is not on the model')
                name = self.solid.names[self.solid.part[triangle[0]]]
                if size is None and name.startswith('led'):
                    size = max(self.solid.leds[int(name[3:])]['size'][:2])
                at = self.cam.position + ray[0] * t[0]
                size = size or .05 * self.solid.size
                near = self.cam.f / np.linalg.norm(at - self.cam.position)
            else:
                at, size, near = px, size or .05 * self.span.max(), 1
            color = to_linear(np.array(ImageColor.getrgb(light.get('color', '#ffffff')), np.float32) / 255) + .02
            self.lights.append(dict(at=at, size=size, near=near, color=color))

    def relight(self, theme):
        shot, k = self.shot, self.tk
        exposure, saturation, black = (np.full(self.mask.shape, shot[n], np.float32) for n in ('exposure', 'saturation', 'black'))
        for name, change in shot['adjust'].items():
            if not self.solid or name not in self.solid.names:
                sys.exit(f'adjust: no part "{name}" in the model' + (f', it has {self.solid.names}' if self.solid else ''))
            here = self.part == self.solid.names.index(name)
            for layer, setting in ((exposure, 'exposure'), (saturation, 'saturation'), (black, 'black')):
                layer[here] = change.get(setting, shot[setting])
        exposure, saturation, black = (blur(i, .8 * k)[..., None] for i in (exposure, saturation, black))
        gray = self.photo.mean(2, keepdims=True)
        img = np.maximum(gray + (self.photo - gray) * saturation - black, 0) * exposure

        # softboxes that share the fine texture of the surface
        inside = np.clip(self.mask, 1e-4, 1)
        low = blur(gray[..., 0] * inside, 9 * k) / blur(inside, 9 * k)
        texture = 1 + (np.clip((gray[..., 0] + .0012) / (low + .0012), .25, 1.8) - 1) * smoothstep(.0008, .004, low)
        if self.solid:
            sideways, towards = self.normal @ self.cam.right, self.normal @ self.cam.front
            around = np.arctan2(sideways, towards)
            upright = np.sqrt(np.maximum(1 - self.normal[..., 2] ** 2, 0)) * (self.normal[..., 2] > -.5)
            light = theme['key'] * np.exp(-((around + .72) / .34) ** 2) + theme['rim'] * np.exp(-((around - 1.22) / .2) ** 2)
            light = blur((light * smoothstep(.6, .95, upright)).astype(np.float32), 2 * k)
        else:
            depth = cv2.distanceTransform((self.mask > .5).astype(np.uint8), cv2.DIST_L2, 5) / (self.span.max() * k)
            across = (self.uv[..., 0] - self.corner[0]) / self.span[0]
            light = theme['rim'] * np.exp(-depth / .02) * smoothstep(.55, .9, across)
        img = img + (light * texture * shot['softbox'])[..., None]
        # lit lights must outshine white surfaces, so those are toned down when there are any. Colours keep theirs
        rolloff = shot['rolloff'] if shot['rolloff'] is not None else 1.1 if self.lights else .15
        peak = img.max(-1, keepdims=True)
        colorful = smoothstep(.15, .6, (peak - img.min(-1, keepdims=True)) / np.maximum(peak, 1e-4))
        rolloff = rolloff + (min(rolloff, .15) - rolloff) * colorful
        return (img / (1 + rolloff * img)).astype(np.float32)

    def shine(self, texture, levels, glow):
        """Light of the product's own lights on its surface. Part of the texture, so it moves along."""
        spill, cores = 0, []
        on = [(l, v) for l, v in zip(self.lights, levels) if v > .003]
        for light, level in on:
            d = np.linalg.norm((self.spot if self.solid else self.uv) - light['at'], axis=-1) / light['size']
            spill = spill + level * light['color'] * (7 * bell(d, .76) + 2.2 * bell(d, 2.4))[..., None] / np.sqrt(len(on))
            cores.append((level * np.exp(-(d / .62) ** 6)[..., None].astype(np.float32), light['color'] * 1.1 + 1.2 * bell(d, .25)[..., None] + .03))
        out = texture * (1 + glow * spill)
        for core, color in cores:
            out = out * (1 - core) + core * color
        return out.astype(np.float32)

    def look(self, motion):
        """Where in the photo to find every pixel of the moved product, and how much of the pixel it covers."""
        rot, move = motion
        corners = cv2.transform(self.cam.project(self.solid.hull @ rot.T + move)[None], self.to_canvas)[0]
        low = np.maximum(np.floor(corners.min(0)) - 2, 0).astype(int)
        high = np.minimum(np.ceil(corners.max(0)) + 2, self.size).astype(int)
        w, h = (high - low) * OVERSAMPLE
        x, y = np.meshgrid((np.arange(w) + .5) / OVERSAMPLE + low[0], (np.arange(h) + .5) / OVERSAMPLE + low[1])
        back = cv2.invertAffineTransform(self.to_canvas)
        rays = self.cam.rays(np.stack([x, y], -1).reshape(-1, 2) @ back[:, :2].T + back[:, 2]) @ rot
        origin = rot.T @ (self.cam.position - move)
        t, triangle = self.solid.trace(origin, rays)
        hit = np.where(triangle >= 0)[0]
        spot = origin + rays[hit] * t[hit, None]
        uv = self.cam.project(spot)
        at = ((uv - self.corner) * self.tk).astype(int)
        inside = ((at >= 0) & (at < self.mask.shape[::-1])).all(1)
        at = np.where(inside[:, None], at, 0)
        seen = inside & self.good[at[:, 1], at[:, 0]]
        seen &= np.linalg.norm(self.spot[at[:, 1], at[:, 0]] - spot, axis=1) < .015 * self.solid.size
        lost = ~seen
        # what something else covered in the photo sits in its shade, so the filled part is darker
        away = lambda p: np.linalg.norm(p - self.cam.position, axis=1)
        covered = lost & inside & (self.behind[at[:, 1], at[:, 0]] | (away(self.spot[at[:, 1], at[:, 0]]) < away(spot) - .012 * self.solid.size))
        if lost.any():
            _, nearest = self.tree.query(self.features(spot[lost], self.solid.normals[triangle[hit[lost]]]), workers=-1)
            uv[lost] = self.good_uv[nearest]
        where = np.full((w * h, 2), -1e4, np.float32)
        where[hit] = (uv - self.corner) * self.tk - .5
        shade = np.ones(w * h, np.float32)
        shade[hit[covered]] = .3
        shade = blur(shade.reshape(h, w), OVERSAMPLE * self.k * 1.2)
        return low, high, where.reshape(h, w, 2), (triangle >= 0).reshape(h, w).astype(np.float32), shade

    def product(self, texture, seen):
        """The product on the canvas: premultiplied colour and coverage."""
        color, cover = np.zeros(self.size[::-1] + (3,), np.float32), np.zeros(self.size[::-1] + (1,), np.float32)
        if seen:
            low, high, where, hit, shade = seen
            part = cv2.remap(texture, where[..., 0], where[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) * (hit * shade)[..., None]
            box = slice(low[1], high[1]), slice(low[0], high[0])
            color[box] = cv2.resize(part, tuple(high - low), interpolation=cv2.INTER_AREA)
            cover[box] = cv2.resize(hit, tuple(high - low), interpolation=cv2.INTER_AREA)[..., None]
            return color, cover
        # from pixels of the texture to pixels of the canvas
        place = self.to_canvas @ np.array([[1 / self.tk, 0, self.corner[0]], [0, 1 / self.tk, self.corner[1]], [0, 0, 1]])
        big = place * OVERSAMPLE
        size = tuple(s * OVERSAMPLE for s in self.size)
        img = cv2.warpAffine(np.dstack([texture * self.mask[..., None], self.mask]), big, size, flags=cv2.INTER_LINEAR)
        img = cv2.resize(img, self.size, interpolation=cv2.INTER_AREA)
        return img[..., :3], img[..., 3:]

    def backdrop(self, theme):
        w, h = self.size
        pool = np.exp(-((self.x - self.bottom[0]) / (.352 * w)) ** 2 - ((self.y - self.bottom[1] + .2 * h) / (.336 * h)) ** 2)
        return np.float32(theme['edge']) + pool[..., None] * np.float32(theme['pool'])

    def shadow(self, motion, strength):
        if not self.solid:
            # ponytail: without a model the contact line is guessed from the lower outline. Guess a shape if it looks wrong
            _, cover = self.product(self.textures[self.shot['themes'][0]], None)
            w, h = self.extent
            low = smoothstep(self.bottom[1] - .35 * h, self.bottom[1], self.y)
            moved = lambda dx, dy: cv2.warpAffine(cover, np.float32([[1, 0, dx], [0, 1, dy]]), self.size)
            contact = blur(moved(0, .006 * h), .012 * h) * low
            near = blur(moved(.01 * w, .02 * h), .05 * h) * low
            far = np.exp(-((self.x - self.bottom[0] - .1 * w) / (.6 * w)) ** 2 - ((self.y - self.bottom[1] + .1 * h) / (.16 * h)) ** 2)
            return ((1 - strength * contact) * (1 - .5 * near) * (1 - .3 * far))[..., None]
        # a map of the table, seen from below: how far above it is the product
        rot, move = motion
        size, n = self.solid.size, 320
        reach = 1.8 * size
        g = (np.arange(n) + .5) / n * 2 * reach - reach
        table = np.stack(np.meshgrid(g, g), -1).reshape(-1, 2)
        start = np.column_stack([table + self.solid.middle[:2], np.full(len(table), -size)])
        t, triangle = self.solid.from_below(start, rot, move)
        gap = np.where(triangle >= 0, np.maximum(t - size, 0), 1e6).reshape(n, n)
        cover = (triangle >= 0).reshape(n, n).astype(np.float32)
        cell = 2 * reach / n
        contact = blur(np.exp(-gap / (.07 * size)).astype(np.float32), .012 * size / cell)
        dx, dy = self.cam.right[:2] * .2 * size / cell
        far = cv2.warpAffine(cover, np.float32([[1, 0, dx], [0, 1, dy]]), (n, n))
        dark = 1 - (1 - strength * contact) * (1 - .5 * blur(cover, .12 * size / cell)) * (1 - .35 * blur(far, .3 * size / cell))
        # and from the table onto the canvas
        small = self.size[0] // 2, self.size[1] // 2
        x, y = np.meshgrid((np.arange(small[0]) + .5) * self.size[0] / small[0], (np.arange(small[1]) + .5) * self.size[1] / small[1])
        back = cv2.invertAffineTransform(self.to_canvas)
        rays = self.cam.rays(np.stack([x, y], -1) @ back[:, :2].T + back[:, 2])
        t = -self.cam.position[2] / np.minimum(rays[..., 2], -1e-6)
        floor = (self.cam.position + rays * t[..., None] - self.solid.middle)[..., :2]
        at = ((floor + reach) / cell - .5).clip(-1e4, 1e4).astype(np.float32)
        dark = cv2.remap(dark.astype(np.float32), at[..., 0], at[..., 1], cv2.INTER_LINEAR, borderValue=0)
        return 1 - cv2.resize(dark, self.size, interpolation=cv2.INTER_LINEAR)[..., None]

    def render(self, motion=STAY, levels=None):
        """One picture per theme. `levels` is the brightness of every light, 0..1."""
        levels = np.ones(len(self.lights)) if levels is None else levels
        seen = self.look(motion) if self.solid else None
        pictures = {}
        for name, texture in self.textures.items():
            theme = THEMES[name]
            color, cover = self.product(self.shine(texture, levels, theme['glow']), seen)
            bloom = 0   # haze in the lens
            for light, level in zip(self.lights, levels):
                if level > .003:
                    at = self.cam.project(motion[0] @ light['at'] + motion[1]) if self.solid else light['at']
                    x, y = self.to_canvas @ np.append(at, 1)
                    d = np.hypot(self.x - x, (self.y - y) / .8) / (light['size'] * light['near'] * self.k)
                    haze = .45 * bell(d, .64) + .09 * bell(d, 1.7) + .015 * bell(d, 4.3)
                    bloom = bloom + theme['glow'] * level * light['color'] * haze[..., None] / np.sqrt(max((np.array(levels) > .003).sum(), 1))
            img = to_srgb(self.backdrop(theme) * self.shadow(motion, theme['shadow']) * (1 - cover) + color + bloom)
            grain = np.random.default_rng(0).normal(0, GRAIN / 255, img.shape[:2])[..., None]
            pictures[name] = Image.fromarray((np.clip(img + grain, 0, 1) * 255 + .5).astype(np.uint8))
        return pictures

    def lowest(self, out):
        """Only the light that is on the side the product leans to."""
        levels = np.zeros(len(self.lights))
        if len(levels):
            levels[np.argmax([(l['at'] - self.solid.middle) @ out for l in self.lights])] = 1
        return levels


# --- commands ------------------------------------------------------------------------------------------------------

def prepare(shot):
    photo = Photo(shot)
    if shot['model'] is None:
        return photo, None, None, None
    solid = Solid(shot['model'], shot['skip'])
    named = [light for light in shot['lights'] if 'led' in light]
    for p in named + shot['points']:
        if 'led' in p and not 0 <= p['led'] < len(solid.leds):
            sys.exit(f'the model has no LED {p["led"]}, it has {len(solid.leds)}')
    cam, at, edge = fit_camera(solid, photo.outline, photo.height, shot['points'] + named, photo.focal)
    solid.snap_leds(cam, named)
    distance = np.linalg.norm(cam.position - solid.center)
    print(f'camera: {distance:.0f} mm away, elevation {np.degrees(np.arcsin((cam.position - solid.center)[2] / distance)):.0f} deg, '
          f'focal length {cam.f:.0f}' + (f' (lens data says {photo.focal:.0f})' if photo.focal else ''))
    print(f'the model is off by {edge.mean():.1f} at the outline (worst {edge.max():.1f})'
          + (f' and {at.mean():.1f} at the points (worst is point {at.argmax()}: {at.max():.1f})' if len(at) else '') + f', in 1/{UNITS} of the photo width')
    if solid.guessed:
        print('WARNING: the 3D shape is a guess. Details will slide and bend when it moves, a real model looks much better')
    # parts sit a few tenths of a mm off in real life, so points get more room than the outline
    off = max(edge.mean(), at.mean() / 2 if len(at) else 0)
    if 3 < off <= 8:
        print('WARNING: the model fits only roughly, look at the picture made by "measure" before rendering')
    return photo, solid, cam, off


def measure(shot):
    photo, solid, cam, _ = prepare(shot)
    # only the product, as large as possible, so coordinates can be read to the unit
    low = np.maximum(photo.outline.min(0) - 25, 0) // 10 * 10
    high = np.minimum(photo.outline.max(0) + 25, [UNITS, photo.height])
    scale = 2000 / (high - low).max()
    to_int = lambda p: np.round((np.asarray(p) - low) * scale).astype(np.int32)
    place = np.float32([[scale / photo.scale, 0, -low[0] * scale], [0, scale / photo.scale, -low[1] * scale]])
    img = cv2.warpAffine(photo.rgb, place, to_int(high).tolist(), flags=cv2.INTER_LINEAR)
    img = (to_srgb(img * 1.6) * 255).astype(np.uint8)
    for axis in (0, 1):
        for v in range(int(low[axis]), int(high[axis]), 10):
            a, b = low.copy(), high.copy()
            a[axis] = b[axis] = v
            line = img.copy()
            cv2.line(line, to_int(a).tolist(), to_int(b).tolist(), (90, 160, 255), 1)
            strength = .6 if v % 100 == 0 else .35 if v % 50 == 0 else .12
            img = cv2.addWeighted(line, strength, img, 1 - strength, 0)
            if v % 50 == 0:
                at = to_int(a) + ([3, 14] if axis == 0 else [3, -3])
                cv2.putText(img, str(v), at.tolist(), cv2.FONT_HERSHEY_SIMPLEX, .5, (20, 90, 220), 1, cv2.LINE_AA)
    cv2.polylines(img, [to_int(photo.outline)], True, (255, 40, 40), 1, cv2.LINE_AA)
    if solid:
        for mesh in solid.meshes.values():
            sharp = mesh.vertices[mesh.face_adjacency_edges[mesh.face_adjacency_angles > np.radians(25)]] - [0, 0, solid.lift]
            if not len(sharp):
                continue
            middle = sharp.mean(1)
            to = middle - cam.position
            t, _ = solid.trace(cam.position, unit(to))
            visible = t > np.linalg.norm(to, axis=1) - .01 * solid.size
            cv2.polylines(img, list(to_int(cam.project(sharp[visible]))), False, (0, 200, 60), 1, cv2.LINE_AA)
        for i, led in enumerate(solid.leds):
            cv2.putText(img, str(i), to_int(cam.project(led['at'])).tolist(), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 140, 40), 2, cv2.LINE_AA)
        print('parts:')
        for name, mesh in solid.meshes.items():
            if not name.startswith('led') or name == 'leds':
                a, b = mesh.bounds - [0, 0, solid.lift]
                print(f'  {name:16} x {a[0]:.1f} .. {b[0]:.1f}   y {a[1]:.1f} .. {b[1]:.1f}   z {a[2]:.1f} .. {b[2]:.1f}')
        for i, led in enumerate(solid.leds):
            print(f'  led {i}: {np.round(led["at"], 1).tolist()}')
    for p in shot['points']:
        cv2.circle(img, to_int(p['px']).tolist(), 5, (255, 0, 200), 2, cv2.LINE_AA)
    for light in shot['lights']:
        cv2.circle(img, to_int(light['px']).tolist(), 9, (255, 170, 0), 2, cv2.LINE_AA)
    shot['out'].mkdir(parents=True, exist_ok=True)
    path = shot['out'] / 'measure.jpg'
    Image.fromarray(img).save(path, quality=92)
    print(f'{path}: red = cutout, green = model, pink = points, orange = lights')


def ready(shot, width):
    photo, solid, cam, off = prepare(shot)
    if solid and off > 8 and not solid.guessed:
        sys.exit('the model does not match the photo, nothing rendered. Look at the picture made by "measure" and add or correct "points"')
    return Studio(shot, photo, width, solid, cam)


def direction(cam, degrees):
    """On the table, as seen in the photo: 0 = right, 90 = towards the camera, 180 = left."""
    a = np.radians(degrees)
    return cam.right * np.cos(a) + cam.front * np.sin(a)


def still(shot, draft):
    studio = ready(shot, 1000 if draft else shot['still_width'])
    pose = shot['pose']
    motion, levels = STAY, None
    if pose.get('tip') or pose.get('turn'):
        if not studio.solid:
            sys.exit('"pose" needs a "model", the product cannot move without one')
        if pose.get('tip'):
            out = direction(studio.cam, pose.get('toward', 0))
            motion, levels = tipped(studio.solid, out, np.radians(pose['tip'])), studio.lowest(out)
        else:
            motion = turned(studio.solid, np.radians(pose['turn']))
    if 'lit' in pose:
        levels = np.isin(np.arange(len(studio.lights)), pose['lit']).astype(float)
    for theme, img in studio.render(motion, levels).items():
        save(img, shot, theme, 'jpg', draft, quality=95)


def animate(shot, draft):
    spec = {'move': 'tip', 'degrees': 6, 'seconds': 3.6, 'fps': 20, 'lights': None, 'reverse': False} | shot['animation']
    if spec['move'] not in ('tip', 'sway', 'none') or spec['lights'] not in (None, 'lowest', 'chase', 'pulse', 'on'):
        sys.exit('animation: "move" is tip, sway or none, "lights" is lowest, chase, pulse or on')
    if spec['move'] != 'none' and shot['model'] is None:
        sys.exit('a moving product needs a "model". Use one, guess one, or set "move": "none" to animate only its lights')
    if abs(spec['degrees']) > 12:
        print('WARNING: more than 12 degrees shows sides that are not in the photo, they get filled with what is next to them')
    if spec['fps'] not in (10, 20, 25, 50):
        sys.exit('animation: "fps" is 10, 20, 25 or 50, other values are not even in the milliseconds WebP stores')
    studio = ready(shot, 640 if draft else shot['animation_width'])
    mode = spec['lights'] or ('lowest' if spec['move'] == 'tip' else 'pulse' if spec['move'] == 'none' else 'on')
    if mode == 'lowest' and spec['move'] != 'tip':
        sys.exit('animation: "lowest" works only with the move "tip"')
    if spec['move'] == 'none' and not studio.lights:
        sys.exit('nothing to animate: no "move" and no "lights"')
    count, frames = round(spec['seconds'] * spec['fps']), []
    for i in range(0, count, 4 if draft else 1):
        turn = i / count * 360 * (-1 if spec['reverse'] else 1)
        motion = STAY
        if spec['move'] == 'tip':
            out = direction(studio.cam, turn)
            motion = tipped(studio.solid, out, np.radians(spec['degrees']))
        elif spec['move'] == 'sway':
            motion = turned(studio.solid, np.radians(spec['degrees'] * np.sin(np.radians(turn))))
        n = len(studio.lights)
        levels = {'lowest': lambda: studio.lowest(out), 'on': lambda: np.ones(n), 'pulse': lambda: np.full(n, .5 - .5 * np.cos(np.radians(turn))),
                  'chase': lambda: (np.arange(n) == int(i / count * n)).astype(float)}[mode]()
        frames.append(studio.render(motion, levels))
        print(f'\rframe {i + 1}/{count}', end='', file=sys.stderr, flush=True)
    print(file=sys.stderr)
    for theme in shot['themes']:
        first, *rest = [f[theme] for f in frames]
        save(first, shot, theme, 'webp', draft, save_all=True, append_images=rest, loop=0, quality=WEBP_QUALITY, method=6, kmin=0, kmax=1,  # whole frames, otherwise slow fades leave blocks behind
             duration=1000 // spec['fps'] * (4 if draft else 1))


def save(img, shot, theme, kind, draft, **options):
    shot['out'].mkdir(parents=True, exist_ok=True)
    path = shot['out'] / f'{shot["name"]}-{theme}{"-draft" if draft else ""}.{kind}'
    img.save(path, **options)
    print(f'{path} ({path.stat().st_size / 1e6:.1f} MB)')


def main():
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument('command', choices=['measure', 'still', 'animate'])
    args.add_argument('shot')
    args.add_argument('--draft', action='store_true')
    args = args.parse_args()
    if sys.platform != 'darwin':
        sys.exit('product-studio works only on macOS 14 or later, it cuts the product out with the Vision framework of macOS')
    shot = read_shot(args.shot)
    if args.command == 'measure':
        measure(shot)
    else:
        {'still': still, 'animate': animate}[args.command](shot, args.draft)


if __name__ == '__main__':
    main()
