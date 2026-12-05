"""Background-swap augmentation: lab leaf -> cluttered, field-like scene.

PlantVillage leaves are photographed on a plain, low-saturation table. A model
trained on them learns "uniform grey surround" as part of every class, which is
exactly what breaks on real farms. We segment the leaf with a saturation mask
and paste it onto a synthetic cluttered background built from *other training
images only* (no field data is used), plus soil/sky-like noise.
"""
from __future__ import annotations

import random

import numpy as np
from PIL import Image, ImageFilter


def leaf_mask(img: Image.Image) -> Image.Image:
    hsv = np.asarray(img.convert("HSV"), dtype=np.float32) / 255.0
    m = (hsv[..., 1] > 0.20) & (hsv[..., 2] > 0.12)
    mk = Image.fromarray((m * 255).astype(np.uint8))
    # close small holes (lesions are often desaturated), drop speckle, soften edge
    mk = mk.filter(ImageFilter.MaxFilter(11)).filter(ImageFilter.MinFilter(11))
    mk = mk.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    return mk.filter(ImageFilter.GaussianBlur(1.5))


def _noise_bg(size, rng):
    base = np.array(rng.choice([(110, 85, 60), (140, 120, 90), (90, 110, 70), (150, 170, 200),
                                (70, 60, 50), (180, 170, 150)]), dtype=np.float32)
    # luminance-correlated noise (natural scenes vary mostly in brightness, not hue)
    npr = np.random.default_rng(rng.getrandbits(32))  # per-worker seeding comes from `random`
    lum = np.asarray(Image.fromarray(np.uint8(npr.random((8, 8)) * 255)).resize(size, Image.BICUBIC),
                     dtype=np.float32)[..., None]
    tint = npr.standard_normal(3) * 12
    hi = npr.standard_normal((size[1], size[0], 1)) * 14
    arr = np.clip(base + (lum - 128) * 0.45 + tint + hi, 0, 255)
    return Image.fromarray(arr.astype(np.uint8))


def _clutter_bg(size, pool, rng):
    W, H = size
    bg = _noise_bg(size, rng)
    for _ in range(rng.randint(3, 8)):
        other = Image.open(rng.choice(pool)).convert("RGB")
        s = rng.uniform(0.35, 0.9)
        other = other.resize((int(W * s), int(H * s))).rotate(rng.uniform(0, 360), expand=True)
        m = leaf_mask(other)
        bg.paste(other, (rng.randint(-W // 4, W - W // 4), rng.randint(-H // 4, H - H // 4)), m)
    return bg.filter(ImageFilter.GaussianBlur(rng.uniform(1.0, 4.0)))


def bg_swap(img: Image.Image, pool: list[str], rng: random.Random | None = None) -> Image.Image:
    rng = rng or random
    img = img.convert("RGB")
    W, H = img.size
    bg = _clutter_bg((W, H), pool, rng) if rng.random() < 0.7 else _noise_bg((W, H), rng).filter(
        ImageFilter.GaussianBlur(2))
    m = leaf_mask(img)
    # random scale / offset of the leaf in the new scene
    s = rng.uniform(0.6, 1.0)
    leaf, m = img.resize((int(W * s), int(H * s))), m.resize((int(W * s), int(H * s)))
    bg.paste(leaf, (rng.randint(0, W - leaf.width), rng.randint(0, H - leaf.height)), m)
    return bg
