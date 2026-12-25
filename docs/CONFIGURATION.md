# Configuration

This document covers everything that is configured outside the website itself:
environment files, the OBS connection, text-to-speech voices, the stream
trigger, and the private media files that are not part of the repository.
Settings made in the admin panel are described in the
[Admin guide](ADMIN_GUIDE.md).

Back to the [main README](../README.md).

## Environment files

None of these files are committed. Each has a tracked `.example` template.

| File | Template | Read by | Purpose |
| --- | --- | --- | --- |
| `.env.docker` | `.env.docker.example` | Docker Compose | All settings for the Docker deployment, including database credentials and secrets |
| `.env.obs` | `.env.obs.example` | Backend | OBS WebSocket connection |
| `.env.local` | `.env.example` | Frontend (development only) | Address of the backend when running `npm run dev` |

Generate random secrets with `openssl rand -hex 32` (Linux and macOS) or any
password manager. Never reuse a value for two variables, and never commit the
filled-in files.

### `.env.docker`

| Variable | Required | Description |
| --- | --- | --- |
| `ATS_MONGODB_DATABASE` | yes | Database name, normally `annoythestreamer` |
| `ATS_MONGODB_ROOT_USERNAME`, `ATS_MONGODB_ROOT_PASSWORD` | yes | MongoDB administrator, created when the database volume is first initialized |
| `ATS_MONGODB_APP_USERNAME`, `ATS_MONGODB_APP_PASSWORD` | yes | Restricted account the backend uses, created on first initialization |
| `ATS_MONGODB_URI_HOST_FILE` | yes | Host path of a file containing the backend's MongoDB connection string; mounted read-only into the backend. Keep it outside the repository |
| `ATS_SECRET_KEY` | yes | Signs login sessions. Changing it logs everyone out |
| `ATS_COOKIE_SECURE` | no | Set to `true` when the site is served over HTTPS |
| `ATS_ALLOWED_ORIGINS` | no | Comma-separated list of the site's public origins, for example `https://example.com`. Socket.IO rejects other origins |
| `ATS_STREAM_CONTROL_TOKEN` | no | Enables the external stream trigger; see [Stream trigger](#stream-trigger) |
| `ATS_TTS_WORKER_ENABLED` | no | `true` by default. Set to `false` only if another deployment processes the same TTS queue |
| `ATS_PIPER_MODELS_HOST_DIR` | yes | Host folder with the Piper voice models, outside the repository |
| `ATS_OBS_HOST`, `ATS_OBS_PORT`, `ATS_OBS_PASSWORD` | no | OBS connection; overrides `.env.obs`. See [OBS](#obs) |
| `ATS_CONTAINER_UID`, `ATS_CONTAINER_GID` | yes | User and group that own the checkout (`id -u`, `id -g`), so files written to `public/` keep the right owner |
| `ATS_TTS_AUDIO_HOST_DIR` | only with `compose.shared-db.yaml` | Audio folder of the deployment that runs the TTS worker |

MongoDB users are created only when the `mongodb-data` volume is empty. Changing
the credentials afterwards does not change them in an existing database.

### Backend variables outside Docker

When the backend runs without Docker, it reads these variables from its process
environment:

| Variable | Default | Description |
| --- | --- | --- |
| `ATS_BACKEND_HOST` | `127.0.0.1` | Bind address. Keep it private |
| `ATS_BACKEND_PORT` | `420` | Port |
| `ATS_MONGODB_URI` | `mongodb://127.0.0.1:27017/` | Connection string |
| `ATS_MONGODB_URI_FILE` | unset | Path to a file containing the connection string; takes precedence over `ATS_MONGODB_URI` |
| `ATS_MONGODB_DATABASE` | `annoythestreamer` | Database name |
| `ATS_SECRET_KEY` | random on each start | Without a fixed value, every restart logs everyone out |
| `ATS_COOKIE_SECURE` | `false` | Secure cookie flag |
| `ATS_ALLOWED_ORIGINS` | `*` | Restrict this for any public deployment |
| `ATS_PIPER_MODEL_DIR` | `~/.cache/annoy-the-streamer/piper` | Piper voice folder |
| `ATS_TTS_WORKER_ENABLED`, `ATS_STREAM_CONTROL_TOKEN`, `ATS_OBS_*` | | As above |

### Frontend variables

| Variable | Default | Description |
| --- | --- | --- |
| `ATS_BACKEND_URL` | `http://127.0.0.1:420` | Where the frontend proxies API, media and Socket.IO requests |
| `ATS_FRONTEND_HOST` | `0.0.0.0` | Bind address |
| `PORT` | `2137` | Port |

## OBS

The backend controls OBS Studio through its WebSocket server. This is required
for camera effects, colour filters, microphone effects, videos and jumpscares; everything else works
without it.

1. In OBS, open **Tools → WebSocket Server Settings**, enable the server and set
   a password. The default port is `4455`.
2. Put the connection into `.env.obs` (or the `ATS_OBS_*` variables in
   `.env.docker`, which take precedence):

   ```ini
   ATS_OBS_HOST=127.0.0.1
   ATS_OBS_PORT=4455
   ATS_OBS_PASSWORD=<the password set in OBS>
   ```

   If OBS runs on the Docker host, use `host.docker.internal` as the host. If it
   runs on another computer, use that computer's address on the local network.
3. Restart the backend.
4. Allow the WebSocket port in the firewall of the OBS computer **only** for the
   machine running the backend. The connection is unencrypted; keep it on a
   trusted local network or a private tunnel and never expose it to the
   internet.

The OBS-side scene setup is described in the
[Admin guide](ADMIN_GUIDE.md#obs-setup).

## Text-to-speech voices

TTS is generated locally with [Piper](https://github.com/rhasspy/piper). Each
language offered in the TTS form needs one voice: an `.onnx` model and its
matching `.onnx.json` file in the model folder (`ATS_PIPER_MODELS_HOST_DIR` in
Docker). Voices can be downloaded with:

```sh
python -m piper.download_voices <voice-name> --data-dir <model folder>
```

| Language | Default voice |
| --- | --- |
| English | `en_US-joe-medium` |
| Polish | `pl_PL-gosia-medium` |
| German | `de_DE-thorsten-medium` |
| French | `fr_FR-siwis-medium` |
| Spanish | `es_ES-sharvard-medium` |
| Italian | `it_IT-serena-medium` |
| Japanese | `ja_JP-hi_fi_captain-medium` |
| Chinese | `zh_CN-chaowen-medium` |
| Korean | `ko_KR-kss-medium` |
| Hindi | `hi_IN-pratham-medium` |
| Russian | `ru_RU-denis-medium` |
| Czech | `cs_CZ-jirka-medium` |

Any other voice for the same locale is accepted. Chinese additionally needs
Piper's `g2pW` resource and the `bert-base-chinese` tokenizer in the model
folder, configured for offline use. Check each voice's licence before use.

Generated audio is written to `public/sounds/tts/`. Only the five newest files
are kept. A missing voice makes the queued message retry and then fail; failed
paid messages are refunded.

## Stream trigger

The stream can be switched on and off from the admin panel. To use a hardware
trigger (for example a Stream Deck button) instead:

1. Generate a token of at least 32 characters and set it as
   `ATS_STREAM_CONTROL_TOKEN` for the backend. Restart the backend.
2. Configure the trigger to send `POST /stream-control` with the header
   `Authorization: Bearer <token>` and a JSON body such as
   `{"action": "toggle", "request_id": "<new UUID>"}`. The actions `start` and
   `stop` are also available, and `GET /stream-control` returns the current
   state.
3. Use a new UUID for every press. A repeated ID is ignored, which protects
   against double toggles when a request is retried.

The backend port is plain HTTP and private. If the trigger runs on another
computer, route it through an HTTPS gateway and keep the token out of scripts
that are shared or committed.

## Private files and placeholders

Some images and sounds are personal or cannot be redistributed, so they are not
in the repository. Each has a **placeholder** with the same name plus
`-placeholder` (silent audio or a neutral image) that is committed instead.

| Real file (local only) | Placeholder (committed) | Used for |
| --- | --- | --- |
| `public/img/meme/facememe/facememe-template.png` | `facememe-template-placeholder.png` | Background artwork of Face Memes and their archive images (4:3) |
| `public/img/meme/imagememe/imagememe-template.avif` | `imagememe-template-placeholder.png` | Archive image used when an Image Meme's remote picture cannot be downloaded |
| `public/img/obsfilter/obsfilter-preview-template.png` | `obsfilter-preview-template-placeholder.png` | Still image of the camera used to preview colour filters in the store |
| `public/img/clicker/clicker-button.png` | `clicker-button-placeholder.png` | The object clicked in the clicker game |
| `public/img/clicker/clicker-cursor.png` | `clicker-cursor-placeholder.png` | Upgrade image shown around the clicked object, one per purchased exclamation point |
| `public/img/easter-egg/easter-egg.png` | `easter-egg-placeholder.png` | Hidden image on the archive page |
| `public/sounds/easter-egg/easter-egg.mp3` | `easter-egg-placeholder.mp3` | Sound played when the hidden image is found |
| `public/sounds/achievement/achievement.mp3` | `achievement-placeholder.mp3` | Achievement pop-up sound |
| `public/sounds/button/button.mp3` | `button-placeholder.mp3` | Sound when the button is pressed |
| `public/sounds/button/yay.mp3` | `yay-placeholder.mp3` | Sound when the button pays a reward |
| `public/sounds/jumpscare/jumpscare.mp3` | `jumpscare-placeholder.mp3` | Sound played with every jumpscare |
| `public/sounds/garden/garden-ping.mp3` | `garden-ping-placeholder.mp3` | Sound of the garden bell when a flower needs to be watered or gathered |

A fresh clone works with the placeholders as they are: the committed code
refers to the `-placeholder` files. There are two ways to use your own files.

**Option 1: replace the placeholders.** Overwrite the placeholder files with
your own content and keep their names. This is the simplest choice if you do
not intend to contribute changes back, but do not commit the replaced files.
The garden and casino share one placeholder per category, so they need option 2.

**Option 2: keep both.** Put your files at the paths in the left column. They are
listed in `.gitignore`, so they cannot be committed by accident. The website and
the backend are then pointed at them separately.

*Website.* `components/site-art.tsx` is the only place in the frontend that names
these files, and it only knows the placeholders. Copy it to
`components/site-art.local.tsx` (ignored by Git), change the paths in the copy to
your files and rebuild the frontend. The build uses the copy whenever it exists
(see `webpack` in `next.config.mjs`). For the games, return
`/img/${game}/${name}.png` from `gameSprite`. The copy must export the same names;
`AdminExtra` can show an extra setting at the end of the Admin tab.

*Backend.* The repository contains a clean/smudge filter
(`tools/facememe-template-filter.mjs`) that rewrites the file references in the
source code: your working copy refers to the real files, while every commit
refers to the placeholders. The files it applies to are listed in
`.gitattributes`. To enable it after cloning:

```sh
git config filter.facememe-template.clean  "node tools/facememe-template-filter.mjs clean %f"
git config filter.facememe-template.smudge "node tools/facememe-template-filter.mjs smudge %f"
git config filter.facememe-template.required true
git ls-files ':(attr:filter=facememe-template)' | xargs rm
git checkout -- .
```

The last two commands check the filtered files out again so the filter is
applied.

When you add a new private file, add an ignore rule with an exception for the
placeholder in `.gitignore`. If the website uses it, add it to
`components/site-art.tsx` and your local copy. If the backend uses it, add both
names as a pair to `templatePaths` in the filter script and list any newly
affected source file in `.gitattributes`.

### Garden sprites

The garden art comes from packs that are not included in the repository. Because
there are about 70 sprites, they share one placeholder per category instead of
having one each. The category is the first word of the file name:

| Placeholder (committed, in `public/img/garden/`) | Shown instead of |
| --- | --- |
| `tile-placeholder.png` | every `tile-*` sprite |
| `plant-placeholder.png` | every `plant-*` sprite |
| `planter-placeholder.png` | every `planter-*` sprite |
| `flower-placeholder.png` | every `flower-*` sprite, seeds included |
| `tool-placeholder.png` | every `tool-*` sprite |
| `bell-placeholder.png` | `bell` |

To use your own art, put the files in `public/img/garden/` (ignored by Git) and
follow option 2 above.

All files are PNGs. Their proportions are set in the same component
(`FLOWER_ART`, `PLANTER_ART`):

| Files | Size | Used for |
| --- | --- | --- |
| `tile-short`, `tile-tall-1` to `-4`, `tile-dirt-1` to `-3`, `tile-dirt-1-wet` to `-3-wet` | 30x27 | Isometric tiles; the top face is 30x16 |
| `plant-planted`, `plant-small`, `plant-almost`, `plant-wilted`, `plant-small-wilted` | 16x32 | Plants growing on a tile |
| `planter-oil-barrel`, `planter-pot`, `planter-rubber-tire`, `planter-toilet` | 20, 16, 24 and 22 wide, 47 high | Empty planters |
| The same names plus `-planted`, `-planted-wet`, `-small`, `-small-wet`, `-almost`, `-almost-wet`, `-wilted`, `-small-wilted` | as above | Planters with a plant in them |
| `flower-<level>-<color>`, for example `flower-1-yellow` | see `FLOWER_ART` | Grown flowers; the colors are listed in `backend/garden.py` |
| `flower-seeds` | 16x16 | Seeds in the shop and while planting |
| `tool-rake`, `tool-watering-can` | 120x116, 92x68 | Tools |
| `bell` | 20x24 | Button that turns the garden bell on and off |

### Casino sprites

The casino art works like the garden art: it is not included, and every sprite of a
category shows the same placeholder until you add your own files.

| Placeholder (committed, in `public/img/casino/`) | Shown instead of |
| --- | --- |
| `coin-placeholder.png` | every `coin-*` sprite |
| `dice-placeholder.png` | every `dice-*` sprite |
| `card-placeholder.png` | every `card-*` sprite, card backs included |

To use your own art, put the files in `public/img/casino/` (ignored by Git) and follow
option 2 above.

| Files | Size | Used for |
| --- | --- | --- |
| `coin-silver-1` to `-6`, `coin-gold-1` to `-6` | 96x144 | The coin in the air, one after the other |
| `coin-silver-heads`, `coin-silver-tails`, `coin-gold-heads`, `coin-gold-tails` | 96x144 | The coin after landing; it lies in the lower third of the image |
| `dice-<look>-0` to `-6`; the looks are `white`, `black`, `light` and `dark` | 22x22 | Dice; `0` is a blank die |
| `card-face-<rank>-<suit>`, for example `card-face-ace-spades`, `card-face-10-hearts` | 39x55 | The 52 cards |
| `card-back-<design>-<color>`, for example `card-back-classic-red` | 39x55 | Card backs; the designs and colors are listed in `LOOKS` in `backend/casino.py` |

### Credits

The credits page (`/credits`) lists who made the art. The links are not in the
repository; without them the page only shows the names of the items. To add yours,
create `public/credits-links.json` (ignored by Git):

```json
{
  "casino-coin": { "name": "Pack name by its author", "url": "https://example.com/pack" }
}
```

The possible keys are the `id`s in `components/credits-page.tsx`. Changes to the
file are visible after reloading the page; creating it for the first time needs a
restart of the frontend.

### Other files that stay local

The following folders hold uploaded or generated content and are ignored by
Git; only empty `.gitkeep` markers are committed so the folders exist after
cloning:

| Folder | Content | How it is filled |
| --- | --- | --- |
| `public/sounds/soundboard/` | Soundboard sounds | Admin panel → Sounds |
| `public/img/emoji/` | Emojis | Admin panel → Emojis |
| `public/img/run/` | Running meme images | Admin panel → Run |
| `public/img/theme/` | Theme backgrounds | Admin panel → Themes |
| `public/img/badges/` | Badge images | Admin panel → Badges |
| `public/img/jumpscare/` | Jumpscare images | Admin panel → Jumpscares |
| `public/img/overlay/`, `public/img/overlay/base/` | Overlay frames (`*-no-bg.png`), rendered overlays and their background pictures; listed in the `stream_overlays` and `stream_overlay_frames` collections | Admin panel → Overlay |
| `public/img/meme/*/base/`, `public/img/meme/*/archive/` | Meme source pictures, archive images and thumbnails | Generated by the site |
| `public/sounds/tts/` | Generated speech | Generated by the TTS worker |
| `public/video/playback/` | Optional storage for the video files used by OBS Media Sources | Copied manually; see [Videos](ADMIN_GUIDE.md#videos) |

The site icons (`public/*icon*.png`, `app/icon.png`, `app/apple-icon.png`) are
also local only. Provide your own files at those paths if you want a custom
favicon.
