<template>
  <section class="fresh" aria-labelledby="discoveries-title" :aria-busy="loading">
    <div class="intro">
      <p class="kicker">New to the archive · last 30 days</p>
      <h2 id="discoveries-title">
        <span class="count">{{ loading || error ? '—' : page.totalElements.toLocaleString() }}</span>
        <span class="caption">songs this tracker heard for the very first time.</span>
      </h2>
      <a :href="discoveriesLink">All discoveries, newest first <span aria-hidden="true">→</span></a>
    </div>

    <p v-if="loading" class="message" role="status">Finding your latest discoveries…</p>
    <div v-else-if="error" class="message" role="alert">
      <p>Could not load new discoveries.</p>
      <button type="button" class="retry" @click="loadDiscoveries">Try again</button>
    </div>
    <div v-else-if="!page.items.length" class="message">
      <h3>No new discoveries yet</h3>
      <p>Songs will appear here when the tracker hears them for the first time.</p>
    </div>
    <ul v-else class="discovery-grid">
      <li v-for="song in page.items.slice(0, 6)" :key="song.id">
        <button type="button" class="discovery" :aria-label="`View details for ${song.title} by ${song.artist}`" @click="$emit('select-song', song)">
          <AlbumArtwork :src="song.coverUrl" :album="song.album" class="cover" loading="lazy" />
          <span class="song-title">{{ song.title }}</span>
          <span class="artist">{{ song.artist }}</span>
          <time class="discovered" :datetime="song.firstPlayed" :title="formatRecordTime(song.firstPlayed)">{{ discoveryDate(song.firstPlayed) }}</time>
        </button>
      </li>
    </ul>
  </section>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import AlbumArtwork from './AlbumArtwork.vue'
import { radioParadiseAPI } from '../services/api.js'
import { formatRecordTime } from '../services/records.js'
import { formatClock } from '../services/onAir.js'

defineEmits(['select-song'])
const discoveriesLink = '#/songs?discovery=30d&sort=firstPlayed&direction=desc'
const page = ref({ items: [], totalElements: 0 })
const loading = ref(true)
const error = ref(false)
const dateFormatter = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short' })
const discoveryDate = value => `${dateFormatter.format(new Date(value))} · ${formatClock(value)}`
let controller

async function loadDiscoveries() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = false
  try {
    const result = await radioParadiseAPI.getRecordsPage('songs', {
      discovery: '30d', sort: 'firstPlayed', direction: 'desc', page: 0, size: 25
    }, request.signal)
    if (!request.signal.aborted) page.value = result
  } catch (failure) {
    if (!request.signal.aborted) error.value = true
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

onMounted(loadDiscoveries)
onBeforeUnmount(() => controller?.abort())
</script>

<style scoped>
.fresh { display: flex; flex-wrap: wrap; gap: 40px 56px; padding: 112px 0 96px; border-bottom: 1px solid var(--line); }
.intro { flex: 1 1 260px; display: flex; flex-direction: column; align-items: flex-start; gap: 16px; }
h2 { display: flex; flex-direction: column; gap: 16px; font-weight: 400; }
.count { font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: clamp(112px, 13vw, 168px); line-height: .82; letter-spacing: -.02em; }
.caption { max-width: 300px; font-size: 20px; line-height: 1.4; }
.intro a { padding: 12px 0; font-weight: 500; text-decoration: none; }
.intro a:hover { text-decoration: underline; text-underline-offset: 5px; }
.discovery-grid { flex: 999 1 640px; display: grid; grid-template-columns: repeat(auto-fill, minmax(128px, 1fr)); align-content: start; gap: 32px 20px; list-style: none; }
.discovery { display: flex; flex-direction: column; gap: 3px; width: 100%; height: 100%; padding: 0; border: 0; background: none; color: var(--ink); text-align: left; cursor: pointer; }
.cover { width: 100%; margin-bottom: 7px; transition: transform .6s cubic-bezier(.2, .7, .2, 1); }
.discovery:hover .cover { transform: scale(1.02); }
.discovery:hover .song-title { text-decoration: underline; text-underline-offset: 4px; }
.song-title { font-size: 15px; font-weight: 600; line-height: 1.25; overflow-wrap: anywhere; }
.artist { font-size: 14px; color: var(--muted); overflow-wrap: anywhere; }
.discovered { margin-top: auto; padding-top: 4px; font-family: var(--font-mono); font-size: 11px; letter-spacing: .04em; text-transform: uppercase; color: var(--muted); }
.message { flex: 999 1 640px; padding: 2rem 0; color: var(--muted); }
.message h3 { font-size: 1rem; margin-bottom: .4rem; color: var(--ink); }
.retry { min-height: 44px; padding: 0 16px; margin-top: .75rem; border: 1px solid var(--line-strong); background: none; color: var(--ink); cursor: pointer; }
@media (max-width: 640px) {
  .fresh { padding: 72px 0 64px; }
  .discovery-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 28px 16px; }
}
</style>
