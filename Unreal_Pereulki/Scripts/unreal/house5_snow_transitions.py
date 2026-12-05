"""Blend the lawn snow into the path below the east wing of House 5."""

from math import sin

from courtyard5_curb_profile import smooth, triangulate
from house5_snow_banks import Survey, floor_sample


def apron_transition(context):
    """Find the lawn-to-path texture boundary below the east wing, then blend across it."""
    survey = Survey(context.project / "Transfer")
    length, columns = 99, 17
    origin = (21.5, 6.7, 0)
    points, colors = [], []
    for station in range(length):
        x = 17.1 + station * .10
        # The surveyed path bends toward the wall at its east end.
        candidates = [5.55 + i * .035 for i in range(80)]
        boundary = next(y for y in candidates if floor_sample(survey, x, y)[1] > .5)
        longitudinal = smooth(0, 10, min(station, length - 1 - station))
        width = .51 + .07 * sin(station * .16)
        for col in range(columns):
            t = (col - (columns - 1) * .5) / ((columns - 1) * .5)
            y = boundary + width * t
            z, _ = floor_sample(survey, x, y)
            cover = .026 * longitudinal * (1 - smooth(.40, 1.0, abs(t)))
            side = smooth(-.84, .83, t + .12 * sin(x * 7.31))
            points.append((x - origin[0], y - origin[1], z + cover - .004))
            colors.append((side, .0, .0, .0))
    triangles = triangulate(0, length, columns, False)
    return ("PavedApron", origin,
            {"points": points, "triangles": triangles, "normals": [(0, 0, 1)] * len(points), "colors": colors},
            {"kind": "transition", "runs": [{"name": "Отмостка восточного крыла", "length_m": 9.8}]})
