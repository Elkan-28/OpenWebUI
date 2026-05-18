<script lang="ts">
	import { browser } from '$app/environment';
	import { onMount, onDestroy } from 'svelte';
	import { executeCode } from '$lib/apis/utils';

	let container: HTMLDivElement | null = null;
	let editor: import('monaco-editor').editor.IStandaloneCodeEditor | null = null;

	let stdout = '';
	let stderr = '';
	let images: string[] = [];
	let status = '';
	let running = false;

	const defaultCode = `import math
import matplotlib.pyplot as plt
import numpy as np

print("sqrt(16) =", math.sqrt(16))
x = np.linspace(0, 2 * np.pi, 50)
plt.plot(x, np.sin(x))
plt.title("sin(x)")
plt.show()
`;

	onMount(async () => {
		if (!browser || !container) return;

		const monaco = await import('monaco-editor');
		const EditorWorker = (
			await import('monaco-editor/esm/vs/editor/editor.worker?worker')
		).default;

		(
			self as unknown as {
				MonacoEnvironment?: { getWorker: () => Worker };
			}
		).MonacoEnvironment = {
			getWorker() {
				return new EditorWorker();
			}
		};

		const dark = typeof document !== 'undefined' && document.documentElement.classList.contains('dark');
		editor = monaco.editor.create(container, {
			value: defaultCode,
			language: 'python',
			theme: dark ? 'vs-dark' : 'vs',
			automaticLayout: true,
			fontSize: 14,
			minimap: { enabled: true },
			scrollBeyondLastLine: false,
			tabSize: 4
		});
	});

	onDestroy(() => {
		editor?.dispose();
		editor = null;
	});

	async function runCode() {
		if (!editor) return;
		const code = editor.getValue();
		const token = localStorage.token;
		if (!token) {
			stderr = 'Not signed in';
			return;
		}
		running = true;
		stdout = '';
		stderr = '';
		images = [];
		status = '';
		try {
			const res = await executeCode(token, code, 120);
			stdout = (res?.stdout as string) ?? '';
			stderr = (res?.stderr as string) ?? '';
			images = (res?.images_base64 as string[]) ?? [];
			status = (res?.status as string) ?? '';
			if (res?.error) {
				stderr = stderr ? `${stderr}\n${res.error}` : String(res.error);
			}
		} catch (e: unknown) {
			const err = e as { detail?: string; message?: string };
			stderr = err?.detail ?? err?.message ?? JSON.stringify(e);
		} finally {
			running = false;
		}
	}
</script>

<div class="flex flex-col gap-4 h-full min-h-[480px]">
	<div class="flex flex-wrap items-center gap-2">
		<button
			type="button"
			class="px-4 py-2 rounded-xl text-sm font-medium bg-black text-white hover:bg-gray-800 dark:bg-white dark:text-black dark:hover:bg-gray-200 disabled:opacity-50 transition"
			disabled={running || !editor}
			on:click={runCode}
		>
			{running ? 'Running…' : 'Run'}
		</button>
		{#if status}
			<span class="text-xs text-gray-500 dark:text-gray-400">status: {status}</span>
		{/if}
	</div>

	<div
		bind:this={container}
		class="flex-1 min-h-[320px] rounded-xl border border-gray-200 dark:border-gray-800 overflow-hidden bg-white dark:bg-gray-950"
	></div>

	<div class="grid md:grid-cols-2 gap-4">
		<div
			class="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900/50 p-3 min-h-[120px]"
		>
			<div class="text-xs font-semibold text-gray-500 dark:text-gray-400 mb-1">stdout</div>
			<pre class="text-sm whitespace-pre-wrap font-mono text-gray-900 dark:text-gray-100">{stdout ||
				'—'}</pre>
		</div>
		<div
			class="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900/50 p-3 min-h-[120px]"
		>
			<div class="text-xs font-semibold text-gray-500 dark:text-gray-400 mb-1">stderr</div>
			<pre class="text-sm whitespace-pre-wrap font-mono text-red-700 dark:text-red-300">{stderr ||
				'—'}</pre>
		</div>
	</div>

	{#if images?.length}
		<div class="space-y-2">
			<div class="text-sm font-medium text-gray-700 dark:text-gray-200">Plots</div>
			<div class="grid gap-3 sm:grid-cols-2">
				{#each images as img, i (i)}
					<img
						src={`data:image/png;base64,${img}`}
						alt="Plot {i + 1}"
						class="rounded-lg border border-gray-200 dark:border-gray-800 max-w-full bg-white"
					/>
				{/each}
			</div>
		</div>
	{/if}
</div>
