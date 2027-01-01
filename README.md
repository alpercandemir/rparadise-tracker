# Radio Paradise Tracker

**Unofficial Radio Paradise Tracker**

This is an independent, non-commercial, open-source project created for music discovery and historical playback statistics.

This project is not affiliated with, endorsed by, or officially connected to Radio Paradise.

Radio Paradise and its trademarks belong to their respective owners. Music metadata is provided for informational purposes.

Visit [Radio Paradise](https://radioparadise.com/) to listen to the original broadcasts.

A continuous tracker and dashboard for Radio Paradise's Main, Mellow, and RockIt! mixes — storing observed playback history, unified song statistics, and catalog links.

## Screenshots

Captured from the live app on December 13, 2026. Songs and totals update continuously as collection runs.

### On air

What each mix is playing now is the page headline. Below it the Main, Mellow, and RockIt! mixes run side by side on one 45-minute time axis, each play as tall as it ran, so you can read across to see what every mix played at the same moment. Then the 30-day New Discoveries preview, the all-time Most Played chart with a sentence explaining it, and archive totals by mix and by decade.

![On air page with the current titles as the headline, three mixes on a shared timeline, New Discoveries, Most Played, and archive totals](docs/screenshots/dashboard-overview.jpg)

### Song Details

Clicking any artwork or title opens song details with large cover art, listening statistics, how often the song comes round, duration, MusicBrainz-matched Spotify/YouTube Music links, and a link to the song's own Radio Paradise page for lyrics, ratings, and comments. Each song has a shareable `/song/{id}` address.

![Song details with large artwork, plays, first and last heard, streaming links, and lyrics](docs/screenshots/song-details.jpg)

### Songs Library

Unified cross-channel catalog combining matching artist/title/album entries with aggregated play counts and first/last heard times.

![Unified Songs library with search, sorting, combined play counts, and pagination](docs/screenshots/songs-library.jpg)

### New Discoveries

Tracks first observed across any channel within the last 30 days, with full search, sorting, and pagination.

![New Discoveries view showing songs first observed in the last 30 days](docs/screenshots/new-discoveries.jpg)

### Records — All Tracks

<details>
<summary>Show searchable channel-specific tracks and listening statistics</summary>

![Searchable tracks table with channel filters and sortable columns](docs/screenshots/records-tracks.jpg)

</details>

### Records — Playback History

<details>
<summary>Show observed playback events and timezone-aware date filters</summary>

![Observed playback events with channel and timezone-aware date filters](docs/screenshots/records-history.jpg)

</details>

### On air on a phone

<details>
<summary>Show On air at a 390px viewport, with the Main / Mellow / RockIt! switcher</summary>

<img src="docs/screenshots/dashboard-mobile.jpg" alt="On air on a phone: the headline, the mix switcher, the current Main Mix song and its timeline" width="390">

</details>

## Design

The interface reads like a printed programme guide rather than a dashboard of cards:

- One dark ground (`#12110f`) with warm off-white ink, hairline rules instead of boxes, and square album covers.
- Archivo, condensed through its width axis, for headlines and big numbers; JetBrains Mono for times, counts, and small labels. Both fonts ship with the app, so pages make no external font requests.
- Each mix keeps one colour everywhere: Main lavender, Mellow teal, RockIt! pink.
- Every page shares the same header, footer, and table style: On air, Songs, Records, and song details.

## Tech Stack

- **Backend:** Java 25, Spring Boot, Spring Data JPA, PostgreSQL, Lombok, Maven
- **Frontend:** Vue 3, Vite
- **Infrastructure & Observability:** Docker Compose, Caddy (automatic HTTPS), optional Prometheus, Grafana, and Loki

## Features

- Follows the Radio Paradise API with as few requests as it can: one row per mix, when the current song should have ended or after 90 seconds, whichever comes first
- Stores songs in a persistent PostgreSQL database
- Tracks per-song play counts and last played timestamps
- Persists playback events and a per-channel checkpoint so an ongoing play is not counted again after a restart
- Exposes browsing endpoints for all, recent, most-played, and channel-filtered songs
- Includes a responsive On air page: the three mixes side by side on one time axis, new discoveries, most-played tracks, and archive totals by mix and decade
- Provides a Records page with searchable, sortable, paginated tracks and playback history, plus channel and history date filters
- Displays timestamps and interprets history date filters in the browser's timezone
- Opens song details from the On air headline, covers and logs, lists, charts, tracks, and playback history, with large artwork,
  listening statistics, and a link to the song's Radio Paradise page
- Gives every song a shareable address (`/song/{id}`) with a link preview showing its title, artist, and cover
- Uses bounded JVM caches for RP reads and internal list/page responses (30-second TTL)
- Uses bundled Archivo and JetBrains Mono fonts (no external font requests), accessible channel colors, keyboard-accessible track rankings and decade controls, and artwork placeholders for unavailable covers
- Offers an optional Grafana, Prometheus, and Loki stack for metrics and logs

## Architecture

- **Backend:** Spring Boot (`src/main/java`)
  - Scheduled polling with `SongTrackerScheduler`
  - External API integration with `RadioParadiseClient`
  - Persistence via Spring Data JPA + PostgreSQL
  - Transactional song statistics and playback events with restart-safe deduplication
- **Frontend:** Vue 3 + Vite (`frontend`)
  - On air: the three channels on a shared 45-minute time axis
  - Most-played ranking, tracks by mix, and decade columns
  - Filterable song list
  - Records tables and song-details modal

## Explore the app

- **On air** (`/#/`): see what each channel is playing and what it played in the last 45 minutes, side by side on one time axis. Decade track lists use the 500 most recently played channel tracks. Total tracks, plays, mix/decade counts, and Most Played cover the full archive.
- **Songs** (`/#/songs`): browse all songs independently of channels. Matching artist/title/album entries appear once, with combined play counts and earliest/latest observed times. Search, sort, and paginate the full library; different albums remain separate.
- **New Discoveries**: On air previews the six newest songs first observed in the last 30 days. “View all discoveries” opens `/#/songs?discovery=30d`, with search, sorting, and pagination. Discovery uses the earliest tracked play across channels, not the release date; a later appearance on another channel does not make an old song new again.
- **Records → All Tracks** (`/#/records`): search by track, artist, or album; filter by channel; sort columns; and choose 25, 50, or 100 rows per page.
- **Records → Playback History** (`/#/records?tab=plays`): browse individual plays and filter by calendar dates in your timezone. Filters, sorting, and pagination are preserved in the URL.
- **Song details**: select artwork or a title to see larger artwork, listening statistics, duration, and a link to the song's Radio Paradise page. **Copy link** copies its `/song/{id}` address, which opens the song on its own mix. Songs retains combined statistics; Records and On air tracks show channel-specific statistics.

Observed plays use the time the tracker first saw them, within its polling interval. Imported broadcasts use the station's timestamps. Downtime can leave gaps. See the [Records API guide](docs/records-api.md) for query parameters and storage details.

## Quick Start

### Task shortcuts

Install [Task v3](https://taskfile.dev/docs/installation) (`brew install go-task` on macOS).
From the repository root, run `task` or `task --list` to see the available commands.

| Workflow | Commands |
| --- | --- |
| Full Docker stack | `task docker:up`, then open [http://localhost:8080](http://localhost:8080) |
| Inspect or stop the stack | `task docker:status`, `task docker:logs`, `task docker:down` |
| Local PostgreSQL | `task dev:db` |
| Local backend (Java 25) | `task dev:backend` |
| Local frontend (Node.js 24) | `task frontend:install`, then `task dev:frontend` |
| Backend verification, frontend tests, and frontend build | `task check` |
| PostgreSQL integration tests (Docker required) | `task test:postgres` |
| Backend, frontend, scripts and both disposable PostgreSQL suites | `task check:full` |
| Browser journeys with synthetic data | `task test:browser:install` once, then `task test:browser` |

For local development, stop the containerized backend if it is running, start
PostgreSQL, and run the backend and frontend in separate terminals. Run
`task frontend:install` before the first `task check` and after frontend
dependency changes.

### Full Docker stack

Install Docker with the Compose plugin, then run:

```bash
docker compose up -d --build --wait
```

Open [http://localhost:8080](http://localhost:8080). The dashboard and `/api` share this address. No local Java, Maven, or Node installation is required: the image tests and builds Vue, runs the backend tests, and packages the frontend into Spring Boot. PostgreSQL integration tests run separately.

The stack contains:

- `app`: Java 25 / Spring Boot, running as a non-root user with a database-aware health check.
- `postgres`: PostgreSQL 17 with persistent data in the `postgres-data` volume.
- `caddy`: HTTP entrypoint and automatic HTTPS when configured with a public domain. Certificates persist in `caddy-data`.

Caddy publishes the website ports, and PostgreSQL publishes `127.0.0.1:5432` for local clients or SSH tunneling. Spring Boot is accessible only over the internal Docker network. Defaults bind the website to localhost. Configuration overrides can be placed in a local `.env` file, starting from `.env.example`.

`APP_TIMEZONE` defaults to `Europe/Istanbul` for application logs. Song and playback timestamps use absolute instants stored as PostgreSQL `timestamp with time zone`; the API returns UTC and the UI displays the browser's timezone. Existing databases with timezone-less song columns require the [timestamp migration](docs/records-api.md#storage-and-migration) before starting the updated application.

```bash
docker compose ps
docker compose logs --tail=100 app
docker compose exec app curl -fsS http://localhost:8081/actuator/health
docker compose down
```

`docker compose down` retains the database and certificate volumes. **Adding `-v` deletes the stored data.** Do not run a second backend against the same database: each backend instance runs its own song collector.

### Development without application containers

To run Maven and Vite directly, start only PostgreSQL with its loopback host port mapping. Stop a running containerized backend first to avoid duplicate collectors:

```bash
docker compose stop app caddy
```

### 1) Start PostgreSQL

With Docker installed and running:

```bash
docker compose -f compose.yaml -f compose.dev.yaml up -d --wait postgres
```

This starts PostgreSQL 17 on `localhost:5432` with database, username, and password all set to `radioparadise` by default for local development. Data survives container and application restarts. If you configured custom credentials in `.env`, export the same values before starting Maven; Spring Boot does not automatically load Docker Compose's `.env` file.

### 2) Start the backend

```bash
./mvnw spring-boot:run
```

Backend runs on `http://localhost:8081`. Use Java 25; the Maven wrapper supplies Maven.

### 3) Start the frontend (optional dashboard)

```bash
npm --prefix frontend install
npm --prefix frontend run dev
```

Frontend runs on `http://localhost:3000` and proxies `/api` to the backend. Node.js 24 is used by CI and Docker. See the [frontend guide](frontend/README.md) for components and UI behavior.

## Playback recovery

Run `task recovery:demo` to see two missed Main broadcasts restored and verified
with disposable PostgreSQL, a synthetic playlist and a private SMTP inbox.
The optional [recovery worker](docs/recovery.md) runs independently of the app.
It requires operator setup and starts in observe mode by default.
[Recovery email](docs/recovery.md#configuration-and-email) uses 000form Express
by default. Verify the recipient once. Authenticated SMTP is optional as a
fallback or as the sole delivery method.

Run `task investigation:demo` to compare synthetic Main gaps using an isolated
database, local telemetry and captured mail. The optional
[incident investigator](docs/investigation.md) is disabled by default. It provides
advisory findings and a weekly summary. Gemini access requires a separate opt-in.

## Deploy to a server

Use a Linux VM with Docker/Compose and a domain whose DNS records point to that VM. A 4 GB RAM VM is a reasonable starting point for this stack. Clone this repository onto the server and copy `.env.example` to `.env`. Set:

```dotenv
DB_USERNAME=radioparadise
DB_PASSWORD=replace-with-a-long-random-password
APP_TIMEZONE=Europe/Istanbul
SITE_ADDRESS=radio.example.com
BIND_ADDRESS=0.0.0.0
HTTP_PORT=80
HTTPS_PORT=443
```

Use your actual domain and a unique password before the database's first startup. Allow incoming TCP ports 80 and 443 through the server/provider firewall, and restrict SSH access. Keep PostgreSQL bound to loopback and the application port unpublished. Then start the stack:

```bash
docker compose up -d --build --wait
```

Caddy obtains and renews the domain's HTTPS certificate automatically. For an update, pull the latest code and run the same Compose command. For database backups, schedule `pg_dump` and copy the output off the VM; Docker volumes alone are not backups.

The image build runs backend unit tests and frontend checks; database integration tests run separately. Internal health is available through `docker compose exec app curl -fsS http://localhost:8081/actuator/health`; Caddy returns 404 for public `/actuator/*` requests. Health checks report failures, while `restart: unless-stopped` restarts containers when their processes exit.

The latest persisted playback event per channel prevents a restart from counting the same ongoing play twice. Full replays during downtime cannot be inferred when the same track is still current after recovery.

On pushes to `main`, [CI](.github/workflows/ci.yml) saves the ARM64 application image and its build provenance together in an OCI archive. After all seven checks pass, the publish job verifies the archive's digest, commit and platform, then copies the image to GHCR under the commit SHA. It also publishes the recovery worker tested in that run. The [Deploy workflow](.github/workflows/deploy.yml) supports environment-approved deployments and SHA-based rollbacks. It skips merges that change nothing in either image or on the host, such as docs, tests and CI.

The optional monitoring stack and Grafana dashboards are covered in the [observability setup](observability/README.md) and [operations guide](docs/observability.md).

## API Endpoints

- `GET /api/songs` - List all tracked songs
- `GET /api/songs/dashboard` - Latest 500 tracks (`lastPlayed` and ID descending), plus all-time total, channel counts, and decade counts; cached for 30 seconds
- `GET /api/songs/library` - Search, sort, and paginate songs combined across channels by artist/title/album, with aggregate listening statistics
  - Optional `discovery=30d` restricts results to an inclusive rolling 720-hour window ending at query time and defaults to `firstPlayed` descending. Filtering happens after channel aggregation; counts cover the full matching library. Results retain the 30-second server cache and `Cache-Control: no-store` response header.
- `GET /api/songs/current` - Latest observed song per channel, from our database
- `GET /api/songs/{id}` - Song details, `radioParadiseUrl` (the song's page on Radio Paradise, null until its RP ID is known), and on-demand, persisted lyrics metadata
- `GET /api/songs/recent` - List latest 20 songs by `lastPlayed`
- `GET /api/songs/most-played` - List top 20 songs by `playCount`
- `GET /api/songs/channel/{channelId}` - Filter songs by channel (`0`, `1`, `2`)
- `GET /api/records/tracks` - Search, filter, sort, and paginate saved tracks
- `GET /api/records/plays` - Search, filter, sort, and paginate observed playback events

Records endpoints accept `page`, `size`, `sort`, `direction`, `q`, and `channel`.
Playback history also accepts `from`, `to`, and `timeZone`. See the
[Records API reference](docs/records-api.md) for defaults, response shapes,
validation, and examples.

### Channel IDs

- `0` -> Main Mix
- `1` -> Mellow Mix
- `2` -> RockIt!

### Song details and caching

The collector polls RP’s richer `/api/nowplaying_list_v2022?mode=wip-channel` feed for the current song only (`list_num=1`).
It checks every 30 seconds whether a poll is due: once the current song should have ended (`play_time` plus `duration`),
or 90 seconds after the last successful poll in case the broadcast changed mid-song. A failed poll, or a song without
those fields, is retried on the next check. All requests identify this application in their `User-Agent`.
The client caches each channel for 30 seconds,
including empty/error results to avoid retry storms. Dashboard lists cache seven response
variants; unified song, track, and playback pages each cache at most 128 validated queries. Cached values
are DTO snapshots, and concurrent cache misses share a load. Caches expire 30 seconds after
loading and reset on application restart. API responses use `Cache-Control: no-store` so
browser/CDN caching does not add another TTL. The app page itself (`/` and `/index.html`) uses
`Cache-Control: no-cache`, so browsers check for a new build on every visit and pick up a
deploy without a manual reload. Polling, server TTLs, and browser polling can
add delay; these are interval settings, not a guarantee of exactly 30 seconds end to end.

On air refreshes only the current songs every 30 seconds and reloads a mix's 45-minute log
when its song changes. Lists, charts, record filters, scroll position, focus, and the open song
window stay stable. Hidden browser tabs skip polling. On air reloads on returning from Songs or
Records; both archive pages have an explicit Refresh button.

Opening a song fetches RP’s own `/siteapi.php?file=music::song&song_id=...` endpoint,
with a 2-second connection timeout and 4-second read timeout. RP song IDs and duration
are collected from the live feed. Existing rows resolve their ID by exact artist/title/album
matching against RP's recent history (up to 100 songs per channel, requested only for this and cached for 30 seconds); rows outside that history gain an ID
when they play again. No account credentials are required.

If RP has no lyrics or its song ID cannot be resolved, [LRCLIB](https://lrclib.net/docs)
is queried on demand as a fallback. RP lyrics and instrumental results take priority.
If RP temporarily fails, saved lyrics are retained; LRCLIB is tried when there is no
saved result. LRCLIB search candidates must match artist, title, and album exactly
(after Unicode, case, and whitespace normalization), and duration within two seconds
when known. Missing album metadata, ambiguous matches, potentially truncated result
sets, and records without plain lyrics or an instrumental marker are left unresolved.
LRCLIB results supply plain lyrics and source attribution, without changing RP IDs or
duration. Requests identify this application, run sequentially with at least 250 ms
between them, and honor rate-limit `Retry-After` headers. LRCLIB uses the same
2-second connection and 4-second read timeouts as RP.

RP’s lyrics HTML is converted to plain text before storage. Lyrics, RP song ID,
source URL, duration, status, and check time persist in PostgreSQL. RP successful/instrumental
results refresh after 30 days; LRCLIB results refresh after one day so RP can take over.
Missing results refresh after one day, and provider failures without a saved result after
five minutes. Each lyrics client has a bounded 256-entry, 30-second cache that coalesces
lookups. Saved lyrics and instrumental results survive refreshes that provide no replacement.
The site does not display lyrics: the song window links to the song's Radio Paradise page instead.
`/api/songs/{id}` still returns the stored text and its source.

`GET /song/{id}` serves the app with that song's title, artist, and cover in the page head, between the
`link-preview` markers of `frontend/index.html`, because preview crawlers do not run JavaScript. It reads
stored data only, never starting lyrics or catalog lookups, and answers 404 for unknown songs.

Large/medium/small RP artwork URLs are retained when collected. Existing rows remain
valid; Hibernate adds the nullable RP ID column. Lyrics stay out of list responses.
`radioparadise.api.base-url` configures both RP clients for local tests.
`lrclib.api.base-url` (or `LRCLIB_API_BASE_URL`) configures the fallback endpoint.

Song details also resolve recording identifiers and streaming links through the
[MusicBrainz API](https://musicbrainz.org/doc/MusicBrainz_API), without Spotify/Google credentials.
The lookup requires an exact normalized artist credit, title, and album, plus duration
within three seconds. It rejects video recordings, nonempty recording disambiguation,
multiple matching recordings, truncated search results, and conflicting ISRCs. This favors
missed matches over linking a different performance or version. A catalog match is an
automatic metadata match, not manual verification or proof of playback availability.

The optional ISRC, MusicBrainz recording source, match status, Spotify/YouTube Music URLs,
and check time persist in nullable columns added by Hibernate's existing schema update.
Direct links are accepted only from active streaming relationships on the matched recording:
Spotify track URLs and explicit `music.youtube.com/watch` URLs. Ordinary YouTube video links
are not converted to YouTube Music links. Recording-level link and ISRC coverage is incomplete;
this version does not query Spotify or YouTube Music by ISRC. Search buttons remain available
for each service without an accepted direct link. Artist/album links are never used as track links.

Lookups run only when opening song details, outside playback transactions, after RP duration
enrichment. Matches refresh after 30 days; absent, ambiguous, or incomplete matches after a day;
temporary failures after five minutes. Previously accepted metadata survives temporary failures.
A bounded 256-entry, 30-second cache coalesces catalog loads, including across channels.
MusicBrainz requests are spaced at least 1.1 seconds apart per application instance, with
2-second connection and 4-second read timeouts. Multiple instances sharing an outbound IP
need a shared rate limiter before enabling catalog traffic on all instances.
`musicbrainz.api.base-url` (or `MUSICBRAINZ_API_BASE_URL`) can select a test server or mirror.
No keys are needed; public API use is subject to MusicBrainz's usage terms.

### Backfill existing recording identifiers

The `recording-backfill` profile runs a one-off maintenance pass without an HTTP server
or playback collector, then closes the application context. It scans stable ID pages of
up to 50 songs, bounded by the highest ID at startup. Existing ISRCs are skipped.
Each song uses the ordinary details path to recover RP duration/IDs where possible and
persist catalog results without changing plays or listening counters. Lookup TTLs and
MusicBrainz rate limiting apply; unavailable catalog lookups do not stop subsequent songs.
Database failures fail the job rather than reporting success. A rerun reuses persisted
lookup outcomes; `--recording.backfill.after-id=123` can explicitly resume after an ID.
The default per-pass limit is 10,000, configurable with `--recording.backfill.limit`.

```bash
java -jar target/radio-paradise-tracker-1.0.0.jar --spring.profiles.active=recording-backfill
java -jar target/radio-paradise-tracker-1.0.0.jar --spring.profiles.active=recording-backfill --recording.backfill.retry-errors-only=true
```

The second command retries only rows whose latest catalog lookup was `unavailable`,
including previously accepted matches retained through an outage. It does not repeatedly
query ambiguous or missing recordings every day. Old rows without sufficient RP metadata
remain unresolved until that metadata becomes available; search buttons still work.

On a Docker host, `scripts/run-recording-backfill.sh /absolute/path/backfill.jar missing`
runs the maintenance JAR using the live application's Java runtime image, database
environment, and Docker network. The live app is not replaced. Use `errors` for retries.
`compose.recording-backfill.yaml` disables the web health check for the worker, which
has no HTTP listener.
The script uses `flock` and one worker container to prevent overlap. Do not start another
catalog worker on the same outbound IP while a pass is running.

Optional systemd unit templates in `scripts/systemd/` schedule error retries daily at **04:00
Europe/Istanbul** (`Persistent=true` catches missed runs after downtime). Running
`bash scripts/install-recording-retry.sh` from the deployment directory extracts the
healthy container's JAR into the maintenance directory (`MAINTENANCE_DIR`, defaulting to
`$HOME/rparadise-maintenance`), renders the service unit for the current user and path,
and enables the timer. The timer runs independently of the playback collector so
catalog/network failures cannot stop collection; failed runs are visible in journald and
retried on the next daily run. Take a database backup before the initial schema
update/backfill.

## Development guidelines and checks

Start with the [product principles](docs/PRODUCT.md) and [security boundaries](docs/SECURITY.md).
Use the [verification guide](docs/VERIFY.md) to select checks, inspect browser screenshots
and collect evidence for [independent review](REVIEW.md).

Java changes follow the repository's [coding guidelines](docs/java-coding-guidelines.md). Keep existing API behavior, transaction boundaries,
cache semantics, and collector metrics intact when refactoring.

Run the backend checks with Java 25:

```bash
./mvnw -B -ntp verify
```

Database integration tests require Docker and run against a disposable PostgreSQL
instance via `bash scripts/test-records-postgres.sh`. Ordinary Maven runs skip these tests.
For frontend changes, run `npm --prefix frontend test` and
`npm --prefix frontend run build`.

## Configuration

All core settings are in `src/main/resources/application.properties`:

- `server.port=8081`
- `radioparadise.api.base-url=https://api.radioparadise.com`
- `radioparadise.api.channels=0,1,2`
- `radioparadise.scheduler.fixed-delay=30000`

## Database Configuration

The backend uses these environment variables, with defaults matching the local Docker setup:

| Variable | Default |
| --- | --- |
| `DB_URL` | `jdbc:postgresql://localhost:5432/radioparadise` |
| `DB_USERNAME` | `radioparadise` |
| `DB_PASSWORD` | `radioparadise` |

To use an existing PostgreSQL server, create the database and a user with permission to create and update tables, then export these variables before starting the backend. Use your own credentials outside local development. Docker Compose also reads `DB_USERNAME` and `DB_PASSWORD`; changing them after the database volume has been initialized does not update the existing database credentials.

Hibernate creates or updates the schema on startup (`spring.jpa.hibernate.ddl-auto=update`) and retains tables on shutdown. The previous H2 database was in memory, so it has no on-disk data to migrate. Switching a running instance does not transfer its in-memory songs.

For local database inspection:

```bash
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

## License and third-party content

The project's original source code and documentation are licensed under the
[MIT License](LICENSE).

The description of this project as non-commercial refers to how the project is
operated. The MIT License permits commercial reuse of the licensed code.

Third-party content is not covered by this project's MIT License. This includes
album artwork, lyrics, music metadata, audio, logos, trademarks, and third-party
content visible in repository screenshots. This project claims no ownership of
that content and grants no rights to it. Any rights remain with their respective
owners, and use is subject to applicable terms and permissions.

Third-party software dependencies retain their own licenses.
