# Annoy the Streamer

Annoy the Streamer is an interactive companion website for a live stream.
Viewers create an account, earn points while they watch, and spend those points
to affect the stream in real time: showing memes, playing sounds, triggering
text-to-speech, changing the camera through OBS, and more. The streamer controls
prices, content and moderation from an admin panel on the same site.

Current version: `2.0.0-alpha.1`.

## Documentation

| Document | Contents |
| --- | --- |
| [Backend](backend/README.md) | Architecture of the Flask service, database collections, APIs, background workers, tests, and how to run the backend on its own |
| [Configuration](docs/CONFIGURATION.md) | Environment variables, OBS connection, TTS voices, private files and their placeholders, and the Git filter that keeps them out of the repository |
| [Admin guide](docs/ADMIN_GUIDE.md) | Setting up and customizing the site through the admin panel and OBS: overlays, camera effects, videos, jumpscares, the store, pricing, the minigames, achievements and moderation |
| [Meme fonts](public/fonts/README.md) | The fonts used for Image Meme text and their licences |
| [Rebuilding the fonts](tools/fonts/README.md) | How the meme fonts are generated |

## What the site does

**For viewers**

- **Accounts and points.** Viewers register with a username, password and email
  address. New accounts receive a configurable starting balance, and logged-in
  viewers earn points for every interval they spend on the site while the stream
  is live.
- **Send Your Chaos.** Points are spent on stream actions: Face Memes and Image
  Memes with custom text, text-to-speech in several languages, soundboard
  sounds, running memes that move across the screen, jumpscares, camera effects
  (turning the camera off, rotating, flipping, resizing, colour filters),
  microphone effects (voice presets, a manual pitch shift, turning the
  microphone off and on) and showing or hiding videos in OBS.
- **Point Shop.** Sounds, emojis, running memes and visual themes can be bought
  permanently. Viewers can also add their own sound or emoji to the site for a
  fee, optionally as an exclusive item.
- **Chat.** A live chat with emojis, @-mentions, polls and point bets. It shows
  how long the stream has been live and can be opened in a separate window.
- **Clicker.** A small idle game in which viewers collect points by clicking,
  buy upgrades and cash out into their balance.
- **Garden.** A 3x3 garden where viewers unlock tiles, plant and water flowers,
  place planters and collect every flower in an encyclopedia. It only grows
  while the site is open, and an optional bell rings when a flower needs
  attention.
- **Casino.** Coin flips, poker dice, poker and blackjack played for points.
  Dice and poker are played against the house or as a bet on a chosen hand.
  Playing unlocks new looks for the coin, the dice and the cards. It is open
  even while the stream is off.
- **The button.** A single, very expensive action that plays a sound on
  stream.
- **Archive.** Galleries of every Face Meme and Image Meme sent on stream. Each
  gallery and its ZIP download are separate permanent purchases.
- **Achievements.** More than a hundred achievements in four tiers. Each one
  pays a point reward and is announced with a pop-up and a sound. Achievements
  are calculated from stored history, so new ones are also granted
  retroactively. A separate page shows the progress towards each one, how many
  people have it, and the achievements of other users.
- **Profiles.** Themes, badges and an account information panel showing rank,
  points, badges and achievements.
- **Credits.** A page that lists the art used in the minigames and who made it.

**For the streamer and staff**

- An admin panel for pricing, assets, themes, badges, OBS settings, stream
  overlays, videos, camera and microphone filters, jumpscares, the clicker,
  the garden, the casino, achievements, polls and users.
- Ranks with different permissions (Admin, Moderator, VIP Moderator, VIP and
  User), timeouts, point adjustments and account recovery.
- Browser-source pages for OBS that display memes, TTS, sounds, running memes,
  jumpscares, the chat and the stream overlay on stream. Overlays are rendered
  by the site from a background picture and a reusable frame.
- A stream on/off switch that controls point awards, available from the admin
  panel or from an external trigger such as a Stream Deck.

## Architecture

| Component | Technology | Port | Role |
| --- | --- | --- | --- |
| Frontend | Next.js, React, TypeScript | `2137` | Serves the website and the OBS overlay pages; proxies API, media and Socket.IO traffic to the backend |
| Backend | Flask, Flask-SocketIO | `420` (private) | API, authentication, points ledger, queues, OBS control, TTS worker, achievements |
| Database | MongoDB | `27017` (private) | All accounts, settings, history and catalog data |

Only the frontend is meant to be reachable by users. The backend and database
must stay on a private network. Media files live in `public/` and are shared by
both services.

## Deployment with Docker Compose

The recommended deployment runs all three services with Docker Compose.

1. Copy the environment template and fill in every empty secret value. The
   variables are described in [Configuration](docs/CONFIGURATION.md).

   ```sh
   cp .env.docker.example .env.docker
   cp .env.obs.example .env.obs
   ```

2. Provide the private media files (or keep the placeholders) as described in
   [Private files and placeholders](docs/CONFIGURATION.md#private-files-and-placeholders).

3. Build and start the stack:

   ```sh
   docker compose --env-file .env.docker up -d --build
   ```

   If your host needs additional networking (for example a VPN container or a
   reverse proxy network), keep that in a separate Compose override file and
   pass it with an additional `-f` option on every command.

4. Check that all containers report `healthy`:

   ```sh
   docker compose --env-file .env.docker ps
   docker compose --env-file .env.docker logs --tail=100 backend frontend
   ```

5. Open the site and register. **The first account created becomes the
   Admin.** Continue with the [Admin guide](docs/ADMIN_GUIDE.md).

The database, collections, indexes and the default achievement list are created
automatically on the first start. Stop the stack with
`docker compose --env-file .env.docker down`. Never add `--volumes` unless you
intend to delete the database.

To run the services without Docker during development, see
[Running the backend on its own](backend/README.md#running-the-backend-on-its-own)
and start the frontend with `npm ci` followed by `npm run dev`.

## When to rebuild or restart

Both containers are rebuilt with the same command; listing a service limits the
rebuild to it:

```sh
docker compose --env-file .env.docker up -d --build frontend
docker compose --env-file .env.docker up -d --build backend
```

| You changed | Action |
| --- | --- |
| Anything in `app/`, `components/`, `lib/`, `hooks/`, `styles/`, `next.config.mjs` or `package.json` | Rebuild **frontend** |
| Anything in `backend/` or `requirements.txt` | Rebuild **backend** |
| `.env.docker` | Run `up -d` again; Compose recreates the services whose settings changed |
| `.env.obs` | Restart **backend** (`docker compose --env-file .env.docker restart backend`) |
| `backend/achievements_catalog.json` | Rebuild **backend**; new entries are imported on start, existing ones are left as they are |
| Files in `public/` (images, sounds, videos, fonts) | No restart: the folder is mounted into both containers. New files in `public/img/run/` are picked up on the next backend start |
| Settings changed in the admin panel | No restart; they are stored in the database and apply immediately |

What a restart does:

- **Backend.** All chat connections drop and reconnect automatically. The
  stream is switched **off** on every start so that no points are awarded for
  the time the service was down; switch it on again from the admin panel or the
  stream trigger. Queued actions that were already paid for are kept.
- **Frontend.** The site is unavailable for a few seconds and open pages
  reconnect on their own.

Avoid restarting the backend during a live stream unless necessary. The backend
must run as a single instance because chat presence and background workers live
in one process.

## Backups

Back up the MongoDB database together with the `public/` folder; the database
references files in `public/` and neither is complete without the other. Stop
the frontend and backend first so no writes happen during the backup:

```sh
docker compose --env-file .env.docker stop frontend backend
docker compose --env-file .env.docker exec mongodb sh -c \
  'mongodump --archive=/tmp/ats.archive.gz --gzip --username "$MONGO_INITDB_ROOT_USERNAME" --authenticationDatabase admin --password'
docker compose --env-file .env.docker cp mongodb:/tmp/ats.archive.gz ./ats.archive.gz
docker compose --env-file .env.docker exec mongodb rm -f /tmp/ats.archive.gz
tar -czf public.tar.gz public
docker compose --env-file .env.docker start backend frontend
```

`mongodump` asks for the root password; do not put it on the command line. Store
backups outside the repository. Restoring uses `mongorestore` with the same
options; only add `--drop` when you intend to replace the existing data.

## Checks

```sh
npm run build
python -m unittest discover -s backend/tests -v
```

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| Backend container restarts repeatedly | MongoDB is unreachable or the credentials in `.env.docker` do not match the database volume |
| Pages load but actions fail with a gateway error | The backend is not healthy or `ATS_BACKEND_URL` does not point to it |
| Chat stays disconnected | The site is not opened through the frontend port, or the origin is missing from `ATS_ALLOWED_ORIGINS` |
| Camera effects or videos fail | OBS is not reachable; check the [OBS settings](docs/CONFIGURATION.md#obs) |
| TTS never plays | Piper voice models are missing; see [TTS voices](docs/CONFIGURATION.md#text-to-speech-voices) |
| The garden only shows placeholders | The garden art is not in the repository; see [Garden sprites](docs/CONFIGURATION.md#garden-sprites) |
| The casino only shows placeholders | The casino art is not in the repository; see [Casino sprites](docs/CONFIGURATION.md#casino-sprites) |
| The credits page does not say who made the art | The names and links are not in the repository; see [Credits](docs/CONFIGURATION.md#credits) |
| An image or sound is missing | The private file is not at its expected path; see [Private files and placeholders](docs/CONFIGURATION.md#private-files-and-placeholders) |
