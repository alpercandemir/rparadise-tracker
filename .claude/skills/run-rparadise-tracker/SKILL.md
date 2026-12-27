---
name: run-rparadise-tracker
description: Build, run, start, launch, drive and screenshot the Radio Paradise Tracker app (Spring Boot API, collector and Vue dashboard) against a disposable database and stub providers. Use to see a change working in the real app, take a screenshot of a page, change what a mix is playing, simulate a provider outage, or query the API and database of a running instance.
---

# Run Radio Paradise Tracker

`driver.mjs` starts the packaged app the way production serves it (UI and API on one port),
with a throwaway PostgreSQL 17 container, 55 seeded tracks and a local stub in place of
Radio Paradise, MusicBrainz and LRCLIB. It then drives the page with the repository's pinned
Playwright. All paths are relative to the repository root.

Use this instead of `./mvnw spring-boot:run` or `docker compose up`: those start collecting real
plays into the developer's real local database within a second of booting.

This is for looking at behavior. Pick the checks a change needs from [docs/VERIFY.md](../../../docs/VERIFY.md).

## Prerequisites

Java 25, Node 24+, a running Docker daemon, and Chromium for Playwright. Verified on macOS arm64 only.

```bash
npm --prefix frontend ci && npm --prefix frontend run test:browser:install
```

## Run (agent path)

```bash
node .claude/skills/run-rparadise-tracker/driver.mjs up      # builds both halves, about 10 s warm
node .claude/skills/run-rparadise-tracker/driver.mjs smoke   # end-to-end check, about 35 s
```

`up` always rebuilds and replaces the running stack, so run it again after every backend or UI change.
The app is on `http://127.0.0.1:18081`, the stub on the next port, logs in `target/run/app.log`,
screenshots in `target/run/screenshots/`. Open the screenshots and look at them.

```bash
D=.claude/skills/run-rparadise-tracker/driver.mjs
node $D shot '/#/records?tab=plays' history            # <path> [name] [WxH]
node $D shot / phone 390x844
node $D play 0 'New Song' 'Some Artist' 'Some Album'   # mix 0 Main, 1 Mellow, 2 RockIt!; waits until the API serves it
node $D sql 'SELECT title, play_count FROM song ORDER BY last_played DESC LIMIT 3'
curl -s 'http://127.0.0.1:18081/api/songs/library?q=solveig'
curl -s http://127.0.0.1:18081/actuator/prometheus | grep collector_polls_total
```

For anything interactive, pipe a script to `browse`. In scope: Playwright's `page` and `expect`, plus
`shot(name)`, `play(chan, title)` and `api(path)`. It exits 1 on page errors, console errors
and requests that leave the machine.

```bash
node .claude/skills/run-rparadise-tracker/driver.mjs browse <<'SCRIPT'
await page.goto('/#/songs')
await page.getByRole('searchbox').fill('solveig')
await page.getByRole('button', { name: 'Search', exact: true }).click()
await expect(page.getByText('1–9 of 9 songs')).toBeVisible()
await page.getByRole('button', { name: 'Seeded 03', exact: true }).click()
await expect(page.getByRole('dialog')).toContainText('combined statistics')
await shot('songs-dialog')
SCRIPT
```

`frontend/e2e/*.spec.js` has working locators for every page.

### Control the providers

```bash
curl -s 'http://127.0.0.1:18082/__stub/outage?chan=1'   # Mellow returns 503
curl -s 'http://127.0.0.1:18082/__stub/outage'          # healthy again
curl -s 'http://127.0.0.1:18082/__stub/requests'        # what the app asked the providers for
```

### Stop

```bash
node .claude/skills/run-rparadise-tracker/driver.mjs down
```

## Run (human path)

`up`, then open `http://127.0.0.1:18081`. For hot reload while editing the UI, run the backend on the
port Vite proxies to:

```bash
RUN_PORT=8081 node .claude/skills/run-rparadise-tracker/driver.mjs up
npm --prefix frontend run dev
```

Then use `http://localhost:3000`, also from the driver: `shot http://localhost:3000/ dev`.

## Gotchas

- **30-second caches stack.** The app caches each provider answer, then each list endpoint per exact
  query. A provider change can take a minute to reach the API, and an open page polls every 30 seconds
  on top. For an immediate answer read the rows with `sql`. Polling a list endpoint too early
  caches the empty answer.
- **The jar from `task check` has no UI.** `/` and `/song/{id}` return 404, because only the
  Dockerfile puts `frontend/dist` in it. `up` adds it to the classpath and leaves `src/` clean.
- **The first open of a song takes over a second.** The app spaces out MusicBrainz requests, stub or not.
- **No `og:image` in `/song/{id}` here.** Link previews accept only `https://` covers and the stub is HTTP.
- **`shot /song/<unknown id>` exits 1** but still saves the image: that page really is a 404.
- **One stack per checkout**, tracked in `target/run/`. Run `down` before `./mvnw clean`, or the processes
  are orphaned. In a second worktree pass `RUN_PORT=18181` to `up`; later commands remember it.

## Troubleshooting

- **`Docker is not running`**: on macOS `open -g -a Docker`, then wait for `docker info` to succeed.
- **`Port 18081 is in use`**: another checkout's stack. Run `down` there or choose another `RUN_PORT`.
- **`The app exited while starting`**: the stack is already torn down, but `target/run/app.log` has the cause.
- **Leftovers after `target/` was deleted**: `docker ps --filter label=rparadise-tracker.run` finds
  the container, and `pgrep -fl target/run/classpath` the app.
