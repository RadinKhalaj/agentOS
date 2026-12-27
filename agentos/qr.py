"""QR codes for links, so a phone can open them: bytes, versions 1 to 10, the middle level of error correction (15 % may be unreadable)."""
from __future__ import annotations

# For each version: how many codewords of each block are for corrections, how many data codewords the blocks have, and where the small squares go.
BLOCKS = {1: (10, [16]), 2: (16, [28]), 3: (26, [44]), 4: (18, [32] * 2), 5: (24, [43] * 2), 6: (16, [27] * 4), 7: (18, [31] * 4), 8: (22, [38] * 2 + [39] * 2), 9: (22, [36] * 3 + [37] * 2), 10: (26, [43] * 4 + [44])}
PLACES = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46), 10: (6, 28, 50)}
MASKS = (lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3, lambda r, c: (r // 2 + c // 3) % 2, lambda r, c: r * c % 2 + r * c % 3,
         lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2)
EXP, LOG = [1] * 512, [0] * 256
for _i in range(1, 512):
    EXP[_i] = EXP[_i - 1] << 1 ^ (0x11D if EXP[_i - 1] & 0x80 else 0)
for _i in range(255):
    LOG[EXP[_i]] = _i


def _corrections(data: list[int], n: int) -> list[int]:
    """The remainder of the data divided by the generator polynomial of degree n (Reed-Solomon)."""
    poly = [1]
    for i in range(n):
        poly = [a ^ (EXP[LOG[b] + i] if b else 0) for a, b in zip([*poly, 0], [0, *poly])]
    rest = [*data, *[0] * n]
    for i in range(len(data)):
        if lead := rest[i]:
            for j, p in enumerate(poly):
                rest[i + j] ^= EXP[LOG[p] + LOG[lead]]
    return rest[-n:]


def _codewords(data: bytes, version: int) -> list[int]:
    fix, sizes = BLOCKS[version]
    room = sum(sizes)
    bits = f"0100{len(data):0{16 if version > 9 else 8}b}" + "".join(f"{b:08b}" for b in data)
    bits += "0" * min(4, room * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(room - len(words))]
    blocks, at = [], 0
    for size in sizes:
        blocks.append(words[at:at + size])
        at += size
    fixes = [_corrections(b, fix) for b in blocks]
    return [b[i] for i in range(max(sizes)) for b in blocks if i < len(b)] + [f[i] for i in range(fix) for f in fixes]


def _with_check(value: int, bits: int, poly: int) -> int:
    """The value, followed by the BCH code that protects it."""
    rest = value << bits
    while rest.bit_length() > bits:
        rest ^= poly << rest.bit_length() - bits - 1
    return value << bits | rest


def _penalty(m: list[list[int]]) -> int:
    n, score = len(m), 0
    for line in [*m, *([m[r][c] for r in range(n)] for c in range(n))]:
        run = 1
        for a, b in zip(line, [*line[1:], None]):
            if a == b:
                run += 1
            else:
                score += run - 2 if run >= 5 else 0
                run = 1
        text = "".join(map(str, line))
        score += 40 * sum(text.startswith(p, i) for p in ("10111010000", "00001011101") for i in range(n - 10))
    score += 3 * sum(m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1] for r in range(n - 1) for c in range(n - 1))
    return score + 10 * (abs(sum(map(sum, m)) * 20 - n * n * 10) // (n * n))


def matrix(text: str) -> list[list[int]]:
    """The squares, 1 for dark. Without the white border every code needs around it: four squares."""
    data = text.encode()
    version = next((v for v, (_, sizes) in BLOCKS.items() if len(data) + (3 if v > 9 else 2) <= sum(sizes)), None)
    if not version:
        raise ValueError("that is too long for a QR code")
    n = 17 + 4 * version
    m: list[list[int | None]] = [[None] * n for _ in range(n)]
    for top, left in ((0, 0), (0, n - 7), (n - 7, 0)):  # the three big squares
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= top + r < n and 0 <= left + c < n:
                    m[top + r][left + c] = int(0 <= r <= 6 and 0 <= c <= 6 and (r in (0, 6) or c in (0, 6) or 2 <= r <= 4 and 2 <= c <= 4))
    for y in PLACES[version]:
        for x in PLACES[version]:
            if m[y][x] is None:
                for r in range(-2, 3):
                    for c in range(-2, 3):
                        m[y + r][x + c] = int(max(abs(r), abs(c)) != 1)
    for i in range(8, n - 8):
        m[6][i] = m[i][6] = 1 - i % 2
    if version > 6:
        code = _with_check(version, 12, 0x1F25)
        for i in range(18):
            m[i // 3][n - 11 + i % 3] = m[n - 11 + i % 3][i // 3] = code >> i & 1

    def form(mask: int, into) -> None:
        code = _with_check(mask, 10, 0x537) ^ 0x5412  # the first two bits say which level of correction, and for the middle one they are 0
        for i in range(15):
            bit = code >> i & 1
            into[i if i < 6 else i + 1 if i < 8 else n - 15 + i][8] = bit
            into[8][n - 1 - i if i < 8 else 15 - i if i < 9 else 14 - i] = bit
        into[n - 8][8] = 1
    form(0, m)  # so that the data keeps out of there
    free, right, up = [], n - 1, True
    while right > 0:
        right -= right == 6
        free += [(r, c) for r in (range(n - 1, -1, -1) if up else range(n)) for c in (right, right - 1) if m[r][c] is None]
        right, up = right - 2, not up
    bits = "".join(f"{w:08b}" for w in _codewords(data, version)).ljust(len(free), "0")

    def masked(k: int) -> list[list[int]]:
        done = [[*row] for row in m]
        for (r, c), bit in zip(free, bits):
            done[r][c] = int(bit) ^ (not MASKS[k](r, c))
        form(k, done)
        return done
    return min((masked(k) for k in range(8)), key=_penalty)


def path(text: str) -> dict | None:
    """The same for an SVG: how many squares it has across with the border, and the path of the dark ones."""
    try:
        m = matrix(text)
    except ValueError:
        return None
    return {"size": len(m) + 8, "path": "".join(f"M{c + 4} {r + 4}h1v1h-1z" for r, row in enumerate(m) for c, dark in enumerate(row) if dark)}


def printed(text: str) -> str:
    """For a terminal: two squares in every character, light ones drawn, so that it works on a dark background."""
    m = [[0, 0, *row, 0, 0] for row in matrix(text)]
    empty = [0] * len(m[0])
    rows = [empty, empty, *m, empty, empty]
    rows += [empty] if len(rows) % 2 else []
    return "\n".join("".join(" ▄▀█"[2 * (1 - a) + (1 - b)] for a, b in zip(top, low)) for top, low in zip(rows[::2], rows[1::2]))
