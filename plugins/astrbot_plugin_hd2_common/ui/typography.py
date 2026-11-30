"""Pixel-measured Chinese and Latin paragraphs shared by Pillow cards."""
import re
from bisect import bisect_right
from dataclasses import dataclass

# Keep signs, decimal percentages, model numbers and rate units on the same line.
_WORD = r"[+-]?[A-Za-z0-9]+(?:[.,:/+\-][A-Za-z0-9]+)*(?:[%‰](?:/[A-Za-z]+)?)?"
_TOKEN = re.compile(r"\n|[^\S\n]+|" + _WORD + r"|.", re.DOTALL)
_OPEN = "（《「『【〈“‘(["
_CLOSE = "，。！？；：、）》」』】〉”’.,!?;:)]"


def tokens(text):
    return _TOKEN.findall(str(text).replace("\r\n", "\n").replace("\r", "\n"))


def wrap_runs(draw, runs, font, max_w, *, font_for=None):
    """Wrap styled runs together. Measure joined spans with the face used to paint them."""
    parts, ends, styles = [], [], []
    length = 0
    for value, style in runs:
        if not value:
            continue
        part = str(value).replace("\r\n", "\n").replace("\r", "\n")
        parts.append(part)
        length += len(part)
        ends.append(length)
        styles.append(style)
    source = "".join(parts).strip("\n")
    if not source or max_w <= 0:
        return []
    # Keep offsets into the original styled string, including any leading newlines.
    original = "".join(parts)
    offset = len(original) - len(original.lstrip("\n"))
    face = font_for or (lambda _style: font)

    def spans(start, end):
        result = []
        index = bisect_right(ends, start)
        while start < end:
            stop = min(end, ends[index])
            value, style = original[start:stop], styles[index]
            if result and result[-1][1] == style:
                result[-1] = (result[-1][0] + value, style)
            else:
                result.append((value, style))
            start, index = stop, index + 1
        return result

    def fits(start, end):
        return sum(draw.textlength(value, font=face(style))
                   for value, style in spans(start, end)) <= max_w

    lines = []
    for paragraph in source.split("\n"):
        end = offset + len(paragraph)
        start = offset
        offset = end + 1
        if not paragraph.strip():
            if lines and lines[-1]:
                lines.append([])
            continue
        # Attach opening/closing punctuation to its neighbour wherever it fits.
        breaks = []
        for match in _TOKEN.finditer(paragraph):
            stop = start + match.end()
            if stop == end or (original[stop - 1] not in _OPEN and original[stop] not in _CLOSE):
                breaks.append(stop)
        while start < end:
            while start < end and original[start].isspace():
                start += 1
            if start == end:
                break
            first = bisect_right(breaks, start)
            # Find a fitting token boundary. Only split a token when it cannot fit a fresh line.
            step = 1
            while first + step < len(breaks) and fits(start, breaks[first + step]):
                step *= 2
            low, high = first, min(len(breaks), first + step + 1)
            while low < high:
                mid = (low + high) // 2
                if fits(start, breaks[mid]):
                    low = mid + 1
                else:
                    high = mid
            if low > first:
                stop = breaks[low - 1]
            else:
                lo, hi = start + 1, breaks[first]
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if fits(start, mid):
                        lo = mid
                    else:
                        hi = mid - 1
                stop = lo
            ink_end = stop
            while ink_end > start and original[ink_end - 1].isspace():
                ink_end -= 1
            lines.append(spans(start, ink_end))
            start = stop
    return lines


@dataclass
class TextBlock:
    """Laid-out lines and baseline offsets. The caller can reserve height before drawing."""
    lines: list
    height: int

    def draw(self, draw, x, top, color, *, align="left", width=0):
        for baseline, parts in self.lines:
            left = x + (width - sum(p[3] for p in parts) if align == "right" else 0)
            for value, font, tone, advance in parts:
                draw.text((left, top + baseline), value, font=font, fill=tone or color, anchor="ls")
                left += advance
        return top + self.height


def measure(draw, value, font, width, *, line_gap=None, font_for=None, color_for=None):
    runs = [(value, None)] if isinstance(value, str) else value
    wrapped = wrap_runs(draw, runs, font, width, font_for=font_for)
    lines = []
    top = 0
    for line in wrapped:
        if not line:
            top += round(font.size * 0.65)
            continue
        parts = []
        ascent, descent = font.getmetrics()
        for text, style in line:
            face = font_for(style) if font_for else font
            upper, lower = face.getmetrics()
            ascent, descent = max(ascent, upper), max(descent, lower)
            color = color_for(style) if color_for else style
            parts.append((text, face, color, draw.textlength(text, font=face)))
        height = max(ascent + descent, round(font.size * 1.48))
        if line_gap is not None:
            height = max(height, font.size + line_gap)
        lines.append((top + ascent, parts))
        top += height
    return TextBlock(lines, top)


def wrap_text(draw, text, font, max_width, max_lines=None):
    lines = ["".join(value for value, _ in line)
             for line in wrap_runs(draw, [(str(text or ""), None)], font, max_width)]
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max(0, max_lines)]
        if lines:
            tail = lines[-1]
            while tail and draw.textlength(tail + "…", font=font) > max_width:
                tail = tail[:-1]
            lines[-1] = tail.rstrip() + "…" if draw.textlength("…", font=font) <= max_width else ""
    return lines
