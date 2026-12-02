"""Renders the Atlas mark (globe of meridians on a wedge — same design as components/Logo.tsx) to PNG and ICO files
with the standard library only. Output goes to frontend/public/. Re-run after changing colours:  python tools/make_icons.py"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "frontend" / "public"
BG = (13, 16, 20)
FG = (255, 166, 43)
SS = 4  # supersampling per axis


def inside_fg(x: float, y: float) -> bool:
    """Shape test in the 32×32 design grid."""
    d = math.hypot(x - 16, y - 12)
    if abs(d - 9) <= 1.0:                                   # outer ring
        return True
    if d <= 9:
        e = math.hypot((x - 16) / 4, (y - 12) / 9)
        if abs(e - 1) * 4 <= 0.75:                           # meridian ellipse
            return True
        if abs(y - 12) <= 0.7:                               # equator
            return True
    # wedge (8,30)-(16,22)-(24,30)
    if 22 <= y <= 30 and abs(x - 16) <= (y - 22):
        return True
    return False


def inside_bg(x: float, y: float, r: float = 6.0) -> bool:
    cx = min(max(x, r), 32 - r)
    cy = min(max(y, r), 32 - r)
    return math.hypot(x - cx, y - cy) <= r


def render(n: int) -> bytes:
    rows = []
    for py in range(n):
        row = bytearray([0])
        for px in range(n):
            fg = bg = 0
            for sy in range(SS):
                for sx in range(SS):
                    x = (px + (sx + 0.5) / SS) * 32 / n
                    y = (py + (sy + 0.5) / SS) * 32 / n
                    if inside_bg(x, y):
                        bg += 1
                        if inside_fg(x, y):
                            fg += 1
            tot = SS * SS
            a = bg / tot
            f = fg / bg if bg else 0
            col = [round(BG[i] * (1 - f) + FG[i] * f) for i in range(3)]
            row += bytes(col + [round(a * 255)])
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico(pngs: dict[int, bytes]) -> bytes:
    head = struct.pack("<HHH", 0, 1, len(pngs))
    entries, data = b"", b""
    off = 6 + 16 * len(pngs)
    for n, p in pngs.items():
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(p), off)
        data += p
        off += len(p)
    return head + entries + data


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sizes = {n: render(n) for n in (16, 32, 48, 192, 256, 512)}
    (OUT / "icon-192.png").write_bytes(sizes[192])
    (OUT / "icon-512.png").write_bytes(sizes[512])
    (OUT / "atlas.ico").write_bytes(ico({n: sizes[n] for n in (16, 32, 48, 256)}))
    print("wrote", ", ".join(str(OUT / f) for f in ("icon-192.png", "icon-512.png", "atlas.ico")))


if __name__ == "__main__":
    main()
