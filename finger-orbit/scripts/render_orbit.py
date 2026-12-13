"""Draw a tracked album as a full-canvas, straight-alpha PNG sequence."""
import argparse
import io
import json
import math
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageCms, ImageDraw, ImageFilter, ImageOps


def pair(value):
    try:
        x, y = (float(v) for v in value.split(","))
        if math.isfinite(x) and math.isfinite(y):
            return x, y
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Expected two finite numbers separated by a comma.")


def dimensions(value):
    try:
        w, h = (int(v) for v in value.lower().split("x"))
        if w > 0 and h > 0:
            return w, h
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Expected a positive WIDTHxHEIGHT.")


def read_phase(path):
    rows = json.loads(path.read_text(encoding="utf-8"))["samples"]
    if len(rows) < 2:
        raise ValueError("Provide at least two unwrapped angle samples.")
    times = np.array([float(r["t"]) for r in rows])
    angles = np.array([float(r["angle"]) for r in rows])
    if not (np.isfinite(times).all() and np.isfinite(angles).all()) or np.any(np.diff(times) <= 0):
        raise ValueError("Angle samples need finite values and strictly increasing times.")
    tips = []
    for row in rows:
        if "x" in row or "y" in row:
            x, y = float(row["x"]), float(row["y"])
            if not (0 <= x <= 1 and 0 <= y <= 1):
                raise ValueError("Fingertip positions must be in normalized display coordinates.")
            tips.append((float(row["t"]), x, y))
    return times, angles, np.array(tips)


def read_cards(manifest):
    items = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not items or not all(isinstance(s, str) for s in items):
        raise ValueError("Supply a nonempty ordered JSON array of image paths.")
    dest = ImageCms.createProfile("sRGB")
    cards = []
    for name in items:
        path = manifest.parent / name
        with Image.open(path) as original:
            im = ImageOps.exif_transpose(original)
            icc = im.info.get("icc_profile")
            if icc:
                src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
                # Embedded JPEG profiles can describe RGB, grayscale or CMYK input.
                if im.mode not in ("CMYK", "L"):
                    im = im.convert("RGB")
                im = ImageCms.profileToProfile(im, src, dest, outputMode="RGB")
            else:
                im = im.convert("RGB")
            picture = ImageOps.fit(im, (419, 516), method=Image.Resampling.LANCZOS)
        card = Image.new("RGBA", (440, 548))
        pen = ImageDraw.Draw(card)
        pen.rounded_rectangle((1, 1, 438, 546), radius=4, fill="#fff9ea", outline="#dbdfda", width=2)
        card.paste(picture.convert("RGBA"), (10, 10))
        pen.line((10, 535, 429, 535), fill="#eeece2")
        cards.append(card)
    return cards


def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def project(theta, center, radii):
    tilt = -0.105
    x, y = radii * [math.cos(theta), math.sin(theta)]
    return center + [math.cos(tilt)*x - math.sin(tilt)*y,
                     math.sin(tilt)*x + math.cos(tilt)*y]


def draw_print(canvas, card, theta, pos, scale, opacity, unit, index):
    c, s = math.cos(theta), math.sin(theta)
    width = (106 + 78*((s+1)/2)**1.35) * scale * unit
    if width < 1 or opacity <= 0.005:
        return
    height = width*1.245
    tilt_offsets = (-.036, .02, .06, -.052, .035, -.005, .032)
    roll = c*.109 + tilt_offsets[index % len(tilt_offsets)]
    yaw = c*.59
    corners = []
    for u, v in ((-1,-1), (1,-1), (1,1), (-1,1)):
        perspective = 1 + u*.057*math.sin(yaw)
        x = u*width*.5*math.cos(yaw)*perspective
        y = v*height*.5*perspective
        corners.append(pos + [x*math.cos(roll)-y*math.sin(roll),
                              x*math.sin(roll)+y*math.cos(roll)+unit*2.4*math.sin(theta*2+index*.91)])
    corners = np.array(corners)
    left, top = np.floor(corners.min(0)-2).astype(int)
    right, bottom = np.ceil(corners.max(0)+2).astype(int)
    W, H = card.size
    matrix, target = [], []
    for (x,y), (u,v) in zip(corners-[left,top], ((0,0),(W,0),(W,H),(0,H))):
        matrix.extend(([x,y,1,0,0,0,-u*x,-u*y], [0,0,0,x,y,1,-v*x,-v*y]))
        target.extend((u,v))
    warp = np.linalg.solve(matrix, target)
    tile = card.transform((right-left, bottom-top), Image.Transform.PERSPECTIVE,
                          tuple(warp), Image.Resampling.BICUBIC)
    alpha = tile.getchannel("A")
    if opacity < .999:
        alpha = alpha.point(lambda a: round(a*opacity))
        tile.putalpha(alpha)
    pad = max(2, round(13*unit))
    shaded = ImageOps.expand(alpha, border=pad, fill=0).filter(
        ImageFilter.GaussianBlur(max(.5,unit*(4.4+1.3*s))))
    shadow = Image.new("RGBA", shaded.size, (22,28,47,0))
    shadow.putalpha(shaded.point(lambda a: round(.25*a)))
    canvas.alpha_composite(shadow, (int(left-pad+round(1.5*unit)),int(top-pad+round(4*unit))))
    canvas.alpha_composite(tile, (int(left),int(top)))


def render(args):
    size = np.array(args.size)
    center = np.array(args.center)*size
    radii = np.array(args.radii)*size
    fps = float(args.fps)
    if not (np.isfinite([fps,args.start,args.end,args.gain]).all() and fps > 0
            and 0 <= args.start < args.end and args.gain > 0):
        raise ValueError("Check positive fps, gain and the edited gesture interval.")
    if not (np.all(np.array(args.center) >= 0) and np.all(np.array(args.center) <= 1)
            and np.all(np.array(args.radii) > 0) and np.all(np.array(args.radii) <= 1)):
        raise ValueError("Use normalized center and positive normalized radii up to one.")
    nframes = max(1, math.ceil((args.end-args.start)*fps - 1e-8))
    last = args.start + (nframes-1)/fps
    times, angles, tips = read_phase(args.phase)
    if times[-1] < args.start or times[0] > args.end:
        raise ValueError("Gesture timestamps do not overlap this edited interval.")
    cards = read_cards(args.photos)
    unit = float(min(radii[0]/199, radii[1]/124))
    print_density = min(1., (6/len(cards))**.7)
    origin = center + [radii[0],0]
    vanish = center
    if tips.size:
        def fingertip(t):
            return size*np.array([np.interp(t,tips[:,0],tips[:,k]) for k in (1,2)])
        origin = fingertip(args.start+.05) + [0, min(radii)*.2]
        vanish = .6*center + .4*fingertip(last)
    end_phase = np.interp(last,times,angles)
    fade = max(1/fps, min(.49,(last-args.start)*.25))
    visible_span = max(1/fps,last-args.start)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    if args.out.exists():
        raise ValueError(f"Choose a new output directory: {args.out}")
    with tempfile.TemporaryDirectory(dir=args.out.parent) as scratch:
        sequence = Path(scratch) / "frames"
        sequence.mkdir()
        for i in range(nframes):
            t = args.start + i/fps
            leave = smooth((last-t)/fade) if nframes>1 else 1.
            enter = smooth((t-args.start)/fade) if nframes>2 else 1.
            canvas = Image.new("RGBA",args.size)
            def locate(theta, f):
                position = origin + f*(project(theta,center,radii)-origin)
                return vanish + leave*(position-vanish)
            if enter*leave > .0001:
                ellipse = [tuple(locate(th,enter)) for th in np.linspace(0,math.tau,181)]
                ImageDraw.Draw(canvas).line(ellipse,fill=(250,244,221,round(139*enter*leave)),
                                            width=max(1,round(unit*1.85)),joint="curve")
                phase = math.pi/2 + (np.interp(t,times,angles)-end_phase)*args.gain
                order = [(phase+j*math.tau/len(cards),j) for j in range(len(cards))]
                for theta,j in sorted(order,key=lambda v:math.sin(v[0])):
                    delay = min(.105,visible_span*.08)*j/max(1,len(cards)-1)
                    entry = smooth((t-args.start-delay)/fade) if nframes>2 else enter
                    scale = (.13+.87*entry)*(.25+.75*leave)*print_density
                    draw_print(canvas,cards[j],theta,locate(theta,entry),scale,entry*leave,unit,j)
            if args.masks:
                with Image.open(args.masks/f"f{i:06}.png") as mask:
                    if (mask.mode!="L" or mask.size!=args.size or mask.getexif().get(274,1)!=1):
                        raise ValueError(f"Mask {i} must be a displayed-orientation L image matching --size.")
                    canvas.putalpha(ImageChops.multiply(canvas.getchannel("A"),ImageOps.invert(mask)))
            canvas.save(sequence/f"f{i:06}.png",compress_level=3)
        if args.out.exists():
            raise ValueError(f"Another render already occupies {args.out}.")
        sequence.rename(args.out)
    print(f"{nframes} straight RGBA frames at {args.fps} fps in {args.out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("photos","phase","out"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--masks",type=Path)
    parser.add_argument("--start",type=float,required=True)
    parser.add_argument("--end",type=float,required=True)
    parser.add_argument("--fps",type=Fraction,default=Fraction(30))
    parser.add_argument("--size",type=dimensions,default=(1080,1920))
    parser.add_argument("--center",type=pair,default=(.55,.73))
    parser.add_argument("--radii",type=pair,default=(.275,.097))
    parser.add_argument("--gain",type=float,default=.45)
    args=parser.parse_args()
    try:
        render(args)
    except (OSError, ValueError, KeyError, TypeError, np.linalg.LinAlgError, ImageCms.PyCMSError) as exc:
        parser.exit(1,f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
