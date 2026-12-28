# Libraries that the app uses

Kept here, unchanged, so that the app works offline and needs no build step.

| File | What it is | Licence |
|---|---|---|
| `three.js` | [three.js](https://threejs.org) 0.188.0, only the parts listed in `three.entry.js`, in one minified file | MIT, `three.LICENSE` |
| `manifold.js`, `manifold.wasm` | [Manifold](https://github.com/elalish/manifold) 4.0.0 (`manifold-3d` on npm), which joins and cuts solids | Apache-2.0, `manifold.LICENSE` |

When the app needs another part of three.js, add its name to `three.entry.js`. To make `three.js` again, in an empty folder with a copy of `three.entry.js`:

```sh
npm install three@0.188.0 esbuild@0.28.2
npx esbuild three.entry.js --bundle --format=esm --minify --outfile=three.js
```

The Manifold files are copied from the npm package as they are.
