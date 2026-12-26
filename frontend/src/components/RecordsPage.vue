<template>
  <section class="records" aria-labelledby="records-title">
    <header class="hero">
      <div class="hero-title">
        <p class="kicker">{{ unified ? 'Songs' : 'Records' }}</p>
        <h1 id="records-title">{{ pageTitle }}</h1>
      </div>
      <p class="lede">
        <template v-if="isDiscoveries">Songs this tracker heard for the very first time in the last 30 days, on any mix. Discovery is the earliest tracked play, not the release date.</template>
        <template v-else-if="unified">One entry per song across the three mixes. Songs with the same artist, title and album are combined; different albums stay separate. Plays and first and last heard cover all mixes.</template>
        <template v-else-if="state.tab === 'plays'">
          <template v-if="page.historyStartedAt">Every play on the three mixes since {{ formatShortDate(page.historyStartedAt, clientTimeZone) }}.</template>
          <template v-else>No playback history is stored yet.</template>
          Older rows use Radio Paradise broadcast times; rows the tracker saw itself use the moment it first saw them, usually within 30 seconds. The source is shown for each row.
        </template>
        <template v-else>One row per song per mix, with how often that mix has played it and when it was first and last heard there.</template>
        Times are in your timezone, <span class="ink">{{ clientTimeZone }}</span>.
      </p>
    </header>

    <div v-if="!unified" class="record-tabs" role="tablist" aria-label="Record views">
      <button v-for="tab in recordTabs" :key="tab.id" type="button" role="tab"
        :id="`tab-${tab.id}`" :aria-selected="state.tab === tab.id" aria-controls="records-panel"
        class="record-tab" @click="change({ tab: tab.id })">
        {{ tab.label }}
      </button>
    </div>
    <div v-else class="record-tabs" aria-hidden="true"></div>

    <form class="filters" role="search" @submit.prevent="applyFilters">
      <label class="field search-field"><span class="field-label">Search</span>
        <input v-model="draft.q" maxlength="200" type="search" placeholder="Title, artist or album" />
      </label>
      <fieldset v-if="unified" class="field">
        <legend class="field-label">Discovery</legend>
        <div class="segments">
          <button v-for="option in discoveryOptions" :key="option.value" type="button" class="segment"
            :aria-pressed="state.discovery === option.value" @click="pick('discovery', option.value)">{{ option.label }}</button>
        </div>
      </fieldset>
      <fieldset v-else class="field">
        <legend class="field-label">Mix</legend>
        <div class="segments">
          <button v-for="option in channelOptions" :key="option.value" type="button" class="segment"
            :style="option.tone ? { '--tone': option.tone } : undefined"
            :aria-pressed="state.channel === option.value" @click="pick('channel', option.value)">
            <span v-if="option.tone" class="live-dot" aria-hidden="true"></span>{{ option.label }}
          </button>
        </div>
      </fieldset>
      <template v-if="state.tab === 'plays'">
        <label class="field date-field"><span class="field-label">From</span><input v-model="draft.from" type="date" min="1900-01-01" max="9998-12-31" /></label>
        <label class="field date-field"><span class="field-label">To</span><input v-model="draft.to" type="date" min="1900-01-01" max="9998-12-31" /></label>
      </template>
      <div class="form-actions">
        <button class="control primary" type="submit">Search</button>
        <button class="control" type="button" @click="clearFilters">Clear</button>
      </div>
    </form>

    <div ref="results" class="table-toolbar">
      <p class="range" aria-live="polite">{{ loading ? `Loading ${entryLabel}…` : pageRange(page) + ' ' + entryLabel }}</p>
      <div class="toolbar-actions">
        <label class="rows">Rows
          <select :value="state.size" @change="change({ size: Number($event.target.value) })">
            <option :value="25">25</option><option :value="50">50</option><option :value="100">100</option>
          </select>
        </label>
        <button class="control" type="button" @click="loadPage" :disabled="loading">Refresh</button>
      </div>
    </div>

    <div id="records-panel" :role="unified ? 'region' : 'tabpanel'" :aria-labelledby="unified ? 'records-title' : `tab-${state.tab}`" :aria-busy="loading">
      <div v-if="error" class="message" role="alert">
        <p>{{ error }}</p><button class="control" type="button" @click="loadPage">Try again</button>
      </div>
      <div v-else-if="loading && (!page.items.length || loadedTab !== state.tab)" class="message" role="status">Loading {{ entryLabel }}…</div>
      <div v-else-if="!page.items.length" class="message">
        <h2>No matching {{ entryLabel }}</h2>
        <p v-if="state.page > 0">This page is empty. Go back to the first page to see what is there.</p>
        <p v-else>Try another search or clear the filters.</p>
        <button v-if="state.page > 0" class="control" type="button" @click="change({ page: 0 })">First page</button>
      </div>
      <div v-else :class="['table-scroll', { stale: loading }]" tabindex="0" aria-label="Records table, scroll sideways for more columns">
        <table>
          <caption class="sr-only">{{ pageTitle }}. Select a column heading to sort. All times use your timezone: {{ clientTimeZone }}.</caption>
          <thead><tr>
            <th v-for="column in columns" :key="column.key" scope="col" :class="`col-${column.kind || column.key}`" :aria-sort="ariaSort(column)">
              <span v-if="column.kind === 'track'" class="sort-pair">
                <button type="button" class="sort-button" @click="sortBy('title')">{{ column.label }} <span aria-hidden="true">{{ arrow('title') }}</span></button>
                <span aria-hidden="true">/</span>
                <button type="button" class="sort-button" @click="sortBy('artist')">Artist <span aria-hidden="true">{{ arrow('artist') }}</span></button>
              </span>
              <button v-else-if="column.sortable !== false" type="button" class="sort-button" @click="sortBy(column.key)">
                {{ column.label }} <span aria-hidden="true">{{ arrow(column.key) }}</span>
              </button>
              <span v-else>{{ column.label }}</span>
            </th>
          </tr></thead>
          <tbody>
            <tr v-for="row in page.items" :key="row.id">
              <td v-for="column in columns" :key="column.key" :class="`col-${column.kind || column.key}`">
                <div v-if="column.kind === 'track'" class="track">
                  <button type="button" class="cover-button" tabindex="-1" aria-hidden="true" @click="$emit('select-song', row)">
                    <AlbumArtwork :src="row.coverUrl" :album="row.album" loading="lazy" class="record-cover" />
                  </button>
                  <span class="track-text">
                    <button type="button" class="song-link" @click="$emit('select-song', row)">{{ row.title }}</button>
                    <span class="muted">{{ row.artist }}</span>
                  </span>
                </div>
                <time v-else-if="column.kind === 'date'" class="stamp" :datetime="row[column.key]" :title="localTime(row[column.key])">
                  <template v-if="parts(row[column.key])"><span>{{ parts(row[column.key]).time }}</span><span class="muted">{{ parts(row[column.key]).date }}</span></template>
                  <template v-else>—</template>
                </time>
                <span v-else-if="column.key === 'channel'" class="mix" :style="{ '--tone': CHANNELS[row.channel]?.tone }">
                  <span class="live-dot" aria-hidden="true"></span>{{ CHANNELS[row.channel]?.short || row.channel }}
                </span>
                <span v-else-if="column.key === 'timeSource'" class="muted" :title="row.timeSource === 'broadcast' ? 'Radio Paradise broadcast time' : 'When the tracker first saw it'">{{ row.timeSource === 'broadcast' ? 'Broadcast' : 'Observed' }}</span>
                <template v-else-if="column.key === 'playCount'">{{ row.playCount?.toLocaleString('en-US') ?? '—' }}</template>
                <template v-else>{{ row[column.key] ?? '—' }}</template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <nav class="pagination" :aria-label="unified ? 'Songs pages' : 'Records pages'">
      <button class="control" type="button" :disabled="loading || state.page === 0" @click="goToPage(state.page - 1)"><span aria-hidden="true">←</span> Previous</button>
      <span class="page-count">Page {{ (state.page + 1).toLocaleString('en-US') }} of {{ Math.max(page.totalPages, 1).toLocaleString('en-US') }}</span>
      <button class="control" type="button" :disabled="loading || state.page + 1 >= page.totalPages" @click="goToPage(state.page + 1)">Next <span aria-hidden="true">→</span></button>
    </nav>
  </section>
</template>

<script setup>
defineEmits(['select-song'])
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import AlbumArtwork from './AlbumArtwork.vue'
import { CHANNELS, radioParadiseAPI } from '../services/api.js'
import { parseRecordsHash, recordsHash, updateRecordsState, formatRecordTime, formatRecordParts, getClientTimeZone, pageRange } from '../services/records.js'
import { formatShortDate } from '../services/onAir.js'

const props = defineProps({ unified: { type: Boolean, default: false } })
const recordTabs = [{ id: 'tracks', label: 'All tracks' }, { id: 'plays', label: 'Playback history' }]
const discoveryOptions = [{ value: '', label: 'Any time' }, { value: '30d', label: 'Last 30 days' }]
const channelOptions = [{ value: '', label: 'All' }, ...Object.entries(CHANNELS).map(([value, channel]) => ({ value, label: channel.short, tone: channel.tone }))]
const clientTimeZone = getClientTimeZone()
const localTime = value => formatRecordTime(value, clientTimeZone)
const parts = value => formatRecordParts(value, clientTimeZone)
const state = ref(parseRecordsHash(window.location.hash))
const isDiscoveries = computed(() => props.unified && state.value.discovery === '30d')
const entryLabel = computed(() => props.unified ? 'songs' : state.value.tab === 'plays' ? 'plays' : 'tracks')
const pageTitle = computed(() => isDiscoveries.value ? 'New discoveries' : props.unified ? 'Song library' : state.value.tab === 'plays' ? 'Playback history' : 'All tracks')
const draft = reactive({ q: state.value.q, discovery: state.value.discovery, channel: state.value.channel, from: state.value.from, to: state.value.to })
const page = ref({ items: [], page: state.value.page, size: state.value.size, totalElements: 0, totalPages: 0, historyStartedAt: null })
const loading = ref(false)
// While a new page loads, the old rows stay (dimmed) only if they have the same columns.
const loadedTab = ref(null)
const error = ref('')
const results = ref(null)
let request = 0
let controller

// The track column shows cover, title and artist together and sorts by title or artist.
const metadataColumns = [
  { key: 'title', label: 'Track', kind: 'track' },
  { key: 'album', label: 'Album' }, { key: 'year', label: 'Year' }, { key: 'channel', label: 'Mix' }
]
const columns = computed(() => {
  const metadata = props.unified
    ? metadataColumns.filter(column => column.key !== 'channel').map(column => column.key === 'title' ? { ...column, label: 'Song' } : column)
    : metadataColumns
  return state.value.tab === 'plays'
    ? [{ key: 'playedAt', label: 'Played', kind: 'date' }, ...metadata,
      { key: 'timeSource', label: 'Source', sortable: false }]
    : [...metadata, { key: 'firstPlayed', label: isDiscoveries.value ? 'Discovered' : 'First heard', kind: 'date' },
      { key: 'lastPlayed', label: 'Last heard', kind: 'date' }, { key: 'playCount', label: 'Plays' }]
})

function syncDraft() {
  for (const key of ['q', 'discovery', 'channel', 'from', 'to']) draft[key] = state.value[key]
}

function change(patch) {
  state.value = updateRecordsState(state.value, patch)
  syncDraft()
  const nextHash = recordsHash(state.value)
  if (window.location.hash === nextHash) loadPage()
  else window.location.hash = nextHash
}

function goToPage(page) {
  change({ page })
  results.value.scrollIntoView()
}

function applyFilters() {
  if (draft.from && draft.to && draft.from > draft.to) {
    error.value = 'From date must not be after To date.'
    return
  }
  change({ ...draft })
}

function clearFilters() { change({ q: '', discovery: '', channel: '', from: '', to: '' }) }
// Segmented filters apply at once, together with whatever else is in the form.
function pick(key, value) { draft[key] = value; applyFilters() }
function sortBy(sort) { change({ sort, direction: state.value.sort === sort && state.value.direction === 'asc' ? 'desc' : 'asc' }) }
function arrow(key) { return state.value.sort === key ? (state.value.direction === 'asc' ? '↑' : '↓') : '↕' }
function ariaSort(column) {
  const keys = column.kind === 'track' ? ['title', 'artist'] : [column.key]
  if (column.sortable === false || !keys.includes(state.value.sort)) return undefined
  return state.value.direction === 'asc' ? 'ascending' : 'descending'
}

async function loadPage() {
  const current = ++request
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = ''
  const { tab, ...params } = state.value
  if (tab !== 'plays') { delete params.from; delete params.to }
  else params.timeZone = clientTimeZone
  if (tab === 'songs') delete params.channel
  else delete params.discovery
  try {
    const data = await radioParadiseAPI.getRecordsPage(tab, params, controller.signal)
    if (current === request) { page.value = data; loadedTab.value = tab }
  } catch (failure) {
    if (current === request && failure.code !== 'ERR_CANCELED') {
      error.value = failure.response?.data?.error || `Could not load ${entryLabel.value}. Please try again.`
    }
  } finally {
    if (current === request) loading.value = false
  }
}

function onHashChange() {
  const route = window.location.hash.split('?')[0]
  if (route !== (props.unified ? '#/songs' : '#/records')) return
  state.value = parseRecordsHash(window.location.hash)
  syncDraft()
  loadPage()
}

onMounted(() => { window.addEventListener('hashchange', onHashChange); loadPage() })
onBeforeUnmount(() => { ++request; controller?.abort(); window.removeEventListener('hashchange', onHashChange) })
</script>

<style scoped>
.records { padding-bottom: 72px; }
.hero { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 24px 64px; padding: 56px 0 36px; }
.hero-title { display: flex; flex-direction: column; gap: 16px; }
h1 { font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: clamp(52px, 7vw, 104px); line-height: .86; text-transform: uppercase; overflow-wrap: anywhere; }
.lede { max-width: 480px; font-size: 16px; line-height: 1.55; color: var(--muted); }
.ink { color: var(--ink); }
.record-tabs { display: flex; flex-wrap: wrap; gap: 8px 32px; border-bottom: 1px solid var(--line); }
.record-tab { display: flex; align-items: center; min-height: 48px; padding: 0; border: 0; background: none; color: var(--muted); font-size: 17px; font-weight: 500; cursor: pointer; }
.record-tab:hover { color: var(--ink); }
.record-tab[aria-selected="true"] { color: var(--ink); box-shadow: inset 0 -2px 0 var(--ink); }
.filters { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 16px 20px; padding: 28px 0; }
.field { display: flex; flex-direction: column; gap: 8px; min-width: 0; margin: 0; padding: 0; border: 0; }
.field-label { padding: 0; font-family: var(--font-mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
legend.field-label { padding-bottom: 8px; }
.search-field { flex: 1 1 300px; }
input, select { height: 48px; padding: 0 14px; border: 1px solid var(--line-strong); border-radius: 0; background: transparent; color: var(--ink); font-size: 16px; }
select { background: var(--ground); }
input::placeholder { color: var(--muted); opacity: .8; }
.segments { display: flex; flex-wrap: wrap; gap: 4px; }
.segment, .control { display: inline-flex; align-items: center; gap: 8px; min-height: 48px; padding: 0 18px; border: 1px solid var(--line-strong); background: transparent; color: var(--ink); font-size: 15px; font-weight: 500; white-space: nowrap; cursor: pointer; }
.segment:hover, .control:hover:not(:disabled) { border-color: var(--ink); }
.segment[aria-pressed="true"], .control.primary { border-color: var(--ink); background: var(--ink); color: var(--ground); }
.segment[aria-pressed="true"] .live-dot { box-shadow: 0 0 0 1.5px var(--ground); }
.form-actions { display: flex; gap: 8px; }
button:disabled { color: var(--muted); border-color: var(--line); cursor: default; }
.table-toolbar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px 24px; padding: 4px 0 20px; }
.range, .page-count { font-family: var(--font-mono); font-size: 13px; color: var(--muted); }
.toolbar-actions { display: flex; align-items: center; gap: 12px; }
.rows { display: flex; align-items: center; gap: 10px; font-size: 15px; color: var(--muted); }
.rows select { height: 44px; padding: 0 10px; }
.toolbar-actions .control { min-height: 44px; }
.table-scroll { overflow-x: auto; transition: opacity .2s; }
.table-scroll.stale { opacity: .5; }
.table-scroll:focus-visible { outline: 2px solid var(--ink); outline-offset: 4px; }
table { width: 100%; min-width: 960px; border-collapse: collapse; }
th { padding: 0 16px 12px 0; border-bottom: 1px solid var(--ink); text-align: left; white-space: nowrap; font-family: var(--font-mono); font-size: 11px; font-weight: 500; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.sort-pair { display: inline-flex; align-items: center; gap: 8px; }
.sort-button { display: inline-flex; gap: 6px; padding: 6px 0; border: 0; background: none; color: inherit; font: inherit; letter-spacing: inherit; text-transform: inherit; cursor: pointer; }
.sort-button:hover, th[aria-sort] .sort-button { color: var(--ink); }
td { padding: 12px 16px 12px 0; border-bottom: 1px solid var(--line); vertical-align: middle; font-size: 14px; color: var(--muted); overflow-wrap: anywhere; }
tbody tr:hover td { background: var(--surface); }
.col-track { width: 34%; min-width: 260px; }
.col-album { width: 22%; }
.col-date { width: 1%; white-space: nowrap; }
td.col-year, td.col-playCount { font-family: var(--font-mono); font-size: 13px; }
td.col-playCount { color: var(--ink); font-size: 14px; }
.track { display: flex; align-items: center; gap: 14px; min-width: 0; }
.cover-button { flex: none; padding: 0; border: 0; background: none; cursor: pointer; }
.record-cover { width: 44px; --artwork-radius: 0; }
.track-text { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.song-link { padding: 0; border: 0; background: none; color: var(--ink); font-size: 15px; font-weight: 600; line-height: 1.3; text-align: left; cursor: pointer; }
.song-link:hover { text-decoration: underline; text-underline-offset: 4px; }
.muted { color: var(--muted); }
.stamp { display: flex; flex-direction: column; gap: 3px; font-family: var(--font-mono); font-size: 14px; color: var(--ink); }
.stamp .muted { font-size: 11px; letter-spacing: .04em; text-transform: uppercase; }
.mix { display: inline-flex; align-items: center; gap: 8px; color: var(--ink); white-space: nowrap; }
.message { display: flex; flex-direction: column; align-items: flex-start; gap: 12px; padding: 48px 0; border-top: 1px solid var(--ink); color: var(--muted); }
.message h2 { font-size: 20px; color: var(--ink); }
.pagination { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 16px; padding-top: 24px; }
@media (max-width: 640px) {
  .hero { padding: 36px 0 28px; }
  .record-tabs { gap: 8px 24px; }
  .filters { gap: 16px 12px; }
  .search-field, .field { flex: 1 1 100%; }
  .date-field { flex: 1 1 calc(50% - 6px); }
  .date-field input { width: 100%; }
  .segments { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; }
  .segment { justify-content: center; padding: 0 10px; }
  .form-actions { flex: 1 1 100%; }
  .form-actions .control { flex: 1; justify-content: center; }
  .pagination .control { padding: 0 14px; }
}
</style>
