import { LIVE_STALE_THRESHOLD_MS } from './liveStatus.js'
import { getClientTimeZone } from './records.js'

export const GUIDE_WINDOW_MINUTES = 45
export const GUIDE_PX_PER_MINUTE = 18
export const GUIDE_PLAYS_PER_CHANNEL = 25

const MINUTE_MS = 60 * 1000
const numberWords = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten']
const formatters = new Map()

function formatter(key, timeZone, options) {
    const cacheKey = `${key}|${timeZone}`
    if (!formatters.has(cacheKey)) {
        formatters.set(cacheKey, new Intl.DateTimeFormat('en-GB', { timeZone, ...options }))
    }
    return formatters.get(cacheKey)
}

function toMs(value) {
    return typeof value === 'number' ? value : Date.parse(value)
}

function parts(value, timeZone) {
    const clock = formatter('parts', timeZone, { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
    return Object.fromEntries(clock.formatToParts(new Date(toMs(value))).map(part => [part.type, part.value]))
}

export function formatClock(value, timeZone = getClientTimeZone()) {
    const ms = toMs(value)
    if (!Number.isFinite(ms)) return '—'
    const { hour, minute } = parts(ms, timeZone)
    return `${hour}:${minute}`
}

export function formatOnAirDate(value, timeZone = getClientTimeZone()) {
    const ms = toMs(value)
    if (!Number.isFinite(ms)) return ''
    const day = formatter('day', timeZone, { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date(ms))
    return `${day}, ${formatClock(ms, timeZone)}`
}

export function formatShortDate(value, timeZone = getClientTimeZone()) {
    const ms = toMs(value)
    if (!Number.isFinite(ms)) return '—'
    return formatter('short', timeZone, { day: '2-digit', month: 'short', year: 'numeric' }).format(new Date(ms))
}

export function formatPlayingFor(startedAt, now) {
    const minutes = Math.floor((toMs(now) - toMs(startedAt)) / MINUTE_MS)
    if (!Number.isFinite(minutes) || minutes < 1) return 'Just started'
    return `Playing for ${minutes} min`
}

// The latest observed song per channel; channel values may be IDs or legacy channel names.
export function latestByChannel(songs, channels) {
    const latest = {}
    for (const [id, channel] of Object.entries(channels)) {
        latest[id] = (songs || [])
            .filter(song => song.channel === id || song.channel === channel.name)
            .reduce((best, song) => !best || toMs(song.lastPlayed) > toMs(best.lastPlayed) ? song : best, null)
    }
    return latest
}

// One row per play, newest first. Each play runs until the next one starts; the newest runs until now.
// Heights are proportional to duration so rows line up across channels on a shared time axis.
export function buildChannelLog(plays, now, options = {}) {
    const windowMinutes = options.windowMinutes ?? GUIDE_WINDOW_MINUTES
    const pxPerMinute = options.pxPerMinute ?? GUIDE_PX_PER_MINUTE
    const nowMs = toMs(now)
    const windowStart = nowMs - windowMinutes * MINUTE_MS
    const sorted = (plays || [])
        .filter(play => Number.isFinite(toMs(play.playedAt)))
        .sort((a, b) => toMs(b.playedAt) - toMs(a.playedAt))

    const rows = []
    let end = nowMs
    for (const play of sorted) {
        if (end <= windowStart) break
        const start = Math.min(toMs(play.playedAt), end)
        const height = (end - start) / MINUTE_MS * pxPerMinute
        const first = rows.length === 0
        if (height >= 1 || first) {
            rows.push({
                key: play.id ?? `${play.songId}-${play.playedAt}`,
                play,
                startMs: start,
                endMs: end,
                height: Math.max(height, first ? 24 : 0),
                variant: height >= 60 ? 'full' : height >= 40 ? 'compact' : 'line',
                onAir: first && nowMs - start <= LIVE_STALE_THRESHOLD_MS
            })
        }
        end = start
    }
    return rows
}

// Clock labels every `stepMinutes`, measured down from `now` (top = 0).
export function guideMarks(now, timeZone = getClientTimeZone(), options = {}) {
    const windowMinutes = options.windowMinutes ?? GUIDE_WINDOW_MINUTES
    const pxPerMinute = options.pxPerMinute ?? GUIDE_PX_PER_MINUTE
    const stepMinutes = options.stepMinutes ?? 10
    const nowMs = toMs(now)
    const { minute, second } = parts(nowMs, timeZone)
    const past = (Number(minute) % stepMinutes) * MINUTE_MS + Number(second) * 1000 + (nowMs % 1000)
    const marks = []
    for (let at = nowMs - past; nowMs - at <= windowMinutes * MINUTE_MS; at -= stepMinutes * MINUTE_MS) {
        marks.push({ label: formatClock(at, timeZone), top: (nowMs - at) / MINUTE_MS * pxPerMinute })
    }
    return marks
}

// Ends a sentence without doubling the mark in names such as "RockIt!".
export function endSentence(text) {
    return /[.!?]$/.test(text) ? text : `${text}.`
}

function countWord(count) {
    return numberWords[count] ?? String(count)
}

// A sentence explaining the most-played chart, or null when no channel dominates it.
export function rotationInsight(mostPlayed, tracksByChannel, playsByChannel, channels, formatNumber = n => n.toLocaleString('en-US')) {
    const top = (mostPlayed || []).slice(0, 10)
    if (top.length < 3) return null
    const counts = {}
    for (const song of top) counts[song.channel] = (counts[song.channel] ?? 0) + 1
    const [dominant, count] = Object.entries(counts).sort((a, b) => b[1] - a[1])[0]
    const channel = channels[dominant]
    if (!channel || count <= top.length / 2) return null

    const share = count === top.length ? 'All' : countWord(count).replace(/^./, letter => letter.toUpperCase())
    const lead = endSentence(`${share} ${count === top.length ? countWord(top.length) : `of the ${countWord(top.length)}`} are from ${channel.phrase}`)

    const rates = Object.keys(channels)
        .filter(id => tracksByChannel?.[id] > 0 && Number.isFinite(playsByChannel?.[id]))
        .map(id => ({ id, tracks: tracksByChannel[id], rate: Math.round(playsByChannel[id] / tracksByChannel[id]) }))
    if (rates.length !== Object.keys(channels).length) return lead

    const mine = rates.find(entry => entry.id === dominant)
    const others = rates.filter(entry => entry.id !== dominant).sort((a, b) => b.rate - a.rate)
    if (others.some(entry => entry.rate >= mine.rate)) return lead

    const against = others.map(entry => `${formatNumber(entry.rate)} on ${channels[entry.id].short ?? channels[entry.id].name}`).join(' and ')
    const smallest = others.every(entry => entry.tracks > mine.tracks)
    const reason = smallest
        ? `It has the smallest catalogue, ${formatNumber(mine.tracks)} tracks, so each one comes round more often`
        : 'Its tracks come round more often'
    return endSentence(`${lead} ${reason}: about ${formatNumber(mine.rate)} plays per track, against ${against}`)
}
