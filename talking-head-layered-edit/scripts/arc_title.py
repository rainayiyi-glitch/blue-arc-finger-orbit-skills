#!/usr/bin/env python3
"""把一行中英文标题绘到透明 PNG。位置和长度均为输出画幅像素。"""
import argparse
import math
import unicodedata
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont


def render(args):
    if min(args.width, args.height, args.size) < 1:
        raise ValueError("画幅宽高和字号必须是正整数")
    if not all(math.isfinite(v) for v in (args.cx, args.apex, args.span, args.rise)):
        raise ValueError("圆弧位置、跨度和拱高必须是有限数值")
    if args.span <= 0 or not 0 <= args.rise <= args.span / 2:
        raise ValueError("跨度必须为正数，拱高应在 0 到跨度的一半之间")
    text = unicodedata.normalize("NFC", args.text).strip()
    if not text or any(unicodedata.category(c) == "Cc" for c in text):
        raise ValueError("请输入一行非空文字，换行和制表符均不支持")
    if not args.font.is_file():
        raise ValueError(f"找不到字体文件 {args.font}")
    font = ImageFont.truetype(str(args.font), args.size, index=args.font_index)
    color = ImageColor.getcolor(args.fill, "RGBA")
    if color[3] == 0:
        raise ValueError("填色透明度需要大于零")

    # 将组合音标留在前一个字母上，空格保留字宽但不绘制。
    units = []
    for char in text:
        if units and unicodedata.category(char).startswith("M"):
            units[-1] += char
        else:
            units.append(char)
    widths = [font.getlength(unit) for unit in units]
    # 相邻字对的实际 advance 保留 AV 等字偶的 kerning。
    steps = [font.getlength(a + b) - wb for a, b, wb in zip(units, units[1:], widths[1:])]
    natural_length = sum(steps) + widths[-1]
    if args.rise:
        angle = 2 * math.atan2(2 * args.rise, args.span)
        radius = (args.span / 2) / math.sin(angle)
        length = 2 * radius * angle
    else:
        length = args.span
    spare = length - natural_length
    if spare < -0.01:
        raise ValueError(f"标题需 {natural_length:.1f} px，弧长仅 {length:.1f} px。请减小字号或加大跨度")
    # 英文短语优先拉开词空格，无空格短句则均匀增加字距。
    gaps = [i for i, unit in enumerate(units[:-1]) if unit.isspace()] or list(range(len(steps)))
    for i in gaps:
        steps[i] += spare / len(gaps)
    cursor = -length / 2 if steps else -widths[0] / 2
    canvas = Image.new("RGBA", (args.width, args.height))
    for i, (unit, width) in enumerate(zip(units, widths)):
        distance = cursor + width / 2
        if i < len(steps):
            cursor += steps[i]
        if unit.isspace():
            continue
        x, y, tilt = args.cx + distance, args.apex, 0
        if args.rise:
            theta = distance / radius
            x = args.cx + radius * math.sin(theta)
            y += 2 * radius * math.sin(theta / 2) ** 2
            tilt = -math.degrees(theta)

        # 以字宽中点的基线为旋转轴，按实际墨迹留全旋转空间。
        l, t, r, b = font.getbbox(unit, anchor="ls")
        side = math.ceil(math.hypot(max(abs(l - width / 2), abs(r - width / 2)), max(abs(t), abs(b)))) + 3
        mask = Image.new("L", (2 * side, 2 * side))
        ImageDraw.Draw(mask).text((side - width / 2, side), unit, font=font, fill=255, anchor="ls")
        mask = mask.rotate(tilt, resample=Image.Resampling.BICUBIC)
        if color[3] < 255:
            mask = mask.point(lambda value: round(value * color[3] / 255))
        ink = mask.getbbox()
        if ink:
            px, py = round(x) - side, round(y) - side
            l, t, r, b = ink
            if min(px + l, py + t) < 0 or px + r > args.width or py + b > args.height:
                raise ValueError(f"“{unit}”的墨迹超出 {args.width}×{args.height} 画幅，请调整位置、跨度或字号")
            stamp = Image.new("RGBA", (r - l, b - t), color)
            stamp.putalpha(mask.crop(ink))
            canvas.alpha_composite(stamp, (px + l, py + t))
    if canvas.getchannel("A").getbbox() is None:
        raise ValueError("整行没有可见墨迹，请检查字体、文案和填色")
    return canvas


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--text", required=True, help="单行标题")
    p.add_argument("--font", required=True, type=Path, help="TTF、OTF 或 TTC 文件")
    p.add_argument("--font-index", type=int, default=0, help="TTC 字体序号，默认 0")
    p.add_argument("--width", required=True, type=int, help="画幅宽度 px")
    p.add_argument("--height", required=True, type=int, help="画幅高度 px")
    p.add_argument("--cx", required=True, type=float, help="圆弧水平中心 x，左边缘为 0 px")
    p.add_argument("--apex", required=True, type=float, help="基线拱顶 y，上边缘为 0 px")
    p.add_argument("--span", required=True, type=float, help="基线端点间水平距离 px")
    p.add_argument("--rise", required=True, type=float, help="端点低于拱顶的距离 px，0 为直线")
    p.add_argument("--size", required=True, type=int, help="字体大小 px")
    p.add_argument("--fill", default="#ffffff", help="色名、#RRGGBB 或 #RRGGBBAA")
    p.add_argument("--out", required=True, type=Path, help="输出透明 PNG")
    args = p.parse_args()
    try:
        if args.font_index < 0:
            raise ValueError("字体序号必须大于或等于 0")
        render(args).save(args.out, format="PNG")
    except (ValueError, OSError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
