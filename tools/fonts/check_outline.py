"""Geometry check: outline mask must contain every pixel within (R - tol) px of the fill. Prints coverage per char."""
import sys, numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage
def check(fill_ttf, out_ttf, R, chars, size=256, tol=0.5):
    ratio = size / 64.0   # outline built for 64px font => R px at 64 => R*ratio px at size
    ff = ImageFont.truetype(fill_ttf, size); fo = ImageFont.truetype(out_ttf, size)
    bad = {}
    for ch in chars:
        W = H = size * 2
        a = Image.new('L', (W, H), 0); ImageDraw.Draw(a).text((size // 2, size // 4), ch, font=ff, fill=255)
        b = Image.new('L', (W, H), 0); ImageDraw.Draw(b).text((size // 2, size // 4), ch, font=fo, fill=255)
        A = np.array(a) > 127; B = np.array(b) > 127
        dist = ndimage.distance_transform_edt(~A)
        need = (dist > 1.5) & (dist <= (R - tol) * ratio)
        miss = need & ~B
        frac = miss.sum() / max(1, need.sum())
        if frac > 0.002: bad[ch] = round(frac, 4)
    return bad
if __name__ == '__main__':
    chars = 'ÓóĆćŚśŹźŃńĄąĘęŻżŁłAEKZSOWMTI'
    print('violations:', check(sys.argv[1], sys.argv[2], float(sys.argv[3]), chars))

def spikes(fill_ttf, out_ttf, R, chars, size=256):
    ratio = size / 64.0
    ff = ImageFont.truetype(fill_ttf, size); fo = ImageFont.truetype(out_ttf, size); res = {}
    for ch in chars:
        W = H = size * 2
        a = Image.new('L', (W, H), 0); ImageDraw.Draw(a).text((size // 2, size // 4), ch, font=ff, fill=255)
        b = Image.new('L', (W, H), 0); ImageDraw.Draw(b).text((size // 2, size // 4), ch, font=fo, fill=255)
        A = np.array(a) > 127; B = np.array(b) > 127
        dist = ndimage.distance_transform_edt(~A)
        far = B & (dist > 1.45 * R * ratio)       # outline further than 1.45 R from the letter = spike
        res[ch] = int(far.sum() / ratio / ratio)   # in px^2 at 64px
    return res
