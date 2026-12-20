"""Build 'Anton Meme': Anton rescaled to Impact's proportions and emboldened."""
import sys, pathops
from fontTools.ttLib import TTFont
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from PIL import ImageFont
import numpy as np

D = float(sys.argv[1])          # embolden per side, font units (2048 upem)
SX = float(sys.argv[2])
OUT = sys.argv[3] if len(sys.argv) > 3 else 'AntonMeme-Regular.ttf'
DM = float(sys.argv[4]) if len(sys.argv) > 4 else D   # extra embolden for accent marks
LIFT = float(sys.argv[5]) if len(sys.argv) > 5 else 0.0
K = float(sys.argv[6]) if len(sys.argv) > 6 else 1.0
GAP = float(sys.argv[7]) if len(sys.argv) > 7 else 120.0
XM = float(sys.argv[8]) if len(sys.argv) > 8 else 1.0      # horizontal scale of above-marks
KB = float(sys.argv[9]) if len(sys.argv) > 9 else 1.0      # vertical scale of below-marks (ogonek, cedilla)
DOTK = 1.0
OGL = float(sys.argv[10]) if len(sys.argv) > 10 else 0.0   # lift of below-marks so they attach to the letter
AW = float(sys.argv[11]) if len(sys.argv) > 11 else 130.0   # custom acute: flat edge width, height, lean (final font units)
AH = float(sys.argv[12]) if len(sys.argv) > 12 else 56.0
AL = float(sys.argv[13]) if len(sys.argv) > 13 else 250.0
ACR = float(sys.argv[19]) if len(sys.argv) > 19 else 0.0   # corner radius of the dash (smoothing only; size unchanged)
OGW = float(sys.argv[16]) if len(sys.argv) > 16 else 100.0   # custom ogonek stub: width, depth below baseline, lean (final units)
OGH = float(sys.argv[17]) if len(sys.argv) > 17 else 110.0
OGLN = float(sys.argv[18]) if len(sys.argv) > 18 else 40.0
DOTSZ = float(sys.argv[14]) if len(sys.argv) > 14 else 64.0   # custom dot: square side
GAPD = float(sys.argv[15]) if len(sys.argv) > 15 else 200.0   # white gap above letter for the dot (design units)
SY = (1619 - 2 * D) / 1760.0  # D<0 (thinning) is compensated the same way

f = TTFont('Anton-Regular.ttf')
gs = f.getGlyphSet(); glyf = f['glyf']; hmtx = f['hmtx']
new = {}
MARKS = {'acute','grave','dieresis','circumflex','caron','dotaccent','ogonek','breve','macron','ring','tilde','hungarumlaut','cedilla','commaaccent'}
def is_mark(n):
    return n.split('.')[0] in MARKS or n.startswith('uni03') and n.split('.')[0] not in ('uni03020300',) and len(n.split('.')[0])<=7


def acute_path(cx_final, y_bottom_final):
    # same parallelogram as the approved dash (AW top/bottom width, AH height, AL lean), corners rounded
    x0 = cx_final - (AW + AL) / 2; yb = y_bottom_final
    pts = [(x0, yb), (x0 + AW, yb), (x0 + AW + AL, yb + AH), (x0 + AL, yb + AH)]
    r = ACR
    import math
    p = pathops.Path(); n = len(pts)
    def toward(a, b, d):
        dx, dy = b[0] - a[0], b[1] - a[1]; L = math.hypot(dx, dy); d = min(d, L / 2.2); return (a[0] + dx / L * d, a[1] + dy / L * d)
    first = True
    for k in range(n):
        prev, cur, nxt = pts[k - 1], pts[k], pts[(k + 1) % n]
        a = toward(cur, prev, r); b = toward(cur, nxt, r)
        if first: p.moveTo(*a); first = False
        else: p.lineTo(*a)
        p.quadTo(cur[0], cur[1], b[0], b[1])
    p.close(); return p

def dot_path(cx_final, y_bottom_final):
    p = pathops.Path(); x0 = cx_final - DOTSZ / 2
    p.moveTo(x0, y_bottom_final); p.lineTo(x0 + DOTSZ, y_bottom_final)
    p.lineTo(x0 + DOTSZ, y_bottom_final + DOTSZ); p.lineTo(x0, y_bottom_final + DOTSZ); p.close()
    return p

def ogonek_path(legL, xr):
    # ONE fixed shape for every letter (only its position differs): stem under the right foot,
    # descends, curls right, tapers; its right-most point sits at the base glyph's right edge.
    import math
    t = 126.0; R = 92.0; y_top = 90.0; y_arc = -150.0
    tip_x = 1.87 * R + 0.19 * t * 0 + 14          # right extent of centre line past stem centre (+ half tip width)
    cx0 = xr - tip_x - 10
    cen = []
    for k in range(0, 6):
        y = y_top + (y_arc - y_top) * k / 5; cen.append((cx0, y, t))
    for k in range(1, 19):
        th = math.radians(180 + 150 * k / 18)
        w = t * (1 - 0.62 * k / 18)
        cen.append((cx0 + R + R * math.cos(th), y_arc + R * math.sin(th), w))
    L = []; Rr = []
    for n, (x, y, w) in enumerate(cen):
        x2, y2 = cen[min(n + 1, len(cen) - 1)][:2]; x1, y1 = cen[max(n - 1, 0)][:2]
        dx, dy = x2 - x1, y2 - y1; d = math.hypot(dx, dy) or 1
        nx, ny = -dy / d, dx / d
        L.append((x + nx * w / 2, y + ny * w / 2)); Rr.append((x - nx * w / 2, y - ny * w / 2))
    poly = L + Rr[::-1]
    p = pathops.Path(); p.moveTo(*poly[0])
    for q in poly[1:]: p.lineTo(*q)
    p.close(); return p

def leg_extent(gname, y=40):
    from fontTools.pens.pointInsidePen import PointInsidePen
    g = glyf[gname]; xmax = g.xMax
    x = xmax - 4
    pen = PointInsidePen(gs, (x, y)); gs[gname].draw(pen)
    if not pen.getResult(): return xmax - 330, xmax
    while x > g.xMin:
        pen = PointInsidePen(gs, (x, y)); gs[gname].draw(pen)
        if not pen.getResult(): break
        x -= 4
    return x, xmax

def embolden(path, d):
    if d < 0 and len(path):
        st = pathops.Path(path)
        st.stroke(2 * -d, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4)
        st.convertConicsToQuads()
        return pathops.op(path, st, pathops.PathOp.DIFFERENCE, fix_winding=True, keep_starting_points=False)
    if d > 0 and len(path):
        st = pathops.Path(path)
        st.stroke(2 * d, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4)
        st.convertConicsToQuads()
        path = pathops.op(path, st, pathops.PathOp.UNION, fix_winding=True, keep_starting_points=False)
    return path

for name in f.getGlyphOrder():
    g0 = glyf[name]
    base = pathops.Path(); marks = pathops.Path()
    if g0.isComposite():
        comps = list(g0.components)
        bases = [c for c in comps if not is_mark(c.glyphName)]
        base_top = max([glyf[c.glyphName].yMax + c.y for c in bases if hasattr(glyf[c.glyphName], 'yMax')] or [1760])
        for c in comps:
            if is_mark(c.glyphName):
                mg = glyf[c.glyphName]
                if c.glyphName.split('.')[0] in ('acute', 'acutecomb') and mg.numberOfContours and mg.yMin > 1000:
                    cx = (mg.xMin + mg.xMax) / 2 + c.x
                    marks.addPath(acute_path(SX * cx, SY * (base_top + GAP) + D)) if hasattr(marks, 'addPath') else None
                    continue
                if c.glyphName.split('.')[0] in ('dotaccent', 'uni0307') and mg.numberOfContours and mg.yMin > 1000:
                    cx = (mg.xMin + mg.xMax) / 2 + c.x
                    marks.addPath(dot_path(SX * cx, SY * (base_top + GAPD) + D))
                    continue
                if mg.numberOfContours and mg.yMin > 1000:   # mark above the letter
                    k = DOTK if c.glyphName.split('.')[0] in ('dotaccent', 'uni0307') else K
                    cx = (mg.xMin + mg.xMax) / 2
                    target = base_top + GAP
                    m = (SX * XM, 0, 0, SY * k, SX * (cx * (1 - XM) + c.x), SY * (target - k * mg.yMin) + D)
                elif mg.numberOfContours and mg.yMax <= 100 and c.glyphName.split('.')[0] in ('ogonek', 'uni0328', 'ogonekcomb'):
                    lL, lR = leg_extent(bases[0].glyphName)
                    marks.addPath(ogonek_path(SX * (lL + bases[0].x) + 30, SX * (lR + bases[0].x) - 36))
                    continue
                elif mg.numberOfContours and mg.yMax <= 100:   # mark below the letter (cedilla etc.)
                    m = (SX, 0, 0, SY * KB, SX * c.x, SY * KB * c.y + D + OGL)
                else:
                    m = (SX, 0, 0, SY, SX * c.x, SY * c.y + D)
                gs[c.glyphName].draw(TransformPen(marks.getPen(glyphSet=gs), m))
            else:
                gs[c.glyphName].draw(TransformPen(base.getPen(glyphSet=gs), (SX, 0, 0, SY, SX * c.x, SY * c.y + D)))
    elif is_mark(name):
        gs[name].draw(TransformPen(marks.getPen(glyphSet=gs), (SX, 0, 0, SY, 0, D)))
    else:
        gs[name].draw(TransformPen(base.getPen(glyphSet=gs), (SX, 0, 0, SY, 0, D)))
    base = embolden(base, D)
    if len(marks):
        # marks were placed with +D lift; embolden by DM and lift to keep a gap
        marks = embolden(marks, DM)
        path = pathops.op(base, marks, pathops.PathOp.UNION, fix_winding=True) if len(base) else marks
    else:
        path = base
    path.convertConicsToQuads()
    pen = TTGlyphPen(None)
    path.draw(pen)
    new[name] = pen.glyph()
for name, g in new.items():
    adv, lsb = hmtx[name]
    glyf[name] = g
    g.recalcBounds(glyf)
    hmtx[name] = (round(adv * SX + (2 * D if adv else 0)), (g.xMin if g.numberOfContours else lsb))
f['hhea'].ascent = 2066; f['hhea'].descent = -432; f['hhea'].lineGap = 0
o = f['OS/2']; o.sTypoAscender = 2066; o.sTypoDescender = -432; o.sTypoLineGap = 0
o.usWinAscent = 2066; o.usWinDescent = 432; o.sCapHeight = 1619
for rec in f['name'].names:
    if rec.nameID in (1, 16): rec.string = 'Anton Meme'
    elif rec.nameID == 4: rec.string = 'Anton Meme Regular'
    elif rec.nameID == 6: rec.string = 'AntonMeme-Regular'
    elif rec.nameID == 3: rec.string = 'AntonMeme-Regular-derived'
for t in ('hdmx', 'LTSH', 'VDMX', 'DSIG', 'gasp'):
    if t in f: del f[t]
f.save(OUT)
imp = ImageFont.truetype('C:/Windows/Fonts/impact.ttf', 64); me = ImageFont.truetype(OUT, 64)
txt = ["STOPÓWKA","BIAŁA","DANTE PIJE","IS THIS A BLACK SILENCE?","THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG","WHEN YOU SEE IT","NO WAY HOME","I AM GROOT 123"]
r = [imp.getlength(t) / me.getlength(t) for t in txt]
print('D', D, 'SX', SX, 'impact/meme width ratios', [round(x, 3) for x in r], 'mean', round(float(np.mean(r)), 4))
