# AnnoyTheStreamer 2.0

The current 2.0 alpha is an interactive streamer website built with Next.js,
Flask, MongoDB, and Socket.IO.

## Architecture

- **Next.js, React, and TypeScript** serve the main website and OBS browser
  views on port `2137`. The Next.js server proxies API and static-file requests
  to Flask and forwards Socket.IO traffic.
- **Flask** provides the application API, authentication and authorization,
  MongoDB-backed accounts and point accounting, media queues, and Socket.IO
  events. It listens on `127.0.0.1:420` by default and should remain private.
- **MongoDB** stores application data in the `annoythestreamer` database and
  listens on `127.0.0.1:27017` in the default local setup.

## Requirements

- Node.js and npm, for the Next.js application.
- Python 3.11 or newer, for the Flask backend.
- MongoDB Community Server, running locally or at the configured database
  address.

Install from the repository root in PowerShell:

```powershell
npm ci
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Configuration

The defaults support local development. The optional root `.env.local` can
override the Next.js backend URL using `ATS_BACKEND_URL`; start from
`.env.example`. Flask settings must be provided in the Flask process
environment. `.env.local` is not Flask configuration:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ATS_BACKEND_URL` | `http://127.0.0.1:420` | Flask target for Next.js API, static, and Socket.IO proxies |
| `ATS_BACKEND_HOST` | `127.0.0.1` | Flask bind address |
| `ATS_BACKEND_PORT` | `420` | Flask port |
| `ATS_FRONTEND_HOST` | `0.0.0.0` | Next.js bind address |
| `PORT` | `2137` | Next.js port |
| `ATS_SECRET_KEY` | Generated at startup if omitted | Set a private, persistent value to keep Flask sessions valid across restarts |
| `ATS_COOKIE_SECURE` | `false` | Set to `true` when serving over HTTPS |
| `ATS_ALLOWED_ORIGINS` | `*` | Flask CORS and Socket.IO origins; restrict this for a public deployment |

Never commit `.env.local` or secret values. Keep Flask private behind the
Next.js proxy; do not expose its port publicly. For local use, bind the frontend
to loopback and set `ATS_ALLOWED_ORIGINS` to the two local website origins.

## MongoDB setup

Install MongoDB Community Server for your operating system using the
[official installation instructions](https://www.mongodb.com/docs/manual/installation/),
then start the MongoDB service. For local development, the default connection
is `mongodb://127.0.0.1:27017/`, with the application database named
`annoythestreamer`. Verify that the server is reachable:

```powershell
mongosh "mongodb://127.0.0.1:27017/" --quiet --eval "db.runCommand({ ping: 1 })"
```

You do not need to create the database or collections manually. Flask pings the
configured server on startup, creates the database and required core
collections/indexes, and initializes optional OBS collections separately.
Startup fails if required database initialization cannot complete. For an
authenticated MongoDB installation, set `ATS_MONGODB_URI` and
`ATS_MONGODB_DATABASE` in the backend process environment; keep the URI and its
credentials private. The Compose setup creates an application database user
and persists database files in the `mongodb-data` volume.

The first account registered through the normal account-creation flow receives
the Admin rank automatically. Later registrations receive the User rank.
Do not manually edit account documents to assign the initial Admin.

## Media files

The Archive link opens `/archive`, with Face Meme and Image Meme galleries and
on-demand ZIP downloads. Archive pages require a website login. Each gallery
requires its own permanent account purchase; its ZIP download is a separate
purchase available after unlocking that gallery. Gallery access includes
viewing and manually saving individual full-size images. Admins must also
unlock each option, but pay zero points; VIP discounts do not apply. Direct image, thumbnail, list
and ZIP endpoints enforce the same account permissions. The gallery loads a stable list until the page is
refreshed; dated filenames appear newest first, followed by legacy filenames
alphabetically. Face Meme galleries and downloads contain the composited
`_face.png` variants. ZIP downloads are streamed without saving ZIP files.
New Image Meme and Face Meme archive filenames begin with the UTC action
timestamp and a stable action ID; paired Face Meme files share that stem and
the composited image ends in `_face.png`. Historical files are preserved until
the admin runs the archive backfill.
Gallery thumbnails are 320x240 WebP files generated when a meme is archived,
including during historical backfill. They are stored in the `thumbnail/`
subdirectory of each archive, with the original PNG's stem and a `.webp`
extension; Face Meme thumbnails use the composited image.
The authenticated gallery loads thumbnails lazily, while the full-size viewer
and ZIP downloads use the original PNGs. Thumbnail responses are not cached.
Admins can permanently delete a meme from its gallery after confirmation. This
removes its archive image, thumbnail, archive records and source meme action;
Face Meme deletion also removes the associated transparent image, while Image
Meme deletion removes associated base images not referenced by another action.
Existing
legacy `.png.webp` thumbnails for the selected meme are removed as well.
Paid-action transaction records are retained to prevent charging a replay.
The Docker frontend expects the existing Compose `public/` bind mount; runtime
media is excluded from the build context and is not copied into the image.

All shared website images and media have one physical home under root
`public/`. Next.js serves these files directly; Flask's `/static/<path>`
compatibility route serves from the same tree. The Next.js server forwards API
and Socket.IO requests to Flask, including WebSocket upgrades at
`/socket.io`; browser clients use the website origin rather than connecting
directly to Flask. Website and OBS browser pages are implemented in Next.js.
Local media is excluded with directory-specific file-extension rules rather
than a blanket `public/` rule. `.gitkeep` markers preserve empty asset
directories; the local-only `public/reference/` folder is excluded.

Required local artwork files are not interchangeable with the similarly named
placeholder images:

- Face Meme uses `public/img/meme/facememe/facememe-template.png` for its
  artwork and archive composition. Provide your actual 4:3 background at that
  exact path. `facememe-template-placeholder.png` is a tracked placeholder,
  but the application does not load it as a fallback.
- Image Meme archive generation uses
  `public/img/meme/imagememe/imagememe-template.avif` when a submitted remote
  image cannot be downloaded. Replace that file with the desired fallback
  artwork at the same path. Uploaded/source images are kept under
  `public/img/meme/imagememe/base/`; generated PNG snapshots are stored under
  `public/img/meme/imagememe/archive/`.
- The OBS filter preview loads the static image at
  `public/img/obsfilter/obsfilter-preview-template.png`. Replace it with a
  still image of the relevant camera view at that exact path. It is only a
  preview background; the web UI does not fetch a live camera feed.

The similar `*-placeholder.png` files are not substitutes for these runtime
paths. Back up `public/` together with MongoDB so local assets and generated
archives can be restored.

Put user-provided soundboard audio (`.mp3`, `.m4a`, or `.wav`) in
`public/sounds/soundboard/`; keep generated TTS audio in
`public/sounds/tts/`. The worker retains the five newest generated files in
MongoDB message-ID order, marking evicted records done and removing their
filepaths while preserving records for request deduplication. Piper generates
WAV files locally; cleanup also recognizes legacy MP3 records. Stored
`/static/sounds/tts/...` playback URL paths remain unchanged.
Emoji images belong in `public/img/emoji/`. Put running-meme images in
`public/img/run/`; the backend scans this directory at startup and the Admin
Panel → Run section manages their catalogue entries. Theme backgrounds and
badge images are stored under `public/img/theme/` and `public/img/badges/`.
User-supplied media and generated output remain local runtime assets and are
not versioned.

`public/sounds/soundboard/_sound-list.txt` is a local-only legacy title list.
The current soundboard obtains its list and titles from Flask's file scan and
audio metadata; it does not read this text file.

## Meme actions and audio

Image Meme accepts an uploaded image or supported image URL. Flask prepares a
locally served JPEG for active use. The Annoy the Streamer panel previews Image
and Face Memes in the same 4:3 frame before submission. The face-meme template
used by the app is the tracked placeholder image; private media files are not
included.

When an Admin is signed in to the main site, soundboard requests and generated
TTS audio also play in that browser locally, in addition to existing stream
playback. Browser audio permissions may need to allow playback.

## Pricing, asset catalog, and Point Shop

Pricing is stored in MongoDB and edited from the capability-guarded Admin
panel. It controls Annoy the Streamer/TTS costs, catalog purchase prices and
named exceptions, theme prices, proposal rewards, upload limits, and sound play
costs.
Price `-1` makes an item unavailable for purchase; the backend enforces prices,
balances, ownership, and idempotency.
Rank discounts apply to usage prices, not Point Shop purchases.

The Admin pricing panel stores separate Face Meme and Image Meme archive
access and download prices. Purchases are permanent per account, with no VIP
discount and a zero price for Admins.

Admins manage sound and emoji uploads, metadata, availability, and removal in
separate tabs. Users can purchase available catalog assets or submit sound
and emoji proposals in the Point Shop. Ownership is stored by account and
stable asset ID; uploaded, available, purchased, and usable states remain
separate. Sound favorites are per account, and sound play pricing is separate
from purchase pricing. These settings and records are database-backed; no
additional local setup or pricing file is required.

## Accounts and interface

The first account created through registration is assigned the Admin rank;
subsequent new accounts receive the User rank.
VIP Moderator has Moderator permissions and a 50% usage discount. Moderators
and VIP Moderators cannot grant or remove staff ranks.

Account recovery supports password and email changes using one-time recovery
codes. Users can choose and save an owned visual theme and one visible owned
badge. Non-standard themes are Point Shop rewards with an initial default
price of 10,000 points; Admins can adjust theme pricing. Themes and badges are
managed in the Admin interface, and the theme picker previews a selection
before it is saved. Authorized user inspection shows account and moderation
details, including badges and points. The emoji picker, account information
panel, and online-user section use animated transitions.

## Run locally

Start MongoDB first. Optionally copy `.env.example` to `.env.local` and set
`ATS_BACKEND_URL=http://127.0.0.1:420`. In a PowerShell terminal from the
repository root, bind the website to loopback and start Flask:

```powershell
$env:ATS_BACKEND_HOST = '127.0.0.1'
$env:ATS_BACKEND_PORT = '420'
$env:ATS_MONGODB_URI = 'mongodb://127.0.0.1:27017/'
$env:ATS_MONGODB_DATABASE = 'annoythestreamer'
$env:ATS_FRONTEND_HOST = '127.0.0.1'
$env:ATS_ALLOWED_ORIGINS = 'http://localhost:2137,http://127.0.0.1:2137'
npm run backend
```

In a second terminal, set the same frontend bind address and start Next.js:

```powershell
$env:ATS_FRONTEND_HOST = '127.0.0.1'
npm run dev
```

Open <http://localhost:2137/>. The backend and frontend ports are intentionally
different: `420` is the private Flask port and `2137` is the website port.
Socket.IO traffic and WebSocket upgrades use the frontend's `/socket.io` proxy;
do not configure a browser to connect directly to Flask. Use matching local
origins if changing the frontend host or port.

For a production build, run `npm run build` and then `npm run start`, with the
Flask backend running separately. Keep `ATS_FRONTEND_HOST=127.0.0.1` for a
local-only production preview. This describes how to build and start the
application; deployment is not part of this repository setup guide.

## OBS configuration

The backend reads the tracked `.env.obs.example`, which supplies safe
`127.0.0.1` and `4455` defaults. Set `ATS_OBS_PASSWORD` in the Flask process
environment to enable OBS, and set `ATS_OBS_HOST` or `ATS_OBS_PORT` there if
your setup differs. Process environment values override file values. Keep
passwords and machine-specific host addresses out of tracked files. Restrict
the WebSocket listener to the Flask host with the operating-system firewall.

For Docker, configure the optional OBS variables in the private `.env.docker`
file. If OBS runs on the Docker host, `host.docker.internal` is configured as
a host-gateway alias for the backend; OBS and the host firewall must still
allow the container to reach the configured WebSocket port. OBS-over-Docker
connectivity was not runtime-tested in this environment.

## Local Docker preparation (Ubuntu Desktop)

The Compose setup prepares a local-only deployment. The `frontend` container is
named `annoy-the-streamer` and is reachable at `http://127.0.0.1:2137`. Flask
uses port `420` inside the Compose network, and MongoDB uses its internal
`27017` port; neither is published to the host. Caddy is not included because
the existing Next.js server already proxies API, static-file, and Socket.IO
traffic, while this setup does not expose the site externally.

Copy the safe template and fill its blank secret fields with distinct random
hexadecimal values. On Ubuntu, `openssl rand -hex 32` generates a URL-safe
value. Set the container UID and GID to the account that owns the checkout,
and set `ATS_PIPER_MODELS_HOST_DIR` to a directory outside the repository:

```sh
cp .env.docker.example .env.docker
id -u
id -g
openssl rand -hex 32
```

Keep `.env.docker` private. MongoDB users are created only when the named data
volume is first initialized; changing the template later does not rotate
credentials in an existing volume. The TTS worker is enabled by default.
Install the supported Piper `.onnx` models and matching `.onnx.json` files in
the configured model directory. Missing models cause queued messages to retry
and then fail; charged actions follow the existing refund handling. Set
`ATS_TTS_WORKER_ENABLED=false` only when intentionally pausing this worker, such
as when another deployment owns the shared queue. The shared `public/`
directory persists uploaded/generated website assets, and the named
`mongodb-data` volume persists database records.

Build and start the stack, then inspect its health:

```sh
docker compose --env-file .env.docker up -d --build
docker compose --env-file .env.docker ps
docker compose --env-file .env.docker logs --tail=100
```

Update the checkout using the normal approved source-control workflow, then
rebuild and recreate changed services with the same `up -d --build` command.
Stop services without deleting persistent data with:

```sh
docker compose --env-file .env.docker down
```

Do not use `down --volumes` for normal shutdown or updates. Before backups,
stop the frontend and backend so application writes are quiescent. Back up
MongoDB and the host `public/` tree outside the repository:

```sh
backup_dir="$HOME/ats-backups"
mkdir -p "$backup_dir"
docker compose --env-file .env.docker stop frontend backend
docker compose --env-file .env.docker exec mongodb sh -c \
  'mongodump --archive=/tmp/ats-mongodb.archive.gz --gzip --username "$MONGO_INITDB_ROOT_USERNAME" --authenticationDatabase admin --password'
docker compose --env-file .env.docker cp \
  mongodb:/tmp/ats-mongodb.archive.gz "$backup_dir/mongodb.archive.gz"
docker compose --env-file .env.docker exec mongodb \
  rm -f /tmp/ats-mongodb.archive.gz
tar -czf "$backup_dir/public.tar.gz" -C . public
```

The database tool prompts for the root password; do not put it in the command
line. To restore, stop the application services, copy the MongoDB archive into
the container, and restore it only after confirming the target database and
backup. Use `mongorestore --drop` only when intentionally replacing the
restored collections. Restore the `public/` archive into a clean checkout after
preserving its existing `public/` directory:

```sh
docker compose --env-file .env.docker cp \
  "$backup_dir/mongodb.archive.gz" mongodb:/tmp/ats-mongodb.archive.gz
docker compose --env-file .env.docker exec mongodb sh -c \
  'mongorestore --archive=/tmp/ats-mongodb.archive.gz --gzip --username "$MONGO_INITDB_ROOT_USERNAME" --authenticationDatabase admin --password'
docker compose --env-file .env.docker exec mongodb \
  rm -f /tmp/ats-mongodb.archive.gz
mkdir -p /tmp/ats-public-restore
tar -xzf "$backup_dir/public.tar.gz" -C /tmp/ats-public-restore
```

After confirming the restored files, copy the contents of
`/tmp/ats-public-restore/public/` into the clean checkout's `public/` directory.
Keep backup files outside the repository and verify that the restored services
become healthy before opening the site.

The backend runs one Flask process because Socket.IO presence and background
workers are process-local. Do not scale it to multiple replicas. Docker image
builds, startup, persistence, and integration behavior still need verification
on a host with Docker Compose; they were not run as part of this preparation.

## Troubleshooting

- **MongoDB connection or startup failure:** confirm the MongoDB service is
  running at the URI configured for Flask. Startup requires MongoDB; it does
  not silently fall back to an in-memory database.
- **Frontend API requests return a gateway error:** confirm Flask listens on
  port `420` and `ATS_BACKEND_URL` points to that address from the Next.js
  process or Compose network.
- **Chat or Socket.IO remains disconnected:** connect through the website on
  port `2137`; verify `/socket.io` is reachable through Next.js and that
  `ATS_ALLOWED_ORIGINS` includes the website origin.
- **OBS requests fail:** verify OBS WebSocket v5 is enabled and that host,
  port, password, and firewall rules match the process environment or Docker
  `.env.docker` configuration.
- **TTS does not play:** the worker is enabled by default but requires local
  Piper `.onnx` models and matching `.onnx.json` files in the configured model
  directory. Only disable the worker intentionally, such as when another
  deployment owns the shared queue.
- **An image or video is missing:** restore the required file in its exact
  `public/` path and verify that the directory is mounted into both services
  in Compose.

## Checks

Run the frontend production build:

```powershell
npm run build
```

Run the backend test suite:

```powershell
python -m unittest discover -s backend/tests -v
```

## Development status

This is **AnnoyTheStreamer 2.0**, currently on the `2.0.0-alpha.1` development
version. The stable `2.0.0` release is reserved for the first stable release.
