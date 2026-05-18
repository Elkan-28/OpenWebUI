import type { PyodideInterface } from 'pyodide';

/** Subset OTF (~8 MB); cached under /mnt/fonts (IDBFS) after first download. */
const NOTO_SC_URL =
	'https://cdn.jsdelivr.net/gh/notofonts/noto-cjk@main/Sans/SubsetOTF/SC/NotoSansSC-Regular.otf';

export const PYODIDE_NOTO_SC_VFS_PATH = '/mnt/fonts/NotoSansSC-Regular.otf';

/**
 * Ensure Noto Sans SC is on the Pyodide virtual FS so matplotlib can render CJK.
 * Default path is under /mnt (IDBFS in chat worker). Use e.g. /tmp/... for kernels without /mnt.
 */
export async function ensureNotoSansScFontFile(
	pyodide: PyodideInterface,
	vfsPath: string = PYODIDE_NOTO_SC_VFS_PATH
): Promise<void> {
	const FS = pyodide.FS;
	try {
		FS.stat(vfsPath);
		return;
	} catch {
		/* download */
	}
	const lastSlash = vfsPath.lastIndexOf('/');
	const dir = lastSlash > 0 ? vfsPath.slice(0, lastSlash) : '/';
	FS.mkdirTree(dir);
	const res = await fetch(NOTO_SC_URL, { mode: 'cors' });
	if (!res.ok) {
		throw new Error(`Noto Sans SC download failed: HTTP ${res.status}`);
	}
	const buf = new Uint8Array(await res.arrayBuffer());
	FS.writeFile(vfsPath, buf);
	if (vfsPath.startsWith('/mnt/')) {
		await new Promise<void>((resolve, reject) => {
			(FS as any).syncfs(false, (err: Error | null) => (err ? reject(err) : resolve()));
		});
	}
}

/** If the snippet only requests SimHei (unavailable in Pyodide), prefer Noto first. */
export function patchMatplotlibSimHeiFontPrefs(code: string): string {
	return code.replace(
		/rcParams\s*\[\s*['"]font\.sans-serif['"]\s*\]\s*=\s*\[\s*(['"])SimHei\1\s*\]/g,
		"rcParams['font.sans-serif'] = ['Noto Sans SC', $1SimHei$1]"
	);
}
