// Installed into the prepare-time Pyodide env then frozen into `pyodide-lock.json`.
// `black` is omitted here: micropip resolves it from PyPI with deps like `mypy-extensions`
// that break under Node; we install Black + deps via `pypiPackages` / `downloadPyPIWheels` instead.
const packages = [
	'micropip',
	'packaging',
	'requests',
	'beautifulsoup4',
	'numpy',
	'pandas',
	'matplotlib',
	'scikit-learn',
	'scipy',
	'regex',
	'sympy',
	'tiktoken',
	'seaborn',
	'pytz',
	'openai',
	'openpyxl'
];

// Pure-Python packages whose wheels must be downloaded from PyPI and saved into
// static/pyodide/ so that the browser can install them offline via micropip.
// Packages already provided by the Pyodide distribution (click, platformdirs,
// typing_extensions, etc.) do NOT need to be listed here.
const pypiPackages = ['black', 'pathspec', 'mypy_extensions', 'pytokens'];

import { loadPyodide } from 'pyodide';
import { setGlobalDispatcher, ProxyAgent } from 'undici';
import { writeFile, readFile, copyFile, readdir, rm, access, mkdir } from 'fs/promises';

/**
 * Loading network proxy configurations from the environment variables.
 * And the proxy config with lowercase name has the highest priority to use.
 */
function initNetworkProxyFromEnv() {
	// we assume all subsequent requests in this script are HTTPS:
	// https://cdn.jsdelivr.net
	// https://pypi.org
	// https://files.pythonhosted.org
	const allProxy = process.env.all_proxy || process.env.ALL_PROXY;
	const httpsProxy = process.env.https_proxy || process.env.HTTPS_PROXY;
	const httpProxy = process.env.http_proxy || process.env.HTTP_PROXY;
	const preferedProxy = httpsProxy || allProxy || httpProxy;
	/**
	 * use only http(s) proxy because socks5 proxy is not supported currently:
	 * @see https://github.com/nodejs/undici/issues/2224
	 */
	if (!preferedProxy || !preferedProxy.startsWith('http')) return;
	let preferedProxyURL;
	try {
		preferedProxyURL = new URL(preferedProxy).toString();
	} catch {
		console.warn(`Invalid network proxy URL: "${preferedProxy}"`);
		return;
	}
	const dispatcher = new ProxyAgent({ uri: preferedProxyURL });
	setGlobalDispatcher(dispatcher);
	console.log(`Initialized network proxy "${preferedProxy}" from env`);
}

async function downloadPackages() {
	console.log('Setting up pyodide + micropip');

	let pyodide;
	try {
		pyodide = await loadPyodide({
			packageCacheDir: 'static/pyodide'
		});
	} catch (err) {
		console.error('Failed to load Pyodide:', err);
		return;
	}

	// Do not `rm static/pyodide` here: it deletes the runtime copied from `node_modules/pyodide`
	// (`pyodide.asm.js`, etc.). Version alignment is handled before `copyPyodide()` at script entry.

	try {
		console.log('Loading micropip package');
		await pyodide.loadPackage('micropip');

		const micropip = pyodide.pyimport('micropip');
		console.log('Downloading Pyodide packages:', packages);

		for (const pkg of packages) {
			try {
				console.log(`Installing package: ${pkg}`);
				await micropip.install(pkg);
			} catch (err) {
				console.warn(`Skipping package "${pkg}" (install failed):`, err?.message || err);
			}
		}

		console.log('Pyodide packages pass done, freezing into lock file');

		try {
			const lockFile = await micropip.freeze();
			await writeFile('static/pyodide/pyodide-lock.json', lockFile);
		} catch (err) {
			console.error('Failed to write lock file:', err);
		}
	} catch (err) {
		console.error('Failed to load or install micropip:', err);
	}
}

async function copyPyodide(options = {}) {
	const { skipLockJson = false } = options;
	console.log('Copying Pyodide files into static directory');
	await mkdir('static/pyodide', { recursive: true });
	// Copy all files from node_modules/pyodide to static/pyodide
	for await (const entry of await readdir('node_modules/pyodide')) {
		if (skipLockJson && entry === 'pyodide-lock.json') {
			continue;
		}
		await copyFile(`node_modules/pyodide/${entry}`, `static/pyodide/${entry}`);
	}
}

/**
 * Download pure-Python wheels from PyPI and save them into static/pyodide/.
 * Also injects entries into pyodide-lock.json so that micropip resolves these
 * packages from the local server instead of fetching them from the internet.
 */
async function downloadPyPIWheels() {
	const lockPath = 'static/pyodide/pyodide-lock.json';
	let lockData;
	try {
		lockData = JSON.parse(await readFile(lockPath, 'utf-8'));
	} catch {
		console.warn('Could not read pyodide-lock.json, skipping PyPI wheel download');
		return;
	}

	for (const pkg of pypiPackages) {
		console.log(`Fetching PyPI metadata for: ${pkg}`);
		const res = await fetch(`https://pypi.org/pypi/${pkg}/json`);
		if (!res.ok) {
			console.error(`Failed to fetch PyPI metadata for ${pkg}: ${res.status}`);
			continue;
		}
		const meta = await res.json();
		const version = meta.info.version;
		const files = meta.urls || [];
		// Find the pure-Python wheel (py3-none-any)
		const wheel = files.find(
			(f) => f.filename.endsWith('.whl') && f.filename.includes('py3-none-any')
		);
		if (!wheel) {
			console.warn(`No pure-Python wheel found for ${pkg}==${version}, skipping`);
			continue;
		}
		const dest = `static/pyodide/${wheel.filename}`;
		// Download wheel if not already present
		try {
			await access(dest);
			console.log(`  Already exists: ${wheel.filename}`);
		} catch {
			console.log(`  Downloading: ${wheel.filename}`);
			const wheelRes = await fetch(wheel.url);
			if (!wheelRes.ok) {
				console.error(`  Failed to download ${wheel.filename}: ${wheelRes.status}`);
				continue;
			}
			const buffer = Buffer.from(await wheelRes.arrayBuffer());
			await writeFile(dest, buffer);
			console.log(`  Saved: ${dest} (${buffer.length} bytes)`);
		}

		// Inject into pyodide-lock.json so micropip resolves locally
		const normalizedName = pkg.replace(/-/g, '_');
		if (!lockData.packages[normalizedName]) {
			lockData.packages[normalizedName] = {
				name: normalizedName,
				version: version,
				file_name: wheel.filename,
				install_dir: 'site',
				sha256: wheel.digests?.sha256 || '',
				package_type: 'package',
				imports: [normalizedName],
				depends: []
			};
			console.log(`  Added ${normalizedName}==${version} to pyodide-lock.json`);
		}
	}

	await writeFile(lockPath, JSON.stringify(lockData, null, 2));
	console.log('Updated pyodide-lock.json with PyPI packages');
}

/**
 * If `static/pyodide` was produced by a different npm `pyodide` version, clear it so the
 * next full `copyPyodide()` does not mix wheels/lock from two releases.
 */
async function removeStaticPyodideIfOutOfSyncWithNodeModules() {
	let nmVer = '';
	try {
		const pj = JSON.parse(await readFile('node_modules/pyodide/package.json', 'utf-8'));
		nmVer = String(pj.version || '').trim();
	} catch {
		return;
	}
	let stVer = '';
	try {
		const pj = JSON.parse(await readFile('static/pyodide/package.json', 'utf-8'));
		stVer = String(pj.version || '').trim();
	} catch {
		return;
	}
	if (stVer && nmVer && stVer !== nmVer) {
		console.log(
			`static/pyodide (${stVer}) does not match node_modules/pyodide (${nmVer}); clearing static/pyodide`
		);
		await rm('static/pyodide', { recursive: true, force: true });
	}
}

async function assertPyodideCorePresent() {
	const required = [
		'static/pyodide/pyodide.asm.js',
		'static/pyodide/python_stdlib.zip',
		'static/pyodide/pyodide-lock.json'
	];
	for (const p of required) {
		try {
			await access(p);
		} catch {
			throw new Error(
				`After pyodide setup, required file is missing: ${p}\n` +
					'Try: rm -rf static/pyodide && npm run pyodide:fetch\n' +
					'(Windows: rmdir /s /q static\\pyodide  then npm run pyodide:fetch)'
			);
		}
	}
}

initNetworkProxyFromEnv();
await removeStaticPyodideIfOutOfSyncWithNodeModules();
// Copy the pinned `node_modules/pyodide` bundle first so `static/pyodide` has `pyodide.asm.js`, etc.
await copyPyodide();
try {
	await downloadPackages();
} finally {
	// Restore wasm/js/stdlib from npm without clobbering `pyodide-lock.json` produced by `micropip.freeze()`.
	await copyPyodide({ skipLockJson: true });
}
await downloadPyPIWheels();
await assertPyodideCorePresent();
