<template>
  <section class="archive" aria-labelledby="archive-title">
    <p class="kicker">The archive</p>
    <h2 id="archive-title" class="section-title">Everything heard so far</h2>

    <dl class="figures">
      <div><dt>tracks, counted once for each mix that played them</dt><dd>{{ format(summary.totalTracks) }}</dd></div>
      <div v-if="totalPlays"><dt>plays logged, one row per broadcast</dt><dd>{{ format(totalPlays) }}</dd></div>
      <div v-if="historyStartedAt"><dt>first play on record: {{ firstPlay }}</dt><dd>{{ firstYear }}</dd></div>
    </dl>

    <div class="charts">
      <figure class="mix">
        <figcaption>Tracks by mix</figcaption>
        <div class="mix-bar" role="img" :aria-label="mixLabel">
          <span v-for="part in mix" :key="part.id" :style="{ flexGrow: part.count, background: part.tone }"></span>
        </div>
        <ul class="legend">
          <li v-for="part in mix" :key="part.id">
            <span class="swatch" :style="{ background: part.tone }" aria-hidden="true"></span>
            <span>{{ part.short }}</span>
            <span class="number">{{ format(part.count) }}</span>
            <span class="share">{{ part.share }}%</span>
          </li>
        </ul>
      </figure>

      <figure class="decades">
        <figcaption><span>Tracks by decade</span><span class="hint">Pick a decade to see its tracks among the latest 500</span></figcaption>
        <div class="columns">
          <button v-for="group in decades" :key="group.label" type="button" class="decade"
            :aria-pressed="selectedDecade === group.label" :aria-label="`${group.label}: ${format(group.count)} tracks`"
            @click="selectedDecade = selectedDecade === group.label ? null : group.label">
            <span class="value">{{ format(group.count) }}</span>
            <span class="column" :style="{ height: `${Math.max(4, group.count / maxDecade * 180)}px` }"></span>
            <span class="label">{{ shortDecade(group.label) }}</span>
          </button>
        </div>
      </figure>
    </div>

    <section v-if="selectedDecade" class="decade-panel" aria-labelledby="decade-title">
      <div class="panel-head">
        <h3 id="decade-title">{{ selectedDecade }} · {{ decadeSongs.length }} of the latest 500 tracks</h3>
        <button type="button" class="close" @click="selectedDecade = null">Close</button>
      </div>
      <p v-if="!decadeSongs.length" class="hint">No tracks from this decade among the latest 500. <a href="#/records">Browse all records</a>.</p>
      <ul v-else class="panel-list">
        <li v-for="song in decadeSongs" :key="song.id">
          <button type="button" :aria-label="`View details for ${song.title} by ${song.artist}`" @click="$emit('select-song', song)">
            <AlbumArtwork :src="song.coverUrl" :album="song.album" class="thumb" loading="lazy" />
            <span class="panel-text"><span class="panel-title">{{ song.title }}</span><span class="panel-meta">{{ song.artist }} · {{ song.year }}</span></span>
          </button>
        </li>
      </ul>
    </section>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import AlbumArtwork from './AlbumArtwork.vue'
import { CHANNELS } from '../services/api.js'
import { getDecade, groupDecades } from '../services/charts.js'
import { formatShortDate } from '../services/onAir.js'

defineEmits(['select-song'])
const props = defineProps({
  summary: { type: Object, required: true },
  playTotals: { type: Object, default: () => ({}) },
  historyStartedAt: { type: String, default: null },
  songs: { type: Array, default: () => [] }
})

const selectedDecade = ref(null)
const format = value => Number(value ?? 0).toLocaleString()
const shortDecade = label => ({ '70s & Earlier': '≤70s', '2000s': '00s', '2010s': '10s', '2020s': '20s' })[label] ?? label

const totalPlays = computed(() => {
  const totals = Object.keys(CHANNELS).map(id => props.playTotals[id])
  return totals.every(Number.isFinite) ? totals.reduce((sum, value) => sum + value, 0) : null
})
const firstPlay = computed(() => formatShortDate(props.historyStartedAt))
const firstYear = computed(() => firstPlay.value.slice(-4))

const mix = computed(() => {
  const counts = props.summary.tracksByChannel || {}
  const total = Object.keys(CHANNELS).reduce((sum, id) => sum + (counts[id] ?? 0), 0) || 1
  return Object.entries(CHANNELS).map(([id, channel]) => ({
    id, short: channel.short, tone: channel.tone, count: counts[id] ?? 0, share: Math.round((counts[id] ?? 0) / total * 100)
  }))
})
const mixLabel = computed(() => `Tracks by mix: ${mix.value.map(part => `${part.short} ${format(part.count)}`).join(', ')}`)

const decades = computed(() => groupDecades(props.summary.tracksByDecade || {}))
const maxDecade = computed(() => Math.max(1, ...decades.value.map(group => group.count)))
const decadeSongs = computed(() => props.songs
  .filter(song => getDecade(song.year) === selectedDecade.value)
  .sort((a, b) => b.playCount - a.playCount))
</script>

<style scoped>
.archive { padding: 96px 0 112px; }
.archive .kicker { margin-bottom: 14px; }
.figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(280px, 100%), 1fr)); gap: 40px; margin: 48px 0 0; padding-bottom: 64px; }
.figures div { display: flex; flex-direction: column-reverse; gap: 8px; }
.figures dd { font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: clamp(52px, 6vw, 76px); line-height: .9; }
.figures dt { font-size: 15px; color: var(--muted); }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(480px, 100%), 1fr)); gap: 56px 72px; }
figure { display: flex; flex-direction: column; gap: 20px; }
figcaption { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 16px; font-size: 17px; font-weight: 600; }
.hint { font-size: 14px; font-weight: 400; color: var(--muted); }
.mix-bar { display: flex; gap: 3px; height: 56px; }
.mix-bar span { flex-basis: 0; min-width: 3px; }
.legend { display: flex; flex-wrap: wrap; gap: 12px 32px; list-style: none; font-size: 15px; }
.legend li { display: flex; align-items: center; gap: 8px; }
.swatch { width: 10px; height: 10px; }
.number { font-family: var(--font-mono); font-size: 14px; }
.share { font-family: var(--font-mono); font-size: 12px; color: var(--muted); }
.columns { display: flex; align-items: flex-end; gap: 14px; height: 248px; }
.decade { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; justify-content: flex-end; gap: 8px; height: 100%; padding: 0; border: 0; background: none; color: var(--ink); text-align: left; cursor: pointer; }
.value { font-family: var(--font-mono); font-size: 12px; color: var(--muted); }
.column { display: block; background: rgba(242, 239, 232, .14); box-shadow: inset 0 2px 0 var(--ink); transition: background .25s; }
.decade:hover .column, .decade[aria-pressed="true"] .column { background: rgba(242, 239, 232, .42); }
.label { font-family: var(--font-display); font-stretch: 72%; font-weight: 700; font-size: 22px; }
.decade-panel { margin-top: 48px; padding-top: 24px; border-top: 1px solid var(--line); }
.panel-head { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 16px; }
.panel-head h3 { font-size: 17px; font-weight: 600; }
.close { min-height: 44px; padding: 0 16px; border: 1px solid var(--line-strong); background: none; color: var(--ink); cursor: pointer; }
.panel-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(280px, 100%), 1fr)); gap: 4px 24px; max-height: 420px; overflow-y: auto; list-style: none; }
.panel-list button { display: flex; align-items: center; gap: 12px; width: 100%; padding: 8px 0; border: 0; border-top: 1px solid var(--line); background: none; color: var(--ink); text-align: left; cursor: pointer; }
.panel-list button:hover .panel-title { text-decoration: underline; }
.thumb { width: 44px; }
.panel-text { display: flex; flex-direction: column; min-width: 0; }
.panel-title { font-weight: 600; overflow-wrap: anywhere; }
.panel-meta { font-size: 14px; color: var(--muted); }
@media (max-width: 640px) {
  .archive { padding: 64px 0 80px; }
  .columns { gap: 8px; }
  .label { font-size: 17px; }
  .value { font-size: 10px; }
}
</style>
