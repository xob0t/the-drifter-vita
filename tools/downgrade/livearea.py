"""PS Vita LiveArea and splash artwork, composed from The Drifter's Steam store art.

    uv run tools/downgrade/livearea.py [--force]

Uses vitakit.downgrade.livearea ([livearea] module = "livearea" in port.toml) for fetching, caching
and stamping, keeping The Drifter's own compositions (Mick's face, the sunset, the logo gate and the
full-colour splash) and k-means palette refinement for the flat-shaded pixel art.
"""

import numpy as np
from PIL import Image
from vitakit.downgrade import livearea as _kit
from vitakit.downgrade.livearea import PALETTE_COLORS, cover, fetch, logo_gate, main  # noqa: F401

STEAM_APP_ID = '1170570'
CDN = f'https://cdn.akamai.steamstatic.com/steam/apps/{STEAM_APP_ID}/'
SCREENSHOTS = f'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{STEAM_APP_ID}/'
# Cached name: (URL, SHA-256 of the file the compositions below were made for).
SOURCES = {
    # Wide key art, logo top left, 616x353.
    'capsule.jpg': (CDN + 'capsule_616x353.jpg', 'ca01a3d5f46f921f14d2a2b1492e098c2797941d781599ef9caeadfa7763aab7'),
    # Vertical key art (library capsule), 600x900; the logo is in its lower quarter.
    'library.jpg': (CDN + 'library_600x900_2x.jpg', '8f903a5fb6f85911e216eed5f15af28a2785b8d352cd8f7bbcae6e36cad389cc'),
    # The library logo, 640x360: white lettering on a transparent background.
    'logo.png': (CDN + 'logo.png', 'b3e5c79a24d4b14f68751fbda82090c9bde1616333b5aaaba7fbb68a76cc9964'),
    # Store screenshot, 1920x1080 (6x the game's 320x180, with the CRT filter): Mick at the
    # sunset by the border fence. The only screenshot without subtitles or interface.
    'sunset.jpg': (
        SCREENSHOTS
        + '00b547d44208071a4f2fa5dfe0c50579642069ca/ss_00b547d44208071a4f2fa5dfe0c50579642069ca.1920x1080.jpg',
        '5aa72d8c52ffcc07fcaebc64741a8f13cc8349029bcaf0ff0436763ec18f52b8',
    ),
}


def indexed(image: Image.Image):
    """8-bit indexed copy: a median-cut palette refined by k-means over the image's colours,
    mapped without dithering. The art is flat-shaded pixel art; with the refined palette its
    glows and skies do not band (mean error 2.6 levels on pic0), while Floyd-Steinberg
    speckled flat areas (skin, sky) with the JPEG noise. Deterministic for the same input."""
    rgb = image.convert('RGB')
    seed = rgb.quantize(PALETTE_COLORS, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    palette = np.array(seed.getpalette()[: PALETTE_COLORS * 3], dtype=np.float64).reshape(-1, 3)
    unique, counts = np.unique(np.asarray(rgb).reshape(-1, 3), axis=0, return_counts=True)
    unique = unique.astype(np.float64)
    for _ in range(12):
        nearest = np.empty(len(unique), dtype=np.int64)
        for start in range(0, len(unique), 8192):
            chunk = unique[start : start + 8192]
            nearest[start : start + 8192] = ((chunk[:, None, :] - palette[None]) ** 2).sum(axis=2).argmin(axis=1)
        weight = np.bincount(nearest, weights=counts, minlength=len(palette))
        for channel in range(3):
            total = np.bincount(nearest, weights=counts * unique[:, channel], minlength=len(palette))
            palette[:, channel] = np.where(weight > 0, total / np.maximum(weight, 1), palette[:, channel])
    reference = Image.new('P', (1, 1))
    reference.putpalette(np.clip(np.rint(palette), 0, 255).astype(np.uint8).flatten().tolist())
    return rgb.quantize(palette=reference, dither=Image.Dither.NONE)


def compose(sources):
    capsule = Image.open(sources['capsule.jpg']).convert('RGB')
    library = Image.open(sources['library.jpg']).convert('RGB')
    sunset = Image.open(sources['sunset.jpg']).convert('RGB')
    logo = Image.open(sources['logo.png']).convert('RGBA')
    # The wide key art fills the boot screen (scaled 1.56x; it is the largest wide version).
    pic0 = cover(capsule, (960, 544))
    return {
        # Mick's face, lit red, centred for the round mask.
        'icon0.png': indexed(library.crop((240, 130, 520, 410)).resize((128, 128), Image.LANCZOS)),
        # Cropped past the CRT filter's darkened corners; Mick kneels left of the gate, the fence
        # and the sun stand to its right, the sky stays clear for the bubble and the title.
        'bg0.png': indexed(cover(sunset, (840, 500), (130, 15, 1894, 1065))),
        'gate.png': logo_gate(logo, (280, 158)),
        'pic0.png': indexed(pic0),
        'splash.png': pic0,
    }


def generate(force=False):
    """Makes the artwork if it is missing or out of date (including splash.png); returns its folder."""
    return _kit.generate(force=force or not (_kit.out_folder() / 'splash.png').exists())


if __name__ == '__main__':
    main()
