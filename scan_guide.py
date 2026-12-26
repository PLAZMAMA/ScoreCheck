"""Optional tools for the isolated ScoreCheck Python workspace. Never reads ground truth.
Use g = __import__('runpy').run_path('scan_guide.py') in each Python call.
Then print(g['guide'](1)), g['show'](1,1), g['show'](1,2), etc. All numbers are 1-based.
"""
from functools import lru_cache
from PIL import Image


@lru_cache(maxsize=2)
def _page(page):
    """Flatten nearly straight staff lines with a shear. Return image, slope, staff rows."""
    import numpy as np
    with Image.open(f"score-{page}.png" if isinstance(page, int) else page) as src:
        gray = src.convert("L")
    w, h = gray.size
    # Estimate horizontal skew from the concentration of dark pixels in long rows.
    xx = np.linspace(.07*w, .93*w, 290).astype(int)
    yy, ii = np.where(np.asarray(gray)[:, xx] < 155)
    dx = xx[ii] - w/2

    def score(s):
        bins = np.bincount(yy - np.rint(dx*s).astype(int) + w//16)
        return int(bins @ bins)

    start = max(np.arange(-.04, .0401, .002), key=score)
    slope = float(max(np.arange(start-.002, start+.0021, .0002), key=score))
    flat = gray.transform((w, h), Image.Transform.AFFINE, (1,0,0,slope,1,-slope*w/2),
                          Image.Resampling.BICUBIC, fillcolor=255)
    ink = np.asarray(flat) < 164
    dark = ink.mean(axis=1)
    rows = np.flatnonzero(dark > .29)
    window = max(3, round(w/320))
    peak = np.maximum.reduce([np.roll(dark, shift) for shift in range(-window, window+1)])
    rows = rows[dark[rows] >= .63 * peak[rows]]
    centers = [round(float(np.average(a,weights=dark[a])), 2)
               for a in np.split(rows, np.flatnonzero(np.diff(rows)>2)+1) if a.size]
    staves = []
    while len(centers)>=5:
        a = centers[:5]
        space = (a[-1]-a[0])/4
        if 4 <= space <= w/30 and max(abs(np.diff(a)-space)) < max(1.6,space*.16):
            staves.append(a)
            del centers[:5]
        else:
            del centers[0]
    if len(staves)%2 or not staves:
        return flat, slope, []
    systems = []
    for upper, lower in zip(staves[::2], staves[1::2]):
        space = (upper[-1]-upper[0]+lower[-1]-lower[0])/8
        if not 5*space < lower[0]-upper[0] < 26*space:
            return flat, slope, []
        # Barlines are estimates. A double/repeat line can produce multiple detections.
        region = ink[round(upper[0]):round(lower[-1])]
        xx = np.flatnonzero((region.mean(axis=0) > .92) & (ink[round(upper[-1]):round(lower[0])].mean(axis=0) > .95))
        bars = [round(float(a.mean())) for a in np.split(xx,np.flatnonzero(np.diff(xx)>1.35*space)+1)
                if a.size]
        systems.append(dict(upper=upper,lower=lower,space=round(space,2),possible_bars=bars))
    return flat, slope, systems


def guide(page):
    """Coordinates in the deskewed image. Always verify estimates by looking at the ink."""
    im, slope, systems = _page(page)
    return dict(size=im.size,slope=round(slope,5),systems=systems)


def image(page):
    """Deskewed PIL image. Coordinates refer to this copy, before any crop or zoom."""
    return _page(page)[0].copy()


def show(page, system, scale=2, pad=6):
    """Two overlapping views without annotations, plus their original deskewed pixel bounds."""
    im, _, systems = _page(page)
    if not 1 <= system <= len(systems):
        raise ValueError("Uncertain staff pairing or unavailable system. Inspect the full page.")
    sys = systems[system-1]
    w,h = im.size
    y1 = max(0, round(sys["upper"][0]-pad*sys["space"]))
    y2 = min(h, round(sys["lower"][-1]+pad*sys["space"]))
    for label,x1,x2 in (("a",0,round(.55*w)),("b",round(.45*w),w)):
        box = (x1, y1, x2, y2)
        part = im.crop(box)
        factor = min(float(scale), 2400/max(part.size))
        view = part.resize(tuple(round(v*factor) for v in part.size), Image.Resampling.LANCZOS)
        name = f"view-p{page:02d}-s{system:02d}-{label}.png"
        view.save(name)
        print(name, 'box', box, 'scale', round(factor,4))


def locate(page, system, staff, x, y, clef):
    """For a selected head, estimate pitch letter and nearby stem support from pixels.
    x,y are its CENTER in the deskewed page, clef G or F at that time. No accidental inference.
    Chords, beams, flags and neighboring symbols can confuse stem scores. Check the crop.
    """
    import numpy as np
    im, _, systems = _page(page)
    sys = systems[system-1]
    lines = sys[{1:"upper",2:"lower"}[staff]]
    space = (lines[4]-lines[0])/4
    p = (lines[4]-y)*2/space
    degree = {"G":30,"F":18}[clef]+round(p)
    def stem(side):
        # Thin vertical runs near the right (up) or left (down) edge of the head.
        xa, xb = sorted(round(x+side*space*r) for r in (.34,.87))
        ya, yb = sorted(round(y-side*space*r) for r in (.55,2.65))
        if xa<0 or ya<0 or xb>im.width or yb>im.height:
            return None
        black = np.asarray(im.crop((xa,ya,xb,yb))) < 155
        return round(float(black.mean(0).max()),2)
    return dict(step_from_bottom=round(p,2),letter='CDEFGAB'[degree%7]+str(degree//7),
                up_support=stem(1),down_support=stem(-1))


def match_rest(page, system, staff, box, ref):
    """Estimate rest center from a same-shape template in this deskewed image.
    box=(l,t,r,b) tightly around the search area, ref=(cx,cy,w,h) around an example.
    Use a known rest on the SAME page and zoom. Verify the match on the page.
    """
    import numpy as np
    from numpy.lib.stride_tricks import sliding_window_view
    im, _, systems = _page(page)
    cx,cy,w,h = ref
    if w*h*(box[2]-box[0])*(box[3]-box[1]) > 100_000_000:
        raise ValueError('Use a smaller rest search area and template.')
    template = 1-np.asarray(im.crop((cx-w//2,cy-h//2,cx-w//2+w,cy-h//2+h)),dtype=float)/255
    pts = 1-np.asarray(im.crop(box),dtype=float)/255
    values = np.einsum('ijkm,km->ij',sliding_window_view(pts,template.shape),template-template.mean())
    j,i = np.unravel_index(np.argmax(values),values.shape)
    x,y = box[0]+int(i)+w//2,box[1]+int(j)+h//2
    line = systems[system-1][{1:"upper",2:"lower"}[staff]]
    return dict(center=(x,y),steps_from_bottom=round(8*(line[4]-y)/(line[4]-line[0]),2))
