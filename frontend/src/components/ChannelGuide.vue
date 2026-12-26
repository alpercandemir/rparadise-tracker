<template>
  <section class="guide" aria-labelledby="guide-title">
    <h2 id="guide-title" class="sr-only">The three mixes, side by side</h2>
    <div class="switcher" role="group" aria-label="Choose a mix">
      <button v-for="(channel, id) in channels" :key="id" type="button" :aria-pressed="selected === id"
        :style="{ '--tone': channel.tone }" @click="selected = id">{{ channel.short }}</button>
    </div>

    <div class="grid heads">
      <p class="axis-label" aria-hidden="true">Last {{ windowMinutes }} minutes ↓</p>
      <article v-for="(channel, id) in channels" :key="id" class="head" :class="{ selected: selected === id }"
        :style="{ '--tone': channel.tone }" :aria-label="channel.name">
        <p class="head-top">
          <span class="channel-name"><span class="live-dot" :class="{ pulse: status[id].isLive }" aria-hidden="true"></span>{{ channel.name }}</span>
          <span v-if="songs[id]">{{ status[id].isLive ? `since ${clock(songs[id].lastPlayed)}` : 'offline' }}</span>
        </p>
        <template v-if="songs[id]">
          <button type="button" class="cover" :aria-label="`View details for ${songs[id].title} by ${songs[id].artist}`"
            @click="$emit('select-song', songs[id])">
            <AlbumArtwork :src="songs[id].coverUrl" :album="songs[id].album" class="cover-art" />
          </button>
          <div class="head-text">
            <p v-if="status[id].isLive" class="playing">{{ formatPlayingFor(songs[id].lastPlayed, now) }}</p>
            <p v-else class="playing offline" role="status">No update since {{ status[id].formattedTime }}</p>
            <h3 class="title"><button type="button" @click="$emit('select-song', songs[id])">{{ songs[id].title }}</button></h3>
            <p class="artist">{{ songs[id].artist }}</p>
            <p class="album">{{ songs[id].album }}<template v-if="songs[id].year"> · {{ songs[id].year }}</template></p>
            <dl class="facts">
              <div><dt>Plays</dt><dd>{{ songs[id].playCount.toLocaleString() }}</dd></div>
              <div><dt>First heard</dt><dd>{{ formatShortDate(songs[id].firstPlayed) }}</dd></div>
            </dl>
          </div>
        </template>
        <p v-else class="empty">No song data yet.</p>
      </article>
    </div>

    <div class="grid timeline" :style="{ height: `${height}px`, '--first-mark': `${marks[0]?.top ?? 0}px`, '--step': `${10 * pxPerMinute}px` }">
      <div class="gutter" aria-hidden="true">
        <span class="mark now">Now</span>
        <span v-for="mark in visibleMarks" :key="mark.label" class="mark" :style="{ top: `${mark.top + 6}px` }">{{ mark.label }}</span>
      </div>
      <ol v-for="(channel, id) in channels" :key="id" class="log" :class="{ selected: selected === id }"
        :style="{ '--tone': channel.tone }" :aria-label="`Last ${windowMinutes} minutes on the ${channel.name}`">
        <li v-for="(row, index) in logs[id]" :key="row.key" class="row" :class="[row.variant, { live: row.onAir }]"
          :style="{ height: `${row.height}px`, animationDelay: `${index * 50}ms` }">
          <button type="button" :aria-label="`${row.onAir ? 'On air' : clock(row.startMs)}: ${row.play.title} by ${row.play.artist}`"
            @click="$emit('select-song', row.play)">
            <span v-if="row.onAir" class="on-air-tag"><span class="live-dot pulse" aria-hidden="true"></span>On air</span>
            <AlbumArtwork v-else-if="row.variant !== 'line'" :src="row.play.coverUrl" :album="row.play.album" class="thumb" loading="lazy" />
            <span class="row-text"><span class="row-title">{{ row.play.title }}</span><span class="row-artist">{{ row.play.artist }}</span></span>
            <time class="row-time" :datetime="row.play.playedAt">{{ clock(row.startMs) }}</time>
          </button>
        </li>
        <li v-if="failed[id]" class="log-message" role="alert">Could not load recent plays.</li>
        <li v-else-if="!logs[id].length" class="log-message">No plays in the last {{ windowMinutes }} minutes.</li>
      </ol>
      <div class="fade" aria-hidden="true"></div>
    </div>

    <div class="guide-foot">
      <p>Each row is one play, sized by how long it ran. Read across to see what every mix played at the same moment.</p>
      <a href="#/records?tab=plays">Full playback history <span aria-hidden="true">→</span></a>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import AlbumArtwork from './AlbumArtwork.vue'
import { CHANNELS } from '../services/api.js'
import { getLiveStatus } from '../services/liveStatus.js'
import {
  GUIDE_PX_PER_MINUTE, GUIDE_WINDOW_MINUTES, buildChannelLog, formatClock, formatPlayingFor, formatShortDate, guideMarks
} from '../services/onAir.js'

defineEmits(['select-song'])
const props = defineProps({
  songs: { type: Object, required: true },
  plays: { type: Object, required: true },
  failed: { type: Object, default: () => ({}) },
  now: { type: Number, required: true }
})

const channels = CHANNELS
const windowMinutes = GUIDE_WINDOW_MINUTES
const pxPerMinute = GUIDE_PX_PER_MINUTE
const height = windowMinutes * pxPerMinute
const selected = ref(Object.keys(CHANNELS)[0])
const clock = value => formatClock(value)

const status = computed(() => Object.fromEntries(
  Object.keys(channels).map(id => [id, getLiveStatus(props.songs[id], props.now)])
))
const logs = computed(() => Object.fromEntries(
  Object.keys(channels).map(id => [id, buildChannelLog(props.plays[id], props.now)])
))
const marks = computed(() => guideMarks(props.now))
const visibleMarks = computed(() => marks.value.filter(mark => mark.top >= 22 && mark.top <= height - 24))
</script>

<style scoped>
.guide { padding-bottom: 104px; border-bottom: 1px solid var(--line); }
.switcher { display: none; }
.grid { display: grid; grid-template-columns: 64px repeat(3, minmax(0, 1fr)); column-gap: 28px; }

.axis-label {
  align-self: end; justify-self: start; padding-bottom: 28px; writing-mode: vertical-rl; transform: rotate(180deg);
  font-family: var(--font-mono); font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted);
}
.head { display: flex; flex-direction: column; gap: 14px; min-width: 0; padding-bottom: 28px; animation: rise .7s cubic-bezier(.2, .7, .2, 1) both; }
.head:nth-of-type(2) { animation-delay: 80ms; }
.head:nth-of-type(3) { animation-delay: 160ms; }
.head-top { display: flex; justify-content: space-between; gap: 12px; font-family: var(--font-mono); font-size: 12px; letter-spacing: .1em; text-transform: uppercase; color: var(--muted); }
.channel-name { display: flex; align-items: center; gap: 8px; color: var(--tone); }
.cover { display: block; width: 100%; padding: 0; border: 0; background: none; cursor: pointer; overflow: hidden; }
.cover-art { width: 100%; transition: transform .6s cubic-bezier(.2, .7, .2, 1); }
.cover:hover .cover-art { transform: scale(1.012); }
.head-text { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.playing { font-family: var(--font-mono); font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); margin-bottom: 6px; }
.playing.offline { color: #ffb4a1; }
.title { font-family: var(--font-display); font-stretch: 72%; font-weight: 700; font-size: 32px; line-height: 1.02; overflow-wrap: anywhere; }
.title button { padding: 0; border: 0; background: none; color: var(--ink); font: inherit; text-align: left; cursor: pointer; }
.title button:hover { text-decoration: underline; text-underline-offset: 5px; text-decoration-thickness: 2px; }
.artist { font-size: 18px; }
.album { font-size: 15px; color: var(--muted); overflow-wrap: anywhere; }
.facts { display: flex; gap: 28px; margin-top: 12px; font-family: var(--font-mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.facts dd { margin-top: 4px; font-size: 15px; letter-spacing: 0; color: var(--ink); }
.empty { color: var(--muted); padding: 2rem 0; }

.timeline {
  --row: color-mix(in srgb, var(--ink) 4.5%, var(--ground));
  position: relative; overflow: hidden; border-top: 1px solid var(--ink);
  background-image: repeating-linear-gradient(to bottom, rgba(242, 239, 232, .14) 0 1px, transparent 1px var(--step));
  background-position: 0 var(--first-mark);
}
.gutter { position: relative; font-family: var(--font-mono); font-size: 11px; letter-spacing: .06em; color: var(--muted); }
.mark { position: absolute; left: 0; }
.mark.now { top: 8px; color: var(--ink); text-transform: uppercase; }
.log { list-style: none; display: flex; flex-direction: column; min-width: 0; padding-top: 2px; }
.row { flex: none; box-sizing: border-box; border-bottom: 2px solid var(--ground); animation: rise .6s cubic-bezier(.2, .7, .2, 1) both; }
.row.live { transition: height .8s linear; }
.row button {
  display: flex; align-items: center; gap: 12px; width: 100%; height: 100%; padding: 0 12px; overflow: hidden;
  border: 0; background: var(--row); color: var(--ink); text-align: left; cursor: pointer; transition: background .25s;
}
.row button:hover { background: color-mix(in srgb, var(--ink) 10%, var(--ground)); }
.row.live button { background: color-mix(in srgb, var(--tone) 16%, var(--ground)); }
.row.full button { align-items: flex-start; padding-top: 9px; }
.thumb { width: 26px; --artwork-radius: 2px; }
.full .thumb { width: 40px; }
.row-text { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 14px; }
.row-title { font-weight: 600; }
.row-artist { color: var(--muted); }
.row-artist::before { content: ' · '; }
.full .row-text { display: flex; flex-direction: column; gap: 2px; }
.full .row-title, .full .row-artist { overflow: hidden; text-overflow: ellipsis; }
.full .row-title { font-size: 15px; }
.full .row-artist { font-size: 13px; }
.full .row-artist::before { content: none; }
.row.live .row-artist { display: none; }
.line .row-text { font-size: 13px; }
.on-air-tag { display: flex; align-items: center; gap: 8px; flex: none; font-family: var(--font-mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--tone); }
/* A row ends at its top edge and starts at its bottom edge, so the start time sits at the bottom. */
.row-time { flex: none; align-self: flex-end; padding-bottom: 4px; font-family: var(--font-mono); font-size: 11px; line-height: 1; color: var(--muted); }
.log-message { padding: 16px 12px; font-size: 14px; color: var(--muted); background: var(--row); }
.fade { position: absolute; inset: auto 0 0; height: 140px; background: linear-gradient(to bottom, transparent, var(--ground)); pointer-events: none; }

.guide-foot { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px 24px; padding: 18px 0 0 92px; font-size: 15px; color: var(--muted); }
.guide-foot a { padding: 12px 0; font-weight: 500; text-decoration: none; white-space: nowrap; }
.guide-foot a:hover { text-decoration: underline; text-underline-offset: 5px; }

@media (max-width: 899px) {
  .guide { padding-bottom: 72px; }
  .switcher { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin-bottom: 20px; }
  .switcher button { min-height: 44px; border: 1px solid var(--line-strong); background: transparent; color: var(--ink); font-weight: 600; cursor: pointer; }
  .switcher button[aria-pressed="true"] { border-color: var(--tone); background: var(--tone); color: var(--ground); }
  .grid { grid-template-columns: 44px minmax(0, 1fr); column-gap: 16px; }
  .head:not(.selected), .log:not(.selected) { display: none; }
  .head { grid-column: 1 / -1; display: grid; grid-template-columns: 136px minmax(0, 1fr); gap: 12px 16px; animation: none; }
  .head-top { grid-column: 1 / -1; }
  .axis-label { display: none; }
  .title { font-size: 26px; }
  .artist { font-size: 16px; }
  .facts { gap: 20px; margin-top: 8px; }
  .guide-foot { padding-left: 0; }
}
</style>
