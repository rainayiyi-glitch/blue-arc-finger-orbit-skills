#!/usr/bin/env python3
"""Build 8-bit hand occlusion mattes from corresponding, hand-keyed outlines.

Input JSON: {"samples": [{"t": 1.2, "points": [[0.70,0.62], ...]}, ...]}.
t uses seconds on the same displayed timeline as the orbit. x and y are
normalized to the displayed, correctly oriented frame, with its top left at
(0,0). Trace only the hand/forearm that should pass in front of the photos.
Start at the same landmark and follow the same outline order in each key.
The polygon closes automatically. Key extra frames where fingers change shape.
Use points:null for a fully hidden hand; key either side of an appearance or
disappearance at most one frame apart. A new visible run may use a new outline.

The sequence starts at --start, ends before --end, and writes f000000.png
onward as L images. White is foreground hand, black reveals the photo.
--feather is the Gaussian edge radius in destination pixels. Existing complete
mattes from another tool with the same timing and convention can be used as-is.
Requires Pillow. The output must be a new or empty folder.
"""
import argparse
from bisect import bisect_right
from fractions import Fraction
import json
import math
from pathlib import Path
import tempfile

from PIL import Image, ImageDraw, ImageFilter


def number(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def cross(a, b, c):
    return (b[0]-a[0]) * (c[1]-a[1]) - (b[1]-a[1]) * (c[0]-a[0])


def edges_cross(a, b, c, d):
    for axis in (0, 1):
        if max(a[axis], b[axis]) < min(c[axis], d[axis]) or max(c[axis], d[axis]) < min(a[axis], b[axis]):
            return False
    return cross(a, b, c) * cross(a, b, d) <= 0 and cross(c, d, a) * cross(c, d, b) <= 0


def winding(points, label):
    area2 = 0.0
    count = len(points)
    for i, point in enumerate(points):
        nxt = points[(i+1) % count]
        if point == nxt:
            raise ValueError(f"{label}: adjacent duplicate vertices")
        area2 += point[0]*nxt[1] - nxt[0]*point[1]
        for j in range(i+2, count):
            if i == 0 and j == count-1:
                continue
            if edges_cross(point, nxt, points[j], points[(j+1) % count]):
                raise ValueError(f"{label}: contour crosses itself; check vertex correspondence")
    if abs(area2) < 1e-12:
        raise ValueError(f"{label}: degenerate contour")
    return 1 if area2 > 0 else -1


def read_keys(path, fps):
    data = json.loads(path.read_text(encoding="utf-8"))
    samples = data.get("samples") if isinstance(data, dict) else None
    if not isinstance(samples, list) or not samples:
        raise ValueError("keys JSON must have a non-empty samples list")
    times, shapes = [], []
    for index, key in enumerate(samples):
        if not isinstance(key, dict) or "points" not in key:
            raise ValueError(f"key {index}: points is required")
        t = number(key.get("t"), f"key {index} time")
        if times and t <= times[-1]:
            raise ValueError("key timestamps must strictly increase")
        shape = key["points"]
        if shape is not None:
            if not isinstance(shape, list) or len(shape) < 3:
                raise ValueError(f"key {index}: contour needs at least 3 vertices")
            points = []
            for vertex in shape:
                if not isinstance(vertex, list) or len(vertex) != 2:
                    raise ValueError(f"key {index}: expected [x, y]")
                x, y = (number(v, f"key {index} coordinate") for v in vertex)
                if not (0 <= x <= 1 and 0 <= y <= 1):
                    raise ValueError(f"key {index}: coordinates must be in [0,1]")
                points.append((x,y))
            if points[-1] == points[0]:
                points.pop()
            if len(points) < 3:
                raise ValueError(f"key {index}: too few distinct vertices")
            current_winding = winding(points, f"key {index}")
            if shapes and shapes[-1] is not None and (len(shapes[-1]) != len(points) or previous_winding != current_winding):
                raise ValueError(f"key {index}: visible keys must have matching vertex counts and winding")
            previous_winding = current_winding
            shape = points
        if shapes and (shape is None) != (shapes[-1] is None):
            if t-times[-1] > 1/float(fps)+1e-6:
                raise ValueError(f"key {index}: key adjacent frames at a visibility change")
        times.append(t)
        shapes.append(shape)
    return times, shapes


def outline(times, shapes, t):
    i = max(0, bisect_right(times, t+1e-9)-1)
    a = shapes[i]
    if i == len(times)-1 or a is None or shapes[i+1] is None or abs(t-times[i]) <= 1e-9:
        return a
    f = (t-times[i])/(times[i+1]-times[i])
    points = [(x+(u-x)*f, y+(v-y)*f) for (x,y),(u,v) in zip(a, shapes[i+1])]
    winding(points, f"interpolation at {t:.4f}s")
    return points


def matte(points, size, feather):
    result = Image.new("L", size)
    if points is None:
        return result
    width, height = size
    xy = [(x*(width-1),y*(height-1)) for x,y in points]
    pad = math.ceil(4*feather)+3
    left = max(0, math.floor(min(x for x,_ in xy))-pad)
    top = max(0, math.floor(min(y for _,y in xy))-pad)
    right = min(width, math.ceil(max(x for x,_ in xy))+pad+1)
    bottom = min(height, math.ceil(max(y for _,y in xy))+pad+1)
    crop_size = (right-left, bottom-top)
    scale = 3
    crop = Image.new("L", tuple(v*scale for v in crop_size))
    hi_points = [(round((x-left)*scale), round((y-top)*scale)) for x,y in xy]
    ImageDraw.Draw(crop).polygon(hi_points, fill=255)
    crop = crop.resize(crop_size, Image.Resampling.LANCZOS)
    if feather:
        crop = crop.filter(ImageFilter.GaussianBlur(feather))
    result.paste(crop,(left,top))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--size", required=True, help="Displayed WIDTHxHEIGHT, e.g. 1080x1920")
    parser.add_argument("--start", type=Fraction, required=True)
    parser.add_argument("--end", type=Fraction, required=True)
    parser.add_argument("--fps", type=Fraction, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--feather", type=float, default=1.25)
    args = parser.parse_args()
    try:
        size = tuple(map(int, args.size.lower().split("x")))
        if len(size) != 2 or min(size) <= 0:
            raise ValueError("size must be positive WIDTHxHEIGHT")
        if args.end <= args.start or args.fps <= 0:
            raise ValueError("use positive fps and end > start")
        if not math.isfinite(args.feather) or args.feather < 0:
            raise ValueError("feather must be finite and nonnegative")
        count = max(1, math.ceil(float((args.end-args.start)*args.fps)-1e-9))
        times, shapes = read_keys(args.keys, args.fps)
        first = float(args.start)
        last = float(args.start+(count-1)/args.fps)
        if times[0] > first+1e-8 or times[-1] < last-1e-8:
            raise ValueError(f"contour keys must bracket the rendered frames {first:.6f}–{last:.6f} s")
        if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
            raise ValueError(f"output exists and is not an empty directory: {args.out}")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            stage = Path(tmp)/"frames"
            stage.mkdir()
            for i in range(count):
                t = float(args.start+i/args.fps)
                matte(outline(times, shapes, t), size, args.feather).save(stage/f"f{i:06d}.png", compress_level=2)
            stage.rename(args.out)
        print(f"{count} hand mattes in {args.out}")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
