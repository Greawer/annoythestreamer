# Backend

The backend is a Flask application with Flask-SocketIO. It owns all game logic
and every security decision: authentication, permissions, prices, balances,
queues, OBS control and achievements. The Next.js frontend never talks to
MongoDB or OBS directly; it calls this service through its proxy.

For an overview of the whole site and the Docker deployment, see the
[main README](../README.md). Environment variables are listed in
[Configuration](../docs/CONFIGURATION.md).

## Running the backend on its own

Requirements: Python 3.11 or newer and a reachable MongoDB server (version 8 is
used in production).

From the repository root:

```sh
python -m venv .venv
. .venv/bin/activate            # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Set at least the database connection and a session key, then start Flask:

```sh
export ATS_MONGODB_URI='mongodb://127.0.0.1:27017/'
export ATS_MONGODB_DATABASE='annoythestreamer'
export ATS_SECRET_KEY='<long random value>'
export ATS_ALLOWED_ORIGINS='http://localhost:2137,http://127.0.0.1:2137'
npm run backend                 # same as: python backend/annoythestreamer.py
```

On Windows PowerShell use `$env:NAME = 'value'` instead of `export`.

The backend listens on `127.0.0.1:420` by default. It serves no pages; open the
site through the frontend (`npm run dev`, port `2137`). Without OBS settings the
backend still starts, and OBS-based actions report that OBS is unavailable.
Without Piper voice models the TTS worker retries and then refunds queued
messages.

To run only the backend in Docker while keeping the rest of the stack, rebuild
just that service:

```sh
docker compose --env-file .env.docker up -d --build backend
```

## Startup sequence

`annoythestreamer.py` runs the following on every start:

1. Connects to MongoDB and fails immediately if it is unreachable. There is no
   in-memory fallback.
2. Creates any missing core collections and indexes (`client.py`,
   `initialize_database`). This is idempotent and safe to repeat.
3. Seeds defaults that only apply once: achievement tier rewards and the
   achievement list from `achievements_catalog.json`. Only achievements that are
   missing from the database are inserted, so edits made in the admin panel are
   never overwritten. Achievements deleted in the admin panel are remembered
   and not re-imported.
4. Initializes the optional OBS collections. A failure here is logged and does
   not stop the site.
5. Switches the stream **off** and clears interval timing, so no points are
   awarded for the time the service was down. Saved award settings are kept.
6. Scans `public/img/run/` for running-meme images and starts the background
   workers (TTS, OBS reward queue, achievement checks).

The backend must run as a single process. Socket.IO presence, rate limits and
workers are process-local; do not scale it horizontally.

## Code layout

| File | Responsibility |
| --- | --- |
| `annoythestreamer.py` | Entry point; creates the Flask and Socket.IO apps and starts the server |
| `client.py` | MongoDB connection, collection list, index creation and first-start seeding |
| `routes.py` | Most HTTP routes and Socket.IO events: accounts, chat, Point Shop, paid actions, admin panel, stream control |
| `achievements.py` | Achievement engine, trigger (metric) registry, unlocking, rewards and admin editing routes |
| `achievements_catalog.json` | Default achievement list, imported into the `achievements` collection |
| `activity.py` | Activity log for user actions that are not stored elsewhere (used by achievements) |
| `clicker.py` | Clicker game: upgrades, server-side validation of cash-outs |
| `garden.py` | Garden game: tiles, flowers, planters, the garden's own clock and its routes |
| `casino.py` | Casino games: coin flip, dice, poker and blackjack, their odds, payouts, unlockable looks and routes |
| `obs_control.py` | OBS WebSocket v5 client: camera effects, filters, videos, jumpscares |
| `stream_overlay.py` | Renders stream overlays from a background picture and a frame |
| `background.py` | Background workers, including the Piper TTS queue |
| `archive_gallery.py` | Archive galleries, thumbnails and streamed ZIP downloads |
| `meme_render.py` | Server-side rendering of Image Meme archive images, including animated GIFs |
| `imagememe_files.py` | Image Meme source download and storage |
| `rerender_imagememe_archives.py` | Maintenance script that rebuilds every Image Meme archive image |

## Data model

All data is stored in one MongoDB database (default `annoythestreamer`). The
main collections:

| Area | Collections |
| --- | --- |
| Accounts | `users` (including each user's clicker, garden and casino state), `ranks`, `permissions` |
| Points | `point_transactions` (signed ledger with a unique request ID per user, which makes every charge idempotent), `pricing`, `settings` (including the settings of the minigames) |
| Chat | `chat`, `chat_events` (polls and bets) |
| Actions | `facememe`, `imagememe`, `ttsmeme`, `sound_actions`, `button_actions`, `obs_reward_jobs` |
| Store | `sounds`, `emojis`, `themes`, `badges`, `running_meme_assets`, `running_memes`, `asset_ownership`, `shop_purchases`, `sound_favorites` |
| Archive | `meme_archives` |
| OBS | `obs_videos`, `obs_filter_presets`, `obs_jumpscare_presets` |
| Achievements | `achievements` (definitions), `achievement_tiers` (reward per tier), `user_achievements` (unlocks), `activity_events`, `stream_sessions` |

Every paid action follows the same pattern: the request carries a client
request ID, the price is resolved on the server, the balance change and the
ledger entry are written once per request ID, and the action is queued. Failed
or uncertain actions are refunded through the same ledger. MongoDB runs as a
standalone server without multi-document transactions, so multi-step
operations (bet settlement, rollback) record their progress and can be resumed
by repeating the admin request.

## Minigames

The clicker, garden and casino keep their state in the user document, together
with a version number. A move is saved only if the version is still the one it
was calculated from, and the balance changes in the same write, so two open
tabs cannot spend the same points twice. The latest request IDs are kept as
well, so a repeated request is not applied again.

- **Garden.** Timers run on the garden's own clock, which moves only while the
  site is open and the garden is not paused. The page reports in regularly; a
  gap of more than three minutes counts as the site being closed. Nothing runs
  in the background.
- **Casino.** Every flip, roll and card is decided on the server. The house's
  dice and cards and the dealer's hidden card are not sent to the browser until
  the round is over. A started round is saved until it is finished and keeps the
  payouts it started with.
- **Odds.** Payouts for a bet on a hand come from the chance of that hand with
  two rerolls or swaps and the best possible play. The chances for dice are
  calculated in `casino.py`. Those for poker take too long for that, so they are
  stored in `CARD_CHANCES` and were calculated with `tools/poker-odds.c`.

Settings are changed in the admin panel; see the
[Admin guide](../docs/ADMIN_GUIDE.md#garden).

## Real-time events

Socket.IO carries chat messages, presence, balance updates, stream status,
achievement pop-ups, changed minigame settings and the overlay events consumed
by the OBS browser-source pages. Connections are authenticated with the same
session cookie as the HTTP API. When the admin is logged in, sounds, TTS and
jumpscares are also played in the admin's browser so the streamer hears them
locally.

## OBS integration

The backend connects to OBS Studio through the built-in WebSocket v5 server.
Browsers and stream triggers never connect to OBS. Each camera effect, video
toggle or jumpscare is charged first, stored as a job in `obs_reward_jobs`, and
then applied by a worker that also restores expired effects. If the outcome of
a command is uncertain (for example the connection drops mid-request), the job
is not replayed and the charge is refunded.

- Camera effects act on the camera source selected in the admin panel.
  Resizing uses three filters owned by the application, so the effect applies
  to every scene that uses the same source.
- Colour filters modify a Color Correction filter named `Default` on the camera
  source. Its settings are saved before a paid filter is applied and restored
  afterwards. Other filters are not touched.
- Videos are Media Sources whose file name matches the name entered in the
  admin panel (`.mp4` or `.mkv`).

See the [Admin guide](../docs/ADMIN_GUIDE.md#obs-setup) for the OBS-side setup.

## Stream control

`/stream-control` lets an external trigger start, stop or toggle the stream
without a browser session. It requires `ATS_STREAM_CONTROL_TOKEN` as a bearer
token (at least 32 characters). A toggle must carry a unique request ID; each ID
is applied at most once, so a repeated request cannot flip the state twice. Do
not expose the plain HTTP backend port to a network; put remote triggers behind
an HTTPS gateway.

## Achievements

An achievement unlocks when its trigger (a metric computed from stored data)
reaches its threshold. Because metrics are computed from history, new or
lowered achievements are granted retroactively the next time a user's
achievements are checked. Checks run when a user loads the site and a few
seconds after relevant actions (chat messages, points changes, poll votes,
recorded activity).

- Rewards come from `achievement_tiers` and are paid exactly once per user and
  achievement; the user document's `achievement_rewards_paid` list guards the
  balance update.
- Unlocks are never revoked. Disabling or deleting an achievement hides it but
  keeps existing unlocks and paid points.
- The list of available triggers is defined in `METRICS` in `achievements.py`.
  A new kind of trigger requires code: add the metric there and implement it in
  `AchievementEngine._metric`. It then appears in the admin editor.
- The achievements page shows how close a user is to each achievement and how
  many people have it. Test accounts, marked in the admin panel, unlock
  achievements as usual but are left out of these numbers.
- `activity.py` records events that no other collection stores, for example
  link visits, theme previews, archive downloads, timeouts and admin profile
  inspections. Browser-reported kinds are whitelisted, rate-limited and stored
  at most once per user, kind and subject per day.

## Media storage

All media lives in the repository's `public/` folder. Next.js serves it
directly, and Flask serves the same tree under `/static/` for older URLs. In
Docker both containers mount the host folder, so files survive rebuilds.
Uploaded files are validated from their content (not their name or MIME type)
and stored under server-generated names.

The Image Meme archive renderer draws text with the fonts in `public/fonts/`.
To rebuild every Image Meme archive image with the current renderer, run inside
the backend container:

```sh
python backend/rerender_imagememe_archives.py --dry-run
python backend/rerender_imagememe_archives.py
```

## Tests

```sh
python -m unittest discover -s backend/tests -v
```

Tests that need a real database (achievements and some integration tests) run
only when `ATS_TEST_MONGODB_URI` points to a disposable MongoDB server. They
create and drop their own uniquely named databases. Never point this variable
at the production server.
