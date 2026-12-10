# 3d-enclosure

Designs 3D-printable enclosures for electronics and makes sure they can really be built. The model is TypeScript code ([manifold-3d](https://github.com/elalish/manifold)), the result is print-ready STL files and an interactive 3D preview.

![The 3D preview: section cut, one-colour view with LEDs on, assembly playback and exploded view](assets/preview.jpg)

## What you get

- **Preview in the browser** - play the assembly step by step, explode it, cut it open, show or hide each part, switch between colourful and the real filament colour, turn the LEDs on
- **Checks on every build** - each part, screw and tool is moved into place the way you'd do it by hand and tested for collisions. Also: loose parts, screw length, room for plugs and fingers, overhangs, thin walls
- **Print files only from a verified design** - no export while something collides

## Usage

Ask for it in your project, for example:

> Design an enclosure for this board with a battery and a USB-C port on the side

> The lid doesn't fit, here's a photo

It asks for the measurements it needs and creates an `enclosure/` folder:

```sh
just preview   # build and open the 3D preview
just export    # final files into print/
just check     # is it ready to print?
```

Needs Node.js 22.18 or later and [just](https://github.com/casey/just). Chrome only for `just shots`.

The checks work with the dimensions in the model, so measure the real parts with a caliper first.
