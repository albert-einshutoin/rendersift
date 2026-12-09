// Next serves on its own port, so copy the shared fixture assets into public/.
import { cpSync, rmSync } from 'node:fs';
const root = new URL('../../', import.meta.url);
for (const dir of ['shared', 'fonts', 'img']) {
  rmSync(new URL(`public/${dir}`, import.meta.url), { recursive: true, force: true });
  cpSync(new URL(dir, root), new URL(`public/${dir}`, import.meta.url), { recursive: true });
}
