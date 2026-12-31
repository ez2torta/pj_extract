"""Capcom LZ used inside the AFS entries (16-bit words, flags MSB first)."""
import struct


def decompress(src, limit=1 << 23, used=None, zeros=False):
    w = memoryview(src)[:len(src) // 2 * 2].cast('H')      # no copy (little-endian host)
    out, i = [], 0
    while i < len(w) and len(out) * 2 < limit:
        flags = w[i]; i += 1
        for bit in range(15, -1, -1):
            if i >= len(w):
                break
            t = w[i]; i += 1
            if not flags >> bit & 1:
                out.append(t)
                continue
            n, off = t >> 11, t & 0x7FF
            if off == 0 and not zeros:        # end marker of the original streams
                if used is not None:
                    used.append(i * 2 + 2)
                return struct.pack('<%dH' % len(out), *out)
            if n == 0:                        # long form: length in next word
                if i >= len(w):
                    return None
                n = w[i]; i += 1
                if n == 0 and off == 0:
                    if used is not None:
                        used.append(i * 2)
                    return struct.pack('<%dH' % len(out), *out)
            if off == 0:                      # zeros=True: offset 0 is a run of zeros
                out.extend([0] * n)           # (used by retranslated discs)
                continue
            if off > len(out):
                return None                   # not a compressed stream
            for _ in range(n):
                out.append(out[-off])
    return None


def compress(data, zeros=False):
    """Optimal-parse LZ: minimises the output size for this token format.

    zeros=True also emits offset-0 zero runs; only for discs whose own data
    already uses them (see decompress).
    """
    w = struct.unpack('<%dH' % (len(data) // 2), data)
    n = len(w)
    best_len, best_off = [0] * n, [0] * n
    head, prev = {}, [-1] * n
    run_off = [0] * 2048
    for i in range(n - 1):
        key = w[i] | w[i + 1] << 16
        j, depth = head.get(key, -1), 0
        if i and best_len[i - 1] > 64:        # inside a long run: reuse it
            best_len[i], best_off[i] = best_len[i - 1] - 1, best_off[i - 1]
            prev[i] = head.get(key, -1)
            head[key] = i
            continue
        top, top_off = 1, 0
        while j >= 0 and i - j <= 2047 and depth < 256:
            if i + top < n and w[j + top] == w[i + top]:
                l = 0
                while i + l < n and l < 0xFFFF and w[j + l] == w[i + l]:
                    l += 1
                if l > top:
                    top, top_off = l, i - j
                    if l >= 4096:
                        break
            j = prev[j]; depth += 1
        if top_off:
            best_len[i], best_off[i] = top, top_off
        prev[i] = head.get(key, -1)
        head[key] = i
    # cost in bits: literal 17, short match 17, long match (>31 words) 33
    cost, step = [0] * (n + 1), [1] * n
    zrun, use_zero = [0] * (n + 1), bytearray(n)
    if zeros:
        for i in range(n - 1, -1, -1):
            if not w[i]:
                zrun[i] = min(zrun[i + 1] + 1, 0xFFFF)
    for i in range(n - 1, -1, -1):
        c, s = cost[i + 1] + 17, 1
        m = best_len[i]
        for l in range(2, min(m, 31) + 1):
            if cost[i + l] + 17 <= c:
                c, s = cost[i + l] + 17, l
        if m > 31:
            for l in {m, *range(max(32, m - 40), m)}:
                if cost[i + l] + 33 < c:
                    c, s = cost[i + l] + 33, l
        z = zrun[i]
        for l in {*range(1, min(z, 31) + 1), z} if z else ():
            bits = 17 if l <= 31 else 33
            if cost[i + l] + bits < c:
                c, s, use_zero[i] = cost[i + l] + bits, l, 1
        cost[i], step[i] = c, s
    tokens, i = [], 0
    while i < n:
        l = step[i]
        if use_zero[i]:
            tokens.append((1, (l << 11,) if l <= 31 else (0, l)))
        elif l == 1:
            tokens.append((0, (w[i],)))
        elif l <= 31:
            tokens.append((1, (l << 11 | best_off[i],)))
        else:
            tokens.append((1, (best_off[i], l)))
        i += l
    tokens.append((1, (0, 0)))                # end marker
    out = []
    for k in range(0, len(tokens), 16):
        group = tokens[k:k + 16]
        out.append(sum(f << (15 - b) for b, (f, _) in enumerate(group)))
        for _, words in group:
            out.extend(words)
    return struct.pack('<%dH' % len(out), *out)
