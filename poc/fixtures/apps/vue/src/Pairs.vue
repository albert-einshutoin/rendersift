<script setup>
import { nextTick, onMounted, ref } from 'vue';

const props = defineProps({ kase: String, after: Boolean });
const items = ref([]);
const error = ref(null);
const avatar = '/img/avatar.png';  // runtime URL served by the fixture server
const tabs = ['Overview', 'Invoices', 'Reminders', 'Payments'];
const label = (t) => {
  if (t !== 'Reminders' || !props.after) return t;
  if (props.kase === 'b10-tabs-wrap') return 'Payment reminders and dunning';
  if (props.kase === 'c09-tab-copy') return 'Nudges';
  return t;
};

onMounted(async () => {
  try {
    const r = await fetch('/api/items');
    if (!r.ok) throw new Error(`/api/items: HTTP ${r.status}`);
    items.value = (await r.json()).items.slice(0, 6);
  } catch (e) {
    error.value = String(e);
  }
  await nextTick();
  window.__p0WhenLoaded().then(window.__p0MarkReady);  // waits for load (images) + fonts
});
</script>

<template>
  <header class="app"><span class="brand">Ledgerly</span><nav aria-label="Main"><a href="#" aria-current="page">Clients</a><a href="#">Invoices</a><a href="#">Settings</a></nav></header>
  <main>
    <p v-if="error" class="err">{{ error }}</p>
    <template v-if="kase === 'b06-alerts-offscreen'">
      <h1>Payments</h1>
      <section id="alerts" class="card alerts">
        <h2>Needs attention</h2>
        <p v-for="it in items.slice(0, 3)" :key="it.id">{{ it.vendor }}: payment of ${{ it.price.toFixed(2) }} failed</p>
      </section>
    </template>
    <template v-else-if="kase === 'b10-tabs-wrap' || kase === 'c09-tab-copy'">
      <h1>Atlas Freight</h1>
      <nav id="tabs" class="tabs" aria-label="Client sections">
        <button v-for="t in tabs" :key="t" class="tab" :class="{ on: t === 'Overview' }">{{ label(t) }}</button>
      </nav>
      <section class="card"><p v-for="it in items.slice(0, 3)" :key="it.id">{{ it.name }}, ${{ it.price.toFixed(2) }}</p></section>
    </template>
    <template v-else-if="kase === 'b20-avatar-aspect'">
      <h1>Team</h1>
      <ul id="team" class="team">
        <li v-for="it in items.slice(0, 4)" :key="it.id" class="card member"><img :src="avatar" width="128" height="128" alt=""><span><strong>{{ it.vendor }}</strong><br><span class="muted">Billing contact</span></span></li>
      </ul>
    </template>
    <template v-else-if="kase === 'c10-grid-gap'">
      <h1>Catalog</h1>
      <div class="grid vgrid"><article v-for="it in items" :key="it.id" class="card"><h2>{{ it.name }}</h2><p class="muted">{{ it.vendor }}</p></article></div>
    </template>
    <p v-else class="err">unknown case {{ kase }}</p>
  </main>
</template>

<style>
.err { color: var(--bad); }
.alerts { border-color: #f3c1bc; }
.after.case-b06-alerts-offscreen .alerts { transform: translateX(-100vw); }
.tabs { display: flex; gap: 6px; margin-bottom: 12px; overflow-x: auto; }
.tab { flex: 0 0 auto; padding: 8px 12px; border: 1px solid var(--line); border-radius: 6px; background: #fff; font: 500 .9rem/1.3 var(--sans); color: var(--ink); white-space: nowrap; }
.tab.on { background: var(--ink); color: #fff; }
.after.case-b10-tabs-wrap .tab { max-width: 120px; white-space: normal; }
.team { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--gap); }
.member { display: flex; align-items: center; gap: 12px; }
.member img { width: 48px; height: 48px; border-radius: 50%; }
.after.case-b20-avatar-aspect .member img { height: 64px; }
.after.case-c10-grid-gap .vgrid { gap: 20px; }
@media (max-width: 600px) { .team { grid-template-columns: minmax(0, 1fr); } }
</style>
