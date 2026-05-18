import { loadPyodide, type PyodideInterface } from 'pyodide';

import {
	ensureNotoSansScFontFile,
	patchMatplotlibSimHeiFontPrefs
} from '../workers/pyodideCjkFont';
import { getPyodideBlockedCodeMessage } from '../workers/pyodideGuard';

declare global {
	interface Window {
		stdout: string | null;
		stderr: string | null;
		pyodide: PyodideInterface;
		cells: Record<string, CellState>;
		indexURL: string;
	}
}

type CellState = {
	id: string;
	status: 'idle' | 'running' | 'completed' | 'error';
	result: any;
	stdout: string;
	stderr: string;
};

/** MEMFS path (kernel worker has no /mnt IDBFS mount). */
const KERNEL_NOTO_VFS = '/tmp/NotoSansSC-Regular.otf';

const initializePyodide = async () => {
	// Ensure Pyodide is loaded once and cached in the worker's global scope
	if (!self.pyodide) {
		self.indexURL = '/pyodide/';
		self.stdout = '';
		self.stderr = '';
		self.cells = {};

		self.pyodide = await loadPyodide({
			indexURL: self.indexURL,
			checkIntegrity: false
		} as Parameters<typeof loadPyodide>[0]);

		const pyApi = self.pyodide as unknown as {
			loadPackage?: (
				names: string | string[],
				opts?: { checkIntegrity?: boolean; [k: string]: unknown }
			) => Promise<unknown>;
			loadPackagesFromImports?: (
				code: string,
				opts?: { checkIntegrity?: boolean; [k: string]: unknown }
			) => Promise<unknown>;
		};
		if (typeof pyApi.loadPackage === 'function') {
			const orig = pyApi.loadPackage.bind(self.pyodide);
			pyApi.loadPackage = (names, options) =>
				orig(names, { checkIntegrity: false, ...(options ?? {}) });
		}
		if (typeof pyApi.loadPackagesFromImports === 'function') {
			const origImp = pyApi.loadPackagesFromImports.bind(self.pyodide);
			pyApi.loadPackagesFromImports = (code, options) =>
				origImp(code, { checkIntegrity: false, ...(options ?? {}) });
		}
	}
};

const executeCode = async (id: string, code: string) => {
	if (!self.pyodide) {
		await initializePyodide();
	}

	// Update the cell state to "running"
	self.cells[id] = {
		id,
		status: 'running',
		result: null,
		stdout: '',
		stderr: ''
	};

	// Redirect stdout/stderr to stream updates
	self.pyodide.setStdout({
		batched: (msg: string) => {
			self.cells[id].stdout += msg;
			self.postMessage({ type: 'stdout', id, message: msg });
		}
	});
	self.pyodide.setStderr({
		batched: (msg: string) => {
			self.cells[id].stderr += msg;
			self.postMessage({ type: 'stderr', id, message: msg });
		}
	});

	const blocked = getPyodideBlockedCodeMessage(code);
	if (blocked) {
		self.cells[id].status = 'error';
		self.cells[id].stderr = blocked;
		self.postMessage({
			type: 'result',
			id,
			state: self.cells[id]
		});
		return;
	}

	try {
		let codeToRun = code;
		if (/\bmatplotlib\b/.test(code)) {
			try {
				await ensureNotoSansScFontFile(self.pyodide, KERNEL_NOTO_VFS);
				await self.pyodide.runPythonAsync(`
import os
os.environ["MPLBACKEND"] = "AGG"
import os as __o
_fp = r"${KERNEL_NOTO_VFS}"
if __o.path.isfile(_fp):
    import matplotlib.font_manager as __fm
    try:
        __fm.fontManager.addfont(_fp)
    except Exception:
        pass
import matplotlib as __mpl
__mpl.rcParams["font.sans-serif"] = [
    "Noto Sans SC",
    "Noto Sans CJK SC",
    "SimHei",
    "Microsoft YaHei",
    "DejaVu Sans",
    "sans-serif",
]
__mpl.rcParams["axes.unicode_minus"] = False
`);
			} catch (_e) {
				/* CJK font optional */
			}
			codeToRun = patchMatplotlibSimHeiFontPrefs(code);
		}

		// Dynamically load required packages based on imports in the Python code
		await self.pyodide.loadPackagesFromImports(codeToRun, {
			messageCallback: (msg: string) => {
				self.postMessage({ type: 'stdout', id, package: true, message: `[package] ${msg}` });
			},
			errorCallback: (msg: string) => {
				self.postMessage({ type: 'stderr', id, package: true, message: `[package] ${msg}` });
			}
		});

		// Execute the Python code
		const result = await self.pyodide.runPythonAsync(codeToRun);
		self.cells[id].result = result;
		self.cells[id].status = 'completed';
	} catch (error) {
		self.cells[id].status = 'error';
		self.cells[id].stderr += `\n${error.toString()}`;
	} finally {
		// Notify parent thread when execution completes
		self.postMessage({
			type: 'result',
			id,
			state: self.cells[id]
		});
	}
};

// Handle messages from the main thread
self.onmessage = async (event) => {
	const { type, id, code, ...args } = event.data;

	switch (type) {
		case 'initialize':
			await initializePyodide();
			self.postMessage({ type: 'initialized' });
			break;

		case 'execute':
			if (id && code) {
				await executeCode(id, code);
			}
			break;

		case 'getState':
			self.postMessage({
				type: 'kernelState',
				state: self.cells
			});
			break;

		case 'terminate':
			// Explicitly clear the worker for cleanup
			for (const key in self.cells) delete self.cells[key];
			self.close();
			break;

		default:
			console.error(`Unknown message type: ${type}`);
	}
};
