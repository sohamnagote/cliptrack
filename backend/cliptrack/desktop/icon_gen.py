"""Generate custom liquid-glass ClipTrack application icons (.ico and .png)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def generate_icon_assets(assets_dir: Path) -> tuple[Path, Path]:
    """Create multi-size icon.ico and 256x256 icon.png in assets_dir."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    png_path = assets_dir / "icon.png"
    ico_path = assets_dir / "icon.ico"

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded squircle base with deep slate-indigo background
    pad = 12
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=56,
        fill=(10, 16, 34, 255),
        outline=(56, 189, 248, 220),
        width=5,
    )

    # Inner glass sheen ring
    draw.rounded_rectangle(
        [pad + 10, pad + 10, size - pad - 10, size - pad - 10],
        radius=46,
        fill=(17, 26, 54, 240),
        outline=(255, 255, 255, 48),
        width=2,
    )

    # Stylized rising analytics bars + play triangle motif
    bars = [
        (68, 152, 92, 188, (34, 211, 238, 190)),
        (106, 126, 130, 188, (34, 211, 238, 225)),
        (144, 96, 168, 188, (56, 189, 248, 255)),
    ]
    for x0, y0, x1, y1, col in bars:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=col)

    # Play / clip emblem top-right-center
    draw.polygon(
        [(108, 66), (108, 114), (154, 90)],
        fill=(248, 250, 252, 245),
    )
    # Trend spark dot
    draw.ellipse([174, 70, 196, 92], fill=(34, 211, 238, 255))

    img.save(png_path, format="PNG")
    img.save(
        ico_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    return ico_path, png_path


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[3] / "assets"
    ico, png = generate_icon_assets(root)
    print(f"Generated {ico} and {png}")
