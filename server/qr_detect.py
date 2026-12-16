"""Locate QR finder triples without reading their contents."""
import io
import logging
import math
import re
from itertools import combinations

from . import pdf_render

_LOG = logging.getLogger(__name__)
_RUN = re.compile(b"\x01+")


def _binary(gray):
    # A coarse mean field avoids a Python loop over all pixels.
    w, h = gray.size
    image = pdf_render.image_module()
    mean = gray.resize((max(1, w//16), max(1, h//16)), image.Resampling.BOX)
    # Keep solid black cores intact even inside large finder patterns.
    mean = mean.point([max(132, min(210, v)) for v in range(256)])
    mean = mean.resize(gray.size, image.Resampling.BILINEAR)
    diff = pdf_render.chops_module().subtract(mean, gray)
    return diff.point([0]*45 + [1]*211).tobytes()


def _ratio(a, b, c, d, e):
    m = (a+b+c+d+e)/7
    if m < 1.4 or not 2.1*m <= c <= 3.95*m:
        return 0
    if min(a, b, d, e) < .42*m or max(a, b, d, e) > 1.7*m:
        return 0
    return m


def _cross(data, pos, stride, limit, width):
    # Walk out from a black centre, in both directions.
    if not data[pos]:
        return None
    low = pos//width*width if stride == 1 else 0
    high = low+width if stride == 1 else len(data)
    runs = []
    for step in (-stride, stride):
        i = pos
        for color in (1, 0, 1):
            start = i
            while low <= i < high and data[i] == color:
                i += step
                if abs(i-start) > limit*stride:
                    return None
            runs.append((i-start)//step)
    left, b, a, right, d, e = runs
    m = _ratio(a, b, left+right-1, d, e)
    if m:
        return (right-left)/2, m
    return None


def _centres(data, w, h):
    groups = []
    for y in range(0, h, 2):
        row = y*w
        spans = [r.span() for r in _RUN.finditer(data, row, row+w)]
        for i in range(1, len(spans)-1):
            l, r = spans[i]
            if r-l < 4:
                continue
            p, q = spans[i-1]
            s, t = spans[i+1]
            m = _ratio(q-p, l-q, r-l, s-r, t-s)
            if not m:
                continue
            x = (l+r)//2-row
            vertical = _cross(data, row+x, w, 5*m, w)
            if not vertical or abs(vertical[1]-m) > .35*m:
                continue
            cy = y+vertical[0]
            horizontal = _cross(data, round(cy)*w+x, 1, 5*m, w)
            if not horizontal and m < 2:
                # A blurred outer stroke can disappear on the central row.
                horizontal = ((l+r-1)/2-row-x, m)
            if not horizontal or abs(horizontal[1]-m) > .35*m:
                continue
            cx = x+horizontal[0]
            m = (vertical[1]+horizontal[1])/2
            for g in reversed(groups):
                if abs(cx-g[0]) < m and abs(cy-g[1]) < m:
                    g[3] += 1
                    for j, v in enumerate((cx, cy, m)):
                        g[j] += (v-g[j])/g[3]
                    break
            else:
                groups.append([cx, cy, m, 1])
    return sorted(groups, key=lambda g: g[3]/g[2], reverse=True)[:80]


def _finder(data, w, h, point, u, v, module):
    # Check both diagonals and the rest of the 7x7 template in QR axes.
    x, y = point[:2]
    errors = diagonal = 0
    for j in range(-3, 4):
        for i in range(-3, 4):
            a = round(x+module*(u*i-v*j))
            b = round(y+module*(v*i+u*j))
            if not (0 <= a < w and 0 <= b < h):
                return False
            if data[b*w+a] != (max(abs(i), abs(j)) != 2):
                errors += 1
                diagonal += abs(i) == abs(j)
                if errors > 6 or diagonal > 2:
                    return False
    return True


def _triples(data, w, h):
    points = _centres(data, w, h)
    for a in points:
        near = [b for b in points if b is not a and .74*a[2] <= b[2] <= 1.35*a[2]]
        for b, c in combinations(near, 2):
            dx, dy = b[0]-a[0], b[1]-a[1]
            ex, ey = c[0]-a[0], c[1]-a[1]
            d, e = math.hypot(dx, dy), math.hypot(ex, ey)
            if not d or not e or abs(d-e) > .13*d:
                continue
            skew = abs(dx*ex+dy*ey)/(d*e)
            if skew > .13:
                continue
            u, v = dx/d, dy/d
            scale = max(abs(u), abs(v))
            m = (a[2]+b[2]+c[2])*scale/3
            modules = (d+e)/(2*m)
            if not 12 <= modules <= 180:
                continue
            # A version has 14 + 4*k modules between finder centres.
            count = min(170, max(14, 14+4*round((modules-14)/4)))
            measured = (d+e)/(2*count)
            if not all(any(_finder(data, w, h, p, u, v, size)
                           for size in (measured, p[2]*scale, m))
                       for p in (a, b, c)):
                continue
            x, y = a[0]+.5, a[1]+.5
            pad = 3.5*measured*(abs(u)+abs(v))
            xs = (x, x+dx, x+ex, x+dx+ex)
            ys = (y, y+dy, y+ey, y+dy+ey)
            box = [max(0., (min(xs)-pad)/w), max(0., (min(ys)-pad)/h),
                   min(1., (max(xs)+pad)/w), min(1., (max(ys)+pad)/h)]
            # Reject triples spanning blank space between neighbouring codes.
            samples = range(2, count-1, max(1, count//20))
            ink = 0
            for i in samples:
                for j in samples:
                    col = round(a[0]+(dx*i+ex*j)/count)
                    row = round(a[1]+(dy*i+ey*j)/count)
                    if 0 <= col < w and 0 <= row < h:
                        ink += data[row*w+col]
            if not .18 <= ink/len(samples)**2 <= .82:
                continue
            score = 1.-skew-abs(d-e)/d-abs(modules-count)/count
            yield dict(box=box, score=score, module=measured, centres=[(p[0]/w, p[1]/h) for p in (a, b, c)])


def _duplicate(a, b):
    x = min(a[2], b[2])-max(a[0], b[0])
    y = min(a[3], b[3])-max(a[1], b[1])
    area = max((t[2]-t[0])*(t[3]-t[1]) for t in (a, b))
    return x > 0 and y > 0 and x*y > .55*area


def detect(image):
    """Return normalised axis-aligned boxes in the input pixel frame."""
    if not pdf_render.available():
        return []
    gray = image.convert("L")
    w, h = gray.size
    if min(w, h) < 21:
        return []
    candidates = []
    for edge in sorted({min(max(w, h), n) for n in (960, 3200)}):
        size = tuple(max(1, round(k*edge/max(w, h))) for k in (w, h))
        view = gray if size == gray.size else gray.resize(size)
        for candidate in _triples(_binary(view), *size):
            candidate['module'] *= max(w, h) / edge
            candidates.append(candidate)
    found = []
    for item in sorted(candidates, key=lambda r: -r["score"]):
        if not any(_duplicate(item["box"], r["box"]) or
                   any(math.hypot(x-u, y-v) < .002 for x, y in item["centres"]
                       for u, v in r["centres"]) for r in found):
            found.append(item)
    return [dict(box=r["box"], score=r["score"], module=r["module"]) for r in found]


def detect_bytes(raw):
    """Read an encoded page in memory. Never log the payload."""
    if not pdf_render.available():
        return []
    try:
        with pdf_render.image_module().open(io.BytesIO(raw)) as im:
            page = im.copy()
    except Exception as exc:
        _LOG.warning("qr_image_open_failed error=%s", type(exc).__name__)
        return []
    return detect(page)
