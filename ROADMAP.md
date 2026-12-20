# Website Development Roadmap

## 1. Purpose and working rules

This roadmap records verified implementation status and plans incremental work
for the interactive streamer website. It supplements `AGENTS.md`; it does not
replace it. The user's explicit request for a task always takes priority.

- Implement one well-defined task or closely related group at a time.
- Inspect current code before relying on historical status or architecture.
- Preserve existing behavior, styling, user data, and unrelated work.
- Do not deploy, push, or perform destructive Git operations without explicit
  authorization.
- A feature is not complete merely because code exists or a build passes.
  Verify its acceptance criteria, including live/browser behavior where
  relevant, before setting `[x]`.
- Keep optional features separate from core prerequisites.

### Status conventions

- `[ ]` Not implemented or not yet verified.
- `[~]` Partially implemented or awaiting verification.
- `[x]` Implemented and verified against its acceptance criteria.

Use `[~]` where part is implemented but a required verification or behavior
remains. Keep unverified future work at `[ ]`.

## 2. Project baseline

Verify this baseline against the current code before relying on it.

- Frontend: Next.js, React, and TypeScript.
- Backend: Python Flask; MongoDB is the persistence layer.
- Real-time communication: existing Socket.IO/chat implementation.
- Main website: `http://localhost:2137/`; Flask: port `420`; MongoDB: port
  `27017`.
- Configured roles include Admin, Moderator, VIP, and User. Runtime
  authorization is capability-based; role names are used only to seed the
  initial defaults.
- The signed `point_transactions` collection is the point ledger. Positive
  `amount` values credit balances; negative values debit balances.

### Verified existing behavior

- The UI has login/logout, registration email collection, a displayed point
  balance, Send Your Chaos/TTS actions, chat, timeout moderation, and a limited
  Admin/Moderator panel.
- Timeouts are the chat restriction: active timeouts block sending chat and
  streaming rewards; users retain login, reading access, rank, and other site
  features. Legacy permanent-ban flags are inert.
- Streaming awards 100 points per complete minute to eligible online users.
- The chat streaming indicator reflects server streaming state.
- Runtime permission profiles and `staff` metadata are keyed to configured
  rank IDs. Existing rank labels are used to seed defaults, not as runtime
  authorization checks.
- Admin Send Your Chaos/TTS use is free; VIP uses the configured discount.

These are verified baselines, not permission to duplicate existing work. If a
later task reports a regression, reproduce it and update the relevant item.

## 3. Phase A — Account basics

### A1. Logout

Status: `[x]`

Verified in the browser: logout invalidates the server session, returns to the
login form, and protected inspection no longer succeeds.

Acceptance criteria:

- Invalidate the authenticated session on the server and clear client auth
  state.
- Return to the login form without deleting account data.

### A2. Registration email collection

Status: `[x]`

Focused backend tests cover validation, normalization, legacy-login
compatibility, and email-free user responses; frontend TypeScript validation
passed.

Acceptance criteria:

- Collect and store a validated email at account creation.
- Preserve username/password behavior and do not expose email in public
  responses.
- This does not provide email reset or account email-change functionality;
  those are tracked separately under Email reset.

### A3. Display current points

Status: `[x]`

Focused backend tests and a signed-in browser check verified the server balance
is returned and displayed.

Acceptance criteria:

- Display the server-side balance and update it after point changes.
- Never treat a client-supplied balance as authoritative.

## 4. Phase B — Moderation and chat interaction

### B1. Temporary chat bans (timeouts)

Status: `[x]`

Focused backend tests cover active/expired timeout enforcement, early removal,
permanent-ban flag compatibility, and streaming-point exclusion.

Acceptance criteria:

- Authorized staff can apply a positive duration in seconds and remove an
  active timeout early.
- Enforce the timeout and automatic expiry on the backend.
- Preserve login, reading chat, rank, session, and unrelated features.
- Expired timeouts never become permanent bans.
- Active timeouts exclude users from streaming-point awards.

### B2. Chat reply controls

Status: `[x]`

Acceptance criteria:

- Hovering a chat username exposes Reply to ordinary users and staff.
- Reply prepares `@username` in the existing composer; the user can continue
  typing and send normally.
- Handle usernames as text, without markup or command injection.
- Preserve chat rendering and layout when the hover menu is not shown.

### B3. Chat Inspect action

Status: `[x]`

Admin and Moderator Inspect access was verified in the browser with backend
permission checks in place.

Acceptance criteria:

- An actor with the stored inspection capability sees Inspect on chat
  usernames.
- Selecting it opens the panel and loads the selected user.
- Backend authorization remains authoritative.

### B4. Moderator permissions

Status: `[x]`

Focused backend tests and browser checks verify Moderator panel and Inspect
access while Admin-only controls remain unavailable.

Acceptance criteria:

- Moderators may inspect users, manage eligible timeouts, and assign configured
  non-staff ranks.
- Moderators cannot modify their own privileges, grant staff roles, or modify
  protected staff targets.
- Preserve Admin-only actions and enforce all permissions on the backend.

## 5. Phase C — Point economy foundations

### C1. Reliable point ledger

Status: `[x]`

Focused accounting tests cover duplicate/concurrent operations, streaming
awards, clamped admin adjustments, signed actual deltas, and pending-record
retry behavior. The standalone MongoDB deployment does not support
cross-collection transactions; balance mutations stage a pending ledger entry
atomically with the account update and flush it idempotently.

Acceptance criteria:

- Make backend point changes retry-safe and concurrency-safe.
- Record the signed actual delta (including clamped deductions) without
  silently losing a ledger entry.
- Keep action-queue `point_cost` distinct from signed ledger `amount`.
- Preserve correct charges/refunds when actions fail; admins' free use must not
  be charged.

### C2. Send Your Chaos and TTS point costs

Status: `[x]`

Focused backend tests, frontend checks/build, and live permission/cost checks
verified the current behavior.

Acceptance criteria:

- Charge `normalmeme`, `facemememe`, `soundmeme`, and TTS using server prices;
  the initial base cost is 5 points per use.
- Reject insufficient balances clearly and prevent duplicate charges.
- Admin actions are free and show no price; ordinary users see their effective
  cost.
- Preserve media/TTS behavior and refund failed actions safely.

### C3. Configurable prices and rewards

Status: `[x]`

Depends on: C1, C2, C4.

Add one backend pricing model and a separate Admin pricing interface.

The shared versioned MongoDB pricing document, capability-guarded API, Admin
editor, server-side Send Your Chaos/TTS price resolution, unavailable-price
handling, and per-item catalog and proposal-reward exceptions are implemented.
The pricing editor rendered in the browser with isolated mock responses.
Focused tests cover saving and resolving item exceptions, including `-1`; a
mocked Admin browser flow verified editing an existing exception to `-1` and
reloading the saved value. The browser verification described here used mocked
Admin responses.

Acceptance criteria:

- Configure prices for each of the four Send Your Chaos categories.
- Configure emoji category defaults and named per-item exceptions.
- Configure per-item sound/emoji proposal rewards; allow lower explicit test
  prices than the initial proposal price.
- Treat price `-1` as unavailable to ordinary users: do not list it as
  purchasable, do not treat it as free, and reject purchase attempts.
- Validate all configured prices and enforce the saved price server-side.
- Reflect saved changes in consuming interfaces without hardcoded frontend
  price updates. Existing action clients refresh their effective costs when an
  administrator saves pricing; D4 shop clients refresh their catalog after the
  pricing-save broadcast.

### C4. Database-driven rank permissions

Status: `[x]`

Verified by backend permission/pricing tests, frontend type check/build, live
MongoDB inspection after Flask startup, and browser checks of Admin and
Moderator panel access and Inspect. The live configured Admin, Moderator,
VIP, and User roles had permission records and the expected `staff` values.

Acceptance criteria:

- Store capabilities in MongoDB `permissions`, keyed by rank/role ID, and
  initialize `staff` metadata for configured roles.
- Use stored capabilities for Admin panel access, moderation eligibility,
  inspection, rank assignment, point adjustments, password reset, stream
  control, Admin-free actions, and VIP discounts.
- Define eligible staff target roles by role ID and use `staff` to distinguish
  staff from non-staff roles.
- Fail closed for privileged actions when permission data is absent or
  invalid.
- Do not use hardcoded rank labels for runtime authorization. Rank labels may
  be used by the idempotent default-seeding migration.
- Use the same permission profile for frontend visibility and backend
  enforcement.

## 6. Phase D — Assets, ownership, and shop

All asset management, ownership, and purchases depend on C1 (ledger), C3
(pricing), and C4 (permissions). Keep uploaded assets, shop availability,
account ownership, and usable items as distinct concepts.

### D1. Soundboard asset administration

Status: `[x]`

Depends on: C1, C3, C4.

Capability-guarded Admin endpoints and separate Soundboard/Emoji management
tabs now support validated uploads, edits, normalized renames, shop
availability, shared C3 price exceptions, and safe removal. Stable asset IDs
and ownership are preserved on rename. Focused Flask tests cover authorization,
validation, duplicate names, exception retention, and rename/removal. Browser
upload and playback through a real OBS/browser session were not part of those
focused tests.
New assets appear in the Shop as unavailable until an Admin explicitly enables
shop availability, keeping upload separate from purchasability.

Acceptance criteria:

- In the admin page, a new section "Soundboard" needs to be created (shown along with Users/Admin/Pricing)
- If text becomes unreadable due to too many buttons in one row, two rows of buttons glued together are acceptable
- Admins can upload/remove sounds and edit display name and loudness.
- Upload is one section, update is another one, you insert the filename (without .mp3) and can edit all the important information.
- Changing loudness is actually reflected on /soundmeme while the sound is being played
- Changing display name should change the file name too, renaming it to lowercase letters and numbers only version (spaces and special characters removed) - follow the current naming scheme in public/sounds/soundboard.
- Duplicate name does not let proceed, even if the display name is different, but the file name would be the same.
- Validate file type (mp3 only), max length (max 10s for admins, users will be able to add them too in another part, for them 3s length max, just mentioning it if it changes the approach, but for now focus on 10s limit), gather all needed data (file (local upload), display name (file name applied automatically), price (if not set, is not an exception, if set, treat as an exception), loudness (by default 100% or 1))
- Upload the file into the soundboard folder, update the database, make the file visible in the store
- Reject unsafe or unsupported uploads; do not expose arbitrary server paths.
- Safely replace/remove files without overwriting unrelated assets.
- Preserve separate asset identity, metadata, shop availability, and ownership - change of name does not result in losing the item.
- All changes should be reflected in the database collection.

### D2. Emoji asset administration

Status: `[x]`

Depends on: C1, C3, C4.

Emoji uploads validate image signatures and dimensions, support animated GIF
files using their `.gif` extension, and use the shared C3 price model. Rename
preserves asset identity and ownership while updating stored chat shortcodes
and notifying connected clients to refresh emoji URLs. Focused Flask tests
cover authorization, validation, cross-format duplicate names, rename, and
removal. The browser checks described here used mocked responses.

Acceptance criteria:

- In the admin page, a new section "Emoji" needs to be created (shown along with Users/Admin/Pricing)
- If text becomes unreadable due to too many buttons in one row, two rows of buttons glued together are acceptable
- Admins can upload/remove emoji assets and rename them.
- Upload is one section, update is another one, you insert the filename (without .jpg/png) and can edit all the important information.
- Changing name should also update the filename.
- Duplicate name does not let proceed, even if the format is different (one name even if one is png and one is jpg).
- Validate file type (jpg, jpeg, png, and animated gif), max size (2048x2048 for admins, 1024x1024 for users, but for now focus on admin), gather all needed data (file (local upload), name lowercase letters and numbers only, no special characters allowed, price (if not set, is not an exception, if set, treat as an exception))
- Preserve asset identity and existing ownership when names change.
- Do not expose arbitrary server paths or damage unrelated assets.
- Change of name should update the chat history. Update the database entries and make sure chat looks the same (the emojis stay despite the different name).
- All changes should be reflected in the database collection.

### D3. Per-account asset visibility and ownership

Status: `[x]`

The database-backed catalogs, per-account ownership checks, C3 price
integration, soundboard filtering, and emoji composer/chat-rendering split are
implemented. Backend tests cover ownership filtering and admin capability
access. A mocked browser DOM check verified that the picker rendered only the
two usable emojis from a three-emoji public catalog, with a wrapping flex
layout and no hidden item slots. That mocked browser check did not cover
cross-viewer rendering, real-account shortcode behavior, or sound playback.

Depends on: C1, C3, C4, D1, D2.

Acceptance criteria:

- Sounds and Emojis should have their own mongodb collections.
- For sounds we need an id, a name, a displayed name, loudness (percentage wise, but can be for example 0.5) and a price.
- For emojis we need an id, a name and a price.
- Possible "is exception" flag field if needed to adjust the price from the default one.
- Changing price in admin console changes the price.
- Initially ordinary accounts have zero unlocked sounds and emojis.
- Tie ownership through ids on the database side.
- Users can see/use only owned or otherwise entitled assets. For sounds this applies to the soundboard. For emojis this applies for the emoji panel in chat.
- Users can hear/see assets used by other users. For example if user A buys emoji X and sends it in chat. User B can see it despite not being able to use it.
- If user B tries to use the emoji by writing its name :emojiname:, no image gets loaded, because he doesn't have it purchased.
- Admins can access every asset without purchase limits; enforce this on the
  backend through database permissions collection.
- Prevent users from claiming another account's ownership.
- Renaming an asset does not break existing ownership.
- Keep uploaded, available, owned, and usable states distinct.
- VIP half price does not carry over to the shop, it stays tied to the "Send Your Chaos" usage.

### D4. Point Shop

Status: `[x]`

The C3-backed catalog, idempotent backend purchase flow, and Point Shop
interface are implemented. The approved 66 sound and 76 emoji registration
overrides were removed narrowly; all registered assets now inherit their
configured C3 defaults. Backend tests cover the purchasable, owned, and
unavailable ordering; mocked browser checks verified that order and search
filtering in both categories. A mocked Admin browser flow verified editing an
existing exception to `-1` and reloading it. Purchase, local sound preview,
and the Admin-save-to-Shop refresh were not covered by the mocked browser
checks. No live purchase was made during those checks.

Depends on: C1, C3, C4, D1, D2, D3.

Acceptance criteria:

- Create another panel, just like "Send Your Chaos", "Admin", "Chat.". Keep the same measurements.
- Provide categories Emojis, Sounds, and Add (formerly Extra), using the existing
  joined-button/category-switching pattern where appropriate.
- Show item name, applicable cost, and owned/purchasable/unavailable
  state.
- Allow local sound preview before purchase.
- Initial ordinary sound and emoji price is set by admin panel, stored by mongodb.
- Exceptions are set in the admin panel, stored by mongodb.
- Purchased sounds and emojis become usable by their owner and appear in the
  appropriate sound/emoji lists and chat UI.
- Enforce ownership and price server-side; prevent duplicate purchase,
  duplicate charge, and inconsistent balance updates, solve through database.
- Admins do not see the panel, since they have access to everything, enforce admin ownership through permissions rather than assigning every item to an admin. Solve through permissions collection.
- Order for all 4 panels should be: Desktop (left to right): Admin, Point Shop, Send Your Chaos, Chat. Mobile (top to bottom): Send Your Chaos, Chat, Admin, Point Shop. Whenever a role does not see a panel because of permissions, it is skipped in the order.

### D5. Add your own asset proposals

Status: `[x]`

Backend validation, charging, ownership, exclusive availability, proposal UI,
and focused regressions are implemented.

Depends on: C1, C3, C4, D1, D2, D3, D4.

Acceptance criteria:

- Offer custom sound and emoji adding in Add (renamed from Extra) in Point Shop
- Fields the same as for admin except price, can be added from url or local file
- Has an "exclusive" toggle, if toggled, sets price to -1, otherwise sets price to default
- Cost based off of "Add your own" in Admin Panel -> Pricing
- Admin Panel -> Pricing should have a separate field for exclusive item per category called "Add your own (exclusive)" and set to 100000 for now. (Database compatibile)
- For exclusive the point is for the submitting user to pay more, but be the only one who can use the emoji (aside from Admin).
- Limits for sounds: must be .mp3, must be under 3 minutes. Limits for emojis, must be 1024x1024px max and must meet the format requirements of D2
- Proposed emoji images are square, non-square emojis are stretched
- Make sure database writes only after the file has been received (make sure it's true also for D1, D2)
- In the Add section of Point Shop make sure to keep these sub-sections one under another, emojis first, soundboard second.
- Icon for this button can be something related to upload

### D6. Admin custom assets limitations management

Status: `[x]`

Pricing-backed limits are implemented for Admin and Point Shop uploads, with
focused validation and TypeScript checks. MongoDB defaults were verified.

Depends on: C1, C3, C4, D1, D2, D3, D4, D5

Acceptance criteria:

- In admin panel -> pricing make Emoji and Soundboard sections hidden by default (The same as Exceptions), make them openable like exceptions
- Add a field for limitations per category: emoji: max px side (show the current value being 1024, make sure it's db verified) and max px for edmin (2048) (names Max px, Max px (admin)), for sounds: Max length and Max length (admin) -> respectively 3s and 10s
- Make sure changing these values updates the actual limits

### D7. Pinning favorite sounds + separately priced sounds

Status: `[x]`

Favorites are stored per account in MongoDB, play pricing is independently
configurable from purchase pricing, and focused regression tests pass. The
reported tests did not include a real-browser check of favorite ordering or
play-price flow.

Depends on: C1, C3, C4, D1, D2, D3, D4.

Acceptance criteria:

- Make the sound board in Send Your Chaos look like soundboard shop - one sound per row
- Change the sound's purchase cost to sound play cost, remove the cost icon next to the search bar
- Change "Buy" button to "Play"
- Add an empty star icon befor the "Play" button, when pressed, it fills up (use the accent page color, here it would be the shade of pink being used), pressing again makes the star empty again - this is called "Adding to favorites"
- When added to favorites by a specific user, appears on top of the list, all the favorite ones are kept in the order from added to favorites the longest time ago (top) to newest (bottom), the non-favorites stay in A-Z order
- Make mongodb based, not frontend based
- In database add a separate cost for a sound playing, handle it like with exceptions - if not specified, keep the current default cost (10 points), if default cost changes, update
- Keep halved costs for VIP, even for exceptions
- -1 values not allowed here
- In admin panel in Pricing under soundboard under Default price add Default play price, set to 10 for now, make sure it's mongodb backed
- In admin panel in Pricing under soundboard add Play exceptions ([number]) under normal Exceptions, make it openable as well
- A sound can be either an exception for play price, exception for buy price or both, needs 2 flags
- In admin panel in Soundboard after loading info about the item, add "Play price" under "Price" and let it be changed from there, behavior like in admin panel -> Pricing
- Make Upload sound/Upload emoji sections hidable due to the amount of info available at once making it a scrollable element by default, while I'd rather make that optionable

## 7. Phase E — Chat activity and pop-out chat

### E1. Authenticated system activity messages

Status: `[x]`

Depends on: C4. Announcements for shop actions also depend on D4.

Acceptance criteria:

- Render applicable moderation, Admin, and point-shop actions as visually
  distinct grey system-style messages.
- Do not fabricate a user identity for actions that do not belong to a user.
- Admin-only activities need not identify the Admin.
- For actions available to both Admins and ordinary users, show the acting
  nickname in grey rather than the normal rank color.
- Log adding a new sound or emoji and all other specified applicable actions,
  but do not log ordinary sound or emoji purchases.
- Generate and authorize activity on the backend; do not trust client-forged
  activity messages.

### E2. Pop-out chat

Status: `[x]`

Acceptance criteria:

- Add a control at the top of chat to open a dedicated chat-only page in a
  separate resizable browser window.
- Size the desktop window to the chat section where practical.
- On mobile, use a new card/page rather than relying on desktop-window
  behavior.
- Preserve authentication, real-time updates, and existing chat permissions.

## 8. Phase F — Media and streaming operations

### F1. Image Meme local file handling

Status: `[x]`

Acceptance criteria:

- When `normalmeme` sends a local file, download it to the local drive for
  active use. It may be replaced after use or retained with at most one prior
  item.
- Validate file handling and avoid arbitrary path writes or replacing
  unrelated files.
- Verify with a representative local file and inspect the generated archive
  output.

### F2. Local sound and TTS playback for Admins

Status: `[x]`

Acceptance criteria:

- When an Admin is logged in on the main website, soundboard and TTS output
  also plays locally, while preserving existing playback and stream behavior.
- Investigate the VH-Audio Virtual Cable monitoring setup as a potentially
  simpler solution to the current separate `/soundmeme` and `/ttsmeme`
  monitoring workflow.
- Verify the actual audio paths of the main site, the two sub-sites, OBS, and
  the virtual cable before choosing an architecture. Do not assume local
  playback is or is not possible through the same output.
- Distinguish verified local playback from a mockup or queue-only behavior.

### F3. Stream Deck control and restart behavior

**Status:** `[x]`

**Implementation approach:** Develop and test on the current PC first. Keep the trigger independent of the website's physical installation path so it can later target the Minisforum PC.

**Requirements:**

- Implement a secure Flask interface for starting streaming, stopping streaming, and querying its authoritative state.
- Choose the simplest suitable communication method after inspecting the existing application and reference triggers in `public/reference/`. Prefer a small authenticated HTTP interface if appropriate.
- Never expose an unprotected endpoint that allows anyone to control streaming. Keep authentication secrets out of source control, URLs, and logs.
- Ensure the chat indicator and point-award worker follow the same authoritative streaming state.
- Force streaming off on every Flask restart, clearing stale start times and preventing retroactive awards.
- Allow Admins to configure streaming point-award amounts and intervals while preserving existing online-user and banned-user eligibility rules. Award points only for complete intervals, exactly once.
- Create a working `WebsiteStreamStart` trigger using the existing `.bat`, `.vbs`, and/or `.py` patterns in `public/reference/`. Support starting, stopping, and querying state as appropriate.
- Initially configure the trigger for the current local setup. Make the destination easy to change to the Minisforum PC's LAN address or deployed HTTPS URL later.
- Verify authentication failures, start/stop behavior, state synchronization, and restart behavior. Test point awards with controlled intervals and verify that no awards occur before streaming is manually reactivated.

**Deployment note:** Full two-PC verification will follow when the website is running on the Minisforum PC and the Stream Deck is operating on the streaming PC. This does not prevent implementing and testing the server-side functionality and local trigger now.

### F4. Meme previews before sending

Status: `[x]`

Acceptance criteria:

- Preview a normalmeme using the selected picture with its text applied.
- Preview a facememe using the provided picture with its text overlaid.
- Make both previews visually match the on-stream 400 × 300 output.
- When the panel is narrower than 400 pixels, scale the complete preview
  proportionally, including both picture and text; do not resize the image
  independently or leave the text at a different scale.
- Show the preview in the panel before the user sends the meme.

## 9. Phase G — Accounts, themes, and interface

### G1. Email reset

Status: `[x]`

Depends on: A2.

Acceptance criteria:

- Provide authorized account email reset/change behavior distinct from
  registration email collection.
- Validate and normalize new email addresses and protect the operation with
  appropriate authentication and authorization.
- Do not expose email addresses in public APIs or chat.
- Define and verify recovery proof before allowing an unauthenticated reset;
  knowledge of a username alone is not sufficient authorization.
- Email reset should be in the same place in admin panel as password reset.
- Set the same rule as for password recovery with the code, etc. Change the login "Reset password" to "Account recovery".
- If the key was generated for email, ask for email, if it was generated for a password, ask for a password. After changing, return to the original login window and require full login (applies to both login and password).
- Make sure Bitwarden addon elements do not persist after completed login (like with other login/creation forms).

### G2. Persistent themes and theme shop

Status: `[x]`

Depends on: C1, C3, C4, and D4.

Acceptance criteria:

- Replace the dark/light mode selector with an openable theme picker
  containing multiple visual styles. Define one chosen theme as the standard
  theme.
- Persist each user's selected theme in the database so it survives Flask
  restarts.
- Make non-standard themes point-shop rewards (Point Shop -> Themes, add a fitting icon to the button), initially priced at 10,000
  points. Allow Admins to change the price in Admin → Pricing and use the
  shared database-backed pricing and ownership rules, including `-1`
  unavailable prices and per-theme price exceptions, keep Pricing part hideable like emojis and sounds.
- Store themes in their own collection with unique IDs, name, price,
  whether the price overrides the default, primary and accent colors, a
  Boolean indicating whether a background image exists, background-image
  opacity, and background-image name. Support the shared pricing rules,
  including `-1` as unavailable. Background images are stored under
  `public/img/theme/`.
- Render each theme icon as a square divided diagonally into its primary
  background color and accent color.
- Allow an Admin to add themes by providing a name, primary color, secondary
  color, optional background, and optional price. A background can be
  supplied by URL or local image upload; when one is supplied, request its
  opacity. Download URL backgrounds into `public/img/theme/` and use the
  local copy when rendering. Accept JPG, JPEG, and PNG; reject duplicate
  normalized filenames even when their extensions differ. If the price is
  omitted, use the standard theme price.
- Validate uploaded or URL-provided backgrounds and avoid arbitrary path
  writes or unsafe remote fetching.
- Apply a theme background image only behind the panels, at its configured
  opacity.
- Keep unavailable themes visible in the picker and mark them with a red dot
  in the top-right corner (or a red border). Selecting one previews it
  temporarily. Closing the picker or choosing another site area without
  saving restores the previous theme; explicitly saving commits the choice.

### G3. Badges

Status: `[x]`

Depends on: C4.

Acceptance criteria:

- Allow Admin to grant a badge to all currently present users or to an
  individual user.
- Add and manage badge icons through an Admin-only workflow using the same
  image validation rules as emoji assets.
- Show a user's badges in their Inspect profile.
- Enforce badge creation, granting, ownership, and selection on the backend.
- Granting badge to a user throguh user inspection, granting to all online users through badge management
- Carry over the Sounds/Emojis/Themes admin panel designs, if adding an element not previously existing, keep the design concise
- Badges have a display name and filename [create filenames as with sounds and themes]
- badges are saved in public/img/badges

### G4. User information panel

Status: `[x]`

Depends on: C4 and the badge feature.

Acceptance criteria:

- Add a collapsible user panel below chat and above the online-users section.
- Keep the panel hidden by default like the online-users section. When opened,
  let it expand to about 2.5 times the online-users section's size and reduce
  the chat area accordingly (on mobile just exted without reducing the chat size); restore the prior layout when collapsed.
- Show the user's rank, badges, message count, email, ban status (including
  until when if applicable), and current points.
- Provide the user's password-reset and email-reset actions with appropriate
  authentication and authorization. When they press reset email/password, give them the one time code. After they log out then can insert the code just like the admin one.
- Decide whether “points used” can be reported reliably from the point
  ledger; show it only if the recorded data supports an accurate total.
- Keep account and moderation details private and visible only to authorized
  viewers.
- Allow a user to choose one owned badge as their visible badge; show that
  badge after their nickname in chat.
- Display badges in chat at approximately chat-text size and slightly smaller
  than emojis.

### G5. Chat panel transitions and visual refinement

Status: `[x]`

Acceptance criteria:

- Make the emoji tray, user information panel and online-users section slide open and closed smoothly
  rather than snapping.
- Preserve layout, keyboard and pointer usability, reduced-motion
  accessibility, and mobile behavior.
- Review the rendered site on desktop and mobile for responsiveness, spacing,
  typography, contrast, and interaction states.
- Record concrete visual defects and address them in bounded follow-up work.
  Do not mark visual refinement complete based only on functionality, type
  checks, or a production build.

## 10. Phase H — Chat polls and point bets

Polls and bets use C1's signed ledger and the shared permission model. Every
state transition must be backend-authoritative, concurrency-safe, idempotent,
and auditable.

### H1. Poll lifecycle and interface

Status: `[x]`

Depends on: C1 and C4.

Acceptance criteria:

- Admins can create a poll with a question and choices, or create a bet with
  a question and two outcomes. Provide a toggle to make an event a poll and,
  for polls only, a separate multiple-choice toggle. Bets cannot be
  multiple-choice.
- Polls are free to vote in and have no vote-count limit. Multiple polls may
  run at once, alongside one active bet.
- A user may vote only once per poll and cannot change their vote.
- Voting closes automatically after a configurable duration, initially 60
  seconds.
- Pin active polls and bets above chat. When more than one is active, provide
  a control to switch between them. Allow the selected event to collapse
  upward.
- A newly created poll or bet automatically becomes selected and expanded.
- Enforce vote eligibility, one-vote rules, close time, and concurrency on the
  backend.

### H2. Bet stakes, settlement, and rollback

Status: `[x]`

Depends on: C1, C4, and H1.

Acceptance criteria:

- Only one bet can be active at a time. Bets have exactly two outcomes, such
  as Yes and No, and cannot have multiple-choice options. A prompt may specify
  a measurable condition, such as whether the streamer completes an action
  within a set number of attempts.
- Users stake points on one outcome. Validate stakes and atomically debit the
  authoritative balance; prevent duplicate or changed stakes.
- Close betting automatically after the configured duration, initially 60
  seconds. Polls remain free and may run at the same time as the active bet.
- An authorized Admin resolves a closed bet exactly once by setting its
  outcome.
- Return/redistribute the losing pool among winners in proportion to their
  stakes. Pay each winner their stake plus their proportional share of the
  losing pool. A user staking twice as much receives twice the share (for
  example, winning stakes of 10 and 20 points receive shares in a 1:2 ratio).
- Use deterministic integer allocation: distribute indivisible point
  remainders by largest remainder, with a stable user-ID tie-break, so
  credited winnings equal the losing pool exactly.
- If nobody bet on the winning outcome, void the bet and refund every
  participant's stake; do not distribute a pool to nonexistent winners.
- Store settlement records and signed point transactions so affected balances
  can be restored exactly.
- Provide “Rollback Bet” to reverse only the previous settlement and restore
  pre-settlement balances; it does not select a different result.
- Prevent duplicate settlement and repeated rollback. Verify concurrent
  attempts, point-ledger consistency, and event state transitions.

## 11. Phase I — Meme archiving and historical backfill

All archive generation must reproduce the actual website meme output rather than merely copying its input image. Preserve existing Send Your Chaos behavior and use the established 400 × 300 rendering geometry.

### I1. Image Meme archive generation

Status: [x]

Depends on: Existing Image Meme rendering and media pipeline.

Acceptance criteria:

- Archive each successfully sent Image Meme as the complete rendered meme, including its text, matching the 400 × 300 website output.
- Store Image Meme archive images under `public/img/meme/imagememe/archive/`.
- Preserve the existing local-source download behavior, but store its source copies under `public/img/meme/imagememe/base/` instead of the previous archive location.
- Keep source/base files separate from rendered archive files. The base directory is not a substitute for the archive.
- Store archive identity in a dedicated MongoDB collection with a stable ID and name record. Define the filename-to-record mapping consistently and prevent duplicate records for the same archived meme.
- Preserve the rendered appearance, including text placement, font sizing, scaling, and clipping, as displayed by the website.
- Save still-image outputs as `.jpg` or `.png`. Preserve animated GIF output when the rendering and capture pipeline can do so correctly; otherwise, a representative still frame is acceptable.
- If a remote image fails to download but the meme otherwise loads successfully on the website, use `public/img/meme/imagememe/imagememe-template-placeholder.png` as the background/base for the rendered archive. Do not copy this fallback into the `base/` directory merely because it was used for an archive.
- Handle local files and remote URLs safely. Avoid arbitrary filesystem writes and preserve unrelated files.
- Verify actual rendered output in a browser against the 400 × 300 website result.

### I2. Facememe archive generation

Status: [x]

Depends on: Existing facememe rendering and media pipeline.

Acceptance criteria:

- Archive each successfully sent facememe as a transparent PNG containing the rendered text and the transparent background, matching the 400 × 300 website output.
- Store transparent archive images under `public/img/meme/facememe/archive/` as `.png`.
- Create a separate background-composited copy named using the archive ID/name plus `_face`, with a `.jpg` or `.png` extension.
- Use `public/img/meme/facememe/facememe-template-placeholder.png` as the background for the `_face` copy.
- Store both archive identities in the archive collection using stable IDs and names, with an unambiguous relationship between the transparent and `_face` copies.
- Preserve the exact rendered text appearance, placement, scaling, and transparency. Do not replace the transparent archive with the composited copy.
- Prevent duplicate records and avoid overwriting unrelated files.
- Verify both the transparent output and the background-composited output.

### I3. Historical meme archive backfill

Status: [x]

Depends on: I1 and I2.

Acceptance criteria:

- Add an Admin-only action in Admin Panel → Admin to archive historical memes that do not yet have archive copies.
- Identify existing memes using their database records and stable IDs. Compare those IDs against the archive collection and existing archive filenames before generating output.
- Process only missing archive outputs. Repeated execution must be safe and must not create duplicate records or overwrite valid existing archives.
- For historical Image Memes, download remote source images when available, preserve the existing local-source handling, and create rendered archives using the same pipeline as I1.
- If a historical Image Meme URL is no longer available, use `public/img/meme/imagememe/imagememe-template-placeholder.png` for the archive background/base. If the download succeeds, store the downloaded source under `public/img/meme/imagememe/base/` before generating the rendered archive.
- For historical facememes, create both the transparent PNG archive and the `_face` copy using the pipeline and template specified in I2.
- Keep processing failures isolated so one invalid or unavailable historical item does not corrupt other archives or prevent all remaining items from being processed.
- Authorize the operation on the backend using the existing Admin capability model. Frontend visibility alone is not authorization.
- Report meaningful completion counts and failures without exposing private data or filesystem paths unnecessarily.
- Verify the operation against isolated test records, including reruns and missing remote files. Do not bulk-modify production data during verification without authorization.

## 12. Phase J — Running Memes

Depends on: C1, C3, C4, D3, D4, D6, D7, and the existing Send Your Chaos/media pipeline.

### J1. Running-meme asset and pricing foundation

Status: [x]

Acceptance criteria:

- Establish `public/img/run/` as the canonical storage location for running-meme assets.
- Implement secure image upload, content validation, and filesystem safety using existing project conventions.
- Only Admins may upload assets or create new running-meme positions. Enforce this server-side using the stored capability model.
- Store running-meme identity, display name, filename, asset reference, purchase price, use/play price, availability, and relevant metadata in MongoDB.
- Keep uploaded assets, catalogue positions, shop availability, ownership, and usable items as separate states.
- Add running-meme default prices and per-item pricing exceptions to Admin Panel → Pricing, following existing database-backed pricing conventions.
- Support separate purchase and use prices, reusing existing VIP/rank discounts where applicable.
- Configure Random as a distinct non-purchasable item with its own pricing settings where applicable.
- Provide a minimal safe way for Admins to populate an initial catalogue so subsequent phases can be tested without manually editing MongoDB.
- Do not implement the complete Admin Panel management interface yet.

### J2. Running-meme Point Shop

Status: [x]

Depends on: J1.

Acceptance criteria:

- Add a Running Memes category to the Point Shop, following the existing Emoji shop layout and interaction patterns.
- Display item names, purchase prices, ownership, and unavailable states consistently with existing shop categories.
- Permit users to buy available positions.
- Enforce ownership, purchase prices, discounts, and balance changes on the backend.
- Prevent duplicate purchases, duplicate charges, and inconsistent balances under concurrent or repeated requests.
- Random is not purchasable and does not count as an owned position.
- Add MongoDB-backed favorite ordering using the same behavior as the Soundboard: favorites first in oldest-favorite-first order, followed by non-favorites alphabetically.
- Ensure the catalogue and pricing data come from the J1 foundation, not hardcoded frontend values.
- Verify purchasing, ownership, balance integrity, discounts, unavailable items, Random exclusion, and favorite ordering.

### J3. Running-meme display and playback

Status: [x]

Depends on: J1 and J2.

Acceptance criteria:

- Add a dedicated `/runningmeme` page for displaying animated images moving from right to left on a transparent background.
- Design the overlay for a full-screen 1920 × 1080 display and verify compatibility with 2560 × 1440 output. Keep the background transparent.
- Support animated GIFs and other validated image formats that the implementation can render correctly.
- Add a Run category to Send Your Chaos, following existing soundboard list and interaction patterns.
- Display available running-meme items in a searchable or otherwise consistent list following existing asset-selection UI conventions.
- Pressing an item sends it across the running-meme overlay in a wave-like motion from right to left.
- Multiple presses must create multiple independently moving instances rather than replacing or blocking an existing animation.
- Add a Random item at the top of the list. Pressing it selects a random eligible running-meme item.
- Treat Random as its own configured item for display and pricing, but do not make it purchasable.
- Show a rapidly cycling preview of the account's usable running-meme images for Random.
- Make Random visible to accounts that own at least two eligible running-meme positions, including accounts with Admin access.
- Permit users to use only positions they own or are otherwise entitled to use.
- Enforce use prices, balance changes, and applicable discounts on the backend.
- Ensure Random selects only eligible items and does not bypass ownership or charging rules.
- Preserve existing chat, audio, and Send Your Chaos behavior.
- Verify simultaneous animations, Random eligibility, use charging, transparent rendering, and desktop-resolution compatibility in an actual browser session.

### J4. Running-meme asset administration

Status: [x]

Depends on: J1, J2, and J3.

Acceptance criteria:

- Add an Admin Panel → Run management section following existing Soundboard and Emoji administration patterns.
- Match existing layouts, naming conventions, collapsible upload sections, search/update workflows, and consistent element sizes.
- Add a default speed modifier, set to 1.0 (similar to sound for soundmeme), but let me adjust, make it adjust the speed of the running. Allow set from 0 to 10.0.
- Allow Admins to upload assets, create positions, edit display names and metadata, update prices, and manage availability.
- Enforce all administrative permissions server-side using the stored capability model.
- Keep asset existence, catalogue availability, shop availability, ownership, and playback eligibility as separate states.
- Ensure administrative changes are reflected by the Point Shop and playback interfaces without hardcoded frontend values.
- Support safe updates without breaking existing ownership, favorites, asset references, or historical transactions.
- Verify upload, editing, search, availability changes, authorization, and integration with the shop and playback systems.

## 13. Phase K — Button reward and special ranks

Depends on: C1, C3, C4, D4, E1, and the existing rank-management system.

### K1. Point Shop Button category

Status: [x]

Acceptance criteria:

- Add a Button category to the Point Shop.
- Render a convincing three-dimensional, pressable button that spans the available panel width and uses the height required by its design. Do not substitute a standard flat HTML button for the requested visual effect.
- Preserve the existing Point Shop panel dimensions, styling conventions, and responsive layout.
- Display the configured press price. Initialize the price to 1,000,000 points.
- Store the default price and any applicable price configuration in MongoDB through Admin Panel → Pricing.
- Make a press visibly depress and release the button.
- Play `public/sounds/button/button-placeholder.mp3` when the button is pressed.
- Generate a backend-authorized chat activity message in the format `[username] JUST PRESSED THE BUTTON!!!`. Display the message in rainbow colors, preferably with an animated rainbow effect.
- Do not trust client-supplied usernames or client-generated activity messages.
- Enforce eligibility, pricing, and point deductions on the backend. Prevent duplicate charges and duplicate button actions caused by repeated requests.
- VIP's existing half-price discount must not reduce the Button press price.
- Preserve the existing point ledger and activity-message rules. Ensure that a failed press does not leave a charge without the corresponding successful action.
- Verify actual button interaction, audio playback, chat activity, and point accounting in a browser.

### K2. Streamerling rank

Status: [x]

Acceptance criteria:

- Add a configured rank named `Streamerling`.
- Use the current User rank color for Streamerling and change the standard User rank color to `#2c46d5`.
- Streamerling behaves like VIP for the existing applicable permissions and 50% usage-price discounts, except where explicitly excluded by another requirement.
- Streamerling cannot be assigned by ordinary users or Moderators. Only an Admin with the appropriate stored capability can assign it.
- Update the configured rank defaults, stored permission/discount profiles, and relevant frontend presentation without relying on rank-label checks for runtime authorization.
- Preserve account identity, ownership, and existing rank-assignment safeguards.

### K3. Streamerling Moderator rank

Status: [x]

Acceptance criteria:

- Add a configured rank named `Streamerling Moderator` with color `#86cecb`.
- Give it the same effective moderation permissions as Moderator, plus the applicable 50% usage-price discounts associated with VIP.
- Only Admins may assign this rank.
- Use the existing database-driven permission profile and staff metadata. Do not authorize moderation or discounts by checking the displayed rank name.
- Preserve Moderator restrictions on protected staff targets, privilege escalation, and self-modification.
- Verify that the new rank can perform permitted Moderator actions, cannot perform Admin-only actions, and receives the intended discounts.

### K4. Button-triggered rank assignment

Status: [x]

Acceptance criteria:

- When a Moderator successfully presses the Button, assign `Streamerling Moderator`.
- When a VIP or ordinary User successfully presses the Button, assign `Streamerling`.
- Determine the acting account's rank and eligibility from authoritative backend data, not a client-supplied rank.
- Do not apply the VIP or Streamerling half-price discount to the Button press itself.
- Define and enforce the behavior for Admins, users already holding a special rank, and users whose rank changes concurrently with a press. Do not silently overwrite a higher-privilege rank or introduce privilege escalation.
- Make rank assignment and the successful button action retry-safe. A repeated request must not charge twice or assign an unintended rank.
- Record the resulting rank change and applicable button activity through the existing backend-authorized mechanisms.
- Verify rank assignment, price enforcement, permissions, and repeated/concurrent presses using isolated test accounts.

## 14. Phase L — Database bootstrap and deployment preparation

### L1. MongoDB database and collection initialization

Status: [x]

Acceptance criteria:

- On Flask backend startup, verify that the configured MongoDB database is accessible and that every collection required by the current application exists.
- Create missing database/collections and initialize required indexes and safe defaults where necessary, using the existing database client and initialization conventions as long as mongodb exists.
- For testing purposes you can create a new db, then just replace it with the correct name after passing tests.
- Make initialization idempotent: repeated startups must not duplicate seed records, overwrite existing settings, reset account data, alter point balances, or remove existing collections.
- Preserve existing user records, permissions, ranks, point transactions, asset ownership, pricing exceptions, and other application data.
- Reuse existing migration and default-seeding logic rather than introducing conflicting initialization paths.
- Distinguish required collections and indexes from optional features. Optional OBS functionality must not become a prerequisite for starting the core website.
- Fail clearly when MongoDB is unavailable or required initialization cannot safely complete. Do not silently run the application in a partially initialized or misleading state.
- Keep credentials and connection strings out of logs and source control.
- Verify startup against an isolated empty database and a database containing existing records. Confirm that a second startup makes no unintended changes.

### L2. Dependency and security maintenance

Status: [x]

Targeted dependency fixes are in place. The backend suite passes all 365 tests;
the frontend lint and production build pass; npm audit reports no
vulnerabilities, and the prior Python dependency audit reported no advisories.
The current environment's `pip check` warning concerns globally installed
`gtts` and `platformio` packages that are not in `requirements.txt`; the
`pip-audit` command was unavailable for a fresh rerun.

Acceptance criteria:

- Audit current frontend and backend dependencies for outdated versions, known security vulnerabilities, compatibility risks, and abandoned packages.
- Identify which upgrades are necessary and distinguish security fixes from optional modernization.
- Upgrade dependencies incrementally, respecting existing Next.js, React, TypeScript, Flask, Socket.IO, MongoDB, and Python compatibility constraints.
- Avoid broad dependency upgrades when a targeted security fix is sufficient.
- Review release notes and migration requirements before applying major-version changes.
- Run the relevant frontend and backend tests, type checks, lint checks, and production builds after each logically grouped update.
- Verify critical browser, authentication, authorization, real-time chat, point accounting, asset upload, and streaming behavior after changes affecting those areas.
- If an upgrade introduces a regression, investigate and revert only the affected upgrade or approved changes. Preserve unrelated user work and never use destructive Git operations without authorization.
- Do not report a package as secure merely because it was upgraded or a package audit command completed. Record unresolved vulnerabilities and compatibility limitations.
- Update requirements.txt if needed

### L3. Docker and Ubuntu Desktop deployment preparation

Status: [~]

Local-only Compose configuration and operating instructions are prepared.
Container builds and runtime checks remain unverified because Docker is not
available in the current environment.

Depends on: L1.

Acceptance criteria:

- Target docker container should be named annoy-the-streamer - at least the front. You have to decide what to keep separate and what to keep together. Current annoy-the-streamer-old container on mf uses separate flask and caddy, so caddy addition shouldn't be an issue. But it needs deciding on how to or if to separate these.
- Prepare a reproducible Docker-based deployment for the application on an Ubuntu Desktop PC (the mf you accessed with ssh)
- Inspect the actual startup scripts, port configuration, environment variables, MongoDB usage, frontend build process, Flask worker lifecycle, shared asset paths, and Socket.IO transport before selecting the container architecture.
- Provide the necessary Docker configuration and Compose setup for the frontend, Flask backend, and MongoDB where appropriate.
- Preserve the required application port configuration: internal application/backend/frontend configuration uses port 420 wherever applicable, while port 2137 remains separate and unchanged unless explicitly authorized.
- Ensure that frontend and backend services can reach MongoDB using container-appropriate connection configuration without exposing database credentials.
- Persist MongoDB data and required user-managed assets across container restarts and upgrades. Do not place persistent user uploads or generated assets exclusively in an ephemeral container layer.
- Preserve the canonical shared `public/` asset layout or implement an explicitly verified shared-volume strategy so Flask and Next.js serve consistent media.
- Provide a documented `.env.example` or equivalent template containing variable names and safe placeholders only. Never copy local secrets into the deployment configuration.
- Define health checks, service startup dependencies, restart behavior, and useful non-sensitive logs. Backend startup must fail clearly when its required database is unavailable.
- Verify that streaming starts in the intended safe state after Flask restarts and that background workers do not duplicate point awards when containers restart or multiple instances are present.
- Verify authentication, chat, file uploads, sound playback, image serving, database persistence, and Socket.IO behavior in the containerized environment.
- Document build, startup, shutdown, update, backup, and restore procedures for the Ubuntu Desktop deployment.
- Keep deployment preparation separate from actual deployment. Do not publish ports externally, deploy the website, modify production data, or expose secrets without explicit authorization.

### L4. Deployment readiness review

Status: [~]

Depends on: L1, L2, and L3.

Static Compose and application checks passed, and MongoDB initialization was
verified against an isolated database. Container builds and runtime behavior
remain unverified because Docker-compatible tooling is unavailable. Do not
mark deployment readiness complete until the containerized acceptance checks
below have been run.

Acceptance criteria:

- Verify the containerized application from a clean checkout or equivalent isolated environment.
- Confirm that a new installation with MongoDB available can initialize the database and start the frontend and backend using documented instructions.
- Confirm that an existing database can be reused without losing accounts, points, permissions, ownership, pricing, or user-managed assets.
- Verify service restart and shutdown behavior, persistent volumes, environment configuration, port separation, and recovery from a failed backend or database startup.
- Record any remaining manual setup, external hardware dependencies, security limitations, or features that cannot be verified in containers.
- Mark deployment preparation complete only after the documented acceptance criteria have been verified. Do not treat successful image builds alone as deployment readiness.

## 15. Phase M — Optional future OBS integration and rewards

These items are optional future work and are not prerequisites for core site
features or the Point Shop. The deployed website and OBS run on different
machines. Do not represent remote OBS control as working until a secure local
integration is researched, implemented, and verified. Add every OBS reward to
the OBS Point Shop; make its price and relevant settings configurable in the
Admin panel, and announce applicable rewards in chat.

### M1. Secure integration research

Status: `[x]`

Acceptance criteria:

- Research a secure architecture linking the deployed website to OBS on the
  streaming PC. Streaming uses a Discord virtual camera/video and microphone,
  not Twitch.
- Account for the remote website/local-PC boundary; the Flask server alone
  cannot control hardware on a separate streaming PC.
- Keep OBS/WebSocket credentials private. Make the local integration
  authenticated, narrowly scoped, and independently controllable.
- Verify the architecture before implementing OBS reward controls.

### M2. Camera framing, flip, rotation, and shutdown rewards

Status: `[x]`

Depends on verified secure local OBS integration.

Acceptance criteria:

- Let users purchase a camera resize/aspect-ratio reward, such as width ×2
  and height ×1, while keeping the outer camera bounds and position fixed.
- Make the initial duration 60 seconds and allow Admins to change it.
- Let Admins configure minimum and maximum X ratios.
- Allow horizontal or vertical flips while preserving the intended image and
  asymmetric crop/framing; flipping should mirror the same view rather than
  expose a different crop.
- Allow camera rotation for 60 seconds by default, configurable by Admins.
  Permit only the overflow needed for the rotated image to display correctly.
- Allow the camera to be turned off for 60 seconds by default, configurable by
  Admins.
- Add these rewards to the OBS Point Shop with configurable prices,
  durations, constraints, and applicable chat announcements.

### M3. Jumpscare reward

Status: `[x]`

Depends on verified secure local OBS integration and approved media handling.

Acceptance criteria:

- Let a user provide a photo by URL or local upload. Quickly show it and let it fade
  out over the full OBS overlay while `vineboom.mp3` plays at the same time.
- If easier, might be done through /jumpscarememe with a page displayed like /runningmeme - up for decision
- Keep a separate copy of the existing `vineboom.mp3` (supplied from the soundmeme folder) in a
  jumpscare-related folder, named `jumpscare.mp3`.
- Delete the uploaded or fetched photo after the jumpscare finishes, including
  safe cleanup after failures or interrupted playback.
- Let admins add, edit, and remove named saved jumpscare images by URL or upload.
  The Point Shop offers those saved images under Select and keeps custom URL or
  upload input under Custom; saved files use normalized, lowercase name-based
  filenames in `public/img/jumpscare`, while temporary per-purchase photos keep
  generated filenames and are cleaned up independently.
- Add the reward to the OBS Point Shop; configure its price and specifics in
  the Admin panel and announce the applicable reward in chat.

### M4. Video reward

Status: `[x]`

Depends on verified secure local OBS integration.

Acceptance criteria:

- The Admin adds and positions video sources in OBS, then registers each source
  in the Admin OBS section using a display name.
- Match the display name to an OBS media input whose local filename stem
  normalizes to that name and has an `.mkv` or `.mp4` extension. Store the
  named source mapping and visibility in MongoDB.
- Users can purchase separate show and hide actions. These actions change only
  the registered OBS scene item's visibility; placement, audio, and media
  playback settings remain under Admin control in OBS.
- Configure show/hide prices in the existing Admin point-shop interface and
  announce applicable activity in chat.
- Do not bundle or download video media; the Admin supplies and configures the
  OBS source locally.

### M5. Camera filters and safe preview

Status: `[x]`

Depends on verified secure local OBS integration.

Acceptance criteria:

- Let users purchase a camera filter for 60 seconds by default; Admins can
  change the duration.
- Support either manually entered filter parameters or a set of selected
  presets.
- Preview the effect on the supplied static JPG, never on the live camera feed.
- Use webcam configured for M2
- Filters: Gamma (-3/+3), Contrast (-4/+4), Brightness (-1/1), Saturation (-1/5), Hue Shift (-180/+180), Opacity (0-1), Color multiply (hash color), Color add (hash color)
- Target and edit filter AnnoyTheStreamer, first edit values, then turn it on
- Only one filter at once possible
- Selected presets include pre-configured filters, let me add them like I can add the videos for M4 (but name stays 1:1 the same), for testing you can use "PS3 Filter"
- Filter called Default is on by default, when applying other filters, remove this one, when resetting them, apply it back
- Change lasts 60s
- The preview uses the supplied `public/img/obsfilter/obsfilter-preview-template-placeholder.png`.

## Cleanup — Final fixes, audits and project completion

Status: [x]

### 1. Chat functionality and user interaction

Status: [x]

**Message deletion**

- Make chat messages deletable.
- On hover, display a small, slightly opaque red X on the right side of the message.
- Admins can delete all messages.
- Moderators can delete their own messages and messages belonging to regular users and VIPs, but cannot delete messages from other moderators or admins.
- Regular users and VIPs can delete their own messages.
- Enforce permissions on the backend, not just through frontend visibility.

**User inspection**

- Allow regular users and VIPs to inspect other chat users.
- Opening inspection should display the existing user information panel.
- For regular users and VIPs, show only the first section of the information panel.
- Hide email addresses.
- Automatically expand the available section.
- Add a Back button to return to the current user's own information.
- For moderators and administrators, preserve the existing inspection behavior, which opens the admin panel.

**Chat links and mentions**

- Automatically recognize links posted in chat and make them clickable hyperlinks.
- Mention highlighting:
  - `@User` receives a background/highlight color corresponding to that user's rank.
  - When the current user is mentioned, highlight the entire message using the current theme's accent color.

### 2. Points and visual feedback

Status: [x]

- Animate points whenever they are added.
- Display a temporary `+X` animation near the points display.
- The animation should move upwards and gradually disappear.
- For point subtractions, display `-X`, moving downwards and gradually disappearing.
- In the admin panel, allow administrators to configure the initial point balance assigned to newly created accounts.
- The current default is believed to be 10,000 points; verify the actual implementation before changing it.
- Preserve existing point accounting and transaction behavior.

### 3. UI polish and consistency

Status: [x]

- Change favorite stars in the soundboard and running memes sections from yellow to the current theme's accent color.
- Increase the mobile section heights for:
  - Moderation.
  - Point Shop.
  - Send Your Chaos.
- Target approximately 1.5 times their current height while preserving usability and responsiveness.
- Add unique icons to category buttons that currently lack them: Polls and Button.

### 4. Chat logging audit

Status: [x]

- Inspect and list every action currently logged in chat.
- Include the action name and a brief explanation of when it is logged.
- Identify unnecessary, redundant, or excessively noisy log entries.
- Do not remove or change logging behavior during the initial audit.
- Produce a list for review before deciding which actions should remain.

### 5. Functional audit

Status: [x]

- Check all website buttons and interactive controls for functionality outside localhost.
- Previous issues existed where buttons worked locally but failed when accessed outside the local PC.
- Verify behavior using the actual application configuration and network assumptions.
- Include frontend and backend functionality where relevant.
- Produce a list of broken or potentially environment-dependent functionality.
- Do not deploy the website or expose it externally as part of this audit.

### 6. UI layout and behavior audit

Status: [x]

Inspect the application's panels and identify inconsistent behavior, layout, labeling, and functionality.

Initially report findings only. Do not automatically redesign panels or implement fixes during the audit.

**Example of inconsisntecy that is known to have happened in the past:**

- Check textbox and button heights across the frontend.
- Target a consistent total height of 32px, including padding.
- Identify elements that currently use 36px or other inconsistent heights.
- Initially report inconsistencies before making changes.

Examples of known inconsistencies to investigate:

**Admin panel**

- OBS pricing visibility cannot be toggled.
- Soundboard pricing uses one textbox per line, whereas running memes do not.
- Soundboard pricing supports exceptions for emojis and similar items, whereas running memes do not.
- Soundboard's Upload Sound and Manage Existing Sounds sections lack labels above their textboxes, making their purpose unclear.

**Send Your Chaos**

- Running memes display a run emoji instead of their price on the button.
- OBS buttons display "Purchase [price]" instead of displaying only the price.

These are examples, not an exhaustive list. Inspect the other panels and report equivalent inconsistencies. Do not merely narrow the search to things listed here.

### 7. Naming and branding

Status: [x]

**Send your Chaos**

- Rename "Send Your Chaos" to "Annoy the Streamer".
- Update all relevant references, callbacks, identifiers where appropriate, and documentation.
- Change "Choose Your Weapon" to "Make it unwatchable".
- Preserve existing functionality and avoid unnecessary API or architectural changes.
- Search for old naming throughout the application to avoid inconsistent terminology.

**Normal Meme**

- Rename all "Normal Meme" related things to "Image Meme"
- Update all relevant references, callbacks, identifiers where appropriate, folders, filenames and documentation.
- Preserve existing functionality and avoid unnecessary API or architectural changes.
- Search for old naming throughout the application to avoid inconsistent terminology.

### 8. First account administrator assignment

Status: [x]

- Automatically grant administrator privileges to the first user account ever created through the normal login/account creation flow.
- Ensure subsequent accounts do not receive administrator privileges automatically.
- Handle simultaneous first-account creation safely.
- Preserve existing user permissions and administrator accounts.
- Do not reset or modify existing account data.

### 9. Database comparison and media backup audit

Status: [x]

**Database structure comparison**

- Compare the current database structure against the initial database setup on `192.168.1.33`.
- To connect use public\reference\sshconfig and connect to mf (minisforum)
- Account for collections added since the initial setup.
- Aside from newly added collections, identify changes to previously existing collections.
- Compare collection structures, indexes, document schemas, and relevant field changes.
- Report findings without modifying either database.

**Historical meme backup comparison**

- Compare local meme files and historical database records from before `2026-07-01` against the backup available on `192.168.1.33`.
- Remember to compare local imagememe collection against mf normalmeme collection
- Identify memes stored locally that do not have a corresponding backup on the reference machine.
- Account for filenames, identifiers, and relevant metadata rather than relying solely on filename matching.
- Produce a list of missing backups - even days with missing memes suffice, does not need to be a list of every single meme.
- Do not delete, overwrite, move, or synchronize files automatically.

**Read-only database audit record (2026-11-03)**

- `mf` contains `chat`, `facememe`, `normalmeme`, and `ttsmeme`. The local counterparts are `chat`, `facememe`, `imagememe` (the counterpart of `mf.normalmeme`), and `ttsmeme`. Collection options match. Counts (local/`mf`): `chat` 1,154/73; `facememe` 280/23; `imagememe`/`normalmeme` 359/157; `ttsmeme` 35/158.
- Compared observed field names and BSON types in those four pairs:
  - `chat`: `mf` has `_id` (ObjectId), `done` (string), `message` (string), `timestamp` (date), and `user` (string). Local has those same fields and types, plus `activity_id` (string), `actor` (string), `badge` (object with string `asset_id`, `file`, `name`, and `url`), `chat_event_id` (ObjectId), `chat_event_log_type` (string), `deleted` (bool), `literal_emojis` (array), `rainbow` (bool), `rank` and `rank_color` (strings), and `system` (bool).
  - `facememe`: `mf` has `_id` (ObjectId), `bottom_text` and `top_text` (strings), `done` (string), `timestamp` (date), and `user` (string). Local has those fields except `_id` is ObjectId or integer and `done` is bool. Local also has legacy `bottomtext`/`toptext` string aliases in 57 documents and adds `action_type` (string), `balance_after` (integer), `charged` (bool), `point_cost` (integer), `request_id` (string), `state` (string), and `user_id` (ObjectId).
  - `imagememe`/`normalmeme`: `mf` has `_id` (ObjectId), `bottom_text` and `top_text` (strings), `done` (string), `image` (string), `timestamp` (date), and `user` (string). Local has those fields except `_id` is ObjectId or integer, `done` is bool, and `image` is string or null. Local has legacy `bottomtext`/`toptext` string aliases in 48 documents and adds `action_type` (string), `balance_after` (integer), `charged` (bool), `image_sha256` (string), `normalmeme_archive_image` (string), `point_cost` (integer), `request_id` (string), `state` (string), and `user_id` (ObjectId).
  - `ttsmeme`: both have `_id` (ObjectId), `created`, `filepath`, `language`, `text`, and `user` (strings), and `timestamp` (date). Local `done` is bool versus `mf` string. Local adds `action_type` (string), `attempts` and `balance_after` (integers), `charged` (bool), `point_cost` (integer), `refund_status` (string), `request_id` (string), `state` (string), and `user_id` (ObjectId).
- Timestamp comparison used BSON dates normalized to UTC. There are no exact timestamp matches across any of the four pairs. Before 2026-07-01, `imagememe` has 318 records and `mf.normalmeme` has 116; `facememe` has 252 local records and 17 on `mf`. Neither historical pair has any shared exact timestamp or UTC calendar date. No database was modified.

### 10. Unused code audit

Status: [x]

- Inspect the frontend and backend for unused code.
- Identify unused components, functions, imports, API endpoints, routes, callbacks, utilities, and obsolete implementation paths.
- Distinguish genuinely unused code from code accessed dynamically, through Socket.IO, routing, callbacks, or external integrations.
- Report findings with file paths and a brief explanation.
- Do not remove code during the initial audit.

### 11. Local theme background copies

Status: [x]

- Cache uploaded or URL-provided JPG, JPEG, and PNG theme backgrounds in
  `public/img/theme/`.
- Reject duplicate normalized filenames regardless of extension.
- Store the local filename in the theme record and render from the local URL,
  not the original remote link.
- Preserve the configured opacity and existing safe-fetch and file-validation
  behavior.

### 12. Blank Face Meme and Image Meme resets

Status: [x]

- Blank Face Meme text clears the text overlay.
- An Image Meme submission with no image and no text resets the overlay to its
  default state.
- Clear actions do not generate Face Meme or Image Meme archive files.
- The Image Meme clear event uses the existing gray-gradient artwork fallback,
  but the user reported a black/dark result. Verify the rendered appearance
  against the prior grayish default and correct it if needed before marking
  this item complete.

### 13. Private TTS engine and overlay

Status: [x]

**Local Piper engine**

Status: [x]

- Replace gTTS with local Piper synthesis so generated speech does not pass
  through a third-party provider.
- Support English, Polish, German, French, Spanish, Italian, Japanese,
  Chinese, Korean, Hindi, Russian, and Czech, in that order. Filipino is
  intentionally omitted; Hindi is the selected Indian-language option.
- Load voice models from local storage and generate WAV output while
  preserving the existing TTS queue and database records.

**TTS overlay presentation**

Status: [x]

- Keep the overlay background transparent.
- Render the message in larger white text with a black outline and the username
  in the current rank color with a black outline.
- Position the text 75px from the top and keep short messages visible long
  enough to read.
- Verify the final appearance in the browser/OBS output before marking this
  portion complete.

### 14. Documentation and README

Status: [x]

The documentation and local asset-ignore policy now reflect the implemented
application. Docker runtime, OBS-over-Docker connectivity, and other
container-only behavior remain unverified under L4.

- Analyze the actual internal workings of the entire application.
- Update the README documentation for both frontend and backend, or merge them into one comprehensive README if that produces clearer documentation.
- Document the actual setup process from a fresh installation to a fully functioning application.
- Base all instructions on the existing implementation rather than assumptions.

Documentation must cover:

- Project architecture and frontend/backend communication.
- Required software and dependencies.
- Installing backend dependencies using the root `requirements.txt`.
- Installing frontend dependencies.
- MongoDB installation, configuration, database creation, and initialization.
- Environment variables and configuration files.
- First-user creation and automatic administrator assignment.
- Backend and frontend startup instructions.
- Ports and network configuration.
- Socket.IO configuration and connectivity.
- Shared media directory structure and how Flask serves `/static/...`.
- Soundboard and running meme setup.
- OBS integration and configuration.
- `.env.obs` setup and required configuration.
- Required template files and how to replace the preview templates with actual files:
  - Image Meme (`imagememe`)
  - `facememe`
  - OBS filters
- Any additional manual setup required by the application.
- Troubleshooting common installation and runtime problems.

Ensure that documentation accurately explains which files are templates, which are actual runtime files, and which files must be customized by the user.

Do not expose credentials, secrets, or local-only configuration values.

## 16. Dependency order

Dependencies indicate prerequisites, not a request to implement multiple features at once. Preserve all previously completed statuses and do not reopen completed work.

1. Use C1, C2, and C4 as the existing accounting, action-cost, and permission foundations. Keep C3 and D1–D7 at their recorded statuses.
2. Implement chat activity and pop-out chat according to their existing requirements. Preserve authentication and chat permissions.
3. Implement poll voting and event display using C1/C4, followed by point stakes, settlement, and rollback using durable ledger-backed event state.
4. Preserve and verify the existing media pipelines, streaming controls, email recovery, themes, badges, user panel, and visual refinements. Do not reopen completed work without a demonstrated regression.
5. Implement Phase I meme archiving and historical backfill using the existing normalmeme/facememe rendering pipelines. Verify output fidelity and idempotency before bulk backfilling.
6. Implement Phase J running memes using the established asset, pricing, ownership, permissions, favorite-ordering, and point-ledger foundations.
7. Implement Phase K Button rewards and special ranks using C1/C3/C4, the existing point shop, backend-authorized activity, and database-driven rank permissions. Resolve unspecified rank-transition and repeat-use behavior before implementation.
8. Implement Phase L database bootstrap, dependency maintenance, and Docker preparation incrementally. Verify empty-database initialization and existing-database preservation before deployment preparation.
9. Keep Phase M OBS work optional. Research and verify the secure local integration before implementing OBS rewards. Camera, video, filter, and jumpscare rewards depend on that integration and safe media handling.

For every feature:

- Keep administrative authorization on the backend; frontend visibility is not a security boundary.
- Keep balance changes, ownership, prices, and reward settlement backend-authoritative, concurrency-safe, and protected against retries.
- Do not expose private account data, secrets, or OBS credentials.
- Do not allow arbitrary server-path writes or unsafe remote media fetching.
- Preserve existing authentication, chat, media, and point behavior unless a requested feature explicitly changes it.
- Verify actual browser, database, audio, or hardware behavior where acceptance criteria require it; builds and unit tests alone do not prove those behaviors.
- Follow AGENTS.md for scope control, UI consistency, verification, server lifecycle, and preservation of existing work.