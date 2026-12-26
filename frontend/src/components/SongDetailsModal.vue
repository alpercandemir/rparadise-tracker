<template>
  <Teleport to="body">
    <dialog ref="dialog" class="song-dialog" aria-labelledby="song-detail-title" :style="{ '--tone': tone }"
      @cancel.prevent="$emit('close')" @click="onBackdropClick">
      <div class="detail-bar">
        <p class="kicker">Song details</p>
        <button v-if="canCopy && track.title" type="button" class="close-button copy-button" @click="copyLink"><span aria-live="polite">{{ copied ? 'Link copied' : 'Copy link' }}</span></button>
        <button type="button" class="close-button" autofocus aria-label="Close song details" @click="$emit('close')">Close <span aria-hidden="true">✕</span></button>
      </div>
      <div class="detail-scroll">
        <div class="overview">
          <AlbumArtwork :src="track.coverUrl" :album="track.album" class="large-cover" />
          <div class="summary">
            <p class="mix-line"><span v-if="!isUnified" class="live-dot" aria-hidden="true"></span>{{ isUnified ? 'All three mixes · combined statistics' : CHANNELS[track.channel]?.name || track.channel || 'Song' }}</p>
            <h2 id="song-detail-title">{{ track.title || (loading ? 'Loading song…' : 'Song unavailable') }}</h2>
            <p class="artist">{{ track.artist }}</p>
            <p class="album">{{ [track.album, track.year, details?.durationSeconds ? duration(details.durationSeconds) : null].filter(Boolean).join(' · ') }}</p>
            <dl v-if="track.title" class="facts">
              <div><dt>Plays</dt><dd>{{ track.playCount?.toLocaleString('en-US') ?? '—' }}</dd></div>
              <div><dt>First heard</dt><dd><time :datetime="track.firstPlayed" :title="localTime(track.firstPlayed)">{{ heard(track.firstPlayed) }}</time></dd></div>
              <div><dt>Last heard</dt><dd><time :datetime="track.lastPlayed" :title="localTime(track.lastPlayed)">{{ heard(track.lastPlayed) }}</time></dd></div>
              <div v-if="interval"><dt>Comes round</dt><dd>{{ interval }}</dd></div>
            </dl>
            <nav v-if="track.title" class="listening-links" aria-label="Find this recording on music services">
              <a v-for="link in links" :key="link.provider" :href="link.url" :target="link.target" rel="noopener noreferrer">
                <img :src="serviceIcons[link.provider]" alt="" aria-hidden="true" />{{ link.label }}
              </a>
            </nav>
            <p v-if="details?.recordingLinks?.isrc" class="recording-isrc">ISRC {{ details.recordingLinks.isrc }}</p>
          </div>
        </div>
        <section class="station-section" aria-labelledby="station-title" :aria-busy="loading">
          <h3 id="station-title">On Radio Paradise</h3>
          <p v-if="loading" class="status" role="status">Finding song details…</p>
          <div v-else-if="error" class="status" role="alert">
            <p>{{ error }}</p><button v-if="!notFound" type="button" class="action" @click="loadDetails">Try again</button>
          </div>
          <template v-else-if="details?.radioParadiseUrl">
            <p class="status">Lyrics, listener ratings and comments are on the station’s own page for this song.</p>
            <a class="action" :href="details.radioParadiseUrl" target="_blank" rel="noopener">Open on Radio Paradise <span aria-hidden="true">↗</span></a>
          </template>
          <p v-else class="status">We don’t know this song’s Radio Paradise page yet. It is added the next time the song plays.</p>
        </section>
      </div>
    </dialog>
  </Teleport>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AlbumArtwork from './AlbumArtwork.vue'
import { CHANNELS, radioParadiseAPI } from '../services/api.js'
import { formatPlayInterval, formatRecordTime } from '../services/records.js'
import { formatClock, formatShortDate } from '../services/onAir.js'
import { listeningLinks } from '../services/listeningLinks.js'
import spotifyIcon from '../assets/spotify.svg'
import youtubeMusicIcon from '../assets/youtube-music.svg'
import { SITE_TITLE, songPath, songTitle } from '../services/songLinks.js'

const props = defineProps({ song: { type: Object, required: true } })
const emit = defineEmits(['close'])
const dialog = ref(null)
const details = ref(null)
// A shared link only carries an ID; its mix arrives with the details.
const isUnified = computed(() => !props.song.channel && !props.song.linked)
const track = computed(() => {
  if (!isUnified.value) return details.value?.song || props.song
  // Detail enrichment belongs to the representative track; retain library-wide statistics.
  return { ...details.value?.song, ...props.song }
})
const browser = typeof navigator === 'undefined' ? {} : {
  userAgent: navigator.userAgent,
  maxTouchPoints: navigator.maxTouchPoints
}
const links = computed(() => listeningLinks(track.value, details.value?.recordingLinks, browser))
const serviceIcons = { spotify: spotifyIcon, youtube: youtubeMusicIcon }
const loading = ref(true)
const error = ref('')
const notFound = ref(false)
const canCopy = Boolean(navigator.clipboard)
const copied = ref(false)
let copiedTimer
let controller
let previousOverflow
const localTime = value => value ? formatRecordTime(value) : '—'
const heard = value => value ? `${formatShortDate(value)} · ${formatClock(value)}` : '—'
const tone = computed(() => isUnified.value ? undefined : CHANNELS[track.value.channel]?.tone)
const interval = computed(() => formatPlayInterval(track.value.firstPlayed, track.value.lastPlayed, track.value.playCount))
const duration = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`

async function loadDetails() {
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = ''
  notFound.value = false
  try { details.value = await radioParadiseAPI.getSongDetails(props.song.id, controller.signal) }
  catch (failure) {
    if (failure.code === 'ERR_CANCELED') return
    notFound.value = failure.response?.status === 404
    error.value = notFound.value ? 'This song could not be found.' : 'Could not load song details. Please try again.'
  } finally { loading.value = false }
}

async function copyLink() {
  try { await navigator.clipboard.writeText(window.location.origin + songPath(props.song.id)) }
  catch (failure) { return console.error('Could not copy the song link:', failure) }
  copied.value = true
  clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => { copied.value = false }, 2000)
}

watch(() => songTitle(track.value), title => { document.title = title }, { immediate: true })

function onBackdropClick(event) {
  if (event.target !== dialog.value) return
  const rect = dialog.value.getBoundingClientRect()
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) emit('close')
}

onMounted(() => {
  previousOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  dialog.value.showModal()
  loadDetails()
})
onBeforeUnmount(() => {
  controller?.abort()
  clearTimeout(copiedTimer)
  document.title = SITE_TITLE
  dialog.value?.close()
  document.body.style.overflow = previousOverflow
})
</script>

<style scoped>
.song-dialog { position: fixed; margin: auto; width: min(1040px, calc(100% - 2rem)); max-height: 92dvh; padding: 0; overflow: hidden; border: 1px solid var(--line-strong); border-radius: 0; color: var(--ink); background: var(--ground); color-scheme: dark; box-shadow: 0 32px 120px #000a; --artwork-radius: 0; --artwork-bg: #1d1c19; --artwork-fallback-bg: #1d1c19; --artwork-fallback-ink: var(--muted); }
.song-dialog[open] { display: flex; flex-direction: column; animation: rise .4s cubic-bezier(.2, .7, .2, 1) both; }
.song-dialog::backdrop { background: rgba(10, 10, 9, .82); backdrop-filter: blur(4px); }
.detail-bar { flex: none; display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 10px 12px 10px 28px; border-bottom: 1px solid var(--line); }
.close-button { flex: none; display: inline-flex; align-items: center; gap: 10px; min-height: 44px; padding: 0 16px; border: 1px solid var(--line-strong); background: none; color: var(--ink); font-size: 15px; font-weight: 500; cursor: pointer; }
.close-button:hover { border-color: var(--ink); }
.copy-button { margin-left: auto; white-space: nowrap; }
.detail-scroll { min-height: 0; overflow-y: auto; padding: 32px 28px 40px; overscroll-behavior: contain; }
.overview { display: grid; grid-template-columns: minmax(220px, 400px) 1fr; gap: 40px; align-items: start; }
.large-cover { width: 100%; }
.summary { display: flex; flex-direction: column; min-width: 0; }
.mix-line { display: flex; align-items: center; gap: 10px; font-family: var(--font-mono); font-size: 12px; letter-spacing: .1em; text-transform: uppercase; color: var(--tone, var(--muted)); }
h2 { margin-top: 18px; font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: clamp(40px, 5.4vw, 72px); line-height: .9; text-transform: uppercase; overflow-wrap: anywhere; }
.artist { margin-top: 16px; font-size: 22px; font-weight: 500; }
.album { margin-top: 6px; font-size: 16px; color: var(--muted); }
.facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 20px 24px; margin-top: 32px; padding-top: 20px; border-top: 1px solid var(--line); }
.facts div { display: flex; flex-direction: column; gap: 6px; }
dt { font-family: var(--font-mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
dd { margin: 0; font-size: 16px; font-variant-numeric: tabular-nums; }
.listening-links { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 32px; }
.listening-links a { display: inline-flex; align-items: center; gap: 10px; min-height: 44px; padding: 0 16px 0 12px; border: 1px solid var(--line-strong); color: var(--ink); font-size: 15px; font-weight: 500; text-decoration: none; }
.listening-links a:hover { border-color: var(--ink); }
.listening-links img { display: block; width: 22px; height: 22px; }
.recording-isrc { margin-top: 14px; font-family: var(--font-mono); font-size: 12px; letter-spacing: .04em; color: var(--muted); overflow-wrap: anywhere; }
.station-section { margin-top: 48px; padding-top: 28px; border-top: 1px solid var(--line); }
h3 { font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: 40px; line-height: 1; }
.status { padding: 24px 0 0; line-height: 1.6; color: var(--muted); }
.action { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; margin-top: 16px; padding: 0 16px; border: 1px solid var(--line-strong); background: none; color: var(--ink); font-size: 15px; font-weight: 500; text-decoration: none; cursor: pointer; }
.action:hover { border-color: var(--ink); }
/* The song title names the window, so narrow phones give this row to the buttons. */
@media (max-width: 420px) { .detail-bar .kicker { display: none; } }
@media (max-width: 720px) {
  .song-dialog { width: calc(100% - 1rem); max-height: 96dvh; }
  .detail-bar { padding-left: 16px; }
  .detail-scroll { padding: 20px 16px 32px; }
  .overview { grid-template-columns: 1fr; gap: 24px; }
  .large-cover { max-width: 360px; }
}
</style>
