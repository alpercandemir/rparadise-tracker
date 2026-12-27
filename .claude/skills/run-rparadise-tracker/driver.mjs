#!/usr/bin/env node
// Runs the packaged tracker against a disposable PostgreSQL and stub providers, and drives it.
// See SKILL.md. Nothing here reads .env*, the compose database or a real provider.
import { execFile, execFileSync, spawn } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, openSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { createRequire } from 'node:module'
import { createConnection } from 'node:net'
import { dirname, join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

const SELF = fileURLToPath(import.meta.url)
const ROOT = join(dirname(SELF), '../../..')
const RUN = join(ROOT, 'target/run')
const SHOTS = join(RUN, 'screenshots')
const STATE = join(RUN, 'state.json')
const [command, ...args] = process.argv.slice(2)
const readState = () => existsSync(STATE) ? JSON.parse(readFileSync(STATE, 'utf8')) : {}
// Later commands follow the running stack; only a new "up" goes back to the default.
const PORT = Number(process.env.RUN_PORT || (command !== 'up' && readState().port) || 18081)
const STUB_PORT = PORT + 1
const APP = 'http://127.0.0.1:' + PORT
const STUB = 'http://127.0.0.1:' + STUB_PORT
const COVERS = STUB + '/covers/'
const MIXES = { 0: 'Main', 1: 'Mellow', 2: 'RockIt!' }
const SECONDS = 215

// ---- stub for Radio Paradise, MusicBrainz and LRCLIB ----

function serveStub() {
    const song = (id, title, artist, album, year) => ({ song_id: id, title, artist, album, year, duration: SECONDS * 1000 })
    const onAir = {
        0: song(8000, 'Live on Main', 'The Pines', 'North', '1996'),
        1: song(8001, 'Live on Mellow', 'Slow Duo', 'Amber', '2004'),
        2: song(8002, 'Live on RockIt', 'Pulse', 'Sky', '2021')
    }
    const down = new Set()
    const recordings = new Map()
    const requests = []
    let nextId = 8100

    const nowPlaying = query => {
        const chan = query.get('chan')
        const cover = 'live-' + onAir[chan].song_id + '.svg'
        // play_time is left out on purpose: the collector then polls on every tick instead of waiting out the song.
        return { chan, cover_base_url: COVERS, song: [{ ...onAir[chan], cover, cover_med: cover, cover_small: cover }] }
    }
    const recording = id => ({
        id, length: SECONDS * 1000, isrcs: ['ZZRPT2600001'],
        title: recordings.get(id).title,
        'artist-credit': [{ name: recordings.get(id).artist }],
        releases: [{ title: recordings.get(id).album }],
        relations: [{ type: 'free streaming', url: { resource: 'https://open.spotify.com/track/' + 'stub'.padEnd(22, '0') } }]
    })
    const search = query => {
        const [title, artist, album] = [...query.get('query').matchAll(/"((?:\\.|[^"\\])*)"/g)].map(m => m[1].replace(/\\(.)/g, '$1'))
        const id = '00000000-0000-4000-8000-' + String(recordings.size).padStart(12, '0')
        recordings.set(id, { title, artist, album })
        return { count: 1, recordings: [recording(id)] }
    }
    const cover = name => {
        const hue = [...name].reduce((sum, c) => sum + c.charCodeAt(0) * 37, 0) % 360
        return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="hsl(${hue} 35% 30%)"/><circle cx="40" cy="40" r="26" fill="hsl(${hue + 40} 45% 65%)"/></svg>`
    }

    createServer((request, response) => {
        const { pathname: path, searchParams: query } = new URL(request.url, STUB)
        const json = (body, status = 200) => {
            response.writeHead(status, { 'content-type': 'application/json' })
            response.end(JSON.stringify(body))
        }
        if (path.startsWith('/covers/')) {
            response.writeHead(200, { 'content-type': 'image/svg+xml' })
            return response.end(cover(path))
        }
        if (path === '/__stub/requests') return json(requests)
        if (path === '/__stub/play') {
            onAir[query.get('chan')] = song(nextId++, query.get('title'), query.get('artist'), query.get('album'), '2026')
            return json(onAir)
        }
        if (path === '/__stub/outage') {
            down.clear()
            if (query.get('chan') in MIXES) down.add(query.get('chan'))
            return json({ down: [...down] })
        }
        requests.push(request.url)
        if (requests.length > 500) requests.shift()
        if (path === '/api/nowplaying_list_v2022') {
            return down.has(query.get('chan')) ? json({ error: 'stub outage' }, 503) : json(nowPlaying(query))
        }
        if (path === '/siteapi.php') return json({ song_id: Number(query.get('song_id')), lyrics: 'Stub lyrics', length: '3:35' })
        if (path === '/ws/2/recording') return json(search(query))
        if (recordings.has(path.split('/').pop())) return json(recording(path.split('/').pop()))
        json({ error: 'stub has no ' + path }, 404)
    }).listen(STUB_PORT, '127.0.0.1')
}

// ---- lifecycle ----

const run = (command, args, options = {}) =>
    execFileSync(command, args, { cwd: ROOT, encoding: 'utf8', stdio: ['pipe', 'pipe', 'inherit'], ...options })
const runAsync = (command, args) => promisify(execFile)(command, args, { cwd: ROOT, maxBuffer: 2 ** 26 })
    .then(({ stdout }) => stdout.trim(), error => { throw new Error([error.message, error.stdout].join('\n').slice(0, 6000)) })
const remember = values => writeFileSync(STATE, JSON.stringify({ ...readState(), ...values }, null, 2))

async function until(what, seconds, check) {
    const deadline = Date.now() + seconds * 1000
    while (Date.now() < deadline) {
        const value = await Promise.resolve().then(check).catch(() => null)
        if (value) return value
        await sleep(300)
    }
    throw new Error('Timed out after ' + seconds + 's waiting for ' + what)
}

const portBusy = port => new Promise(resolve => {
    const socket = createConnection({ port, host: '127.0.0.1' })
    socket.on('connect', () => { socket.destroy(); resolve(true) }).on('error', () => resolve(false))
})

function background(name, command, args, env = process.env) {
    const log = openSync(join(RUN, name + '.log'), 'w')
    const child = spawn(command, args, { cwd: ROOT, env, detached: true, stdio: ['ignore', log, log] })
    child.unref()
    remember({ [name]: child.pid })
}

// An inherited datasource, profile or provider override must never reach the app.
const cleanEnv = () => Object.fromEntries(Object.entries(process.env).filter(([key]) =>
    !/^(DB|SPRING|SERVER|MANAGEMENT|RADIOPARADISE|RECORDING|MUSICBRAINZ|LRCLIB)_/.test(key)))

async function buildApp() {
    await runAsync('./mvnw', ['-B', '-ntp', '-q', '-DskipTests', 'package'])
    await runAsync('java', ['-Djarmode=tools', '-jar', 'target/radio-paradise-tracker-1.0.0.jar',
        'extract', '--force', '--destination', join(RUN, 'classpath/app')])
}

async function buildFrontend() {
    if (!existsSync(join(ROOT, 'frontend/node_modules/@playwright/test'))) await runAsync('npm', ['--prefix', 'frontend', 'ci'])
    await runAsync('npm', ['--prefix', 'frontend', 'run', 'build'])
    // The Dockerfile copies the UI into src/main/resources. Put it on the classpath instead, to keep src clean.
    rmSync(join(RUN, 'classpath/static'), { recursive: true, force: true })
    cpSync(join(ROOT, 'frontend/dist'), join(RUN, 'classpath/static'), { recursive: true })
}

async function startDatabase() {
    // tmpfs: the image declares a volume, and "docker rm -f" would otherwise orphan one per run.
    const container = await runAsync('docker', ['run', '--rm', '-d', '--label', 'rparadise-tracker.run=' + PORT,
        '--tmpfs', '/var/lib/postgresql/data', '-e', 'POSTGRES_DB=run', '-e', 'POSTGRES_USER=run',
        '-e', 'POSTGRES_PASSWORD=run', '-p', '127.0.0.1::5432', 'postgres:17'])
    remember({ container })
    // Over TCP: the image's first-boot init server answers on the socket only, then restarts.
    await until('PostgreSQL', 30, () => runAsync('docker', ['exec', container, 'pg_isready', '-h', '127.0.0.1', '-U', 'run']))
    return (await runAsync('docker', ['port', container, '5432/tcp'])).split(':').pop()
}

async function up() {
    try { run('docker', ['info'], { stdio: 'ignore' }) } catch { throw new Error('Docker is not running. Start it, then retry.') }
    await down()
    for (const port of [PORT, STUB_PORT]) {
        if (await portBusy(port)) throw new Error('Port ' + port + ' is in use. Set RUN_PORT to a free pair, e.g. RUN_PORT=18181.')
    }
    mkdirSync(SHOTS, { recursive: true })
    remember({ port: PORT })
    try {
        background('stub', process.execPath, [SELF, 'serve-stub'])
        // Settle all of them before failing, so a container started meanwhile is known to down().
        const steps = await Promise.allSettled([startDatabase(), buildApp(), buildFrontend(),
            until('the provider stub', 10, () => fetch(STUB + '/__stub/requests'))])
        const failed = steps.find(step => step.status === 'rejected')
        if (failed) throw failed.reason

        const classpath = [join(RUN, 'classpath'), join(RUN, 'classpath/app/radio-paradise-tracker-1.0.0.jar')].join(':')
        background('app', 'java', ['-cp', classpath, 'com.radioparadise.tracker.RadioParadiseTrackerApplication',
            '--server.port=' + PORT, '--server.address=127.0.0.1',
            '--spring.datasource.url=jdbc:postgresql://127.0.0.1:' + steps[0].value + '/run',
            '--spring.datasource.username=run', '--spring.datasource.password=run',
            '--radioparadise.api.base-url=' + STUB, '--musicbrainz.api.base-url=' + STUB, '--lrclib.api.base-url=' + STUB,
            '--radioparadise.scheduler.fixed-delay=1000'], cleanEnv())
        // Watch the rows, not /api/songs/current: polling that caches its first, empty answer for 30 seconds.
        const { app } = readState()
        const outcome = await until('the collector to record all three mixes. See target/run/app.log', 60, () =>
            !isOurs(app) ? 'exited' : query('SELECT count(*) FROM playback_event') === '3' && 'ready')
        if (outcome === 'exited') throw new Error('The app exited while starting. See target/run/app.log')
        psql(['-v', 'covers=' + COVERS], readFileSync(join(dirname(SELF), 'seed.sql'), 'utf8'))
    } catch (error) {
        await down()
        throw error
    }
    console.log('app   ' + APP + '\nstub  ' + STUB + '\nlogs  target/run/app.log')
}

function isOurs(pid) {
    // Never signal a reused PID.
    try {
        const command = run('ps', ['-o', 'command=', '-p', String(pid)], { stdio: 'pipe' })
        return command.includes(RUN) || command.includes(SELF)
    } catch { return false }
}

async function stop(pid) {
    if (!isOurs(pid)) return
    process.kill(pid)
    // A collector blocked on the database can outlast this; the data is disposable, so do not wait for it.
    await until('process ' + pid + ' to exit', 8, () => !isOurs(pid)).catch(() => process.kill(pid, 'SIGKILL'))
}

async function down() {
    const { app, stub, container } = readState()
    await Promise.all([app, stub].filter(Boolean).map(stop))
    if (container) try {
        run('docker', ['rm', '-f', container], { stdio: 'pipe' })
    } catch (error) {
        // Keep the state unless the container is really gone, so a later down() can still find it.
        if (!/No such container/.test(error.stderr)) throw new Error('Could not remove container ' + container + '\n' + error.stderr)
    }
    rmSync(STATE, { force: true })
}

// ---- driving ----

async function api(path) {
    const response = await fetch(APP + path)
    if (!response.ok) throw new Error(path + ' returned ' + response.status + ': ' + await response.text())
    return response.json()
}

function psql(args, input) {
    const { container } = readState()
    if (!container) throw new Error('Not running. Start it with: up')
    return run('docker', ['exec', '-i', container, 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'run', '-d', 'run', ...args],
        { input, stdio: 'pipe' })
}

const query = sql => psql(['-At', '-c', sql]).trim()

/** Changes what a mix is playing and waits until the API serves it. Allow a minute: see the caches in SKILL.md. */
async function play(chan, title, artist = 'Stub Artist', album = 'Stub Album') {
    if (!(chan in MIXES) || !title) throw new Error('Usage: play <0|1|2> <title> [artist] [album]')
    await fetch(STUB + '/__stub/play?' + new URLSearchParams({ chan, title, artist, album }))
    return until('"' + title + '" to go on air', 75, async () =>
        (await api('/api/songs/current')).find(song => song.channel === chan && song.title === title))
}

async function withPage(viewport, action) {
    const { chromium } = createRequire(join(ROOT, 'frontend/package.json'))('@playwright/test')
    const browser = await chromium.launch()
    const problems = []
    try {
        const page = await browser.newPage({ baseURL: APP, viewport, reducedMotion: 'reduce' })
        page.on('pageerror', error => problems.push('page error: ' + error.message))
        page.on('console', message => message.type() === 'error' && problems.push('console: ' + message.text()))
        await page.route(url => !['127.0.0.1', 'localhost'].includes(url.hostname), route => {
            problems.push('blocked external request: ' + route.request().url())
            return route.abort()
        })
        const shot = async (name, options) => {
            const path = join(SHOTS, name + '.png')
            await page.evaluate(() => document.fonts.ready)
            await page.screenshot({ path, animations: 'disabled', ...options })
            console.log(path)
        }
        await action(page, shot)
    } finally {
        await browser.close()
    }
    if (problems.length) throw new Error(problems.join('\n'))
}

async function shoot(path = '/', name = 'page', size = '1280x900') {
    const [width, height] = size.split('x').map(Number)
    await withPage({ width, height }, async (page, shot) => {
        await page.goto(path)
        await page.waitForLoadState('networkidle')
        await shot(name)
    })
}

async function browse() {
    const script = readFileSync(0, 'utf8')
    const { expect } = createRequire(join(ROOT, 'frontend/package.json'))('@playwright/test')
    const AsyncFunction = (async () => {}).constructor
    await withPage({ width: 1280, height: 900 }, (page, shot) =>
        new AsyncFunction('page', 'shot', 'expect', 'play', 'api', script)(page, shot, expect, play, api))
}

async function collectorFailures(chan) {
    const metrics = await (await fetch(APP + '/actuator/prometheus')).text()
    return Number(metrics.match(new RegExp('collector_polls_total\\{channel="' + chan + '",outcome="failure"\\} (\\S+)'))[1])
}

/** A provider outage must be counted as failed polls without recording or losing a play. */
async function checkOutage(chan) {
    const plays = () => query("SELECT count(*) FROM playback_event WHERE channel = '" + chan + "'")
    const before = { failures: await collectorFailures(chan), plays: plays() }
    await fetch(STUB + '/__stub/outage?chan=' + chan)
    try {
        await until('a failed poll on ' + MIXES[chan], 45, async () => await collectorFailures(chan) > before.failures)
        if (plays() !== before.plays) throw new Error('An outage on ' + MIXES[chan] + ' changed its recorded plays')
        console.log('ok  an outage counts failed polls and records no play')
    } finally {
        await fetch(STUB + '/__stub/outage')
    }
}

async function smoke() {
    // Both wait on the app's 30-second provider cache, on different mixes, so run them together.
    const results = await Promise.allSettled([checkSongJourney('1'), checkOutage('2')])
    const failures = results.filter(result => result.status === 'rejected').map(result => result.reason.message)
    if (failures.length) throw new Error(failures.join('\n\n'))
}

async function checkSongJourney(chan) {
    const { expect } = createRequire(join(ROOT, 'frontend/package.json'))('@playwright/test')
    const title = 'Smoke ' + Date.now()
    await withPage({ width: 1280, height: 900 }, async (page, shot) => {
        await page.goto('/')
        const headline = page.getByRole('heading', { level: 1 })
        await expect(headline.getByRole('button')).toHaveCount(3)
        await expect(page.getByRole('list', { name: /Last 45 minutes/ })).toHaveCount(3)

        const song = await play(chan, title)
        // Returning to the tab makes the page refresh now rather than on its next 30-second tick.
        await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
        await expect(headline).toContainText(title)
        await shot('smoke-on-air')
        console.log('ok  a new song reached the open page')

        await headline.getByRole('button', { name: title }).click()
        const dialog = page.getByRole('dialog', { name: title })
        await expect(dialog.getByRole('link', { name: /Open on Radio Paradise/ })).toBeVisible({ timeout: 15000 })
        await expect(dialog).toContainText('ISRC ZZRPT2600001')
        await expect(page).toHaveURL(new RegExp('/song/' + song.id))
        await shot('smoke-details')
        console.log('ok  details came from the stub providers')

        await page.goto('/#/records?tab=plays')
        await page.getByRole('searchbox').fill(title)
        await page.getByRole('button', { name: 'Search', exact: true }).click()
        await expect(page.getByText('1–1 of 1 plays')).toBeVisible()
        await shot('smoke-history')
        console.log('ok  playback history has exactly one play')
    })
    const plays = query("SELECT s.play_count, count(p.id) FROM song s JOIN playback_event p ON p.song_id = s.id WHERE s.title = '" + title + "' GROUP BY s.id")
    if (plays !== '1|1') throw new Error('Expected one committed play, got ' + plays)
    console.log('ok  counter and event committed together')
}

const commands = {
    up, down, smoke, browse, 'serve-stub': serveStub,
    play: async () => console.log(await play(...args)),
    shot: () => shoot(...args),
    sql: () => process.stdout.write(psql(['-c', args[0]]))
}
if (!commands[command]) {
    console.error('Usage: driver.mjs up | down | smoke | shot <path> [name] [WxH] | browse < script | play <chan> <title> [artist] [album] | sql <query>')
    process.exit(2)
}
try {
    await commands[command]()
} catch (error) {
    console.error(error.message)
    process.exitCode = 1
}
