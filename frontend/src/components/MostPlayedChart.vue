<template>
  <section class="chart" aria-labelledby="most-played-title">
    <div class="chart-head">
      <div>
        <p class="kicker">All time</p>
        <h2 id="most-played-title" class="section-title">Most played</h2>
      </div>
      <p v-if="insight" class="insight">{{ insight }}</p>
    </div>
    <div v-if="topSongs.length" class="columns">
      <ol v-for="(group, groupIndex) in groups" :key="groupIndex" :start="groupIndex * 5 + 1" class="ranking">
        <li v-for="(song, index) in group" :key="song.id">
          <button type="button" class="ranked"
            :aria-label="`${groupIndex * 5 + index + 1}. ${song.title} by ${song.artist}, ${song.playCount} ${song.playCount === 1 ? 'play' : 'plays'}, view details`"
            @click="$emit('select-song', song)">
            <span class="rank">{{ String(groupIndex * 5 + index + 1).padStart(2, '0') }}</span>
            <AlbumArtwork :src="song.coverUrl" :album="song.album" class="cover" loading="lazy" />
            <span class="info">
              <span class="title">{{ song.title }}</span>
              <span class="meta">{{ song.artist }}<span class="album"> · {{ song.album }}</span></span>
            </span>
            <span class="count"><span class="number">{{ song.playCount.toLocaleString() }}</span><span class="unit">{{ song.playCount === 1 ? 'play' : 'plays' }}</span></span>
          </button>
        </li>
      </ol>
    </div>
    <p v-else class="empty">Play counts will appear as tracks are collected.</p>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import AlbumArtwork from './AlbumArtwork.vue'

defineEmits(['select-song'])
const props = defineProps({
  songs: { type: Array, default: () => [] },
  insight: { type: String, default: null }
})
const topSongs = computed(() => props.songs.slice(0, 10))
const groups = computed(() => [topSongs.value.slice(0, 5), topSongs.value.slice(5, 10)].filter(group => group.length))
</script>

<style scoped>
.chart { padding: 96px 0; border-bottom: 1px solid var(--line); }
.chart-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 24px 56px; margin-bottom: 40px; }
.chart-head .kicker { margin-bottom: 14px; }
.insight { max-width: 560px; font-size: 17px; line-height: 1.55; color: var(--muted); }
.columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(520px, 100%), 1fr)); gap: 0 56px; }
.ranking { list-style: none; }
.ranked {
  display: grid; grid-template-columns: 44px 56px minmax(0, 1fr) auto; align-items: center; gap: 16px; width: 100%;
  padding: 14px 0; border: 0; border-top: 1px solid var(--line); background: none; color: var(--ink); text-align: left; cursor: pointer;
}
.ranked:hover .title { text-decoration: underline; text-underline-offset: 4px; }
.rank { font-family: var(--font-mono); font-size: 13px; color: var(--muted); }
.cover { width: 56px; }
.info { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.title, .meta { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.title { font-size: 17px; font-weight: 600; }
.meta { font-size: 14px; color: var(--muted); }
.count { display: flex; align-items: baseline; gap: 6px; }
.number { font-family: var(--font-display); font-stretch: 72%; font-weight: 700; font-size: 30px; }
.unit { font-family: var(--font-mono); font-size: 11px; text-transform: uppercase; color: var(--muted); }
.empty { color: var(--muted); }
@media (max-width: 640px) {
  .chart { padding: 64px 0; }
  .ranked { grid-template-columns: 24px 44px minmax(0, 1fr) auto; gap: 12px; }
  .cover { width: 44px; }
  .album { display: none; }
  .number { font-size: 24px; }
}
</style>
