# Radio Paradise Tracker — Frontend

Vue 3 + Vite dashboard for the Main, Mellow, and RockIt! mixes. See the
[project README](../README.md) for the full Docker stack, screenshots, backend
setup, and deployment instructions.

## Views

- **On air** (`/#/`): a headline of what each mix is playing now, then the three
  mixes side by side on one time axis: a large cover for the current song and a log
  of the last 45 minutes in which each play is as tall as it ran. Below that:
  new discoveries, the all-time most-played chart with a sentence explaining it,
  and archive totals by mix and by decade (select a decade to list its tracks
  among the latest 500). Below 900px the columns become a Main/Mellow/RockIt! switcher.
- **Songs** (`/#/songs`): the song library, all songs combined across channels by
  exact artist/title/album, with summed plays and first/last heard. Includes search,
  an Any time / Last 30 days discovery filter, sorting, and pagination, without
  channel filters. Different albums remain separate.
- **Records — All tracks** (`/#/records`): searchable, sortable track records
  with artwork, metadata, first/last heard times, and play counts per mix.
- **Records — Playback history** (`/#/records?tab=plays`): individual
  plays with mix and date filters. Each row identifies a tracker observation
  or an imported Radio Paradise broadcast. Gaps can remain.
- **Song details**: select a song from the headline, a cover, a log row, a list, chart track, or Records
  title/artwork to open large artwork, listening statistics (combined in Songs,
  channel-specific elsewhere), how often the song comes round on average,
  duration, and a link to the song's Radio Paradise page for lyrics, ratings, and comments.
  An open song has its own address, `/song/{id}`, with the page behind it kept in the hash;
  Back closes it and **Copy link** copies the address. A shared link opens the song on its own mix.

Songs and Records share one page layout: a large title, a search form, a table
whose Track column shows cover, title and artist (sortable by title or artist),
and Previous/Next pages. Mix and discovery buttons apply at once; search text and
dates apply with **Search**. Tables keep 25/50/100 rows per page. Filters, sorting, and pagination are stored
in the URL so views can be bookmarked and browser Back/Forward works.
Timestamps include seconds and use the browser's timezone; playback date
filters use the same timezone. The API returns UTC instants.

## Opening music apps

The Spotify and YouTube Music icons prefer the installed apps where the browser
supports app links. Android Chrome uses a user-initiated
[intent link with an HTTPS fallback](https://developer.chrome.com/docs/android/intents)
for both matched tracks and artist/title searches. If the app cannot be opened,
Chrome follows the original service URL. Android WebViews retain HTTPS links.

iPhone/iPad links use same-tab HTTPS navigation for the providers' universal-link
handling. Other Android browsers also retain same-tab HTTPS links. Desktop and
unknown browsers continue opening HTTPS links in a new tab. No installation
probing, automatic launch timers, or additional app permissions are used.

The OS, browser, and user link preferences ultimately control app handoff. Check
real iOS and Android devices with and without the apps installed when validating
native behavior; a desktop browser or unit test cannot verify an installed mobile app.

## Local development

Use Node.js 24 to match CI and Docker, and start the backend on port 8081.
From the repository root:

```bash
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open [http://localhost:3000](http://localhost:3000). Vite proxies `/api` to
`http://localhost:8081` via `vite.config.js`.

Run the frontend checks and production build:

```bash
npm --prefix frontend test
npm --prefix frontend run build
```

The build writes `frontend/dist`. The Docker build packages these assets into
Spring Boot so the dashboard and API share one origin.

## Refresh behavior

On air loads everything on entry. Every 30 seconds it refreshes only the current
songs; a channel's 45-minute log is reloaded only when its current song is newer
than the latest play the log holds. A 15-second clock keeps the time axis and
"playing for" labels moving. Polling pauses while the browser tab is hidden or
Songs/Records is open, and runs at once when the tab becomes visible again. Lists,
charts, scroll position, focus, and the selected modal stay stable. Returning from
Songs or Records reloads On air.

On air does not call `/api/songs/{id}` for the current songs (that endpoint can
fetch lyrics and links from other services), so it shows how long a song has been
playing rather than a progress bar.

Songs and Records reload when filters, sorting, or pagination change and have an explicit
**Refresh** button. Backend caches can retain responses for 30 seconds, so
refreshing does not guarantee new data immediately. See the
[caching notes](../README.md#song-details-and-caching).

## Components and services

```text
frontend/src/
├── components/
│   ├── AlbumArtwork.vue       # Shared cover image and failure fallback
│   ├── OnAirPage.vue          # On air data loading, polling and layout
│   ├── OnAirHeadline.vue      # Current titles as the page headline
│   ├── ChannelGuide.vue       # Three mixes on one time axis
│   ├── NewDiscoveries.vue     # Songs first heard in the last 30 days
│   ├── MostPlayedChart.vue    # Top tracks by play count
│   ├── ArchiveSummary.vue     # Totals, tracks by mix and by decade
│   ├── RecordsPage.vue        # Songs, All tracks and Playback history pages
│   └── SongDetailsModal.vue   # Artwork, statistics, and links
├── services/
│   ├── api.js                # Axios API calls and channel definitions
│   ├── records.js            # URL state, validation, and time formatting
│   ├── songLinks.js          # Song addresses and tab titles
│   ├── onAir.js              # Guide rows, time marks, clock formats, chart sentence
│   ├── api.test.js
│   ├── onAir.test.js
│   └── records.test.js
├── App.vue                   # Header, hash navigation, footer and song modal
├── main.js
└── style.css                 # Shared styles and CSS variables
```

The UI uses Axios for HTTP. Archivo (variable, with its width axis for the condensed
display type) and JetBrains Mono are bundled from `@fontsource-variable` packages,
so the page makes no external font request. Charts are plain HTML and CSS.

## API integration

| Endpoint | Used for |
| --- | --- |
| `/api/songs/dashboard` | On air totals, tracks by mix and decade, latest 500 tracks |
| `/api/songs/current` | Latest observed song per channel |
| `/api/songs/most-played` | Most-played ranking |
| `/api/songs/channel/{id}` | Channel-filtered songs |
| `/api/songs/{id}` | Song details and persisted lyrics metadata |
| `/api/records/tracks` | Paginated track records |
| `/api/songs/library` | Paginated songs combined across channels |
| `/api/records/plays` | Paginated playback history; On air's 45-minute logs (25 plays per channel) and total plays |

See the [Records API reference](../docs/records-api.md) for supported query
parameters, validation, response shapes, and timezone behavior.

## Customization

Channel names and colours are defined in `src/services/api.js`. `tone` is each
mix's colour on the dark ground; `short` is used where space is tight and `phrase` inside a sentence:

```javascript
export const CHANNELS = {
  '0': { name: 'Main Mix', short: 'Main', phrase: 'the Main Mix', tone: '#a39dff' },
  '1': { name: 'Mellow Mix', short: 'Mellow', phrase: 'the Mellow Mix', tone: '#5ccfbf' },
  '2': { name: 'RockIt!', short: 'RockIt!', phrase: 'RockIt!', tone: '#ff7fae' }
}
```

The design tokens (`--ground`, `--ink`, `--muted`, `--line`, `--line-strong`,
`--surface`, and the text, display and mono font stacks) and shared helpers
(`.kicker`, `.section-title`, `.live-dot`, `.sr-only`) are in `src/style.css`;
component styles live alongside their templates. Every page uses the same dark
ground, hairline rules instead of cards, square covers, Archivo condensed for
display type and JetBrains Mono for times and labels.

## Visual checks and screenshots

Run `task test:browser:install` once after frontend installation, then
`task test:browser` from the repository root. The [browser verification guide](../docs/VERIFY.md#inspect-the-browser)
explains how to watch a journey and inspect screenshots and failure traces.
Keep the Node service tests alongside these browser checks.

Preserve the [programme guide design](../README.md#design) and shared tokens
above. Keep all three logs aligned on desktop. On phones, switching mix must
change the cover and timeline together. Keep names and pressed states visible
so the mix can be identified without relying on colour.

Check desktop and 390px / 320px mobile layouts. Page content should not scroll
sideways; Records keeps wide columns inside its labeled table scroller. Confirm
keyboard selection in the most-played ranking and decade controls, modal focus
and Escape, and Records filtering/pagination. Reduced-motion preferences disable
CSS animations.

Artwork uses a shared placeholder when a URL is missing or fails. The placeholder
resets when a new song supplies a different URL. Records and long song lists keep
lazy loading: before taking a full-page screenshot, scroll through the view,
allow covers to finish loading, then return to the top. Check that each image has
loaded or has a visible fallback; a full-page capture alone does not load every
image below the viewport. Use the current screenshot filenames in `docs/screenshots`.
