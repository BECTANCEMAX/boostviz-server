// Construit l'overlay et l'admin du LIVE (réutilise draw.ts / sky.ts / rhythm.ts du générateur vidéo)
import {build} from '../../remotion/node_modules/esbuild/lib/main.js';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const shim = path.join(here, 'src/shim-remotion.ts');
const watch = process.argv.includes('--watch');

const common = {
  bundle: true,
  minify: !watch,
  sourcemap: true,
  target: ['chrome100'],
  outdir: path.join(here, 'dist'),
  nodePaths: [path.join(here, '../../remotion/node_modules')],
  alias: {remotion: shim},
  loader: {'.woff2': 'file', '.woff': 'file'},
  logLevel: 'info',
};
await build({...common, entryPoints: [path.join(here, 'src/overlay.ts'), path.join(here, 'src/admin.ts')]});
