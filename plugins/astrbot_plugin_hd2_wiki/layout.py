"""Choose column boundaries for a single Wiki image, in source reading order."""


def table_breaks(breaks, groups, limit):
    """Keep the table whole if it fits. Split oversized column groups only between data rows."""
    start, end = groups[0][0], groups[-1][1]
    breaks[start] = breaks[end] = None
    if end - start <= limit:
        return
    for start, end, header, row_ends in groups:
        breaks[start] = breaks[end] = None
        if end - start <= limit:
            continue
        for row_end in row_ends[:-1]:
            if header is None or row_end > header[1]:
                breaks[row_end] = header


def plan_columns(height, breaks, limit):
    """Prefer fewer columns, then balance their occupied heights including repeated headers.

    Each break maps its source Y to the header crop needed if a column begins there.
    A single exceptionally tall row can occupy its own column without losing pixels.
    """
    if height <= limit:
        return [(0, height, None)]
    points = sorted({0, height, *breaks})
    best = [(0, 0)]
    previous = [-1]
    for end_index, end in enumerate(points[1:], 1):
        score = None
        parent = None
        for i in range(end_index - 1, -1, -1):
            start = points[i]
            adjacent = i == end_index - 1
            if end - start > limit and not adjacent:
                break
            header = breaks.get(start)
            occupied = end - start + (header[1] - header[0] if header else 0)
            if occupied > limit and not adjacent:
                continue
            count, cost = best[i]
            candidate = (count + 1, cost + occupied * occupied)
            if score is None or candidate < score:
                score, parent = candidate, i
        best.append(score)
        previous.append(parent)
    columns = []
    index = len(points) - 1
    while index:
        start = previous[index]
        columns.append((points[start], points[index], breaks.get(points[start])))
        index = start
    return columns[::-1]
