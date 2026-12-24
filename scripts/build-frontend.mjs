import { readFile, rm, writeFile } from "node:fs/promises";
import { gunzipSync, gzipSync } from "node:zlib";

import { build } from "esbuild";

import { loaderSource } from "./bundle-loader.mjs";
import { entries, shared } from "./bundle-entries.mjs";

// Astryx declares its design tokens on `:root`, which never matches inside a
// shadow root. Hosts such as marimo adopt the widget CSS into one, so the
// tokens also need to land on the shadow host for the rules to resolve.
async function scopeRootTokensToHost(cssFile) {
  let css;
  try {
    css = await readFile(cssFile, "utf8");
  } catch (error) {
    if (error.code === "ENOENT") {
      return;
    }
    throw error;
  }
  await writeFile(cssFile, css.replaceAll(/:root(?=[\s,{])/g, ":root,:host"));
}

// The kernel sends this file to the page as it is, so only the compressed code ships.
// gzip output can differ between machines and Node versions, and the workflows
// compare the committed files after a rebuild, so a file that already holds this
// code stays as it is.
async function compressBundle(file, code) {
  const target = `${file}.gz`;
  const current = await readFile(target)
    .then(gunzipSync)
    .catch(() => null);
  if (!current?.equals(code)) {
    await writeFile(target, gzipSync(code, { level: 9 }));
  }
  await rm(file);
}

for (const [entryPoint, outfile, options] of entries) {
  await build({ ...shared, ...options, entryPoints: [entryPoint], outfile });
  if (outfile.endsWith(".bundle.js")) {
    const code = await readFile(outfile);
    await writeFile(outfile.replace(/\.bundle\.js$/, ".loader.js"), loaderSource(outfile, code));
    await compressBundle(outfile, code);
  }
  if (outfile.endsWith(".js")) {
    await scopeRootTokensToHost(outfile.replace(/\.js$/, ".css"));
  }
}
