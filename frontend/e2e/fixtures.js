import { test as base, expect } from '@playwright/test'

export { expect }

// Sunday evening in New York, already Monday in UTC.
const now = new Date('2026-11-02T04:30:00Z')
const minutesAgo = minutes => new Date(now.getTime() - minutes * 60000).toISOString()

const main = {
    id: 11, channel: '0', title: 'Drift', artist: 'The Pines', album: 'North', year: '1996',
    coverUrl: '/art/cover.svg', firstPlayed: '2026-10-12T10:00:00Z', lastPlayed: minutesAgo(3), playCount: 12
}
const mellow = {
    ...main, id: 22, channel: '1', title: 'Still', artist: 'Slow Duo', album: 'Amber',
    coverUrl: '/art/broken.png', lastPlayed: minutesAgo(4), playCount: 8
}
const rock = {
    ...main, id: 33, channel: '2', title: 'Orbit', artist: 'Pulse', album: 'Sky',
    coverUrl: null, lastPlayed: minutesAgo(5), playCount: 6
}
const echoes = Array.from({ length: 26 }, (_, i) => ({
    ...mellow, id: 100 + i, title: 'Echo ' + String(i + 1).padStart(2, '0'),
    coverUrl: main.coverUrl, lastPlayed: minutesAgo(10 + i * 5), playCount: 1
}))
const tracks = [main, mellow, rock, ...echoes]
const library = [{ ...main, channel: undefined, playCount: 17 }, { ...rock, channel: undefined }]
const olderSong = { ...mellow, channel: undefined, firstPlayed: '2025-12-01T16:00:00Z' }
const earlier = { ...echoes[1], lastPlayed: '2026-10-31T18:00:00Z' }

function play({ id, channel, title, artist, album, year, coverUrl, lastPlayed }, timeSource = 'observed') {
    return { id: id + 1000, songId: id, channel, title, artist, album, year, coverUrl, playedAt: lastPlayed, timeSource }
}

function records(rows, query, historyStartedAt = null) {
    const page = Number(query.get('page'))
    const size = Number(query.get('size'))
    const items = rows.slice(page * size, (page + 1) * size)
    return { items, page, size, totalElements: rows.length, totalPages: Math.ceil(rows.length / size), historyStartedAt }
}

function responseFor({ pathname, searchParams: query }, current) {
    switch (pathname) {
        case '/api/songs/dashboard':
            return { latestTracks: tracks, totalTracks: 29, tracksByChannel: { 0: 1, 1: 27, 2: 1 }, tracksByDecade: { '90s': 29 } }
        case '/api/songs/current':
            return current
        case '/api/songs/most-played':
            return [main, mellow, rock]
        case '/api/songs/library':
            return records(query.get('discovery') === '30d' ? library : [...library, olderSong], query)
        case '/api/records/tracks': {
            let rows = tracks.filter(row => !query.get('channel') || row.channel === query.get('channel'))
            if (query.get('q')) rows = rows.filter(row => row.title.includes(query.get('q')))
            if (query.get('sort') === 'title' && query.get('direction') === 'desc') rows.reverse()
            return records(rows, query)
        }
        case '/api/records/plays': {
            const plays = [...current.map(song => play(song)), play(echoes[0], 'broadcast')]
            if (!query.get('from')) plays.push(play(earlier, 'broadcast'))
            const rows = plays.filter(row => !query.get('channel') || row.channel === query.get('channel'))
            return records(rows, query, earlier.lastPlayed)
        }
    }
    const song = tracks.find(row => pathname === '/api/songs/' + row.id)
    if (song) return { song, durationSeconds: 185, radioParadiseUrl: 'https://radioparadise.com/music/song/42' }
}

// Only built assets and SPA navigations reach Vite. Nothing can fall through to its API proxy.
export const test = base.extend({
    radio: [async ({ page, context, baseURL }, use) => {
        const radio = {
            current: [main, mellow, rock],
            nextMellow: { ...echoes[2], lastPlayed: '2026-11-02T04:30:20Z' },
            requests: []
        }
        const errors = []
        page.on('pageerror', error => errors.push(error.message))
        page.on('console', message => {
            if (message.type() === 'error') errors.push(message.text())
        })
        await page.clock.install({ time: new Date(minutesAgo(1)) })
        await page.clock.pauseAt(now)
        await context.route('**/*', async route => {
            const request = route.request()
            const url = new URL(request.url())
            const path = url.pathname
            if (url.origin === baseURL && request.method() === 'GET') {
                if (path === '/' || path === '/favicon.svg' || path.startsWith('/assets/') || /^\/song\/\d+$/.test(path)) {
                    return route.continue()
                }
                if (path === '/art/cover.svg') {
                    return route.fulfill({
                        contentType: 'image/svg+xml',
                        body: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="#49356b"/><circle cx="40" cy="40" r="27" fill="#cdaf9b"/></svg>'
                    })
                }
                // A decode failure exercises the image error handler without an HTTP console error.
                if (path === '/art/broken.png') return route.fulfill({ contentType: 'image/png', body: 'broken' })
                if (path.startsWith('/api/')) {
                    radio.requests.push(url)
                    const json = responseFor(url, radio.current)
                    if (json) return route.fulfill({ json })
                }
            }
            errors.push('Unexpected request: ' + request.method() + ' ' + url)
            await route.abort()
        })
        await use(radio)
        expect(errors, 'Browser errors and unexpected network requests').toEqual([])
    }, { auto: true }]
})

export async function capture(page, name) {
    await page.evaluate(async () => {
        await document.fonts.ready
        const images = Array.from(document.images).filter(image => image.getClientRects().length)
        for (const image of images) {
            image.scrollIntoView({ block: 'center' })
            await image.decode().catch(() => {}) // A failed image must be replaced by AlbumArtwork.
        }
        window.scrollTo(0, 0)
    })
    await expect.poll(() => page.locator('img:visible').evaluateAll(images =>
        images.every(image => image.complete && image.naturalWidth > 0)
    )).toBe(true)
    const body = await page.screenshot({ fullPage: true, animations: 'disabled' })
    await test.info().attach(name, { body, contentType: 'image/png' })
}
