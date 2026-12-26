import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { linkedSongId, songFromHistory, songPath, songTitle } from './songLinks.js'

test('a song address round-trips and keeps the page behind it in the hash', () => {
    assert.equal(songPath(42), '/song/42')
    assert.equal(songPath(42, '#/records?tab=plays&page=3'), '/song/42#/records?tab=plays&page=3')
    assert.equal(linkedSongId('/song/42'), 42)
})

test('other addresses do not open a song', () => {
    for (const path of ['/', '/song/', '/song/0', '/song/abc', '/song/42/', '/song/42/extra', `/song/${'9'.repeat(16)}`]) {
        assert.equal(linkedSongId(path), null)
        assert.equal(songFromHistory(path, { song: { id: 42 } }), null)
    }
})

test('a song opened here keeps its statistics; a shared or stale entry only has the ID', () => {
    const song = { id: 42, title: 'Jóga', playCount: 225 }
    assert.equal(songFromHistory('/song/42', { song }), song)
    assert.deepEqual(songFromHistory('/song/42', null), { id: 42, linked: true })
    assert.deepEqual(songFromHistory('/song/7', { song }), { id: 7, linked: true })
})

test('the tab title names the song once it is known', () => {
    assert.equal(songTitle({ title: 'Jóga', artist: 'Björk' }), 'Jóga by Björk · Radio Paradise Tracker')
    assert.equal(songTitle({ id: 42, linked: true }), 'Radio Paradise Tracker')
})

// SongPageController replaces everything between these markers.
test('index.html keeps its title and default preview inside the markers the server replaces', () => {
    const page = readFileSync(new URL('../../index.html', import.meta.url), 'utf8')
    const preview = page.split('<!-- link-preview:start -->')[1].split('<!-- link-preview:end -->')[0]
    for (const tag of ['<title>', 'name="description"', 'og:title', 'og:description']) {
        assert.ok(preview.includes(tag), tag)
        assert.equal(page.split(tag).length, 2, `${tag} appears once`)
    }
})
