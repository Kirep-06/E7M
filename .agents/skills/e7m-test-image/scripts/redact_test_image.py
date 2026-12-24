"""Export a reviewed E7M screenshot without metadata or original private pixels."""

import argparse
from pathlib import Path

from PIL import Image

SIZE = (1280, 720)


def parse_roi(value):
    try:
        x, y, width, height = map(int, value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected x,y,width,height") from exc
    if not (0 <= x < x + width <= SIZE[0] and 0 <= y < y + height <= SIZE[1]):
        raise argparse.ArgumentTypeError("ROI must be nonempty and inside 1280x720")
    return x, y, x + width, y + height


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    review = parser.add_mutually_exclusive_group(required=True)
    review.add_argument("--roi", type=parse_roi, action="append", metavar="X,Y,W,H")
    review.add_argument("--reviewed-clean", action="store_true",
                        help="confirmed no private pixels remain in the input")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".png":
        parser.error("output must be a new PNG file")
    try:
        with Image.open(args.source) as source:
            if source.size != SIZE or getattr(source, "n_frames", 1) != 1:
                parser.error("expected a single 1280x720 frame")
            if source.getexif().get(274, 1) != 1:
                parser.error("use an upright screenshot without EXIF rotation")
            rgba = source.convert("RGBA")
            if rgba.getchannel("A").getextrema() != (255, 255):
                parser.error("expected an opaque screenshot")
            image = Image.new("RGB", SIZE)
            image.paste(rgba.convert("RGB"))
        for box in args.roi or []:
            image.paste((0, 255, 0), box)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as stream:
            image.save(stream, format="PNG")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
