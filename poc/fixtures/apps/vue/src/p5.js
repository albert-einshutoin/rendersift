// P0.5 pair fixtures (Vue). ?case=<id>&v=before|after picks the page and its variant.
import { createApp } from 'vue';
import Pairs from './Pairs.vue';

const params = new URLSearchParams(location.search);
const kase = params.get('case') || '';
const after = params.get('v') === 'after';
document.documentElement.classList.add(after ? 'after' : 'before', `case-${kase}`);
createApp(Pairs, { kase, after }).mount('#app');
