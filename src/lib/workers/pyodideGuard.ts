/**
 * Pyodide omits parts of the CPython stdlib (no real OS/display/tk).
 * Return a short user-facing message when `code` cannot run in-browser.
 */
export function getPyodideBlockedCodeMessage(code: string): string | null {
	if (/\bimport\s+turtle\b/.test(code) || /\bfrom\s+turtle\b/.test(code)) {
		return [
			'Pyodide（浏览器内 Python）不包含 turtle 模块（无本地图形窗口）。',
			'The turtle module is not available in Pyodide; see https://pyodide.org/en/stable/usage/loading-packages.html',
			'Use matplotlib instead (e.g. import matplotlib.pyplot as plt), or in Admin → Settings → Code Execution switch the engine to Jupyter / a backend that supports turtle.'
		].join('\n');
	}
	return null;
}
