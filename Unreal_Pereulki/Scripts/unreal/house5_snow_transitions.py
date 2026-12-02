"""Feather the existing courtyard's three curb runs over the exposed curb faces."""

from math import sin

from courtyard5_curb_profile import ORIGIN, fit, smooth, triangulate
from house5_snow_banks import Survey, floor_sample


def curb_transition(context):
    points, triangles, colors, survey = fit(context.project / "Transfer")
    points = list(points)
    colors = list(colors)
    columns = 27
    first = 0
    for run_index, run in enumerate(survey["runs"]):
        count = run["cross_sections"]
        for station in range(count):
            row = first + station * columns
            crown = points[row + 13][2]
            near = points[row + 9][2]
            far = points[row + 26][2]
            x, y, _ = points[row + 14]
            phase = .54 + .26 * sin(x * .74 + y * .61) + .20 * sin(x * 1.47 - y * 1.28)
            cover = .77 + .23 * smooth(.16, .8, phase)
            if not run["closed"]:
                cover *= smooth(0, 8, min(station, count - station - 1))
            front = max(near + .008, crown + .045)
            for column in range(columns):
                index = row + column
                px, py, previous = points[index]
                if column < 10:
                    target = previous + .046 * smooth(3, 9, column)
                elif column <= 17:
                    target = max(crown, near) + .028 + .016 * phase
                    target += (front - target) * smooth(13, 17, column)
                else:
                    target = far + (front - far) * (1 - smooth(17, 26, column))
                amount = max(0.0, target - previous) * cover
                z = previous + amount - .006
                points[index] = px, py, z
                pavement, feather, grit, alpha = colors[index]
                colors[index] = pavement, feather, grit * (1 - .55 * smooth(.005, .055, amount)), alpha
        first += count * columns
    if first != len(points):
        raise RuntimeError("The existing curb profile has changed its cross section")
    # Using the same tile utility and normal convention keeps the tangent frame coherent at its toe.
    from courtyard5_curb_snow import smooth_normals
    normals = [(normal.x, normal.y, normal.z) for normal in smooth_normals(points, triangles, colors)]
    return ("CurbTransitions", ORIGIN,
            {"points": points, "triangles": triangles, "normals": normals, "colors": colors},
            {"kind": "transition", "runs": survey["runs"]})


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


def build(context):
    return [curb_transition(context), apron_transition(context)]
