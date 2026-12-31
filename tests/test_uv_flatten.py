"""Раскладка на плоскость: известные формы с известным ответом."""
import numpy as np
import pytest

from buildbible.extensions.mesh_check.flatten import flatten, serve


def sheet(nx, ny, at):
    i, j = np.meshgrid(np.arange(nx + 1), np.arange(ny + 1))
    points = np.array([at(a, b) for a, b in zip(i.ravel() / nx, j.ravel() / ny)], float)
    a = (np.arange(ny)[:, None] * (nx + 1) + np.arange(nx)).ravel()
    return points, np.concatenate([np.stack([a, a + 1, a + nx + 2], 1), np.stack([a, a + nx + 2, a + nx + 1], 1)])


def bend(u, v):
    return [np.cos(u * 6), np.sin(u * 6), v * 2]


def test_tube_unrolls_without_stretch():
    points, faces = sheet(40, 12, bend)
    uv, report, s, _ = flatten(points, faces)
    assert report["flipped"] == 0
    assert abs(s - 1).max() < 0.01
    size = np.ptp(uv @ np.linalg.svd(uv - uv.mean(0), full_matrices=False)[2].T, axis=0)
    assert size == pytest.approx([6, 2], rel=0.02)      # лист того же размера, что труба


def test_dome_stretches_a_little_and_never_flips():
    points, faces = sheet(24, 24, lambda u, v: [(u - .5) * 2, (v - .5) * 2, np.sqrt(3 - (2 * u - 1) ** 2 - (2 * v - 1) ** 2)])
    _, report, s, _ = flatten(points, faces)
    assert report["flipped"] == 0 and 1.01 < s.max() < 1.6 and s.min() > 0.7


def ball(degrees, around=36, down=24):
    """Шар с дырой внизу: чем больше градусов, тем уже горловина и труднее уложить."""
    points, faces = [[0, 0, 1]], [[0, 1 + i, 1 + (i + 1) % around] for i in range(around)]
    for row in range(1, down + 1):
        a = np.radians(degrees) * row / down
        points += [[np.sin(a) * np.cos(t), np.sin(a) * np.sin(t), np.cos(a)] for t in np.linspace(0, 2 * np.pi, around, endpoint=False)]
    for row in range(down - 1):
        for i in range(around):
            a, b = 1 + row * around + i, 1 + row * around + (i + 1) % around
            faces += [[a, a + around, b + around], [a, b + around, b]]
    return np.array(points, float), np.array(faces)


def test_narrow_neck_restarts_and_stays_clean():      # здесь быстрый путь складывает кусок, спасает только второй
    _, report, s, _ = flatten(*ball(172))
    assert report["restarted"] == 1 and report["flipped"] == 0 and s.min() > 0.1


def test_bumpy_sheet_stays_clean():
    rng = np.random.default_rng(3)
    bumps = rng.uniform(0, 1, (14, 2))
    points, faces = sheet(40, 40, lambda u, v: [u, v, sum(0.35 * np.exp(-((u - a) ** 2 + (v - b) ** 2) / 0.003) for a, b in bumps)])
    _, report, s, _ = flatten(points, faces)
    assert report["flipped"] == 0 and s.min() > 0


def test_two_pieces_and_bad_triangle_keep_common_scale():
    a, fa = sheet(10, 10, lambda u, v: [u, v, 0])
    b, fb = sheet(10, 10, lambda u, v: [u * 3, 0, v * 3 + 5])
    b[5] = b[4]      # схлопнутая сторона
    uv, report, _, chart = flatten(np.concatenate([a, b]), np.concatenate([fa, fb + len(a)]))
    assert report["charts"] == 2 and report["flipped"] == 0 and set(chart) == {0, 1}
    span = [np.linalg.norm(np.ptp(part, axis=0)) for part in (uv[:len(a)], uv[len(a):])]
    assert 2 < span[1] / span[0] < 4.5


def test_exchange_refuses_broken_input():
    with pytest.raises(ValueError):
        serve(b"\x01\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00")
