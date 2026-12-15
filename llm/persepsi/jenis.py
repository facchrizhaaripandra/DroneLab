"""Jenis cacat untuk /detect (kontrak v0.3 bagian 4): potongan kotak defect -> retak atau karat.

Tahap kedua sesudah YOLO. Hanya numpy, supaya layanan dan CI tidak butuh paket baru.
- Potongan = kotak YOLO ditambah margin 20 % tiap sisi; bagian dalam = kotak, cincin = margin.
- Fitur: kegelapan (retak = garis hitam), piksel gelap di sepanjang diagonal kotak (retak =
  batang tipis dari sudut ke sudut, karat = bercak yang memenuhi kotak), bentuk piksel yang
  menonjol, ukuran kotak, dan warna (karat 0xb5532a, beda warna dalam dan cincin).
  /detect tidak menerima mode kamera, jadi foto panas dikenali dari warna seluruh gambar; di foto
  panas fitur warna dimatikan karena seluruh dinding berwarna jingga.
- Model: regresi logistik L2 (Newton), lalu temperature scaling pada split validasi, supaya
  kind_conf bisa dipakai dengan ambang 0,5 (replan M5 di B).
Bobot: models/jenis_v3.json (persepsi/latih_jenis.py). Gambar masukan BGR seperti cv2.imdecode.
"""

import json
from pathlib import Path

import numpy as np

KINDS = ("retak", "karat")  # indeks 0 dan 1; p = peluang karat
MARGIN = 0.2
MIN_SIDE_PX = 4.0
WEIGHTS_FILE = "models/jenis_v3.json"
FORMAT = 1


def _hsv(rgb):
    """rgb float 0..1 (..., 3) -> h derajat, s, v."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    v = rgb.max(-1)
    c = v - rgb.min(-1)
    s = np.where(v > 0, c / np.maximum(v, 1e-9), 0.0)
    cz = np.maximum(c, 1e-9)
    h = np.where(v == r, ((g - b) / cz) % 6, np.where(v == g, (b - r) / cz + 2, (r - g) / cz + 4))
    return np.where(c > 0, h * 60.0, 0.0), s, v


def _rust(h, s, v):
    return (h >= 8) & (h <= 32) & (s > 0.5) & (v > 0.45) & (v < 0.9)


def _elongation(mask):
    """0 = garis lurus, 1 = bulat; 0 juga bila piksel terlalu sedikit."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 3:
        return 0.0
    cov = np.cov(np.stack([xs, ys]).astype(float))
    lo, hi = np.linalg.eigvalsh(cov)
    return float(np.sqrt(max(lo, 0.0) / hi)) if hi > 1e-9 else 0.0


def thermal_score(frame):
    """Bagian gambar yang berwarna palet panas (jingga); foto normal hampir 0."""
    rgb = frame[::8, ::8, ::-1].astype(float) / 255.0
    h, s, _ = _hsv(rgb)
    return float(np.mean((h >= 10) & (h <= 45) & (s > 0.35)))


def _diagonal(mask, inner, x1, y1, x2, y2, xx, yy):
    """Isi pita sepanjang diagonal kotak dikurangi isi di luar pita, diagonal yang paling cocok.

    Retak digambar sebagai batang tipis, jadi kotaknya terentang dari sudut ke sudut dan pikselnya
    berkumpul di salah satu diagonal; karat berupa bercak yang memenuhi kotak.
    """
    if not inner.any():
        return 0.0
    band = max(1.0, 0.15 * min(x2 - x1, y2 - y1))
    best = -1.0
    for ax, ay, bx, by in ((x1, y1, x2, y2), (x1, y2, x2, y1)):
        dx, dy = bx - ax, by - ay
        dist = np.abs(dy * (xx - ax) - dx * (yy - ay)) / max(np.hypot(dx, dy), 1e-9)
        near = inner & (dist <= band)
        far = inner & (dist > band)
        if near.any():
            score = float(mask[near].mean()) - (float(mask[far].mean()) if far.any() else 0.0)
            best = max(best, score)
    return best


BASE_FEATURES = 17


def _base(frame, box):
    hgt, wid = frame.shape[:2]
    x1, y1, x2, y2 = (float(v) for v in box)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    bw, bh = max(x2 - x1, MIN_SIDE_PX), max(y2 - y1, MIN_SIDE_PX)
    ox1, ox2 = (
        int(max(0, np.floor(cx - bw * (0.5 + MARGIN)))),
        int(min(wid, np.ceil(cx + bw * (0.5 + MARGIN)))),
    )
    oy1, oy2 = (
        int(max(0, np.floor(cy - bh * (0.5 + MARGIN)))),
        int(min(hgt, np.ceil(cy + bh * (0.5 + MARGIN)))),
    )
    if ox2 - ox1 < 2 or oy2 - oy1 < 2:
        return np.zeros(BASE_FEATURES)
    crop = frame[oy1:oy2, ox1:ox2, ::-1].astype(float) / 255.0
    yy, xx = np.mgrid[oy1:oy2, ox1:ox2]
    inner = (xx >= cx - bw / 2) & (xx < cx + bw / 2) & (yy >= cy - bh / 2) & (yy < cy + bh / 2)
    if not inner.any():
        inner[:] = True
    box_px = (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)
    ring = ~inner if (~inner).any() else inner
    h, s, v = _hsv(crop)
    rust = _rust(h, s, v)
    ring_v = float(np.median(v[ring]))
    dark = v < 0.55 * ring_v
    ring_rgb = np.median(crop[ring], axis=0)
    distinct = np.linalg.norm(crop - ring_rgb, axis=-1) > 0.15
    diff = crop[inner].mean(0) - crop[ring].mean(0)
    return np.array(
        [
            float(np.mean(v[inner] < 0.2)),
            float(np.mean(dark[inner])),
            float(np.mean(rust[inner])),
            float(np.mean(rust[ring])),
            *diff.tolist(),
            float(np.std(v[inner])),
            float(np.mean(s[inner]) - np.mean(s[ring])),
            float(np.mean(distinct[inner])),
            _elongation(dark & inner),
            _elongation(distinct & inner),
            abs(float(np.log(bw / bh))),
            float(np.log(bw * bh)),
            ring_v,
            _diagonal(dark, inner, *box_px, xx + 0.5, yy + 0.5),
            _diagonal(distinct, inner, *box_px, xx + 0.5, yy + 0.5),
        ]
    )


COLOR = [2, 3, 4, 5, 6, 8]  # warna karat, beda RGB dan saturasi: tidak bermakna di palet panas
SHAPE = [i for i in range(BASE_FEATURES) if i not in COLOR]


def features(frame, box):
    """Fitur gelap dan bentuk, fitur warna x (1 - penanda foto panas), lalu penanda itu sendiri.

    Di foto panas seluruh dinding jingga, jadi warna karat menyala di mana-mana; warna hanya dipakai
    untuk foto normal, sedangkan garis gelap di diagonal kotak berlaku di kedua mode.
    """
    f = _base(frame, box)
    t = thermal_score(frame)
    return np.concatenate([f[SHAPE], f[COLOR] * (1 - t), [t]])


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -60, 60)))


def _fit_logistic(x, y, l2):
    """Regresi logistik L2 dengan Newton; x sudah dibakukan. Bias tidak diregularisasi."""
    xb = np.hstack([x, np.ones((len(x), 1))])
    w = np.zeros(xb.shape[1])
    reg = np.full(xb.shape[1], l2)
    reg[-1] = 0.0
    for _ in range(50):
        p = _sigmoid(xb @ w)
        grad = xb.T @ (p - y) + reg * w
        hess = (xb * (p * (1 - p))[:, None]).T @ xb + np.diag(reg + 1e-6)
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.max(np.abs(step)) < 1e-8:
            break
    return w[:-1], float(w[-1])


def _nll(z, y, t):
    p = np.clip(_sigmoid(z / t), 1e-12, 1 - 1e-12)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def fit_temperature(logits, y):
    """Suhu T > 0 yang meminimalkan log loss sigmoid(logit / T) (temperature scaling)."""
    z, y = np.asarray(logits, float), np.asarray(y, float)
    grid = np.exp(np.linspace(np.log(0.05), np.log(50.0), 400))
    return float(min(grid, key=lambda t: _nll(z, y, t)))


class Classifier:
    def __init__(self, mean, std, w, b, temperature=1.0, info=None):
        self.mean, self.std = np.asarray(mean, float), np.asarray(std, float)
        self.w, self.b = np.asarray(w, float), float(b)
        self.temperature = float(temperature)
        self.info = dict(info or {})

    def logits(self, x):
        return ((np.atleast_2d(x) - self.mean) / self.std) @ self.w + self.b

    def proba(self, x):
        """Peluang karat sesudah kalibrasi."""
        return _sigmoid(self.logits(x) / self.temperature)

    def classify(self, frame, box):
        """("retak" | "karat", keyakinan 0,5..1)."""
        p = float(self.proba(features(frame, box))[0])
        kind = KINDS[1] if p >= 0.5 else KINDS[0]
        return kind, round(max(p, 1 - p), 3)

    def to_dict(self):
        return {
            "format": FORMAT,
            "kinds": list(KINDS),
            "margin": MARGIN,
            "features": len(self.w),
            "mean": self.mean.tolist(),
            "std": self.std.tolist(),
            "w": self.w.tolist(),
            "b": self.b,
            "temperature": self.temperature,
            "info": self.info,
        }

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")


def load(path):
    """Classifier dari berkas bobot; None bila tidak ada atau tidak cocok dengan kode ini."""
    p = Path(path)
    if not p.exists():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    n = len(features(np.zeros((8, 8, 3), np.uint8), [2, 2, 6, 6]))
    if d.get("format") != FORMAT or d.get("features") != n:
        return None
    return Classifier(d["mean"], d["std"], d["w"], d["b"], d["temperature"], d.get("info"))


def train(x, y, xv, yv, l2_grid=(0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0)):
    """Latih di (x, y), pilih L2 dan suhu di (xv, yv). y: 0 = retak, 1 = karat."""
    x, y, xv, yv = (np.asarray(a, float) for a in (x, y, xv, yv))
    mean = x.mean(0)
    std = x.std(0)
    std[std < 1e-9] = 1.0
    xs, xvs = (x - mean) / std, (xv - mean) / std
    best = None
    for l2 in l2_grid:
        w, b = _fit_logistic(xs, y, l2)
        z = xvs @ w + b
        acc = float(np.mean((z >= 0) == (yv == 1)))
        key = (acc, -_nll(z, yv, 1.0))
        if best is None or key > best[0]:
            best = (key, l2, w, b, z)
    _, l2, w, b, z = best
    t = fit_temperature(z, yv)
    info = {"l2": l2, "val_acc": round(best[0][0], 4), "n_train": len(y), "n_val": len(yv)}
    return Classifier(mean, std, w, b, t, info)
