# product-studio

Turns a phone photo of something you built into a professional studio shot, and into an animation where it really moves. It stays your photo: no image generator is involved, so every detail is the real one.

![A round black gadget with a ring of LEDs on a dark studio backdrop, one LED glowing orange](assets/hero-dark.jpg)

![The same gadget leaning in a circle while the light rolls around its LED ring](assets/hero-dark.webp)

Both are made from a single photo taken on white paper.

> [!IMPORTANT]
> **Works only on macOS 14 or later.** The product is cut out of the photo with Apple's own image cutout (the Vision framework, the same thing as "Copy Subject" in Photos), which doesn't exist on other systems.

## What you get

- **Studio shots** - cut out, relit, on a seamless light and dark backdrop with real-looking shadows
- **Animations** - the product tips or turns as a solid body, as looping WebP files that are sharp enough for a README
- **Glowing LEDs** - switched on afterwards in any colour, with light falling on the parts around them

## Usage

Put the product on white paper, take a photo in soft daylight with its LEDs off, and ask for example:

> Make a studio photo of this for my README: ~/Downloads/IMG_1234.HEIC

> Now animate it, the LED on the lowest side is always on

A still needs nothing but the photo. **An animation needs a 3D model of the product**, ideally from the [`3d-enclosure`](../3d-enclosure) skill, or any STL. The photo is projected onto the model, so the product can move without being distorted. Without a model the shape can only be guessed, which looks clearly worse. The agent tells you before it does that. Animating only the lights works without one.

Needs [uv](https://docs.astral.sh/uv/) and the Xcode command line tools (`xcode-select --install`). Everything runs on your Mac, the photo isn't uploaded anywhere by the script.

One photo shows one side, so the product can move by about 10 degrees, not spin all the way around.
