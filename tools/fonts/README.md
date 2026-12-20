# Rebuilding the meme fonts

`public/fonts/AntonMeme-Regular.ttf` and `AntonMeme-Outline.ttf` are committed,
so you normally do not need this. Run it only to change the design.

Requirements: Python 3.10+ and `pip install fonttools skia-pathops pillow numpy scipy`.

```sh
cd tools/fonts

# 1) fill font: Anton, widened and re-spaced, with compact accents
python build_font15.py -30 1.13 ../../public/fonts/AntonMeme-Regular.ttf \
    0 0 0.56 90 0.89 0.55 90 190 120 190 128 110 320 275 0 0

# 2) outline font: mitered stroke united with a rounded stroke, 3.5 px at 64 px text
python build_outline_font.py ../../public/fonts/AntonMeme-Regular.ttf \
    ../../public/fonts/AntonMeme-Outline.ttf 3.5 1.5 3.5 1

# 3) check that the outline fully surrounds every accented letter (prints {} when fine)
python -c "import check_outline as c; print(c.check('../../public/fonts/AntonMeme-Regular.ttf','../../public/fonts/AntonMeme-Outline.ttf',3.5,'ÓóĆćŚśŹźŃńĄąĘęŻżŁłAEKZSOWMTI'))"
```

Step 1 reads `Anton-Regular.ttf` from this folder (SIL OFL, see
`public/fonts/OFL.txt`). If a script cannot find the source font, check the
path at the top of `build_font15.py`.
