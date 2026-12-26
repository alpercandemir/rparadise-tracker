export const SITE_TITLE = 'Radio Paradise Tracker'

// The server serves the app at /song/{id} with that song's link preview; the hash keeps the page behind it.
export function songPath(id, hash = '') {
    return `/song/${id}${hash}`
}

export function linkedSongId(pathname) {
    const match = /^\/song\/([1-9][0-9]{0,14})$/.exec(pathname)
    return match ? Number(match[1]) : null
}

// The song an address points to. A song opened in this tab is kept in the history entry,
// so Back, Forward and reload show the same statistics; a shared link only carries the ID.
export function songFromHistory(pathname, state) {
    const id = linkedSongId(pathname)
    if (id === null) return null
    return state?.song?.id === id ? state.song : { id, linked: true }
}

export function songTitle(song) {
    return song?.title ? `${song.title} by ${song.artist} · ${SITE_TITLE}` : SITE_TITLE
}
