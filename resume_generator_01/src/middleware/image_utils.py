import base64
import struct
import zlib


def downscale_png_for_llm(
    b64_data: str, mime_type: str, max_width: int = 640
) -> tuple[str, str]:
    """Box-downscales large 8-bit RGB/RGBA PNGs in pure Python so LLM vision input stays compact.

    Falls back cleanly to the original image if smaller than `max_width` or unsupported.
    """
    if max_width <= 0 or "png" not in mime_type.lower():
        return b64_data, mime_type

    try:
        raw_png = base64.b64decode(b64_data)
        if not raw_png.startswith(b"\x89PNG\r\n\x1a\n"):
            return b64_data, mime_type

        pos = 8
        idat = bytearray()
        w = h = bit_depth = color_type = interlace = 0
        while pos + 8 <= len(raw_png):
            length = struct.unpack(">I", raw_png[pos : pos + 4])[0]
            ctype = raw_png[pos + 4 : pos + 8]
            chunk = raw_png[pos + 8 : pos + 8 + length]
            pos += 12 + length
            if ctype == b"IHDR" and len(chunk) >= 13:
                w, h, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk[:13])
            elif ctype == b"IDAT":
                idat.extend(chunk)
            elif ctype == b"IEND":
                break

        if w <= max_width or h < 2 or bit_depth != 8 or interlace != 0 or color_type not in (2, 6):
            return b64_data, mime_type

        factor = max(2, (w + max_width - 1) // max_width)
        nw, nh = w // factor, h // factor
        if nw < 1 or nh < 1:
            return b64_data, mime_type

        bpp = 3 if color_type == 2 else 4
        stride = w * bpp
        decompressed = zlib.decompress(bytes(idat))
        rows: list[bytearray] = []
        prev = bytearray(stride)
        idx = 0
        for _ in range(h):
            ftype = decompressed[idx]
            idx += 1
            scan = bytearray(decompressed[idx : idx + stride])
            idx += stride
            if ftype == 1:
                for i in range(bpp, stride):
                    scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
            elif ftype == 2:
                for i in range(stride):
                    scan[i] = (scan[i] + prev[i]) & 0xFF
            elif ftype == 3:
                for i in range(stride):
                    a = scan[i - bpp] if i >= bpp else 0
                    scan[i] = (scan[i] + ((a + prev[i]) >> 1)) & 0xFF
            elif ftype == 4:
                for i in range(stride):
                    a = scan[i - bpp] if i >= bpp else 0
                    b = prev[i]
                    c = prev[i - bpp] if i >= bpp else 0
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                    scan[i] = (scan[i] + pr) & 0xFF
            rows.append(scan)
            prev = scan

        area = factor * factor
        out_raw = bytearray()
        for ny in range(nh):
            out_raw.append(0)
            row_buf = bytearray(nw * bpp)
            for nx in range(nw):
                sums = [0] * bpp
                for dy in range(factor):
                    src = rows[ny * factor + dy]
                    for dx in range(factor):
                        off = (nx * factor + dx) * bpp
                        for ch in range(bpp):
                            sums[ch] += src[off + ch]
                out_off = nx * bpp
                for ch in range(bpp):
                    row_buf[out_off + ch] = sums[ch] // area
            out_raw.extend(row_buf)

        def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
            return (
                struct.pack(">I", len(payload))
                + ctype
                + payload
                + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF)
            )

        ihdr = struct.pack(">IIBBBBB", nw, nh, 8, color_type, 0, 0, 0)
        compressed = zlib.compress(bytes(out_raw), level=6)
        reduced_png = (
            b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", compressed)
            + _png_chunk(b"IEND", b"")
        )
        if len(reduced_png) >= len(raw_png):
            return b64_data, mime_type
        return base64.b64encode(reduced_png).decode("ascii"), mime_type
    except Exception:
        return b64_data, mime_type
