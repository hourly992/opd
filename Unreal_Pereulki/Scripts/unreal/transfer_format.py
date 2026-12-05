"""Read the Unity exporter data without requiring Unreal."""

import json
import math
import struct
from pathlib import Path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def vector_to_unreal(value, factor=1.0):
    """Unity right/up/forward to Unreal forward/right/up."""
    return value[2] * factor, value[0] * factor, value[1] * factor


def vec(value):
    if isinstance(value, dict):
        return value["x"], value["y"], value["z"]
    return tuple(value)


def matrix(value):
    if isinstance(value, dict):
        return tuple(value[f"m{row}{column}"] for row in range(4) for column in range(4))
    if len(value) == 4 and all(isinstance(row, list) for row in value):
        return tuple(element for row in value for element in row)
    if len(value) == 16:
        return tuple(value)
    raise ValueError(f"Unexpected matrix: {value!r}")


IDENTITY = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)


def multiply(left, right):
    return tuple(
        sum(left[row * 4 + index] * right[index * 4 + column] for index in range(4))
        for row in range(4)
        for column in range(4)
    )


def transform_point(transform, point, is_vector=False):
    x, y, z = point
    return tuple(
        transform[index] * x + transform[index + 1] * y + transform[index + 2] * z
        + (0.0 if is_vector else transform[index + 3])
        for index in (0, 4, 8)
    )


def _dot(one, two):
    return sum(a * b for a, b in zip(one, two))


def _cross(one, two):
    x, y, z = one
    a, b, c = two
    return y * c - z * b, z * a - x * c, x * b - y * a


def _divide(column, divisor):
    return tuple(element / divisor for element in column)


def _rotation_quaternion(columns):
    a, d, g = columns[0]
    b, e, h = columns[1]
    c, f, i = columns[2]
    trace = a + e + i
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2.0
        return (h - f) / s, (c - g) / s, (d - b) / s, 0.25 * s
    if a > e and a > i:
        s = math.sqrt(1.0 + a - e - i) * 2.0
        return 0.25 * s, (b + d) / s, (c + g) / s, (h - f) / s
    if e > i:
        s = math.sqrt(1.0 + e - a - i) * 2.0
        return (b + d) / s, 0.25 * s, (f + h) / s, (c - g) / s
    s = math.sqrt(1.0 + i - a - e) * 2.0
    return (c + g) / s, (f + h) / s, 0.25 * s, (d - b) / s


def decompose(transform):
    """Return UE TRS and whether the original affine transform requires baking."""
    translation = vector_to_unreal((transform[3], transform[7], transform[11]), 100.0)
    columns = [vector_to_unreal((transform[i], transform[i + 4], transform[i + 8]))
               for i in (2, 0, 1)]
    scales = [math.sqrt(_dot(column, column)) for column in columns]
    if min(scales) < 1e-9:
        return translation, (0, 0, 0, 1), (1, 1, 1), True
    unit = [_divide(column, scale) for column, scale in zip(columns, scales)]
    if max(abs(_dot(unit[a], unit[b])) for a, b in ((0, 1), (0, 2), (1, 2))) > 1e-5:
        return translation, (0, 0, 0, 1), (1, 1, 1), True
    if _dot(_cross(unit[0], unit[1]), unit[2]) < 0:
        unit[0] = tuple(-value for value in unit[0])
        scales[0] *= -1.0
    return translation, _rotation_quaternion(unit), tuple(scales), False


def linear_part(transform):
    return tuple(0.0 if index in (3, 7, 11) else value
                 for index, value in enumerate(transform))


def area_basis(transform):
    """Cofactor matrix, preserving normal direction after a shear or reflection."""
    a, b, c = transform[0:3]
    d, e, f = transform[4:7]
    g, h, i = transform[8:11]
    return (e*i-f*h, f*g-d*i, d*h-e*g, 0, c*h-b*i, a*i-c*g,
            b*g-a*h, 0, b*f-c*e, c*d-a*f, a*e-b*d, 0, 0, 0, 0, 1)


def is_mirrored(transform, basis):
    return sum(a * b for a, b in zip(transform[:3], basis[:3])) < 0.0


def unit_vector(values):
    length = math.sqrt(sum(value * value for value in values))
    return tuple(value / length for value in values) if length else (0, 0, 0)


def local_placement(x, y, z, yaw, horizontal, vertical):
    sine = math.sin(yaw) * horizontal
    cosine = math.cos(yaw) * horizontal
    return (cosine, 0.0, sine, x, 0.0, vertical, 0.0, y,
            -sine, 0.0, cosine, z, 0.0, 0.0, 0.0, 1.0)


def read_placements(path, count=None):
    data = Path(path).read_bytes()
    if len(data) % 24 or (count is not None and len(data) != count * 24):
        raise ValueError(f"Invalid foliage placement length for {path}")
    return struct.iter_unpack("<6f", data)


class MeshData:
    def __init__(self, entry, path):
        source = Path(path).read_bytes()
        offset = 0
        vertex_count = entry["vertexCount"]

        def field(count, layout):
            nonlocal offset
            size = struct.calcsize(layout) * count
            end = offset + size
            if end > len(source):
                raise ValueError(f"Mesh data ends at byte {len(source)}, expected {end}")
            result = list(struct.iter_unpack(layout, memoryview(source)[offset:end]))
            offset = end
            return result

        self.vertices = field(vertex_count, "<3f")
        self.normals = field(vertex_count, "<3f") if entry["hasNormals"] else []
        if entry["hasTangents"]:
            offset += vertex_count * struct.calcsize("<4f")
        self.colors = field(vertex_count, "<4B") if entry["hasColors"] else []
        self.uvs = [
            field(vertex_count, f"<{dimension}f") if dimension else []
            for dimension in entry["uvDimensions"]
        ]
        self.submeshes = [
            (submesh["topology"], [row[0] for row in field(submesh["indexCount"], "<I")])
            for submesh in entry["submeshes"]
        ]
        if offset != len(source):
            raise ValueError(f"Mesh records leave {len(source) - offset} trailing bytes")
