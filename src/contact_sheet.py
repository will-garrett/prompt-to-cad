"""Compose multi-view contact sheets and before/after strips."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def _label(img: Image.Image, text: str) -> Image.Image:
    canvas = Image.new("RGB", (img.width, img.height + 28), (245, 245, 245))
    canvas.paste(img, (0, 28))
    draw = ImageDraw.Draw(canvas)
    draw.text((8, 6), text, fill=(20, 20, 20))
    return canvas


def make_contact_sheet(
    view_paths: dict[str, Path | str],
    out_path: Path,
    *,
    title: str = "",
    order: tuple[str, ...] = ("front", "right", "top", "iso", "quad"),
) -> Path:
    images: list[Image.Image] = []
    for key in order:
        path = view_paths.get(key)
        if not path:
            continue
        p = Path(path)
        if not p.is_file():
            continue
        images.append(_label(Image.open(p).convert("RGB"), key))
    if not images and view_paths:
        # Fall back to whatever was provided.
        for key, path in sorted(view_paths.items()):
            p = Path(path)
            if p.is_file():
                images.append(_label(Image.open(p).convert("RGB"), key))
    if not images:
        raise FileNotFoundError("no render images available for contact sheet")

    gap = 8
    cell_w = max(im.width for im in images)
    cell_h = max(im.height for im in images)
    cols = min(2, len(images))
    rows = (len(images) + cols - 1) // cols
    header = 36 if title else 0
    sheet = Image.new(
        "RGB",
        (cols * cell_w + (cols + 1) * gap, header + rows * cell_h + (rows + 1) * gap),
        (235, 235, 235),
    )
    if title:
        ImageDraw.Draw(sheet).text((gap, 10), title, fill=(10, 10, 10))
    for idx, im in enumerate(images):
        r, c = divmod(idx, cols)
        x = gap + c * (cell_w + gap)
        y = header + gap + r * (cell_h + gap)
        sheet.paste(im, (x, y))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


def make_before_after(
    before_path: Path | str,
    after_path: Path | str,
    out_path: Path,
    *,
    before_label: str = "iteration 0 (before)",
    after_label: str = "final (after)",
) -> Path:
    before = _label(Image.open(before_path).convert("RGB"), before_label)
    after = _label(Image.open(after_path).convert("RGB"), after_label)
    # Match heights
    h = max(before.height, after.height)
    def _pad(im: Image.Image) -> Image.Image:
        if im.height == h:
            return im
        canvas = Image.new("RGB", (im.width, h), (235, 235, 235))
        canvas.paste(im, (0, 0))
        return canvas

    before, after = _pad(before), _pad(after)
    gap = 12
    strip = Image.new("RGB", (before.width + after.width + 3 * gap, h + 2 * gap), (220, 220, 220))
    strip.paste(before, (gap, gap))
    strip.paste(after, (2 * gap + before.width, gap))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    strip.save(out_path)
    return out_path
