import assert from 'node:assert/strict'
import test from 'node:test'
import axios from 'axios'
import { execFileSync } from 'node:child_process'
import { parseRecordsHash, recordsHash, updateRecordsState, formatRecordTime, formatRecordParts, formatPlayInterval, pageRange } from './records.js'
import { radioParadiseAPI } from './api.js'

test('songs URL preserves browsing state and excludes channel and history filters', () => {
    const state = parseRecordsHash('#/songs?q=Muse&page=2&size=50&sort=playCount&direction=asc&channel=2&from=2026-11-01&tab=plays')
    assert.deepEqual(state, { tab: 'songs', page: 2, size: 50, sort: 'playCount', discovery: '', direction: 'asc', q: 'Muse', channel: '', from: '', to: '' })
    assert.ok(recordsHash(state).startsWith('#/songs?'))
    assert.deepEqual(parseRecordsHash(recordsHash(state)), state)
    assert.equal(parseRecordsHash('#/songs?sort=channel').sort, 'lastPlayed')
    assert.equal(parseRecordsHash('#/songs?q=Sade').sort, 'relevance')
    const searched = updateRecordsState(state, { q: 'Pink Floyd' })
    assert.equal(searched.page, 0)
    assert.equal(searched.sort, 'relevance')
    assert.equal(updateRecordsState(searched, { sort: 'playCount', direction: 'desc' }).sort, 'playCount')
    assert.equal(updateRecordsState(searched, { q: '' }).sort, 'lastPlayed')
})

test('records URL preserves filters, ordering, and page across refresh', () => {
    const state = parseRecordsHash('#/records?tab=plays&page=2&size=50&sort=artist&direction=asc&q=King%20Buffalo&channel=2&from=2026-11-01&to=2026-11-02')
    assert.deepEqual(state, { tab: 'plays', page: 2, size: 50, sort: 'artist', discovery: '', direction: 'asc', q: 'King Buffalo', channel: '2', from: '2026-11-01', to: '2026-11-02' })
    assert.deepEqual(parseRecordsHash(recordsHash(state)), state)
})

test('unsupported URL values get safe defaults', () => {
    const state = parseRecordsHash('#/records?tab=unknown&page=-1&size=999&sort=bad&direction=sideways&channel=9')
    assert.equal(state.tab, 'tracks')
    assert.equal(state.page, 0)
    assert.equal(state.size, 25)
    assert.equal(state.sort, 'lastPlayed')
    assert.equal(state.direction, 'desc')
    assert.equal(state.channel, '')
})

test('discoveries survive search, sorting, paging and URL round trips', () => {
    const state = parseRecordsHash('#/songs?discovery=30d')
    assert.equal(state.discovery, '30d')
    assert.equal(state.sort, 'firstPlayed')
    assert.equal(state.direction, 'desc')
    const filtered = updateRecordsState(state, { q: 'Muse', sort: 'playCount' })
    const paged = updateRecordsState(filtered, { page: 2 })
    assert.deepEqual(parseRecordsHash(recordsHash(paged)), paged)
    assert.equal(paged.discovery, '30d')
    assert.equal(updateRecordsState(paged, { discovery: '' }).page, 0)
    assert.equal(updateRecordsState(paged, { tab: 'plays' }).discovery, '')
    assert.equal(parseRecordsHash('#/records?discovery=30d').discovery, '')
    assert.equal(parseRecordsHash('#/songs?discovery=7d').discovery, '')
})

test('filter and sort changes reset pagination; tabs reset incompatible sorting and dates', () => {
    const state = parseRecordsHash('#/records?tab=plays&page=8&sort=playedAt&from=2026-11-01')
    assert.equal(updateRecordsState(state, { q: 'Muse' }).page, 0)
    assert.equal(updateRecordsState(state, { q: 'Muse' }).sort, 'playedAt')
    assert.equal(updateRecordsState(state, { sort: 'artist', direction: 'asc' }).page, 0)
    assert.equal(updateRecordsState(state, { page: 3 }).page, 3)
    const tracks = updateRecordsState(state, { tab: 'tracks' })
    assert.equal(tracks.sort, 'lastPlayed')
    assert.equal(tracks.from, '')
    assert.equal(tracks.page, 0)
    const searchedTracks = updateRecordsState(tracks, { q: 'Sade' })
    assert.equal(searchedTracks.sort, 'relevance')
    assert.equal(parseRecordsHash('#/records?tab=tracks&q=Sade').sort, 'relevance')
    assert.equal(updateRecordsState(searchedTracks, { q: '' }).sort, 'lastPlayed')
})

test('timestamps convert absolute instants to the requested zone including day rollover', () => {
    assert.equal(formatRecordTime('2026-10-31T21:05:07Z', 'Europe/Istanbul'), '01.11.2026 00:05:07')
    assert.equal(formatRecordTime('2026-11-01T12:00:00+03:00', 'UTC'), '01.11.2026 09:00:00')
    assert.equal(formatRecordTime('2026-10-31T21:05:07Z', 'Asia/Tokyo'), '01.11.2026 06:05:07')
    assert.equal(formatRecordTime('2026-10-31T21:05:07Z', 'America/New_York'), '31.10.2026 17:05:07')
    assert.equal(formatRecordTime(null), '—')
    assert.equal(formatRecordTime('not-a-date'), '—')
})

test('formatting follows the browser runtime timezone by default', () => {
    const moduleUrl = new URL('./records.js', import.meta.url).href
    for (const [zone, expected] of [
        ['UTC', '31.10.2026 21:05:07'],
        ['America/New_York', '31.10.2026 17:05:07'],
        ['Asia/Tokyo', '01.11.2026 06:05:07']
    ]) {
        const result = execFileSync(process.execPath, ['--input-type=module', '-e',
            `import {formatRecordTime} from ${JSON.stringify(moduleUrl)}; process.stdout.write(formatRecordTime('2026-10-31T21:05:07Z'))`
        ], { env: { ...process.env, TZ: zone }, encoding: 'utf8' })
        assert.equal(result, expected, zone)
    }
})

test('local formatting applies daylight saving for the date being shown', () => {
    assert.equal(formatRecordTime('2026-03-08T06:59:59Z', 'America/New_York'), '08.03.2026 01:59:59')
    assert.equal(formatRecordTime('2026-03-08T07:00:00Z', 'America/New_York'), '08.03.2026 03:00:00')
})

test('empty and final pages have honest ranges', () => {
    assert.equal(pageRange({ page: 0, size: 25, totalElements: 0, items: [] }), '0 of 0')
    assert.equal(pageRange({ page: 2, size: 25, totalElements: 53, items: [{}, {}, {}] }), '51–53 of 53')
    assert.equal(pageRange({ page: 9, size: 25, totalElements: 53, items: [] }), '0 of 53')
    assert.equal(pageRange({ page: 40, size: 25, totalElements: 1329814, items: [{}, {}] }), '1,001–1,002 of 1,329,814')
})

test('table times split into a local time and date', () => {
    assert.deepEqual(formatRecordParts('2026-10-31T21:05:07Z', 'Europe/Istanbul'), { time: '00:05:07', date: '01 Nov 2026' })
    assert.deepEqual(formatRecordParts('2026-10-31T21:05:07Z', 'America/New_York'), { time: '17:05:07', date: '31 Oct 2026' })
    assert.equal(formatRecordParts(null), null)
    assert.equal(formatRecordParts('not-a-date'), null)
})

test('play interval averages the gaps between first and last play', () => {
    assert.equal(formatPlayInterval('2026-06-02T10:00:00Z', '2026-12-13T14:40:00Z', 61), 'every 3.2 days')
    assert.equal(formatPlayInterval('2026-12-01T00:00:00Z', '2026-12-02T00:00:00Z', 3), 'every 12 hours')
    assert.equal(formatPlayInterval('2025-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 2), 'every 365 days')
    assert.equal(formatPlayInterval('2026-12-01T00:00:00Z', '2026-12-01T00:30:00Z', 4), 'more than once an hour')
    assert.equal(formatPlayInterval('2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 1), null)
    assert.equal(formatPlayInterval(null, '2026-12-01T00:00:00Z', 5), null)
})

test('API requests the right paginated endpoint and passes cancellation and filters', async () => {
    const original = axios.defaults.adapter
    const signal = new AbortController().signal
    const calls = []
    axios.defaults.adapter = async config => {
        calls.push(config)
        return { data: { items: [], totalElements: 0 }, status: 200, statusText: 'OK', headers: {}, config }
    }
    try {
        await radioParadiseAPI.getRecordsPage('plays', { page: 3, size: 50, channel: '1' }, signal)
        await radioParadiseAPI.getRecordsPage('tracks', { sort: 'playCount', direction: 'desc' }, signal)
        await radioParadiseAPI.getRecordsPage('songs', { page: 2, q: 'Muse' }, signal)
        assert.equal(calls[0].url, '/api/records/plays')
        assert.deepEqual(calls[0].params, { page: 3, size: 50, channel: '1' })
        assert.equal(calls[0].signal, signal)
        assert.equal(calls[1].url, '/api/records/tracks')
        assert.equal(calls[2].url, '/api/songs/library')
        assert.deepEqual(calls[2].params, { page: 2, q: 'Muse' })
        assert.equal(calls[2].signal, signal)
    } finally {
        axios.defaults.adapter = original
    }
})
