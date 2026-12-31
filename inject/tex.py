"""Dreamcast PowerVR texture codec: square twiddled, 16bpp or VQ."""
import numpy as np

FORMATS = {0: 'argb1555', 1: 'rgb565', 2: 'argb4444'}
# channel layout: (channel index in RGBA, shift, bits)
LAYOUT = {
    'argb1555': [(3, 15, 1), (0, 10, 5), (1, 5, 5), (2, 0, 5)],
    'rgb565': [(0, 11, 5), (1, 5, 6), (2, 0, 5)],
    'argb4444': [(3, 12, 4), (0, 8, 4), (1, 4, 4), (2, 0, 4)],
}


def twiddle_order(side):
    """index[y, x] -> position in twiddled data (y in the even bits)."""
    v = np.arange(side)
    spread = sum(((v >> b) & 1) << (2 * b) for b in range(11))
    return spread[:, None] | (spread[None, :] << 1)


def unpack(words, fmt):
    rgba = np.full(words.shape + (4,), 255, np.uint8)
    for ch, shift, bits in LAYOUT[fmt]:
        v = (words >> shift) & ((1 << bits) - 1)
        rgba[..., ch] = v.astype(np.uint32) * 255 // ((1 << bits) - 1)
    return rgba


def pack(rgba, fmt):
    words = np.zeros(rgba.shape[:-1], np.uint16)
    for ch, shift, bits in LAYOUT[fmt]:
        top = (1 << bits) - 1
        words |= (((rgba[..., ch].astype(np.uint32) * top + 127) // 255) << shift).astype(np.uint16)
    return words


def decode(data, side, fmt, vq):
    """Return RGBA in the orientation Flycast dumps it (row 0 = first row)."""
    if not vq:
        words = np.frombuffer(data, '<u2', side * side)[twiddle_order(side)]
        return unpack(words, fmt)
    book = np.frombuffer(data, '<u2', 1024).reshape(256, 4)
    idx = np.frombuffer(data, np.uint8, side * side // 4, 2048)[twiddle_order(side // 2)]
    out = np.zeros((side, side), np.uint16)
    for k, (dx, dy) in enumerate([(0, 0), (0, 1), (1, 0), (1, 1)]):
        out[dy::2, dx::2] = book[idx, k]
    return unpack(out, fmt)


def _kmeans(vectors, weights, k, iterations=25):
    rng = np.random.default_rng(1)
    centres = [vectors[np.argmax(weights)]]
    dist = ((vectors - centres[0]) ** 2).sum(1)
    for _ in range(k - 1):                    # k-means++ seeding
        p = dist * weights
        centres.append(vectors[rng.choice(len(vectors), p=p / p.sum())])
        dist = np.minimum(dist, ((vectors - centres[-1]) ** 2).sum(1))
    c = np.array(centres)
    for _ in range(iterations):
        d = (vectors ** 2).sum(1)[:, None] - 2 * vectors @ c.T + (c ** 2).sum(1)
        label = d.argmin(1)
        total = np.bincount(label, weights, k)
        used = total > 0
        for dim in range(c.shape[1]):
            c[used, dim] = np.bincount(label, weights * vectors[:, dim], k)[used] / total[used]
    d = (vectors ** 2).sum(1)[:, None] - 2 * vectors @ c.T + (c ** 2).sum(1)
    return c, d.argmin(1)


def encode(rgba, fmt, vq, colours=256):
    side = rgba.shape[0]
    words = pack(rgba, fmt)
    if not vq:
        out = np.zeros(side * side, np.uint16)
        out[twiddle_order(side)] = words
        return out.tobytes()
    blocks = np.stack([words[dy::2, dx::2] for dx, dy in [(0, 0), (0, 1), (1, 0), (1, 1)]], -1)
    uniq, inverse, count = np.unique(blocks.reshape(-1, 4), axis=0, return_inverse=True, return_counts=True)
    if len(uniq) <= colours:                  # lossless
        book, label = uniq, np.arange(len(uniq))
    else:
        vec = unpack(uniq, fmt).astype(np.float64).reshape(len(uniq), 16)
        centres, label = _kmeans(vec, count.astype(np.float64), colours)
        book = pack(np.clip(centres + 0.5, 0, 255).astype(np.uint8).reshape(colours, 4, 4), fmt)
    full = np.zeros((256, 4), np.uint16)
    full[:len(book)] = book
    idx = np.zeros(side * side // 4, np.uint8)
    idx[twiddle_order(side // 2)] = label[inverse.reshape(-1)].reshape(side // 2, side // 2)
    return full.tobytes() + idx.tobytes()
