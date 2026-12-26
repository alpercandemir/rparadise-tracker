<template>
  <div class="container">
    <header class="site-header">
      <a href="#/" class="wordmark">
        <svg width="28" height="20" viewBox="0 0 28 20" aria-hidden="true">
          <rect v-for="(bar, index) in bars" :key="index" x="0" :y="1 + index * 7.5" :width="bar.width" height="3" :fill="bar.tone" />
        </svg>
        <span class="wordmark-text">Radio Paradise Tracker</span>
      </a>
      <nav class="main-nav" aria-label="Main navigation">
        <a href="#/" :aria-current="view === 'dashboard' ? 'page' : undefined">On air</a>
        <a href="#/songs" :aria-current="view === 'songs' ? 'page' : undefined">Songs</a>
        <a href="#/records" :aria-current="view === 'records' ? 'page' : undefined">Records</a>
      </nav>
      <p class="clock">{{ clock }}</p>
    </header>

    <main>
      <OnAirPage v-if="view === 'dashboard'" @select-song="openSong" />
      <RecordsPage v-else :key="view" :unified="view === 'songs'" @select-song="openSong" />
    </main>

    <footer class="site-footer">
      <p>Observed from the Main, Mellow and Rock mixes every 30 seconds. Times are shown in your timezone.</p>
      <nav aria-label="Archive">
        <a href="#/songs" @click.exact="scrollToTop">Song library</a>
        <a href="#/records?tab=plays" @click.exact="scrollToTop">Playback history</a>
      </nav>
    </footer>
    <SongDetailsModal v-if="selectedSong" :song="selectedSong" @close="selectedSong = null" />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import OnAirPage from './components/OnAirPage.vue'
import RecordsPage from './components/RecordsPage.vue'
import SongDetailsModal from './components/SongDetailsModal.vue'
import { CHANNELS } from './services/api.js'
import { formatClock } from './services/onAir.js'

const selectedSong = ref(null)
const openSong = song => { selectedSong.value = { ...song, id: song.songId ?? song.id } }
const currentView = () => {
  const path = window.location.hash.split('?')[0]
  return path === '#/songs' ? 'songs' : path === '#/records' ? 'records' : 'dashboard'
}
const view = ref(currentView())
const syncView = () => { view.value = currentView() }
const scrollToTop = () => window.scrollTo(0, 0)
// Hash links keep the old scroll position, so a new page would open part-way down.
watch(view, scrollToTop, { flush: 'post' })

const bars = Object.values(CHANNELS).map((channel, index) => ({ tone: channel.tone, width: [28, 17, 22][index] ?? 20 }))
const now = ref(Date.now())
const dayFormatter = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
const clock = computed(() => `${dayFormatter.format(new Date(now.value))} · ${formatClock(now.value)}`)
let clockTimer

onMounted(() => {
  window.addEventListener('hashchange', syncView)
  clockTimer = setInterval(() => { now.value = Date.now() }, 15000)
})

onBeforeUnmount(() => {
  clearInterval(clockTimer)
  window.removeEventListener('hashchange', syncView)
})
</script>

<style scoped>
.site-header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 32px; padding: 14px 0; border-bottom: 1px solid var(--line); }
.wordmark { display: flex; align-items: center; gap: 12px; min-height: 44px; color: var(--ink); text-decoration: none; }
.wordmark-text { font-family: var(--font-display); font-stretch: 72%; font-weight: 700; font-size: 20px; line-height: 1; letter-spacing: .03em; text-transform: uppercase; }
.main-nav { display: flex; gap: 4px; }
.main-nav a { display: flex; align-items: center; min-height: 44px; padding: 0 14px; font-size: 15px; font-weight: 500; color: var(--muted); text-decoration: none; }
.main-nav a:hover { color: var(--ink); }
.main-nav a[aria-current="page"] { color: var(--ink); box-shadow: inset 0 -2px 0 var(--ink); }
.clock { font-family: var(--font-mono); font-size: 12px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.site-footer { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 16px 40px; padding: 32px 0 48px; border-top: 1px solid var(--line); font-size: 14px; color: var(--muted); }
.site-footer p { max-width: 620px; line-height: 1.5; }
.site-footer nav { display: flex; gap: 24px; }
.site-footer a { color: var(--muted); }
.site-footer a:hover { color: var(--ink); }
@media (max-width: 640px) {
  .site-header { padding: 8px 0; }
  .main-nav a { padding: 0 10px; }
  .clock { display: none; }
}
</style>
