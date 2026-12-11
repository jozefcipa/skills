---
name: product-studio
description: Turn a phone photo of a product on a white background into professional studio shots - cut out, relit, on a seamless light or dark backdrop with soft shadows and glowing LEDs - and into looping animations where the real product tips or turns as a solid body. Uses the 3D model of the product (such as one made by the 3d-enclosure skill) for movement. Use whenever the user wants a product photo, hero image, landing picture, README or shop image, studio look, background removal for a product, or an animated GIF/WebP of a physical thing they built. macOS only.
---

# Product studio

The picture stays a photo: every visible detail comes from the user's picture, only the light, backdrop, shadow and movement are computed. Never replace the product with a generated image, and never fake a movement by stretching the photo. People notice both at once.

**macOS 14 or later only.** The cutout uses Apple's Vision framework (`scripts/cutout.swift`). On another system say so and stop. Also needs `uv` and the Xcode command line tools (`xcode-select --install`).

## 1. Get the photo

If the user hasn't given one, ask for it and pass on these tips:

- on white paper, curved up behind the product so there's no edge, with space on every side
- bright soft light from one side, such as a window without direct sun. No flash
- phone on something stable, 2x zoom or more, looking down at 30-45 deg
- product's own LEDs and screens **off**: their glow is added later, and a lit one would stay lit in every frame
- dust and fingerprints wiped off, the original file (HEIC is fine), not a copy from a chat app

Ask at the same time, only if it isn't clear: still, animation or both, and whether the product has lights, in which colours and order. Read the code if it's there (firmware often has the colours).

With several photos, look at all of them and take the sharpest one with the most even light. If a photo can't give a good result (cluttered or dark background, blurred, product cropped), say so and ask for another one rather than spending an hour on it.

## 2. Set up

Keep everything in the project, so the shot can be repeated:

```
studio/
  photo.heic     copy of the original, users tidy up their downloads
  shot.json      all settings, see below
```

```sh
uv run <this skill>/scripts/studio.py measure studio/shot.json   # always first, then look at the picture
uv run <this skill>/scripts/studio.py still studio/shot.json     # hero-light.jpg, hero-dark.jpg
uv run <this skill>/scripts/studio.py animate studio/shot.json   # hero-light.webp, hero-dark.webp, takes ~5 min
```

`--draft` renders small and quickly. Use it until everything looks right. Start with the minimum:

```json
{ "photo": "photo.heic", "out": "../docs/hero" }
```

**Look at `measure.jpg`**: the red line has to follow the product, with no shadow included and nothing missing. The grid gives the coordinates for everything below: units are 1/1000 of the photo width, x to the right, y down.

## 3. Still

Works from the photo alone. Render a draft, look at it, adjust, then render without `--draft`.

| Setting | |
|---|---|
| `level` | degrees clockwise, when the product leans in the photo. Ignored with a model, that levels itself |
| `exposure`, `saturation`, `black` | look of the product. `black` (0.002-0.005) removes the haze from black plastic, `saturation: 0` its colour cast |
| `adjust` | the same per part of the model: `{"board": {"exposure": 1.9}}` |
| `softbox` | strength of the added studio lights, 0 = only the light of the photo |
| `retouch` | `[[x, y, radius]]`, small spots to remove. Only dust and tiny blemishes, and tell the user |
| `lights` | `[{"px": [x, y], "color": "#ff8000", "size": 5}]`, size in model units (without a model in photo units). `"led": 3` ties it to LED 3 of the model |
| `rolloff` | how much white surfaces are toned down, so that lit LEDs outshine them |
| `themes`, `name`, `fill`, `aspect`, `still_width`, `animation_width` | output |

A still may also use the model, for a better shadow and to pose the product: `"pose": {"tip": 6, "toward": 30}` or `{"turn": 10}`. `toward` is the direction on the table as seen in the photo: 0 right, 90 to the camera, 180 left. `"lit": [0, 3]` picks the lights that are on.

## 4. Animation

Movement needs the 3D shape, because the photo is projected onto it. Look for one in this order:

1. `enclosure/generator/preview-data.js` from the `3d-enclosure` skill. Best: named parts, the electronics and the LED positions
2. a folder of STL files or a single one (`enclosure/stl/`, any `*.stl` or `*.obj` in the project). z must be up, all parts in their assembled place. Never `print/`, parts lie on the print bed there
3. ask the user whether there is one, also for bought things: many have a model online

```json
{ "model": "../enclosure/generator/preview-data.js", "animation": { "move": "tip" } }
```

**No model?** Tell the user before rendering anything, in plain words: without a 3D model the shape is a guess, edges and details that the guess doesn't have will slide, smear or bend as it moves, and it will look clearly worse. Then offer:

- a real model, such as one from the `3d-enclosure` skill, or a file they have
- animating only its lights (`"move": "none"`). Nothing is guessed and it looks perfect
- a guessed shape, if they're fine with the quality: `"model": {"box": [w, d, h]}` or `{"revolve": [[radius, height], ...]}` with the outline from bottom to top. Measure the real size if possible. Keep `degrees` at 3 or less, and repeat in the final message that the shape was a guess

### Fit the model

Run `measure` again and look: the green model has to lie on the photo, edges on edges. The printed error should be about 1 at the outline and below 5 at the points.

- **A round product** fits at any rotation, so it needs points. Other products usually fit on their own
- Points are things you can find in both: `"points": [{"px": [x, y], "mm": [x, y, z]}]`. Three or more, far apart, not on one line. `measure` prints the size and place of every part. Give LEDs as `lights` with `led` instead, they work as points and also correct the place of that LED
- Read the coordinates from `measure.jpg`, zoomed in (crop it). A few units make a visible difference, reading them from a small preview isn't enough
- Parts that aren't in the photo: `"skip": ["battery-door"]`
- It's off and points don't help: the model isn't what's in the photo. Look for the difference instead of adding points until the number is small

### Move

| `animation` | |
|---|---|
| `move` | `tip` - leans in a circle over the edge of its base. `sway` - turns left and right. `none` - only the lights |
| `degrees` | default 6. More than ~10 shows sides that the photo doesn't have. A full turn isn't possible from one photo, say so if asked |
| `seconds`, `fps`, `reverse` | default 3.6 and 20 |
| `lights` | `lowest` - the one on the low side (for `tip`), `chase`, `pulse`, `on` |

Match what the product really does. Don't show a behaviour it doesn't have.

## 5. Check before showing it

Look at the pictures at full size, not only at a small overview, and at 4-6 frames of the animation from all sides of the movement:

- outline: no bright fringe on dark, no jagged or missing pieces
- straight edges, seams and text stay straight while it moves
- behind things that stick out, no copies of them or streaks. If there are, the points are off
- it stands on the table: the shadow touches it where it touches the table
- white surfaces darker than lit LEDs, black plastic black instead of grey
- dark backdrop without steps or blocks

Then open the files for the user.

## 6. Hand over

- GitHub shows the right one for each theme:

  ```html
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/hero/hero-dark.webp">
    <img src="docs/hero/hero-light.webp" alt="What the product is and what it does in the animation">
  </picture>
  ```

- WebP instead of GIF: 256 colours turn the backdrop into stripes. Make a GIF only if a site needs it
- Say what isn't from the photo: backdrop, shadow, part of the light, LED glow, movement, anything retouched, and a guessed shape if there was one
- Say what you had to assume, such as the order of the LED colours

## Changing the script

`uv run scripts/test_studio.py` checks the geometry. An improvement that isn't specific to one product belongs here, offer it to the user. Never write project names, photos or measurements into the skill.
