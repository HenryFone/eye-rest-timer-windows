# -*- coding: utf-8 -*-
"""按配色重新生成 icon.ico。

几何参数是从旧图标上量出来的（256 网格）：
圆角半径 50、环外半径 83、环宽 15、中心轴半径 8，指针 10:10。
换配色只需要改 accent / bg 两个色值。

用法：python make_icon.py <accent> <bg> [输出路径]
"""
import os
import sys

from PIL import Image, ImageDraw

S = 1024                       # 先画大图再降采样，小尺寸才不会糊
K = S / 256.0                  # 256 网格 → 1024

accent = sys.argv[1] if len(sys.argv) > 1 else "#4da3ff"
bg = sys.argv[2] if len(sys.argv) > 2 else "#262d36"
out = sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")


def c(hexs, a=255):
    return (int(hexs[1:3], 16), int(hexs[3:5], 16), int(hexs[5:7], 16), a)


img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# 圆角底板
d.rounded_rectangle([0, 0, S - 1, S - 1], radius=50 * K, fill=c(bg))

cx = cy = S / 2.0
r_out = 83 * K
w_ring = 15 * K
r_in = r_out - w_ring

# 环（外圆减内圆，比画粗弧稳）
d.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], fill=c(accent))
d.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], fill=c(bg))

# 指针：10:10，分针指向 2 点、时针指向 10 点
import math

white = c("#eef2f5")


def hand(angle_deg, length, width):
    a = math.radians(angle_deg - 90)      # 0 度在 12 点
    ex, ey = cx + length * math.cos(a), cy + length * math.sin(a)
    d.line([cx, cy, ex, ey], fill=white, width=int(width))
    r = width / 2.0
    d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=white)   # 圆头
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=white)   # 圆根


hand(305, 0.50 * r_in, 15 * K)     # 时针 → 10 点
hand(58, 0.70 * r_in, 15 * K)      # 分针 → 2 点

# 中心轴
hub = 8 * K
d.ellipse([cx - hub, cy - hub, cx + hub, cy + hub], fill=c(accent))

sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
img.save(out, format="ICO", sizes=sizes)
print("已生成", out, "accent=", accent, "bg=", bg)


