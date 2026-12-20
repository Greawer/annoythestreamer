"""Bake a mitered outline into a copy of the meme font: every glyph = glyph UNION stroke(glyph, width 2R, miter join).
Usage: python build_outline_font.py IN.ttf OUT.ttf R_px   (font-size 64px => 1px = upem/64 units)"""
import sys, pathops
from fontTools.ttLib import TTFont
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.cu2quPen import Cu2QuPen
src, dst, R = sys.argv[1], sys.argv[2], float(sys.argv[3]); R_MARK = float(sys.argv[5]) if len(sys.argv) > 5 else R; MITER = float(sys.argv[4]) if len(sys.argv) > 4 else 1.5; ROUND_UNION = (sys.argv[6] != '0') if len(sys.argv) > 6 else True
f = TTFont(src); gs = f.getGlyphSet(); glyf = f['glyf']; upem = f['head'].unitsPerEm
r_units = R * upem / 64.0
new = {}
def stroke_union(p, r_px):
    ru = r_px * upem / 64.0
    s = pathops.Path(p); s.stroke(2 * ru, pathops.LineCap.BUTT_CAP, pathops.LineJoin.MITER_JOIN, MITER); s.convertConicsToQuads()
    s.simplify(fix_winding=True)
    r = pathops.Path(p); r.stroke(2 * ru, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4); r.convertConicsToQuads()
    r.simplify(fix_winding=True)
    u = pathops.op(p, s, pathops.PathOp.UNION, fix_winding=True)
    if ROUND_UNION: u = pathops.op(u, r, pathops.PathOp.UNION, fix_winding=True)
    return u

def split_marks(p):
    """(body, marks): marks = contours lying entirely above the body (accents, dots)."""
    cs = list(p.contours)
    if len(cs) < 2: return p, None
    bb = [c.bounds for c in cs]   # (xmin, ymin, xmax, ymax)
    body_top = max([b[3] for b in bb if b[1] < 300] or [0])
    body = pathops.Path(); marks = pathops.Path()
    for c, b in zip(cs, bb):
        (marks if b[1] > body_top - 5 and b[1] > 900 else body).addPath(c)
    return (body, marks) if len(marks) else (p, None)

new = {}
for name in f.getGlyphOrder():
    p = pathops.Path(); gs[name].draw(p.getPen(glyphSet=gs))
    if len(p) == 0:
        new[name] = None; continue
    p.simplify(fix_winding=True)
    body, marks = split_marks(p)
    u = stroke_union(body, R)
    if marks is not None:
        u = pathops.op(u, stroke_union(marks, R_MARK), pathops.PathOp.UNION, fix_winding=True)
    u.convertConicsToQuads()
    pen = TTGlyphPen(None); u.draw(pen); new[name] = pen.glyph()
for name, g in new.items():
    if g is None: continue
    glyf[name] = g
    g.recalcBounds(glyf)
    adv, _ = f['hmtx'][name]; f['hmtx'][name] = (adv, g.xMin if g.numberOfContours else 0)
if 'fpgm' in f: del f['fpgm']
if 'prep' in f: del f['prep']
if 'cvt ' in f: del f['cvt ']
for n in f['name'].names:
    if n.nameID in (1, 4, 16): n.string = 'Anton Meme Outline'
    if n.nameID == 6: n.string = 'AntonMemeOutline-Regular'
f.save(dst); print('ok', dst, 'R units', round(r_units, 1))
