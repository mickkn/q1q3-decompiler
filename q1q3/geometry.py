"""
:File:      q1q3/geometry.py

:Details:   Approximates quadratic patches with closed triangular-prism
            brushes and derives texture projection axes from patch UVs.

:Date:      2026-12-22
:Author:    Mick K
"""

import math

from .mapfile import Brush, Face, Patch, Vec


def sub(a: Vec, b: Vec) -> Vec:
    return tuple(x - y for x, y in zip(a, b))


def dot(a: Vec, b: Vec) -> float:
    return sum(x * y for x, y in zip(a, b))


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def patch_brushes(patch: Patch, subdivisions: int, thickness: float) -> tuple[list[Brush], int]:
    brushes = []
    degenerate = 0

    def sample(x: int, y: int, u: float, v: float) -> list[float]:
        bu = ((1 - u) ** 2, 2 * u * (1 - u), u * u)
        bv = ((1 - v) ** 2, 2 * v * (1 - v), v * v)
        return [
            sum(bu[i] * bv[j] * patch.grid[x + i][y + j][axis] for i in range(3) for j in range(3))
            for axis in range(5)
        ]

    for x in range(0, len(patch.grid) - 2, 2):
        for y in range(0, len(patch.grid[0]) - 2, 2):
            grid = [
                [sample(x, y, i / subdivisions, j / subdivisions) for j in range(subdivisions + 1)]
                for i in range(subdivisions + 1)
            ]
            for i in range(subdivisions):
                for j in range(subdivisions):
                    a, b, c, d = grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]
                    for tri in ((a, b, c), (a, c, d)):
                        brush = prism(tri, patch.texture, thickness)
                        if brush is None:
                            degenerate += 1
                        else:
                            brushes.append(brush)
    return brushes, degenerate


def prism(triangle: tuple, texture: str, thickness: float) -> Brush | None:
    front = [tuple(vertex[:3]) for vertex in triangle]
    normal = cross(sub(front[1], front[0]), sub(front[2], front[0]))
    length = math.sqrt(dot(normal, normal))
    if length < 1e-6:
        return None
    offset = tuple(-thickness * value / length for value in normal)
    back = [tuple(value + delta for value, delta in zip(point, offset)) for point in front]
    center = tuple(sum(point[axis] for point in front + back) / 6 for axis in range(3))
    faces = []
    polygons = [(front, True), (back, False)]
    polygons += [([front[i], back[i], front[(i + 1) % 3]], False) for i in range(3)]
    for points, visible in polygons:
        points = list(points)
        uv = [tuple(vertex[3:]) for vertex in triangle] if visible else None
        # Quake plane point winding has its cross-product pointing into the solid.
        if dot(cross(sub(points[1], points[0]), sub(points[2], points[0])), sub(center, points[0])) < 0:
            points[1], points[2] = points[2], points[1]
            if uv:
                uv[1], uv[2] = uv[2], uv[1]
        faces.append(Face(
            points, texture if visible else "__q1q3_skip", [0, 1, 1],
            axes=[[1, 0, 0, 0], [0, 1, 0, 0]], uv=uv,
        ))
    return Brush(faces)


def set_patch_uv(face: Face, width: int, height: int) -> None:
    a, b = sub(face.points[1], face.points[0]), sub(face.points[2], face.points[0])
    aa, ab, bb = dot(a, a), dot(a, b), dot(b, b)
    determinant = aa * bb - ab * ab
    axes = []
    for axis, size in enumerate((width, height)):
        values = [uv[axis] * size for uv in face.uv]
        du, dv = values[1] - values[0], values[2] - values[0]
        s = (du * bb - dv * ab) / determinant
        t = (dv * aa - du * ab) / determinant
        gradient = tuple(s * x + t * y for x, y in zip(a, b))
        axes.append([*gradient, values[0] - dot(gradient, face.points[0])])
    face.axes = axes
    face.projection = [0, 1, 1]
