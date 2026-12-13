<template>
  <p v-if="loading" class="state" role="status"><span class="live-dot pulse" aria-hidden="true"></span>Tuning in…</p>
  <div v-else-if="loadError" class="state" role="alert">
    <h1>Could not load On air</h1>
    <p>{{ loadError }}</p>
    <button type="button" @click="load">Try again</button>
  </div>
  <div v-else class="on-air">
    <OnAirHeadline :songs="currentSongs" :now="now" @select-song="selectSong" />
    <ChannelGuide :songs="currentSongs" :plays="plays" :failed="playsFailed" :now="now" @select-song="selectSong" />
    <NewDiscoveries @select-song="selectSong" />
    <MostPlayedChart :songs="mostPlayed" :insight="insight" @select-song="selectSong" />
    <ArchiveSummary :summary="summary" :play-totals="playTotals" :history-started-at="historyStartedAt"
      :songs="latestSongs" @select-song="selectSong" />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import ArchiveSummary from './ArchiveSummary.vue'
import ChannelGuide from './ChannelGuide.vue'
import MostPlayedChart from './MostPlayedChart.vue'
import NewDiscoveries from './NewDiscoveries.vue'
import OnAirHeadline from './OnAirHeadline.vue'
import { CHANNELS, radioParadiseAPI } from '../services/api.js'
import { GUIDE_PLAYS_PER_CHANNEL, latestByChannel, rotationInsight } from '../services/onAir.js'

const emit = defineEmits(['select-song'])
const selectSong = song => emit('select-song', song)
const channelIds = Object.keys(CHANNELS)

const loading = ref(true)
const loadError = ref('')
const now = ref(Date.now())
const liveSongs = ref([])
const summary = ref({ totalTracks: 0, tracksByChannel: {}, tracksByDecade: {} })
const latestSongs = ref([])
const mostPlayed = ref([])
const plays = reactive(Object.fromEntries(channelIds.map(id => [id, []])))
const playsFailed = reactive({})
const playTotals = reactive({})
const historyStartedAt = ref(null)

const currentSongs = computed(() => latestByChannel(liveSongs.value, CHANNELS))
const insight = computed(() => rotationInsight(mostPlayed.value, summary.value.tracksByChannel, playTotals, CHANNELS))

async function loadPlays(id) {
  try {
    const page = await radioParadiseAPI.getRecordsPage('plays', {
      channel: id, page: 0, size: GUIDE_PLAYS_PER_CHANNEL, sort: 'playedAt', direction: 'desc'
    })
    plays[id] = page.items
    playTotals[id] = page.totalElements
    playsFailed[id] = false
    historyStartedAt.value = page.historyStartedAt ?? historyStartedAt.value
  } catch (error) {
    playsFailed[id] = true
    console.error(`Could not load recent plays for channel ${id}:`, error)
  }
}

async function load() {
  loadError.value = ''
  loading.value = true
  try {
    const [dashboard, most, current] = await Promise.all([
      radioParadiseAPI.getDashboard(),
      radioParadiseAPI.getMostPlayedSongs(),
      radioParadiseAPI.getCurrentSongs(),
      ...channelIds.map(loadPlays)
    ])
    summary.value = dashboard
    latestSongs.value = dashboard.latestTracks
    mostPlayed.value = most
    liveSongs.value = current
    now.value = Date.now()
  } catch (error) {
    loadError.value = 'Please check your connection and try again.'
    console.error('Error loading On air:', error)
  } finally {
    loading.value = false
  }
}

// A channel's log is behind when its current song started after the newest play we hold.
function isBehind(id) {
  const song = currentSongs.value[id]
  if (!song) return false
  if (playsFailed[id]) return true
  const newest = plays[id][0]
  return !newest || Date.parse(song.lastPlayed) > Date.parse(newest.playedAt)
}

async function refresh() {
  if (document.hidden || loading.value || loadError.value) return
  now.value = Date.now()
  try {
    liveSongs.value = await radioParadiseAPI.getCurrentSongs()
  } catch (error) {
    console.error('Could not refresh live songs:', error)
    return
  }
  await Promise.all(channelIds.filter(isBehind).map(loadPlays))
}

const tick = () => { if (!document.hidden) now.value = Date.now() }
const onVisibility = () => { if (!document.hidden) refresh() }
let refreshTimer
let clockTimer

onMounted(() => {
  load()
  // Only live data refreshes; lists, charts, scroll position and the open modal stay put.
  refreshTimer = setInterval(refresh, 30000)
  clockTimer = setInterval(tick, 15000)
  document.addEventListener('visibilitychange', onVisibility)
})

onBeforeUnmount(() => {
  clearInterval(refreshTimer)
  clearInterval(clockTimer)
  document.removeEventListener('visibilitychange', onVisibility)
})
</script>

<style scoped>
.on-air { --artwork-radius: 0; --artwork-bg: #1d1c19; --artwork-fallback-bg: #1d1c19; --artwork-fallback-ink: var(--muted); }
.state { display: flex; flex-direction: column; align-items: flex-start; gap: 16px; padding: 96px 0; color: var(--muted); }
p.state { flex-direction: row; align-items: center; gap: 12px; font-family: var(--font-mono); font-size: 13px; letter-spacing: .08em; text-transform: uppercase; }
.state h1 { font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: 56px; line-height: .95; color: var(--ink); }
.state button { min-height: 44px; padding: 0 20px; border: 1px solid var(--line-strong); background: none; color: var(--ink); cursor: pointer; }
</style>
