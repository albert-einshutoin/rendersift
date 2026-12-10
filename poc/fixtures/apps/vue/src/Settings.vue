<script setup>
import { computed, onMounted, ref, watch } from 'vue';

const items = ref([]);
const error = ref('');
const query = ref('');
const onlyNew = ref(false);
const notify = ref({ email: true, slack: false, digest: 'weekly' });
const filtered = computed(() => items.value.filter((i) => i.name.toLowerCase().includes(query.value.toLowerCase()) && (!onlyNew.value || i.tags.includes('new'))));

onMounted(async () => {
  try {
    const r = await fetch('/api/items');
    if (!r.ok) throw new Error(`/api/items: HTTP ${r.status}`);
    items.value = (await r.json()).items;
    query.value = 'a'; // simulate typing into the filter
  } catch (e) {
    error.value = String(e);
  }
});
watch(filtered, () => window.__p0WhenLoaded().then(window.__p0MarkReady), { flush: 'post' });
</script>

<template>
  <header class="site"><span class="brand">Fieldnotes</span><nav aria-label="Main"><a href="#">Board</a><a href="#" aria-current="page">Settings</a></nav></header>
  <main class="settings">
    <h1>Settings</h1>
    <section class="group"><h2>Notifications</h2>
      <label class="row"><input type="checkbox" v-model="notify.email"> Email me when a diff exceeds the threshold</label>
      <label class="row"><input type="checkbox" v-model="notify.slack"> Post to Slack</label>
      <fieldset class="row"><legend>Digest</legend>
        <label v-for="d in ['daily', 'weekly', 'never']" :key="d"><input type="radio" :value="d" v-model="notify.digest"> {{ d }}</label>
      </fieldset>
    </section>
    <section class="group"><h2>Tracked products <small class="muted">{{ filtered.length }} / {{ items.length }}</small></h2>
      <div class="filterbar"><input v-model="query" placeholder="Filter…" aria-label="Filter"><label><input type="checkbox" v-model="onlyNew"> New only</label></div>
      <p v-if="error" class="err">{{ error }}</p>
      <ul class="plist"><li v-for="i in filtered" :key="i.id"><img :src="i.image" width="48" height="36" alt=""><span>{{ i.name }}</span><small class="muted">{{ i.vendor }}</small><b>${{ i.price.toFixed(2) }}</b></li></ul>
    </section>
  </main>
</template>

<style>
.settings .group { background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 1rem 1.25rem; margin-bottom: 1rem; }
.settings .row { display: block; margin: .4rem 0; } fieldset.row { border: 0; padding: 0; } fieldset.row label { margin-right: 1rem; }
.filterbar { display: flex; gap: 1rem; align-items: center; margin-bottom: .5rem; } .filterbar input[aria-label] { font: inherit; padding: .4rem .6rem; border: 1px solid var(--line); border-radius: 6px; }
.plist { list-style: none; padding: 0; margin: 0; } .plist li { display: grid; grid-template-columns: 48px 1fr auto auto; gap: .75rem; align-items: center; padding: .4rem 0; border-bottom: 1px solid var(--line); }
.plist img { border-radius: 4px; object-fit: cover; } .err { color: var(--accent); }
</style>
