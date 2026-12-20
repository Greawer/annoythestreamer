# Meme fonts

These fonts draw the Image Meme text on the live page, in previews and in the
server-rendered archive. They are committed to the repository, so a fresh clone
works without installing anything (Docker bind-mounts `public/` into both the
frontend and the backend).

| File | What it is | Licence |
| --- | --- | --- |
| `AntonMeme-Regular.ttf` | White fill. Derived from [Anton](https://github.com/googlefonts/AntonFont): widened x1.13, thinned and re-spaced to Impact's metrics, with compact accents. | SIL OFL 1.1 (`OFL.txt`) |
| `AntonMeme-Outline.ttf` | Black outline of the same glyphs, drawn underneath the fill and used for the drop shadow. | SIL OFL 1.1 (`OFL.txt`) |
| `DejaVuSans-Bold.ttf` | Unmodified fallback for characters Anton does not contain (for example Cyrillic or Greek). | Bitstream Vera / public domain (`DejaVu-LICENSE.txt`) |

Impact is not shipped and not needed.

The derived fonts are renamed ("Anton Meme", "Anton Meme Outline") as the OFL
requires of modified versions. They can be rebuilt from `tools/fonts/`, see the
README there.

The browser loads them through `@font-face` in `app/globals.css`; the backend
(`backend/meme_render.py`) reads the same files from `public/fonts`.
