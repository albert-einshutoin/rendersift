<script setup>
import { computed, nextTick, onMounted, ref } from 'vue';

const columns = ['Backlog', 'In review', 'Done'];
const cards = ref([
  { id: 1, title: 'Diff heatmap for PR comments', col: 'Backlog', tag: 'feature', pts: 5 },
  { id: 2, title: 'Fix flaky font swap on /pricing', col: 'In review', tag: 'bug', pts: 2 },
  { id: 3, title: 'Viewport presets: 390×844', col: 'Done', tag: 'feature', pts: 1 },
  { id: 4, title: 'Cache layout trees between runs', col: 'Backlog', tag: 'perf', pts: 8 },
  { id: 5, title: 'Overflow detector false positive on <pre>', col: 'In review', tag: 'bug', pts: 3 },
  { id: 6, title: '日本語ページの折り返し確認', col: 'Backlog', tag: 'i18n', pts: 2 },
  { id: 7, title: 'MCP: return selector paths', col: 'Done', tag: 'feature', pts: 3 },
]);
const byCol = computed(() => Object.fromEntries(columns.map((c) => [c, cards.value.filter((k) => k.col === c)])));
const total = (c) => byCol.value[c].reduce((n, k) => n + k.pts, 0);
const settled = ref(false);

onMounted(async () => {
  // Simulate a drag-and-drop: move card 4 to "In review" after first paint.
  await new Promise((r) => setTimeout(r, 100));
  cards.value = cards.value.map((k) => (k.id === 4 ? { ...k, col: 'In review' } : k));
  await nextTick();
  setTimeout(() => { settled.value = true; window.__p0WhenLoaded().then(window.__p0MarkReady); }, 450);
});
</script>

<template>
  <header class="site"><span class="brand">Fieldnotes</span><nav aria-label="Main"><a href="#" aria-current="page">Board</a><a href="#">Settings</a></nav></header>
  <main>
    <h1>Sprint 42 <small class="muted">{{ cards.length }} cards</small></h1>
    <div class="board">
      <section v-for="c in columns" :key="c" class="col">
        <h2>{{ c }} <span class="pts">{{ total(c) }} pts</span></h2>
        <TransitionGroup name="move" tag="ul">
          <li v-for="k in byCol[c]" :key="k.id" class="kcard" :class="'t-' + k.tag">
            <span class="tag">{{ k.tag }}</span><p>{{ k.title }}</p><small>#{{ k.id }} · {{ k.pts }} pts</small>
          </li>
        </TransitionGroup>
      </section>
    </div>
    <p class="muted" v-if="settled">Board synced.</p>
  </main>
</template>

<style>
.board { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; align-items: start; }
.col { background: #f1ead9; border-radius: 10px; padding: .75rem; }
.col h2 { font-size: 1rem; display: flex; justify-content: space-between; margin: 0 0 .5rem; }
.col ul { list-style: none; margin: 0; padding: 0; display: grid; gap: .5rem; min-height: 3rem; }
.kcard { background: #fff; border-radius: 8px; padding: .6rem .7rem; box-shadow: 0 1px 2px rgba(0,0,0,.08); border-left: 4px solid var(--line); }
.kcard p { margin: .3rem 0; } .t-bug { border-left-color: var(--accent); } .t-perf { border-left-color: var(--accent-2); } .t-i18n { border-left-color: var(--warn); }
.pts { color: var(--muted); font-weight: 400; }
.move-move, .move-enter-active, .move-leave-active { transition: all .3s ease; }
.move-enter-from, .move-leave-to { opacity: 0; transform: translateY(10px); }
.move-leave-active { position: absolute; }
@media (max-width: 600px) { .board { grid-template-columns: 1fr; } }
</style>
