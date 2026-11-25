"""Render model grounding output without estimating locations."""
import json
import math
import re

from .tidy import tidy


REF = re.compile(r'<\|ref\|>.*?<\|/ref\|>', re.S)
DET = re.compile(r'<\|det\|>(.*?)<\|/det\|>', re.S)


def _bbox(raw):
    try:
        boxes = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(boxes, list) or not boxes:
        return None
    for box in boxes:
        if (not isinstance(box, list) or len(box) != 4 or
                any(type(n) not in (int, float) or
                    (type(n) is float and not math.isfinite(n)) for n in box) or
                box[0] >= box[2] or box[1] >= box[3]):
            return None
    bounds = [min(b[0] for b in boxes), min(b[1] for b in boxes),
              max(b[2] for b in boxes), max(b[3] for b in boxes)]
    bounds = [max(0, min(999, n)) / 999 for n in bounds]
    return bounds if bounds[0] < bounds[2] and bounds[1] < bounds[3] else None


def render(raw):
    tags = list(REF.finditer(raw))
    if not tags:
        return raw, None
    parts, regions, offset = [], [], 0

    def append(content, bbox=None):
        nonlocal offset
        content = tidy(content)
        if not content:
            return
        if parts:
            offset += 2
        start = offset
        parts.append(content)
        offset += len(content)
        if bbox is not None:
            regions.append(dict(bbox=bbox, start=start, end=offset))

    # Retain any ordinary leading text, without inventing coordinates for it.
    append(raw[:tags[0].start()])
    for index, tag in enumerate(tags):
        end = tags[index + 1].start() if index + 1 < len(tags) else len(raw)
        body = raw[tag.end():end]
        det = DET.search(body)
        append(DET.sub('', body), _bbox(det.group(1)) if det else None)
    return '\n\n'.join(parts), regions
