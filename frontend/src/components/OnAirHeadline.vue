<template>
  <section class="headline" aria-labelledby="on-air-title">
    <p class="kicker">On air now · {{ formatOnAirDate(now) }}</p>
    <h1 id="on-air-title">
      <template v-if="live.length">
        <span v-for="(entry, index) in live" :key="entry.id" class="title-group">
          <button type="button" :style="{ color: entry.channel.tone }"
            :aria-label="`${entry.song.title} by ${entry.song.artist} on the ${entry.channel.name}, view details`"
            @click="$emit('select-song', entry.song)">{{ entry.song.title }}</button>
          <span v-if="index < live.length - 1" class="slash" aria-hidden="true">/</span>
        </span>
      </template>
      <template v-else>Off air</template>
    </h1>
    <p v-if="live.length" class="deck">
      <template v-for="(entry, index) in live" :key="entry.id"><strong>{{ entry.song.artist }}</strong> on {{ index === 0 ? `the ${entry.channel.name}` : entry.channel.short }}{{ joiner(index) }}</template>
    </p>
    <p v-else class="deck">None of the mixes has sent an update in the last 15 minutes.</p>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { CHANNELS } from '../services/api.js'
import { getLiveStatus } from '../services/liveStatus.js'
import { formatOnAirDate } from '../services/onAir.js'

defineEmits(['select-song'])
const props = defineProps({
  songs: { type: Object, required: true },
  now: { type: Number, required: true }
})

const live = computed(() => Object.entries(CHANNELS)
  .filter(([id]) => getLiveStatus(props.songs[id], props.now).isLive)
  .map(([id, channel]) => ({ id, channel, song: props.songs[id] })))

const joiner = index => {
  const last = live.value.length - 1
  if (index === last) return '.'
  if (index === last - 1) return last > 1 ? ', and ' : ' and '
  return ', '
}
</script>

<style scoped>
.headline { padding: 56px 0 48px; }
.kicker { margin-bottom: 22px; }
h1 {
  display: flex; flex-wrap: wrap; column-gap: .22em;
  font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: clamp(44px, 7.2vw, 108px);
  line-height: .9; letter-spacing: -.01em; text-transform: uppercase;
}
.title-group { display: inline-flex; gap: .22em; }
h1 button { padding: 0; border: 0; background: none; font: inherit; letter-spacing: inherit; text-transform: inherit; text-align: left; cursor: pointer; }
h1 button:hover { text-decoration: underline; text-underline-offset: .08em; text-decoration-thickness: .04em; }
.slash { color: #4d4a43; }
.deck { max-width: 860px; margin-top: 26px; font-size: 22px; line-height: 1.45; color: var(--muted); }
.deck strong { font-weight: 400; color: var(--ink); }
@media (max-width: 640px) {
  .headline { padding: 32px 0 32px; }
  .deck { font-size: 18px; }
}
</style>
