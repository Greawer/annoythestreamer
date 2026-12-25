# Admin guide

This guide explains how to set up and run the site from the admin panel and how
to prepare OBS so the stream actions work. Server configuration (environment
files, OBS connection, voices, private files) is covered in
[Configuration](CONFIGURATION.md).

Back to the [main README](../README.md).

## Contents

1. [First steps](#first-steps)
2. [Ranks and permissions](#ranks-and-permissions)
3. [OBS setup](#obs-setup)
4. [Running a stream](#running-a-stream)
5. [Admin panel reference](#admin-panel-reference)
6. [Achievements](#achievements)
7. [Moderation](#moderation)

## First steps

1. Open the site and register. **The first account ever created becomes the
   Admin.** Every later account starts as a User. Do not edit account documents
   in the database to change this.
2. Open the admin panel (the card that replaces the Point Shop for the Admin)
   and go through the tabs in this order:
   1. **Pricing**: set the price of every action and store item.
   2. **Admin**: set the points awarded while the stream is live and the
      starting balance of new accounts.
   3. **OBS**, **Filters**, **Video**, **Jumpscares**: connect the stream
      actions to OBS (see [OBS setup](#obs-setup)).
   4. **Sounds**, **Emojis**, **Run**, **Themes**, **Badges**: add content for
      the store.
3. Add the overlay pages to OBS as browser sources.
4. Test each action with the stream switched off; actions work at any time,
   only point awards depend on the stream state.

A price of `-1` makes an item or action unavailable. It never means free. The
Admin can use every action and store item without paying, except archive
purchases, which the Admin unlocks for zero points. Moderators and VIPs pay
like everyone else, although some ranks receive a usage discount.

## Ranks and permissions

| Rank | Permissions |
| --- | --- |
| Admin | Everything, including pricing, assets, OBS, achievements and staff ranks. Uses actions for free |
| Moderator | Users tab (inspect, timeouts, points, ranks below staff) and polls/bets. Cannot assign staff ranks |
| VIP Moderator | Moderator permissions plus a 50% discount on actions |
| VIP | Discount on actions |
| User | Default rank |

Rank discounts apply to actions, not to Point Shop purchases. All permissions
are enforced by the backend; hiding a button in the interface is never the only
protection.

## OBS setup

The site changes OBS through its WebSocket server (see
[Configuration → OBS](CONFIGURATION.md#obs)). Prepare the following in OBS.

### Overlay pages (browser sources)

Add a **Browser** source for each overlay you want on stream. Use the public
address of the site followed by the path, a transparent background, and a size
matching your canvas (1920 × 1080 is typical).

| Path | Shows |
| --- | --- |
| `/facememe` | Face Memes |
| `/imagememe` | Image Memes |
| `/ttsmeme` | Text-to-speech playback |
| `/soundmeme` | Soundboard sounds and the button sounds |
| `/runningmeme` | Running memes moving across the screen |
| `/jumpscarememe` | Jumpscares |
| `/chatcapture` | The chat, styled for the stream |
| `/stream-overlay` | The stream overlay selected under Admin → Overlay |

Enable **Control audio via OBS** on the sources that play sound so their volume
can be mixed. The overlay pages do not need a login.

The Admin's own browser also plays sounds, TTS and jumpscare audio while the
Admin is logged in to the site, so the streamer hears them without monitoring
OBS. Allow audio playback for the site in the browser if nothing is heard.

### Camera

1. Add the webcam as a Video Capture Device source in the scenes where camera
   effects should work.
2. On that source, add a **Color Correction** filter named exactly `Default`
   and leave it at neutral values. Paid colour filters temporarily change this
   filter and restore it afterwards. Other filters on the source are not
   touched.
3. In the admin panel, open **OBS** and select the camera under
   **Camera source**.

Camera effects (turn off, rotate, flip, resize, filter) affect the selected
source in every scene that uses it.

### Microphone

Viewers choose **Device → Microphone** on the OBS tab, then a **Microphone
action**:

- **Effect → Preset**: Deep, Demon, Chipmunk, Helium, Broken mic, or
  **Default** (turns every voice filter off; Noise Gate and Noise Suppression
  stay on).
- **Effect → Manual**: any pitch from −12 (low) to +12 (high) semitones. The site
  keeps its own Pitch Shift filter named `Manual` on the source for this and
  creates it on first use.
- **Turn on/off**: mutes or unmutes the microphone. Viewers can only turn it off
  while it is on and on while it is off.

1. Install the free **Pitch Shift** plugin by ChiwaBots for OBS; the pitch
   presets need it. Broken mic uses the built-in Noise Gate.
2. Use an **Audio Input Capture** source for the microphone and add one
   disabled filter per preset, named exactly `Deep`, `Demon`, `Chipmunk`,
   `Helium` and `Broken mic` (Pitch Shift −5, −10, +7, +12 semitones; Broken
   mic is a Noise Gate with open −30 dB, close −31 dB, 1 ms times). A purchase
   enables one of them; tune them in OBS whenever you like. A preset whose
   filter is missing cannot be bought.
3. In the admin panel, open **OBS** and select the source under
   **Microphone source**.

A new filter purchase replaces the active filter. Turning the microphone off
restores the original mute state when it expires; turning it on ends an active
turn-off early.

### Stream overlay

Add a **Browser Source** in OBS pointing at `/stream-overlay`, sized 1920×1080. It
shows the overlay selected under **Admin → Overlay** and switches within a few
seconds when you pick another one. One source replaces all separate overlay
images in OBS.

**Admin → Overlay** has these sections:

- **Overlays**: pick an overlay to preview it and see its frame. **Use on
  stream** shows it; on the overlay already shown the same button reads **Hide
  on stream**.
- **New overlay**: a name, a background (file or HTTPS URL) and a frame, or
  **None**.
- **Frames** (collapsed): preview a frame and see how many overlays use it.
- **New frame**: a name and a PNG (file or HTTPS URL). A frame is uploaded once
  and can be used by any number of overlays.
- **Manage existing overlay elements**: choose **Overlay** or **Frame**, find it
  by name and **Load** it to rename or remove it. Renaming also renames its
  files. A frame cannot be removed while an overlay uses it; removing an overlay
  keeps its frame.

When an overlay is created, the background is scaled to cover the frame, the
frame is drawn on top, and every transparent area enclosed by the frame (the
camera, game and meme boxes) is cut out. The transparent area around the frame
keeps the background. Without a frame the picture is shown as it is. Uploads are
limited to 25 MB.

Adding, renaming and removing overlays and frames is announced in the chat log;
switching the overlay on stream is not.

### Videos

Videos are shown and hidden by toggling a Media Source in OBS.

1. Add a **Media Source** in OBS that plays a local `.mp4` or `.mkv` file, and
   hide it. Keeping the files in `public/video/playback/` is convenient but not
   required; OBS only needs to be able to read them.
2. In the admin panel, open **Video**, enter a name that matches the file name
   (for example `Intro clip` matches `intro-clip.mp4`; letters and numbers are
   compared, everything else is ignored) and choose **Upload video**. The site
   searches all scenes for exactly one matching Media Source.
3. The video appears in the Video section of Send Your Chaos, where viewers can
   show it, hide it, or show or hide all videos at once.

If the site reports that no source or more than one source matches, rename the
file or the entry until exactly one Media Source matches.

### Jumpscares

Jumpscares are images shown full screen by the `/jumpscarememe` overlay, with
the jumpscare sound. They do not need any OBS configuration beyond the browser
source.

## Running a stream

- **Start and stop.** Switch the stream on in the **Admin** tab or with the
  stream trigger (see [Configuration → Stream trigger](CONFIGURATION.md#stream-trigger)).
  While the stream is on, every logged-in viewer receives the configured
  points for each complete interval spent on the site. The stream is switched
  off automatically whenever the backend restarts.
- **Queues.** Memes, TTS, sounds and running memes are queued and shown one
  after another. Paid actions that fail or cannot be confirmed are refunded
  automatically.
- **Chat log.** Many admin actions (new presets, achievement changes, polls,
  bets, changed settings of the clicker, garden and casino) are announced in the
  chat as system messages.

## Admin panel reference

The Admin sees all tabs. Moderators see only **Users** and **Polls**.

### Users

Search for an account to inspect it. From here you can:

- see rank, message count, ban state, points, badges and achievements;
- add or remove points (the change is recorded in the points ledger);
- time a user out of the chat, or lift a timeout;
- change the rank;
- grant or remove badges;
- mark it as a **test account**: it plays and unlocks achievements as usual, but is
  left out of the "unlocked" numbers under **Achievements**. Unticking it counts
  the account again;
- reset the password or email. This creates a one-time reset code to pass on
  to the user, who then chooses a new password or email. The old password stops
  working immediately; administrators never see or set passwords.

### Admin

| Setting | Description |
| --- | --- |
| Start streaming / Stop streaming | Controls point awards |
| Points per interval, Interval | Points awarded to each logged-in viewer for every complete interval while the stream is on. Changes apply from the next stream start |
| Initial points for new accounts | Starting balance of newly registered accounts |
| Show Point Shop | Shows the Point Shop on the Admin's own page for testing. Other users are unaffected |
| Archive memes | Creates archive images for older memes that have none yet |
| Running meme speed | Global speed multiplier for running memes (`0` to `10`; `0` keeps them still) |

### Polls

Create a **poll** (single or multiple choice, up to ten options) or a **bet**
(viewers stake points on an option) with a question and a duration. When a bet
ends, resolve it by choosing the winning option; the winners share all stakes in
proportion to what they staked. The
Admin can roll back a resolved bet, which returns every stake. Creation and
results are announced in the chat.

### Pricing

Every price on the site is set here, grouped by area: memes, TTS, sounds,
emojis, running memes, themes, jumpscares, OBS camera effects, videos, archive
access and downloads, the button, the clicker, the garden, the casino, and adding your own
sound or emoji (normal and exclusive). Some areas have a default price plus per-item
exceptions. Limits for uploads (maximum text length, image size) are also set
here, with separate values for the Admin.

Running memes have a purchase price and a use price; the Random and Random
Favorite options use a percentage discount from the default use price.

### Sounds and Emojis

Upload a sound (`.mp3`, `.m4a` or `.wav`) or an emoji image, give it a name and
choose whether it is available in the Point Shop. Viewers must own a sound to
play it and an emoji to use it in chat. Viewers can also add their own sound or
emoji from the store's **Add** tab for the configured price; such items belong
to the viewer who added them. An **exclusive** item is not offered to anyone
else.

### Run

Running memes are images (JPG, PNG or animated GIF) that run across the stream.
Upload an image from a file or URL, set its name, purchase price and use price.
A purchase price of `-1` removes it from the store while existing owners can
still use it. Random requires at least two usable running memes; Random
Favorite requires at least three favorites.

### Themes

A theme sets the site's colours (background, panels, accents) and an optional
background image with adjustable opacity. Upload a background (JPG or PNG) from
a file or URL, choose the colours and set a price. Standard themes are free for
everyone; others are sold in the Point Shop. Viewers can preview a theme before
buying or applying it.

### Badges

Upload a badge image and give it a name. Badges are granted by staff, either to
one inspected user or to everyone currently online. Each user can display one
owned badge next to their name in the chat.

### OBS

Select the **camera source** used for camera effects and set how long each kind
of effect lasts (zoom/resize, flip, rotation, camera off, filter), in seconds.
`-1` means the effect stays until it is reset. Under **Effects**, **Reset
camera effects** restores the camera's original position, size and the
`Default` colour filter.

Select the **microphone source** the same way. **Microphone effect duration**
sets how long a voice filter and Microphone off last. **Reset microphone
effects** turns the preset filters off and unmutes the microphone if
the site muted it. Prices are under **Pricing → OBS**, split into **Camera** and
**Microphone** (filter preset, filter manual, turn on/off; 1000, 1500 and 5000
by default).

### Filters

Colour filters are presets for the camera's `Default` Color Correction filter.
Choose **Add filter**, enter a name and set the colour values. Viewers see a
preview of each filter on the still image configured in
[Configuration → Private files](CONFIGURATION.md#private-files-and-placeholders)
(not the live camera). Only one paid filter is active at a time; a new one
replaces the current one. Existing filters can be found by name, edited and
deleted.

### Video

Lists the configured videos and their current visibility in OBS. Adding a
video is described in [OBS setup → Videos](#videos).

### Jumpscares

Upload a jumpscare image from a file or URL (up to 16 MB), give it a name and
set its use price and timing: **hold** (how long it stays fully visible) and
**fade** (how long it takes to disappear). Default timing applies to new
jumpscares. Viewers can also send a custom jumpscare with their own image for
the price set in Pricing.

### Clicker

Sets the clicker game: the maximum number of each upgrade (exclamation points,
speed, click power), their base prices and price multipliers. Cash-outs are
validated by the server, so the game cannot be used to generate points faster
than its rules allow.

### Garden

Sets the garden game: the names of the five flowers, tile, seed and planter prices, the
phase time of each flower, the odds and payout of the four color tiers, and how long raked soil
takes to turn into short and then tall grass.

- **Flower names** are shown everywhere in the game and next to the prices and times
  of each flower.
- **Phase time** is how long a flower grows between waterings, in seconds, and also how
  long a viewer has to water it. A grown flower can be gathered for three
  phases, then it wilts. A wilted flower pays nothing.
- **Color odds** must add up to 100. Tier 1 is the most common color, tier 4
  the rarest.
- **Payout reward** is a percentage of the price paid for the seed, so 150 returns the
  price and half of it again.
- Changes apply to seeds and planters bought afterwards; flowers that are
  already growing keep their time and price. Payout changes apply at once.

Each viewer's garden only runs while they have the site open, and they can also
pause it themselves. With the bell next to the tools turned on, a sound plays when a
growing flower needs to be watered or gathered, at most once every 15 seconds; it is off by
default and remembered per browser.

### Casino

Sets the four casino games, one section per game, and what unlocks the looks under
**Customization**. Each game can be closed on its own; a round that has
already started can still be finished, with the payouts it started with.

- **Coin Flip and Blackjack** start at the starting bet. After a win the next bet
  may be one step higher (raise multiplier), after a loss it drops one step (lower
  multiplier). Viewers can always go lower themselves. Bets never go above the
  highest bet.
- **Payout multipliers** include the bet: 2 returns the bet and the same amount again.
- **Dice and Poker, against the house** offers the two bets set here.
- **Dice and Poker, bet on a hand** has a fixed bet. The payouts are calculated from the
  chances with two rerolls or swaps and perfect play, multiplied by the **return**: at
  100% a perfect player breaks even, below that the payouts shrink. The game itself lists
  the chances and payouts. For a high card in poker, each highest card has its own chance.
- **Allow straight flush and royal flush** (Poker) adds these two to the
  list of hands. It is off by default because they pay thousands of times the bet and
  have no upper limit.
- **Customization** sets what viewers have to do for each look on the **Customize** screen: the
  gold coin, the dice, and the designs (from poker) and colors (from blackjack) of the
  cards, which both card games share. "At most this chance" is for winning a bet on a hand
  that is at most this likely. Once unlocked, a look stays unlocked.

The info panel of each game shows the bets and payouts set here.

Bets and payouts are also listed under **Pricing**.

### Achievements

See [Achievements](#achievements) below.

## Achievements

Achievements reward viewers for using the site. There are four tiers, each with
a fixed reward: Common, Rare, Super Rare and Platinum. An unlock shows a pop-up
with a sound and pays the reward once. Viewers see their achievements in
**Account information → Achievements**; locked ones are shown greyed out with
their description. The trophy in the top right opens the **achievements page**,
which also shows how close they are and how many people have each one. It can sort
and filter the list and show the achievements of other users.

Because achievements are calculated from stored history, a new achievement (or
a lowered threshold) is granted to everyone who already qualifies the next time
they visit the site. Unlocks are never taken away.

### Managing the list

The **Achievements** tab lists every achievement in display order.

- **Rename** directly in the name field. **Reorder** by dragging the handle next
  to **Edit**. Both are saved together with **Save** at the bottom of the list.
- **Edit** opens all fields of one achievement:
  - name and description;
  - tier and category;
  - **trigger**: what is counted (chat messages, points earned, streams
    watched and so on), with an extra choice for triggers that have a target
    (for example which link or which archive);
  - **threshold**: how much is needed. Triggers that support it also accept
    `all` (for example every camera effect type);
  - icon and corner label (a short text such as `50` or `1H` shown on the
    icon);
  - **Enabled**: disabled achievements are hidden and stop unlocking.
    Existing unlocks are kept and return if the achievement is enabled again.
- **Delete** removes an achievement after confirmation. Points already paid
  for it are kept.
- **Add achievement** creates a new one with the same fields.

Saving a change, saving the list, adding and deleting are announced in the
chat.

### Manual achievements

Choose the trigger **Granted by admin (manual)** for an achievement that is
awarded by hand, for example for a special event. After saving it, its edit
form shows a username field and **Grant**. Granting pays the reward and shows
the pop-up like any other unlock.

### New kinds of triggers

The trigger list contains everything the site can measure. A trigger that
depends on something new (a new feature or a hidden interaction) has to be
added in the code first; see the
[backend documentation](../backend/README.md#achievements). It then becomes
available in the editor.

The default list is stored in `backend/achievements_catalog.json` and imported
when the database is created. Changes made in the admin panel are stored in the
database and are not written back to that file.

## Moderation

- **Delete messages.** Users can delete their own messages. Moderators can
  delete messages of users below staff rank; the Admin can delete any message.
  The Admin can also delete the remaining "message deleted" line, which removes
  it from the visible chat; the message itself stays in the database.
- **Timeouts.** A timed-out user cannot write in the chat until the timeout
  ends or is lifted.
- **Points.** Adjust a user's balance in the Users tab. Every change is written
  to the points ledger.
- **Archive.** The Admin can **clear** an archive image (it can be recreated
  with **Archive memes**) or **delete** a meme permanently from its gallery,
  which also removes its source files and records.
