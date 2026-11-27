import {build} from 'esbuild';
import {mkdir,copyFile} from 'node:fs/promises';
await mkdir('frontend/dist/assets',{recursive:true});
await build({entryPoints:['frontend/src/app.js'],bundle:true,minify:true,format:'esm',outdir:'frontend/dist/assets',loader:{'.woff':'file','.woff2':'file','.ttf':'file'},assetNames:'fonts/[name]-[hash]',splitting:true});
await copyFile('frontend/index.html','frontend/dist/index.html');
