<template>
  <section class="headline" aria-labelledby="on-air-title">
    <p class="kicker">On air now · {{ formatOnAirDate(now) }}</p>
    <h1 id="on-air-title">
      <template v-if="live.length">
        <button v-for="entry in live" :key="entry.id" type="button" :style="{ color: entry.channel.tone }"
          :aria-label="`${entry.song.title} by ${entry.song.artist} on ${entry.channel.phrase}, view details`"
          @click="$emit('select-song', entry.song)">{{ entry.song.title }}</button>
      </template>
      <template v-else>Off air</template>
    </h1>
    <p v-if="live.length" class="deck">
      <template v-for="(entry, index) in live" :key="entry.id"><strong>{{ entry.song.artist }}</strong> on {{ place(entry, index) }}</template>
    </p>
    <p v-else class="deck">None of the mixes has sent an update in the last 15 minutes.</p>
    <p class="credit">An unofficial fan project. <a :href="RADIO_PARADISE.listen" target="_blank" rel="noopener">Listen on Radio Paradise <span aria-hidden="true">↗</span></a></p>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { CHANNELS, RADIO_PARADISE } from '../services/api.js'
import { getLiveStatus } from '../services/liveStatus.js'
import { endSentence, formatOnAirDate } from '../services/onAir.js'

defineEmits(['select-song'])
const props = defineProps({
  songs: { type: Object, required: true },
  now: { type: Number, required: true }
})

const live = computed(() => Object.entries(CHANNELS)
  .filter(([id]) => getLiveStatus(props.songs[id], props.now).isLive)
  .map(([id, channel]) => ({ id, channel, song: props.songs[id] })))

// "the Main Mix, ", "Mellow, and ", "RockIt!": the mix with the punctuation that follows it.
const place = (entry, index) => {
  const last = live.value.length - 1
  const name = index === 0 ? entry.channel.phrase : entry.channel.short
  if (index === last) return endSentence(name)
  if (index === last - 1) return name + (last > 1 ? ', and ' : ' and ')
  return `${name}, `
}
</script>

<style scoped>
.headline { padding: 56px 0 48px; }
.kicker { margin-bottom: 22px; }
h1 {
  display: flex; flex-wrap: wrap; column-gap: .4em;
  font-family: var(--font-display); font-stretch: 72%; font-weight: 800; font-size: clamp(44px, 7.2vw, 108px);
  line-height: .9; letter-spacing: -.01em; text-transform: uppercase;
}
h1 button { padding: 0; border: 0; background: none; font: inherit; letter-spacing: inherit; text-transform: inherit; text-align: left; cursor: pointer; }
h1 button:hover { text-decoration: underline; text-underline-offset: .08em; text-decoration-thickness: .04em; }
.deck { max-width: 860px; margin-top: 26px; font-size: 22px; line-height: 1.45; color: var(--muted); }
.deck strong { font-weight: 400; color: var(--ink); }
.credit { margin-top: 18px; font-size: 16px; color: var(--muted); }
.credit a { display: inline-block; padding: 10px 0; text-underline-offset: 4px; }
@media (max-width: 640px) {
  .headline { padding: 32px 0 32px; }
  .deck { font-size: 18px; }
}
</style>
