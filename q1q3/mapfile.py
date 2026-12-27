"""
:File:      q1q3/mapfile.py

:Details:   Parses axial and Valve 220 brushes and Quake III quadratic
            patches, and writes converted Quake MAP entities and faces.

:Date:      2026-12-22
:Author:    Mick K
"""

from dataclasses import dataclass, field
import math
import re

from .model import ConversionError

Vec = tuple[float, float, float]
TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|[{}()[\]]|[^\s{}()[\]"]+', re.S)


def tokens(text: str) -> list[str]:
    result = []
    position = 0
    for match in TOKEN.finditer(text):
        if text[position:match.start()].strip():
            raise ConversionError("Invalid or unterminated quoted string in map/shader.")
        value = match.group()
        if not value.startswith(("//", "/*")):
            result.append(value)
        position = match.end()
    if text[position:].strip():
        raise ConversionError("Invalid trailing map/shader text.")
    return result


def unquote(value: str) -> str:
    if value.startswith('"'):
        return value[1:-1].replace(r"\"", '"').replace(r"\\", "\\")
    return value


def quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', r"\"").replace("\n", " ") + '"'


def number(value: str) -> float:
    try:
        result = float(value)
    except ValueError as exc:
        raise ConversionError(f"Expected a number, got {value!r}.") from exc
    if not math.isfinite(result):
        raise ConversionError("Non-finite map coordinates or texture projection.")
    return result


def fmt(value: float) -> str:
    return f"{value:.9g}"


def fmt_offset(value: float) -> str:
    nearest = math.floor(abs(value) / 2 + 0.5) * 2
    return str(-nearest if value < 0 else nearest)


def fmt_scale(value: float) -> str:
    for decimals in range(4):
        rounded = round(value, decimals)
        if rounded and abs(value - rounded) <= 0.000001:
            return fmt(rounded)
    return fmt(value)


def clean_axis_components(axes: list[list[float]]) -> list[list[float]]:
    original = [axis[:3] for axis in axes]
    cleaned = [[0 if abs(value) <= 0.00001 else value for value in axis] for axis in original]
    if any(any(axis) and not any(clean) for axis, clean in zip(original, cleaned)):
        return original

    def cross(a: list[float], b: list[float]) -> tuple[float, float, float]:
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    if any(cross(*original)) and not any(cross(*cleaned)):
        return original
    return cleaned


@dataclass
class Face:
    points: list[Vec]
    texture: str
    projection: list[float]
    axes: list[list[float]] | None = None
    flags: list[str] = field(default_factory=list)
    uv: list[tuple[float, float]] | None = None

    def resize(self, ratio_x: float, ratio_y: float) -> None:
        if self.axes:
            self.axes[0][3] *= ratio_x
            self.axes[1][3] *= ratio_y
        else:
            self.projection[0] *= ratio_x
            self.projection[1] *= ratio_y
        self.projection[-2] /= ratio_x
        self.projection[-1] /= ratio_y

    def render(self) -> str:
        points = " ".join("( " + " ".join(map(fmt, point)) + " )" for point in self.points)
        axes = ""
        if self.axes:
            components = clean_axis_components(self.axes)
            axes = " ".join(
                "[ " + " ".join([*(fmt(value) for value in direction), fmt_offset(axis[3])]) + " ]"
                for axis, direction in zip(self.axes, components)
            ) + " "
            projection = [fmt(self.projection[0]), *(fmt_scale(value) for value in self.projection[-2:])]
        else:
            projection = [*(fmt_offset(value) for value in self.projection[:2]),
                          fmt(self.projection[2]), *(fmt_scale(value) for value in self.projection[-2:])]
        return f"{points} {self.texture} {axes}{' '.join(projection)}"


@dataclass
class Brush:
    faces: list[Face]


@dataclass
class Patch:
    texture: str
    grid: list[list[list[float]]]


@dataclass
class Entity:
    properties: dict[str, str] = field(default_factory=dict)
    brushes: list[Brush] = field(default_factory=list)
    patches: list[Patch] = field(default_factory=list)


class Parser:
    def __init__(self, text: str):
        self.items = tokens(text)
        self.index = 0

    def peek(self) -> str:
        return self.items[self.index] if self.index < len(self.items) else ""

    def take(self, expected: str | None = None) -> str:
        value = self.peek()
        if not value or (expected is not None and value != expected):
            raise ConversionError(f"Map syntax: expected {expected or 'a token'}, got {value or 'end of file'}.")
        self.index += 1
        return value

    def group(self, opening: str = "(", closing: str = ")") -> list[float]:
        self.take(opening)
        result = []
        while self.peek() != closing:
            result.append(number(self.take()))
        self.take(closing)
        return result

    def face(self) -> Face:
        points = [self.group() for _ in range(3)]
        if any(len(point) != 3 for point in points):
            raise ConversionError("Brush planes must have three 3D points.")
        texture = unquote(self.take())
        axes = [self.group("[", "]") for _ in range(2)] if self.peek() == "[" else None
        if axes and any(len(axis) != 4 for axis in axes):
            raise ConversionError("Valve 220 texture axes must have four components.")
        projection = [number(self.take()) for _ in range(3 if axes else 5)]
        if 0 in projection[-2:]:
            raise ConversionError(f"Zero texture scale on {texture}.")
        flags = []
        while self.peek() not in ("(", "}", ""):
            flag = self.take()
            number(flag)
            flags.append(flag)
        return Face([tuple(p) for p in points], texture, projection, axes, flags)

    def patch(self) -> Patch:
        self.take("patchDef2")
        self.take("{")
        texture = unquote(self.take())
        header = self.group()
        if len(header) != 5:
            raise ConversionError("Invalid patchDef2 dimensions.")
        width, height = int(header[0]), int(header[1])
        if width != header[0] or height != header[1] or not (3 <= width <= 99 and 3 <= height <= 99):
            raise ConversionError("Patch dimensions must be odd integers between 3 and 99.")
        if width % 2 == 0 or height % 2 == 0:
            raise ConversionError("Quadratic patch dimensions must be odd.")
        self.take("(")
        grid = []
        for _ in range(width):
            self.take("(")
            row = [self.group() for _ in range(height)]
            self.take(")")
            if any(len(point) != 5 for point in row):
                raise ConversionError("Patch control points need x y z u v.")
            grid.append(row)
        self.take(")")
        self.take("}")
        return Patch(texture, grid)

    def parse(self) -> list[Entity]:
        entities = []
        while self.peek():
            self.take("{")
            entity = Entity()
            while self.peek() != "}":
                if self.peek() == "{":
                    self.take("{")
                    if self.peek() == "patchDef2":
                        entity.patches.append(self.patch())
                    elif self.peek() == "(":
                        faces = []
                        while self.peek() == "(":
                            faces.append(self.face())
                        if len(faces) < 4:
                            raise ConversionError("A brush needs at least four planes.")
                        entity.brushes.append(Brush(faces))
                    else:
                        raise ConversionError(
                            f"Unsupported geometry {self.peek()!r}. Export axial or Valve 220 MAP "
                            "from NetRadiant-custom (q3map2 -convert -format map_220)."
                        )
                    self.take("}")
                else:
                    key = unquote(self.take())
                    if key in ("{", "}", "(", ")"):
                        raise ConversionError("Invalid entity property.")
                    entity.properties[key] = unquote(self.take())
            self.take("}")
            entities.append(entity)
        if not entities or entities[0].properties.get("classname") != "worldspawn":
            raise ConversionError("The first map entity must be worldspawn.")
        return entities


def render(entities: list[Entity]) -> str:
    lines = ["// q1q3: Quake / QuakeWorld; Valve 220 projections are supported by ericw-tools."]
    for entity in entities:
        lines.append("{")
        lines.extend(f"{quoted(key)} {quoted(value)}" for key, value in entity.properties.items())
        for brush in entity.brushes:
            lines.append("{")
            lines.extend(face.render() for face in brush.faces)
            lines.append("}")
        lines.append("}")
    return "\n".join(lines) + "\n"
