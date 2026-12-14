# -*- coding: utf-8 -*-
"""מנוע 2 – המרות צבע (sRGB D65 <-> Lab), numpy בלבד."""
import numpy as np

M_RGB2XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                      [0.2126729, 0.7151522, 0.0721750],
                      [0.0193339, 0.1191920, 0.9503041]])
M_XYZ2RGB = np.linalg.inv(M_RGB2XYZ)
WHITE = np.array([0.95047, 1.0, 1.08883])

PAINTS = {  # קטלוג (כיול 2, Lab D65)
    "AC11": ("לבן שלג", "acryl", (96.8, -0.7, 0.8)),
    "AC01": ("לבן עתיק", "acryl", (95.2, -0.5, 5.8)),
    "AC18": ("שמנת", "acryl", (92.6, -0.1, 11.4)),
    "P622": ("אפור בהיר", "polymer", (87.0, -0.2, -0.6)),
    "AC17": ("לאטה", "acryl", (70.0, 5.5, 12.4)),
    "P624": ("מרווה", "polymer", (54.2, -6.9, 1.9)),
    "AC02": ("כחול מעושן", "acryl", (57.9, -3.8, -13.4)),
    "AC14": ("קקאו", "acryl", (39.5, 0.6, 11.1)),
    "P625": ("פחם", "polymer", (26.7, 0.0, 0.0)),
}


def srgb_to_lin(c):
    c = np.asarray(c, np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(np.asarray(c, np.float64), 0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def _f(t):
    d = 6 / 29
    return np.where(t > d ** 3, np.cbrt(t), t / (3 * d * d) + 4 / 29)


def _finv(t):
    d = 6 / 29
    return np.where(t > d, t ** 3, 3 * d * d * (t - 4 / 29))


def lin_to_lab(rgb):
    xyz = rgb @ M_RGB2XYZ.T / WHITE
    f = _f(xyz)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], -1)


def lab_to_lin(lab):
    lab = np.asarray(lab, np.float64)
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    xyz = np.stack([_finv(fx), _finv(fy), _finv(fz)], -1) * WHITE
    return xyz @ M_XYZ2RGB.T


def bgr8_to_lin(img):
    return srgb_to_lin(img[..., ::-1].astype(np.float64) / 255.0)


def lin_to_bgr8(lin):
    s = lin_to_srgb(lin)
    return np.clip(np.round(s * 255.0), 0, 255).astype(np.uint8)[..., ::-1]


def bgr8_to_lab(img):
    return lin_to_lab(bgr8_to_lin(img))


def de76(a, b):
    return float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float)))
