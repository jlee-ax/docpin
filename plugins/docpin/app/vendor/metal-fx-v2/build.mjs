import { mkdtemp, readFile, writeFile, copyFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { execFileSync } from 'node:child_process';
import { withIdleBend } from './idle-bend.mjs';

const directory = dirname(fileURLToPath(import.meta.url));
const temporary = await mkdtemp(join(tmpdir(), 'docpin-metal-v2-'));
try {
  await writeFile(join(temporary, 'package.json'), '{"private":true,"type":"module"}\n');
  execFileSync('npm', ['install', '--ignore-scripts', '--no-audit', '--no-fund', '--save-exact',
    'metal-fx@2.0.10', 'react@18.3.1', 'react-dom@18.3.1', 'scheduler@0.23.2',
    'loose-envify@1.4.0', 'js-tokens@4.0.0', 'esbuild@0.25.10'], { cwd: temporary, stdio: 'inherit' });
  const modules = join(temporary, 'node_modules');
  const { build } = await import(pathToFileURL(join(modules, 'esbuild/lib/main.js')));
  await build({
    entryPoints: [join(directory, 'search-metal-source.mjs')],
    outfile: join(directory, 'search-metal.js'),
    nodePaths: [modules],
    bundle: true,
    minify: true,
    format: 'esm',
    target: ['es2020'],
    define: { 'process.env.NODE_ENV': '"production"' },
    legalComments: 'eof',
    banner: { js: '/* metal-fx 2.0.10; React/ReactDOM 18.3.1. See LICENSE, NOTICE, and LICENSES.txt. */' },
    plugins: [{
      name: 'isolate-metal-css',
      setup(builder) {
        builder.onLoad({ filter: /metal-fx\/dist\/index\.es\.js$/ }, async ({ path }) => ({
          contents: withIdleBend(await readFile(path, 'utf8'))
            .replaceAll('metal-fx-', 'docpin-mfx2-')
            .replaceAll('mfx-bend-style', 'docpin-mfx2-bend-style')
            .replaceAll('mfx-bare-style', 'docpin-mfx2-bare-style'),
          loader: 'js',
          resolveDir: dirname(path),
        }));
      },
    }],
  });
  await copyFile(join(modules, 'metal-fx/LICENSE'), join(directory, 'LICENSE'));
  await copyFile(join(modules, 'metal-fx/NOTICE'), join(directory, 'NOTICE'));
  const licenses = await Promise.all(['react', 'react-dom', 'scheduler'].map(async (name) =>
    `${name}\n${await readFile(join(modules, name, 'LICENSE'), 'utf8')}`));
  await writeFile(join(directory, 'LICENSES.txt'), licenses.join('\n\n'));
} finally {
  await rm(temporary, { recursive: true, force: true });
}
