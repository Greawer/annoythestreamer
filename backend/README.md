# Flask backend

The Flask service is the API and real-time backend for the Next.js website. It
provides account authentication, capability-checked administration,
MongoDB-backed point and action records, meme/TTS queues, soundboard and emoji
APIs, and chat/presence events. Next.js proxies API and Socket.IO traffic to
Flask and preserves existing `/static/*` media URLs. Flask does not render the
website's pages; the main site and OBS browser views are implemented in Next.js.
In local development, keep Flask on its private loopback address; users access
the application through Next.js.

Admin theme backgrounds supplied as files or URLs are stored under
`public/img/theme`. Theme API responses use the local image path; supported
background formats are JPG, JPEG, and PNG.

## Setup and startup

Start MongoDB, then from the repository root install the backend dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Start Flask from the repository root with the existing npm script:

```powershell
npm run backend
```

This runs `python backend/annoythestreamer.py`. Flask listens on
`127.0.0.1:420` by default. Start the frontend separately with `npm run dev`;
the website uses port `2137`.

The pinned Python dependencies in `requirements.txt` are Eventlet, Flask,
Flask-CORS, Flask-SocketIO, Piper TTS, PyMongo, Mutagen, Pillow, and
websocket-client.

## Database and configuration

`backend/client.py` uses `ATS_MONGODB_URI` and `ATS_MONGODB_DATABASE`, which
default to `mongodb://127.0.0.1:27017/` and `annoythestreamer`. For deployments
that mount the URI as a secret file, set `ATS_MONGODB_URI_FILE`; it takes
precedence over `ATS_MONGODB_URI`. Keep credentials private and outside source
control.

At startup Flask verifies MongoDB connectivity, migrates the legacy
`normalmeme` collection name when needed, creates missing core collections,
and applies the required indexes. Initialization is idempotent and fails
startup explicitly if the database is unavailable or existing data prevents
safe index creation. OBS collections and indexes are initialized separately; an OBS-only
initialization failure is logged and does not prevent the core website from
starting. OBS preset and saved stream-award defaults are inserted only when
absent. On every Flask startup, streaming is set to off and the active interval
timestamps/settings are cleared to prevent awards for time the service was
stopped. Saved award rates, account data, and point balances are preserved.
Existing default-theme colors are preserved.

The Flask process reads these optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ATS_BACKEND_HOST` | `127.0.0.1` | Flask bind address |
| `ATS_BACKEND_PORT` | `420` | Flask port |
| `ATS_MONGODB_URI` | `mongodb://127.0.0.1:27017/` | MongoDB connection URI; credentials must remain private |
| `ATS_MONGODB_URI_FILE` | unset | Optional path to a mounted MongoDB URI secret file; takes precedence over `ATS_MONGODB_URI` |
| `ATS_MONGODB_DATABASE` | `annoythestreamer` | MongoDB database name |
| `ATS_SECRET_KEY` | Random value generated at startup | Flask session signing key; provide a private persistent value to preserve sessions across restarts |
| `ATS_COOKIE_SECURE` | `false` | Enables the secure session-cookie flag when set to `true` |
| `ATS_ALLOWED_ORIGINS` | `*` | CORS and Socket.IO allowed origins; a comma-separated list is accepted |
| `ATS_TTS_WORKER_ENABLED` | `true` | Starts the local Piper queue worker unless explicitly set to false |
| `ATS_PIPER_MODEL_DIR` | `~/.cache/annoy-the-streamer/piper` | Directory containing Piper `.onnx` models and matching `.onnx.json` files |
| `ATS_STREAM_CONTROL_TOKEN` | unset | Private 32-character-minimum bearer token for `/stream-control`; required for external triggers |
| `ATS_OBS_HOST` | unset | OBS host reachable from Flask for OBS WebSocket v5 |
| `ATS_OBS_PORT` | unset | OBS WebSocket v5 TCP port |
| `ATS_OBS_PASSWORD` | unset | OBS WebSocket v5 password; server-side only |

`ATS_BACKEND_URL` is read by the Next.js proxy, not Flask. Its default is
`http://127.0.0.1:420`; the root `.env.example` documents this frontend setting.
Do not commit secret values or local environment files. Store the stream-control
token in the Flask process environment, never in a script or repository file.
`public/reference/WebsiteStreamStart.py` reads it from the current process
environment or the current Windows user's environment registry value.

On Windows, generate and store a private token without displaying it, then
restart Flask so it inherits the setting:

```powershell
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
$rng.Dispose()
$token = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
[Environment]::SetEnvironmentVariable('ATS_STREAM_CONTROL_TOKEN', $token, 'User')
[Environment]::SetEnvironmentVariable('ATS_STREAM_CONTROL_TOKEN', $token, 'Process')
Remove-Variable token, bytes, rng
```

`WebsiteStreamStart.vbs` launches the local toggle trigger using the existing
VBS-to-BAT reference-script pattern. The authenticated `/stream-control` API
supports status, explicit start/stop, and an atomic `toggle` action. The trigger
uses `toggle` with a unique request ID; MongoDB applies each ID at most once
and retries state transitions against the latest persisted state. It defaults to
`http://127.0.0.1:420/stream-control`; set `ATS_STREAM_CONTROL_URL` on the
trigger PC to change its destination. It does not retry a timed-out toggle;
verify backend state before manually retrying. For a Stream Deck on another PC,
configure the same private token there and use an HTTPS destination protected by
a firewall. Flask defaults to loopback-only; do not expose its plain HTTP
listener to the LAN. Use a TLS-terminating private gateway for remote control.

OBS rewards use the OBS Studio v5 WebSocket server directly from Flask; the
browser and Stream Deck script do not connect to OBS. The tracked
`.env.obs.example` supplies the loopback host and default port (`4455`). Set
`ATS_OBS_PASSWORD` in the Flask process environment to enable OBS, and set
`ATS_OBS_HOST` or `ATS_OBS_PORT` there if needed; process environment values
override file values. Keep passwords and machine-specific host addresses out
of tracked files. Do not copy the password into `.env.example` or
`.env.obs.example`, the Stream Deck token, logs, or browser configuration.
Restrict OBS's WebSocket port to the Flask host with the streaming PC firewall.
The direct OBS WebSocket connection uses `ws://`; use a trusted, isolated LAN
or a private encrypted network path rather than exposing the OBS port to the
public internet.

Compose passes the optional OBS variables from the private `.env.docker` file
into the backend container. When OBS runs on the Docker host, use
`host.docker.internal` for `ATS_OBS_HOST`. The Compose configuration adds that
host-gateway alias, but the OBS listener and host firewall must allow access
from the container network. This Docker connection path was not runtime-tested
here.

Admins select a camera source and configure framing limits and separate zoom,
flip, rotation, camera on/off, and filter durations in Admin OBS settings.
Durations are in seconds; -1 means no time limit. Existing single-duration
settings provide the initial value for each category. Reset camera effects
restores the saved camera baseline and default filter. Camera width and
height ratios are independently limited to 0.5×–5×; horizontal and vertical
flips and rotation preserve the scene item's visual center. Reward requests are
authenticated and charged by Flask, then stored in MongoDB before OBS is
changed. The Flask-hosted worker applies queued rewards and restores expired
camera effects. If a connection fails after OBS may have received a command,
the job is marked uncertain, is not automatically replayed, and its point
charge is refunded idempotently. If the refund cannot be confirmed immediately,
the worker retries it. The OBS reward controls are in Annoy the Streamer. The
Stream Deck `/stream-control` integration remains independent and continues to
control persisted streaming state and point eligibility.

Camera filters use the M2-selected webcam and the exact OBS filter names
`AnnoyTheStreamer` and `Default`. The paid filter settings are written before
`AnnoyTheStreamer` is enabled; `Default` is disabled during the effect and
restored when it expires or an Admin resets it. Only one purchased camera
filter is active at a time; a new purchase overrides the active one. Admin-managed presets retain their exact names,
and Annoy the Streamer previews them only against the supplied static image
(`public/img/obsfilter/obsfilter-preview-template.png`), never
the live camera feed.

## API and real-time behavior

Routes are registered in `backend/routes.py`. The main API routes include:

- `/auth/lookup`, `/auth/login`, `/auth/session`, and `/auth/logout` for account
  lookup, login/registration, and session management.
- `/admin/*` for permission-guarded pricing, user inspection, point adjustment,
  rank and timeout management, and stream controls.
- `/admin/assets/<sound|emoji>` and `/admin/assets/<sound|emoji>/<id>` for
  capability-guarded asset management; `/admin/pricing` for saved prices,
  proposal rewards, and upload limits.
- `/admin/running-memes/assets` for Admin-only image uploads and
  `/admin/running-memes` for creating catalogue positions from uploaded assets.
  `/running-memes/catalog` returns authenticated catalogue, ownership, and
  effective-price data for the future shop and playback phases.
- `/admin/obs/scenes` and `/admin/obs/target` for Admin-only OBS camera
  selection, `/admin/obs/filter-presets` and `/admin/obs/filter/reset` for
  Admin-only camera filter preset management and reset, plus `/shop/obs/reward`
  for authenticated OBS reward purchases.
- `/shop/catalog`, `/shop/purchase`, and `/shop/propose` for the authenticated
  Point Shop, purchases, and custom asset proposals; `/soundboard/favorites`
  persists each account's favorites.
- `POST /handle_post` for one authenticated Face Meme, Image Meme, or TTS
  action. The backend resolves its price and balance change.
- `/facememe/next`, `/imagememe/next` (legacy alias `/normalmeme/next`),
  `/ttsmeme/next`, and
  `/tts/done/<id>` for queued content; `/chathistory`, `/soundboardlist`,
  `/api/list-emojis`, `/public-emojis`, and `/static/*` for chat and media.
- `/chat-events` and `/chat-events/<id>/vote|stake` for active polls, votes,
  and bet stakes. Admins and Moderators with panel access can create polls and
  resolve bets; rollback remains Admin-only. Polls support up to ten answer
  options. Multi-choice polls allow each voter to select and submit multiple
  options in a single vote.
  Creation and completion are logged as system chat messages.

Bet debits, payouts, and rollbacks use idempotent per-user signed ledger
operations and persisted event-processing states. This standalone MongoDB
deployment does not support cross-collection transactions; if a multi-user
settlement is interrupted, its Admin resolve or rollback request must be
retried to resume the recorded operation.

Image Meme uploads and supported image URLs are stored as locally served JPEGs
under `public/img/meme/imagememe/base/` for active use and source retention;
new source files are not copied to the parent directory. Rendered 800 × 600
PNG archives and their stable records in `meme_archives` are stored separately
under `public/img/meme/imagememe/archive/`. The authenticated
`POST /imagememe/archive` endpoint (with `/normalmeme/archive` as a legacy
alias) accepts the rendered output for an accepted Image Meme. Existing
The legacy `normalmeme` collection is renamed to `imagememe` on startup when
needed. Existing action and request keys remain unchanged. A remote image that
cannot be downloaded remains the Image Meme's stream URL, while the archive
uses `imagememe-template.avif` as its image layer. When a new Image Meme is
accepted, previously existing parent-directory images are left untouched. The
main Annoy the Streamer panel previews Image Meme and Face Meme output in a
proportional 4:3 frame before submission. Accepted Facememes are captured as
transparent 800 × 600 PNGs, then composited over
`public/img/meme/facememe/facememe-template.png` as a related `_face.png`
archive. Both outputs use linked, stable records in `meme_archives` through
the authenticated `POST /facememe/archive` endpoint.

Socket.IO handles authenticated `playsound` requests, chat messages, connection
presence, and streaming status. Backend permissions and accounting are
authoritative; frontend visibility is not a security boundary. When an Admin
is signed in to the main site, its Socket.IO client also plays requested
soundboard audio and generated TTS audio locally in that browser; existing
stream playback remains in place.

Stream control is available to admins through their authenticated website
session and to local/external triggers through the bearer-token-protected
`/stream-control` endpoint. Status, start, stop, and toggle operations are
authenticated. Toggle requires a unique UUID request ID and uses an atomic
MongoDB state transition to serialize concurrent requests and deduplicate
retries. Admins configure points per interval and interval seconds in the
Admin panel; saved settings apply when the next stream starts. Each Flask
startup forces streaming off and clears active timing, while preserving saved
award settings. Only complete intervals accrue to eligible online users.

## Pricing, assets, and ownership

The `pricing` collection stores the shared versioned pricing document. It
contains Annoy the Streamer/TTS costs, sound, emoji, theme, and running-meme
catalog defaults and exceptions, proposal reward defaults/exclusive
costs/named exceptions, upload limits, and sound play costs. Running-meme
purchase and use prices have separate defaults and stable-ID exceptions;
Random is stored separately with purchase price `-1` and its own use price.
The initial running-meme defaults follow existing pricing conventions: 100
points to purchase and 10 points to use. An Admin needs the `admin_console`
capability to read or save pricing and administer assets. Prices and upload
limits are validated and enforced by Flask; a price of `-1` means unavailable,
never free.

Assets are stored separately in the `sounds` and `emojis` collections.
`asset_ownership` associates accounts with stable asset IDs, `shop_purchases`
records idempotent purchases, and `sound_favorites` stores per-account sound
favorites and their ordering. Admin uploads are distinct from shop availability
and account ownership. User proposals are charged from the configured proposal
reward settings and become owned by their submitter; they do not become
shop-available automatically. The backend uses unique indexes for asset names,
ownership, purchase idempotency, and favorite membership.

Running-meme image files are stored only under `public/img/run/`. Admin uploads
are validated from file contents with Pillow (JPG, PNG, and GIF, including
animated GIFs), limited to 16 MB, 8192 pixels per dimension, 32 megapixels per
frame, and 120 frames/64 megapixels decoded per animation. Files receive
server-generated UUID filenames; submitted filenames and MIME types are never
used as storage paths or content proof.
MongoDB stores uploaded assets in `running_meme_assets` and separate catalogue
positions in `running_memes`. Positions use ObjectId identity, reference an
asset ObjectId and filename, and store display name and purchase/use prices.
Uploading an asset does not create ownership. A purchase price of `-1` makes a
position unavailable in the shop; catalogue positions remain usable by their
owners regardless of purchase availability.
The existing `asset_ownership` collection uses `asset_type: "running_meme"`
and the position ObjectId for future ownership. `GET /running-memes/catalog`
returns both available and unavailable positions, effective rank-discounted
prices, and the authenticated account's ownership state; Random is returned
separately and cannot be purchased or owned.

Admins manage running memes in Admin Panel → Run. Uploads accept either a URL or
a local file and are deduplicated by content. Creating the same position again
returns its existing record. Position edits preserve their identity, asset
reference, ownership, and shared price configuration. Default purchase/use
prices and the Random use price remain managed through Admin Panel → Pricing;
per-item prices are managed alongside each item. The global running-meme speed
modifier is managed in Admin Panel → Admin, defaults to `1.0`, and is validated
between `0` and `10`; `0` keeps every item stationary for its display duration.

Themes and badges are database-backed assets. Theme selection is saved per
account; non-standard themes use shop ownership and shared pricing rules.
Admins manage themes and badge assets, and can grant badges to inspected users
or currently online users. Users can select one owned badge to display beside
their chat name. Authorized account inspection exposes profile and moderation
details only to permitted viewers.

All shared website images and media live under root `public/`: images and emoji
are in `public/img/`, and audio/video assets are in `public/sounds/` and
`public/video/`. Next.js serves these files directly. Flask disables its
built-in static folder and retains existing `/static/<path>` URLs by serving
the requested path from `public/`; the Next.js proxy forwards `/static/*` to
Flask. The project keeps directory-specific media ignore rules rather than
ignoring the entire `public/` tree. Preserve `.gitkeep` markers and the
tracked Face Meme placeholder; supply local runtime assets separately.

The following exact files are used at runtime in this local checkout:

- `public/img/meme/facememe/facememe-template.png` supplies Face Meme artwork
  and archive composition. Replace it with the intended 4:3 background at
  that exact filename. `facememe-template-placeholder.png` is not loaded as a
  fallback by the app.
- `public/img/meme/imagememe/imagememe-template.avif` is used as the Image
  Meme archive image layer when a remote source cannot be downloaded. Replace
  it with the desired fallback artwork at the same path.
- `public/img/obsfilter/obsfilter-preview-template.png` is the static camera
  image used to preview OBS filter presets. Replace it with a representative
  still at the same path; filter previews do not show the live camera feed.

The tracked `*-placeholder.png` files are safe public substitutes for private
or unlicensed runtime artwork. Do not force-add the private runtime artwork.

Image Meme source files are stored under
`public/img/meme/imagememe/base/`; generated Image Meme and Face Meme PNG
archives are stored under `public/img/meme/imagememe/archive/` and
`public/img/meme/facememe/archive/`. Back up these files with the MongoDB
`meme_archives` records.

User-provided soundboard audio belongs in `public/sounds/soundboard/`.
`/soundboardlist` scans that directory and derives titles from audio metadata
when available; `public/sounds/soundboard/_sound-list.txt` is a local-only
configuration file and is not read by the current code. Runtime-generated TTS
files belong in `public/sounds/tts/`. Piper synthesizes WAV audio locally using
voice models stored outside the repository. Set `ATS_PIPER_MODEL_DIR` to the
directory containing each voice's `.onnx` and `.onnx.json` files; by default
the worker uses `~/.cache/annoy-the-streamer/piper`. Install one Piper voice
for every language offered by the form. Voices can be downloaded with
`python -m piper.download_voices <voice-name> --data-dir <directory>`; synthesis
does not require network access. The approved form languages and voice
identifiers, in form order, are: English (`en_US-lessac-medium`), Polish
(`pl_PL-gosia-medium`), German (`de_DE-thorsten-medium`), French
(`fr_FR-siwis-medium`), Spanish (`es_ES-sharvard-medium`), Italian
(`it_IT-serena-medium`), Japanese (`ja_JP-hi_fi_captain-medium`), Chinese
(`zh_CN-huayan-medium`), Korean (`ko_KR-kss-medium`), Hindi
(`hi_IN-rohan-medium`), Russian (`ru_RU-irina-medium`), and Czech
(`cs_CZ-jirka-medium`). A different installed voice for the same locale is
also accepted. Review each voice's model card and license.

The worker keeps the five newest audio files in MongoDB message-ID order. On
eviction, it removes the file, marks the message done, and removes its
`filepath`; it retains the MongoDB document so retries remain deduplicated.
Missing files are handled the same way, and `created=yes` records are not
requeued. WAV files are generated by Piper; existing MP3 records remain
recognized during cleanup. The worker is enabled by default. Set
`ATS_TTS_WORKER_ENABLED=false` only when intentionally pausing this worker,
such as while another deployment owns the shared TTS queue; only one
deployment should process that queue at a time.

## Tests

Run the backend unit tests from the repository root:

```powershell
python -m unittest discover -s backend/tests -v
```

The suite includes focused coverage for point accounting and pricing, paid
actions, TTS oldest-first retention and queue-record cleanup, shared public
media routes, registration email, moderation permissions, timeouts, and
transaction migration.
