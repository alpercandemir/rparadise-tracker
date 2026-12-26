import assert from 'node:assert/strict'
import test from 'node:test'
import { CHANNELS } from './api.js'
import {
    buildChannelLog, endSentence, formatClock, formatOnAirDate, formatPlayingFor, guideMarks, latestByChannel, rotationInsight
} from './onAir.js'

const NOW = Date.parse('2026-12-13T11:43:30Z')
const play = (id, playedAt) => ({ id, songId: id * 10, playedAt, title: `Song ${id}`, artist: 'Artist' })

test('sizes each play by how long it ran and marks the newest live play as on air', () => {
    const rows = buildChannelLog([
        play(1, '2026-12-13T11:40:00Z'),
        play(2, '2026-12-13T11:34:17Z'),
        play(3, '2026-12-13T11:30:39Z')
    ], NOW)

    assert.equal(rows.length, 3)
    assert.equal(rows[0].onAir, true)
    assert.equal(rows[0].height, 63)
    assert.equal(rows[0].variant, 'full')
    assert.equal(rows[1].onAir, false)
    assert.equal(rows[1].height.toFixed(1), '102.9')
    assert.equal(rows[2].height.toFixed(1), '65.4')
    assert.equal(rows[2].endMs, Date.parse('2026-12-13T11:34:17Z'))
})

test('stops at the first play that reaches past the 45-minute window', () => {
    const rows = buildChannelLog([
        play(1, '2026-12-13T11:20:00Z'),
        play(2, '2026-12-13T10:57:56Z'),
        play(3, '2026-12-13T10:54:00Z')
    ], NOW)

    assert.deepEqual(rows.map(row => row.key), [1, 2])
})

test('sorts plays, skips invalid timestamps and drops zero-length duplicate rows', () => {
    const rows = buildChannelLog([
        play(2, '2026-12-13T11:30:00Z'),
        play(9, 'not a date'),
        play(1, '2026-12-13T11:40:00Z'),
        play(3, '2026-12-13T11:30:00Z')
    ], NOW)

    assert.deepEqual(rows.map(row => row.key), [1, 2])
})

test('picks a row layout that fits its height', () => {
    const rows = buildChannelLog([
        play(1, '2026-12-13T11:42:30Z'),
        play(2, '2026-12-13T11:40:00Z'),
        play(3, '2026-12-13T11:37:30Z'),
        play(4, '2026-12-13T11:33:00Z')
    ], NOW)

    assert.deepEqual(rows.map(row => row.variant), ['line', 'compact', 'compact', 'full'])
})

test('does not call a channel on air when its latest play is older than the live threshold', () => {
    const rows = buildChannelLog([play(1, '2026-12-13T11:20:00Z')], NOW)

    assert.equal(rows[0].onAir, false)
    assert.equal(rows[0].height, 23.5 * 18)
})

test('keeps a just-started play visible and tolerates clock skew', () => {
    const rows = buildChannelLog([play(1, '2026-12-13T11:43:45Z')], NOW)

    assert.equal(rows[0].onAir, true)
    assert.equal(rows[0].height, 24)
})

test('places clock marks every ten minutes down from now in the given timezone', () => {
    assert.deepEqual(guideMarks(NOW, 'Europe/Istanbul'), [
        { label: '14:40', top: 63 },
        { label: '14:30', top: 243 },
        { label: '14:20', top: 423 },
        { label: '14:10', top: 603 },
        { label: '14:00', top: 783 }
    ])
    assert.deepEqual(guideMarks(NOW, 'Asia/Kathmandu').slice(0, 2), [
        { label: '17:20', top: 153 },
        { label: '17:10', top: 333 }
    ])
})

test('formats clock times, playing time and the on-air date', () => {
    assert.equal(formatClock('2026-12-13T11:40:00Z', 'Europe/Istanbul'), '14:40')
    assert.equal(formatClock('not a date', 'UTC'), '—')
    assert.equal(formatPlayingFor('2026-12-13T11:40:00Z', NOW), 'Playing for 3 min')
    assert.equal(formatPlayingFor('2026-12-13T11:43:00Z', NOW), 'Just started')
    assert.equal(formatPlayingFor('2026-12-13T11:44:00Z', NOW), 'Just started')
    assert.equal(formatOnAirDate(NOW, 'Europe/Istanbul'), 'Sunday 13 December, 14:43')
})

test('finds the latest song per channel by ID or legacy channel name', () => {
    const songs = [
        { id: 1, channel: '0', lastPlayed: '2026-12-13T11:30:00Z' },
        { id: 2, channel: 'Main Mix', lastPlayed: '2026-12-13T11:40:00Z' },
        { id: 3, channel: '2', lastPlayed: '2026-12-13T11:41:00Z' }
    ]

    const latest = latestByChannel(songs, CHANNELS)

    assert.equal(latest['0'].id, 2)
    assert.equal(latest['1'], null)
    assert.equal(latest['2'].id, 3)
})

const tracks = { '0': 9916, '1': 3033, '2': 1912 }
const plays = { '0': 463297, '1': 482662, '2': 383855 }
const chart = channels => channels.map((channel, index) => ({ id: index, channel }))

test('explains a chart owned by the channel with the smallest, fastest-rotating catalogue', () => {
    assert.equal(
        rotationInsight(chart(Array(10).fill('2')), tracks, plays, CHANNELS),
        'All ten are from RockIt! It has the smallest catalogue, 1,912 tracks, so each one comes round more often: about 201 plays per track, against 159 on Mellow and 47 on Main.'
    )
})

test('describes a majority, and leaves out the reason when plays are unknown or another mix rotates faster', () => {
    const mostly = chart(['2', '2', '2', '2', '2', '2', '0', '0', '1', '1'])

    assert.equal(rotationInsight(mostly, tracks, {}, CHANNELS), 'Six of the ten are from RockIt!')
    assert.equal(
        rotationInsight(mostly, tracks, { '0': 1, '1': 9_000_000, '2': 383855 }, CHANNELS),
        'Six of the ten are from RockIt!'
    )
})

test('says nothing when no mix dominates the chart or the chart is too short', () => {
    assert.equal(rotationInsight(chart(['0', '0', '0', '1', '1', '1', '2', '2', '2', '2']), tracks, plays, CHANNELS), null)
    assert.equal(rotationInsight(chart(['2', '2']), tracks, plays, CHANNELS), null)
})

test('ends sentences once, whatever the mix is called', () => {
    assert.equal(endSentence('Heard on the Main Mix'), 'Heard on the Main Mix.')
    assert.equal(endSentence('Heard on RockIt!'), 'Heard on RockIt!')
    assert.equal(
        rotationInsight(chart(Array(10).fill('0')), { '0': 5, '1': 9, '2': 9 }, { '0': 50, '1': 9, '2': 18 }, CHANNELS),
        'All ten are from the Main Mix. It has the smallest catalogue, 5 tracks, so each one comes round more often: about 10 plays per track, against 2 on RockIt! and 1 on Mellow.'
    )
})
