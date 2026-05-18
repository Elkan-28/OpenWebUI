import fs from 'node:fs';
import path from 'node:path';

import basicSsl from '@vitejs/plugin-basic-ssl';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig, loadEnv } from 'vite';
import type { Plugin } from 'vite';

import { viteStaticCopy } from 'vite-plugin-static-copy';

/** Avoid SPA HTML for missing `/pyodide/*` (clear 404 instead of bogus JSON/asm errors). */
function pyodideMissingAssetGuard(): Plugin {
	const rootStaticPyodide = (cwd: string) => path.resolve(cwd, 'static', 'pyodide');
	return {
		name: 'pyodide-missing-asset-guard',
		enforce: 'pre',
		configureServer(server) {
			server.middlewares.use((req, res, next) => {
				const raw = req.url?.split('?')[0] ?? '';
				if (!raw.startsWith('/pyodide/')) {
					next();
					return;
				}
				const cwd = process.cwd();
				const base = rootStaticPyodide(cwd);
				const abs = path.resolve(cwd, 'static', raw.replace(/^\//, ''));
				const rel = path.relative(base, abs);
				if (rel.startsWith('..') || path.isAbsolute(rel)) {
					next();
					return;
				}
				try {
					if (fs.statSync(abs).isFile()) {
						next();
						return;
					}
				} catch {
					// missing or not a file
				}
				res.statusCode = 404;
				res.setHeader('Content-Type', 'text/plain; charset=utf-8');
				res.end(
					`Missing Pyodide file: ${raw}\n\n` +
						`From the project root run:\n  npm run pyodide:fetch\n` +
						`then restart the dev server (npm run dev).\n`
				);
			});
		}
	};
}

export default defineConfig(({ mode }) => {
	const env = loadEnv(mode, process.cwd(), '');
	const devHttps =
		env.DEV_USE_HTTPS === '1' ||
		env.DEV_USE_HTTPS === 'true' ||
		env.VITE_DEV_USE_HTTPS === '1' ||
		env.VITE_DEV_USE_HTTPS === 'true';

	const sslKey = env.DEV_SSL_KEY?.trim();
	const sslCert = env.DEV_SSL_CERT?.trim();
	const useCustomSsl = Boolean(
		sslKey && sslCert && fs.existsSync(sslKey) && fs.existsSync(sslCert)
	);

	const plugins = [
		pyodideMissingAssetGuard(),
		...(devHttps && !useCustomSsl ? [basicSsl()] : []),
		sveltekit(),
		viteStaticCopy({
			targets: [
				{
					src: 'node_modules/onnxruntime-web/dist/*.jsep.*',

					dest: 'wasm'
				}
			]
		})
	];

	const server = devHttps
		? {
				host: true,
				https: useCustomSsl
					? {
							key: fs.readFileSync(sslKey as string),
							cert: fs.readFileSync(sslCert as string)
						}
					: {}
			}
		: undefined;

	return {
		plugins,
		...(server ? { server } : {}),
		define: {
			APP_VERSION: JSON.stringify(process.env.npm_package_version),
			APP_BUILD_HASH: JSON.stringify(process.env.APP_BUILD_HASH || 'dev-build')
		},
		build: {
			sourcemap: true
		},
		worker: {
			format: 'es'
		},
		esbuild: {
			pure: process.env.ENV === 'dev' ? [] : ['console.log', 'console.debug', 'console.error']
		}
	};
});
