<template>
  <Teleport to="body">
    <dialog ref="dialog" class="song-dialog" aria-labelledby="song-detail-title" :style="{ '--tone': tone }"
      @cancel.prevent="$emit('close')" @click="onBackdropClick">
      <div class="detail-bar">
        <p class="kicker">Song details</p>
        <button type="button" class="close-button" autofocus aria-label="Close song details" @click="$emit('close')">Close <span aria-hidden="true">✕</span></button>
      </div>
      <div class="detail-scroll">
        <div class="overview">
          <AlbumArtwork :src="track.coverUrl" :album="track.album" class="large-cover" />
          <div class="summary">
            <p class="mix-line"><span v-if="!isUnified" class="live-dot" aria-hidden="true"></span>{{ isUnified ? 'All three mixes · combined statistics' : CHANNELS[track.channel]?.name || track.channel }}</p>
            <h2 id="song-detail-title">{{ track.title }}</h2>
            <p class="artist">{{ track.artist }}</p>
            <p class="album">{{ [track.album, track.year, details?.durationSeconds ? duration(details.durationSeconds) : null].filter(Boolean).join(' · ') }}</p>
            <dl class="facts">
              <div><dt>Plays</dt><dd>{{ track.playCount?.toLocaleString('en-US') ?? '—' }}</dd></div>
              <div><dt>First heard</dt><dd><time :datetime="track.firstPlayed" :title="localTime(track.firstPlayed)">{{ heard(track.firstPlayed) }}</time></dd></div>
              <div><dt>Last heard</dt><dd><time :datetime="track.lastPlayed" :title="localTime(track.lastPlayed)">{{ heard(track.lastPlayed) }}</time></dd></div>
              <div v-if="interval"><dt>Comes round</dt><dd>{{ interval }}</dd></div>
            </dl>
            <nav class="listening-links" aria-label="Find this recording on music services">
              <a v-for="link in links" :key="link.provider" :href="link.url" :target="link.target" rel="noopener noreferrer">
                <img :src="serviceIcons[link.provider]" alt="" aria-hidden="true" />{{ link.label }}
              </a>
            </nav>
            <p v-if="details?.recordingLinks?.isrc" class="recording-isrc">ISRC {{ details.recordingLinks.isrc }}</p>
          </div>
        </div>
        <section class="lyrics-section" aria-labelledby="lyrics-title" :aria-busy="loading">
          <div class="lyrics-heading">
            <h3 id="lyrics-title">Lyrics</h3>
            <a v-if="lyricSource && (details?.lyrics || details?.lyricsStatus === 'instrumental')" :href="lyricSource.url" target="_blank" rel="noopener noreferrer">Source: {{ lyricSource.label }} <span aria-hidden="true">↗</span></a>
          </div>
          <p v-if="loading" class="status" role="status">Finding song details…</p>
          <div v-else-if="error" class="status" role="alert">
            <p>{{ error }}</p><button type="button" class="retry-button" @click="loadDetails">Try again</button>
          </div>
          <p v-else-if="details?.lyricsStatus === 'instrumental'" class="status">Instrumental, no lyrics.</p>
          <p v-else-if="details?.lyrics" class="lyrics">{{ details.lyrics }}</p>
          <p v-else-if="details?.lyricsStatus === 'unavailable'" class="status">Lyrics are temporarily unavailable. We’ll try again later.</p>
          <p v-else class="status">No lyrics found for this recording yet.</p>
        </section>
      </div>
    </dialog>
  </Teleport>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AlbumArtwork from './AlbumArtwork.vue'
import { CHANNELS, radioParadiseAPI } from '../services/api.js'
import { formatPlayInterval, formatRecordTime } from '../services/records.js'
import { formatClock, formatShortDate } from '../services/onAir.js'
import { listeningLinks } from '../services/listeningLinks.js'
import spotifyIcon from '../assets/spotify.svg'
import youtubeMusicIcon from '../assets/youtube-music.svg'
import { lyricsSource } from '../services/lyrics.js'

const props = defineProps({ song: { type: Object, required: true } })
const emit = defineEmits(['close'])
const dialog = ref(null)
const details = ref(null)
const isUnified = computed(() => !props.song.channel)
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
const lyricSource = computed(() => lyricsSource(details.value?.lyricsSource))
const loading = ref(true)
const error = ref('')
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
  try { details.value = await radioParadiseAPI.getSongDetails(props.song.id, controller.signal) }
  catch (failure) {
    if (failure.code !== 'ERR_CANCELED') error.value = failure.response?.status === 404
      ? 'This song could not be found.' : 'Could not load song details. Please try again.'
  } finally { loading.value = false }
}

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
  dialog.value?.close()
  document.body.style.overflow = previousOverflow
})
</script>

<style scoped>
.song-dialog { position: fixed; margin: auto; width: min(1040px, calc(100% - 2rem)); max-height: 92dvh; padding: 0; overflow: hidden; border: 1px solid var(--line-strong); border-radius: 0; color: var(--ink); background: var(--ground); color-scheme: dark; box-shadow: 0 32px 120px #000a; --artwork-radius: 0; --artwork-bg: #1d1c19; --artwork-fallback-bg: #1d1c19; --artwork-fallback-ink: var(--muted); }
.song-dialog[open] { display: flex; flex-direction: column; animation: rise .4s cubic-bezier(.2, .7, .2, 1) both; }
.song-dialog::backdrop { background: rgba(10, 10, 9, .82); backdrop-filter: blur(4px); }
.detail-bar { flex: none; display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 10px 12px 10px 28px; border-bottom: 1px solid var(--line); }
.close-button { display: inline-flex; align-items: center; gap: 10px; min-height: 44px; padding: 0 16px; border: 1px solid var(--line-strong); background: none; color: var(--ink); font-size: 15px; font-weight: 500; cursor: pointer; }
.close-button:hover { border-color: var(--ink); }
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
.lyrics-section { margin-top: 48px; padding-top: 28px; border-top: 1px solid var(--line); }
.lyrics-heading { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px 16px; }
h3 { font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: 40px; line-height: 1; }
.lyrics-heading a { font-size: 14px; color: var(--muted); }
.lyrics-heading a:hover { color: var(--ink); }
.lyrics { max-width: 62ch; margin-top: 24px; font-size: 17px; line-height: 1.75; white-space: pre-wrap; overflow-wrap: anywhere; }
.status { padding: 24px 0 0; line-height: 1.6; color: var(--muted); }
.retry-button { min-height: 44px; margin-top: 12px; padding: 0 16px; border: 1px solid var(--line-strong); background: none; color: var(--ink); cursor: pointer; }
@media (max-width: 720px) {
  .song-dialog { width: calc(100% - 1rem); max-height: 96dvh; }
  .detail-bar { padding-left: 16px; }
  .detail-scroll { padding: 20px 16px 32px; }
  .overview { grid-template-columns: 1fr; gap: 24px; }
  .large-cover { max-width: 360px; }
}
</style>
