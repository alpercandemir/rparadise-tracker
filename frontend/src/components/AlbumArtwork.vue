<template>
  <span class="artwork">
    <img v-if="src && !failed" :key="src" :src="src" :alt="`${album || 'Album'} cover`"
      :loading="loading" @error="failed = true" />
    <span v-else class="artwork-fallback" role="img" :aria-label="`Artwork unavailable for ${album || 'this album'}`"
      title="Artwork unavailable"><span aria-hidden="true">♪</span></span>
  </span>
</template>

<script setup>
import { ref, watch } from 'vue'
const props = defineProps({ src: String, album: String, loading: { type: String, default: 'eager' } })
const failed = ref(false)
watch(() => props.src, () => { failed.value = false })
</script>

<style scoped>
/* Dark pages override the --artwork-* variables; light cards keep these defaults. */
.artwork { display: block; flex-shrink: 0; aspect-ratio: 1; overflow: hidden; border-radius: var(--artwork-radius, 10px); background: var(--artwork-bg, #edeaf5); }
img, .artwork-fallback { display: block; width: 100%; height: 100%; object-fit: cover; }
.artwork-fallback { display: grid; place-items: center; color: var(--artwork-fallback-ink, #62528c); font-size: 2rem; background: var(--artwork-fallback-bg, linear-gradient(135deg, #edeaf5, #dce6f0)); }
</style>
