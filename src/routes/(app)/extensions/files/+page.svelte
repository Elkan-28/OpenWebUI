<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { toast } from 'svelte-sonner';
	import { uploadFile, getFiles, deleteFileById } from '$lib/apis/files';
	import { rebuildFileRag, fetchFileChunksPreview } from '$lib/apis/extensionFiles';

	const i18n = getContext<Writable<i18nType>>('i18n');

	type Row = {
		id: string;
		filename: string;
		size?: number;
		parsed?: boolean;
		parse_error?: string | null;
		meta?: { chunks?: number };
	};

	type Job = {
		file: File;
		status: 'pending' | 'uploading' | 'done' | 'error';
		id?: string;
		preview?: string;
		error?: string;
	};

	let list: Row[] = [];
	let loading = false;
	let jobs: Job[] = [];
	let previewId: string | null = null;
	let previewText = '';
	let previewChunks: { content_preview: string; position: number }[] = [];
	let inputEl: HTMLInputElement | null = null;

	async function refreshList() {
		const token = localStorage.token;
		if (!token) return;
		loading = true;
		try {
			const raw = await getFiles(token);
			list = Array.isArray(raw) ? raw : [];
		} catch {
			list = [];
			toast.error($i18n.t('Failed to load files'));
		} finally {
			loading = false;
		}
	}

	onMount(refreshList);

	function onPick(e: Event) {
		const t = e.target as HTMLInputElement;
		const picked = t.files ? Array.from(t.files) : [];
		if (!picked.length) return;
		jobs = [...jobs, ...picked.map((file) => ({ file, status: 'pending' as const }))];
		t.value = '';
	}

	async function runBatch() {
		const token = localStorage.token;
		if (!token) {
			toast.error($i18n.t('Not signed in'));
			return;
		}
		for (let i = 0; i < jobs.length; i++) {
			const j = jobs[i];
			if (j.status !== 'pending') continue;
			jobs[i] = { ...j, status: 'uploading' };
			jobs = jobs;
			try {
				const res = await uploadFile(token, j.file, null, true);
				if (!res?.id) throw new Error('No file id');
				const preview = res.parse_error
					? `Parse error: ${res.parse_error}`
					: (res as { meta?: { chars?: number } }).meta?.chars != null
						? `Parsed OK · ${(res as { meta: { chars: number } }).meta.chars} chars`
						: 'Uploaded';
				jobs[i] = {
					...jobs[i],
					status: 'done',
					id: res.id,
					preview
				};
			} catch (err: unknown) {
				const msg = typeof err === 'string' ? err : (err as Error)?.message ?? 'Upload failed';
				jobs[i] = { ...jobs[i], status: 'error', error: String(msg) };
			}
			jobs = jobs;
		}
		await refreshList();
		toast.success($i18n.t('Batch finished'));
	}

	function clearJobs() {
		jobs = [];
	}

	async function openPreview(row: Row) {
		previewId = row.id;
		previewText = '';
		previewChunks = [];
		const token = localStorage.token;
		if (!token) return;
		try {
			const { getFileById } = await import('$lib/apis/files');
			const detail = await getFileById(token, row.id);
			const content = (detail as { data?: { content?: string } })?.data?.content ?? '';
			previewText = content.slice(0, 12_000) + (content.length > 12_000 ? '\n…' : '');
			previewChunks = await fetchFileChunksPreview(token, row.id, 8);
		} catch {
			previewText = row.parse_error || $i18n.t('Could not load preview');
		}
	}

	async function onRebuild(id: string) {
		const token = localStorage.token;
		if (!token) return;
		try {
			await rebuildFileRag(token, id);
			toast.success($i18n.t('RAG rebuild complete'));
			await refreshList();
		} catch (e: unknown) {
			toast.error(String((e as Error)?.message ?? e));
		}
	}

	async function onDelete(id: string) {
		const token = localStorage.token;
		if (!token) return;
		if (!confirm($i18n.t('Delete this file?'))) return;
		try {
			await deleteFileById(token, id);
			toast.success($i18n.t('Deleted'));
			if (previewId === id) previewId = null;
			await refreshList();
		} catch {
			toast.error($i18n.t('Delete failed'));
		}
	}
</script>

<div class="max-w-6xl mx-auto px-2 py-4 space-y-6">
	<div class="flex flex-wrap items-center justify-between gap-3">
		<div>
			<h1 class="text-xl font-semibold text-gray-900 dark:text-white">
				{$i18n.t('File uploads')}
			</h1>
			<p class="text-sm text-gray-600 dark:text-gray-400">
				{$i18n.t('Batch upload, parsing status, and RAG chunk preview')}
			</p>
		</div>
		<button
			type="button"
			class="px-3 py-1.5 rounded-xl text-sm border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-900"
			on:click={refreshList}
			disabled={loading}
		>
			{loading ? $i18n.t('Loading...') : $i18n.t('Refresh')}
		</button>
	</div>

	<div
		class="rounded-2xl border border-dashed border-gray-300 dark:border-gray-700 p-6 bg-gray-50/50 dark:bg-gray-900/30"
	>
		<input
			bind:this={inputEl}
			type="file"
			multiple
			class="hidden"
			on:change={onPick}
		/>
		<button
			type="button"
			class="w-full py-8 text-sm text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white"
			on:click={() => inputEl?.click()}
		>
			{$i18n.t('Click to choose files (multiple)')}
		</button>
		{#if jobs.length}
			<div class="flex flex-wrap gap-2 mt-4">
				<button
					type="button"
					class="px-4 py-2 rounded-xl text-sm font-medium bg-black text-white dark:bg-white dark:text-black"
					on:click={runBatch}
				>
					{$i18n.t('Upload & parse all')}
				</button>
				<button
					type="button"
					class="px-4 py-2 rounded-xl text-sm border border-gray-300 dark:border-gray-600"
					on:click={clearJobs}
				>
					{$i18n.t('Clear queue')}
				</button>
			</div>
			<ul class="mt-4 space-y-2 text-sm">
				{#each jobs as j, idx (idx)}
					<li
						class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gray-200 dark:border-gray-800 px-3 py-2"
					>
						<span class="font-medium truncate">{j.file.name}</span>
						<span class="text-xs text-gray-500">
							{j.status === 'pending' && $i18n.t('pending')}
							{j.status === 'uploading' && $i18n.t('uploading…')}
							{j.status === 'done' && (j.preview ?? 'OK')}
							{j.status === 'error' && (j.error ?? 'Error')}
						</span>
					</li>
				{/each}
			</ul>
		{/if}
	</div>

	<div class="rounded-2xl border border-gray-200 dark:border-gray-800 overflow-hidden">
		<div class="px-4 py-2 bg-gray-50 dark:bg-gray-900/50 text-sm font-medium border-b border-gray-200 dark:border-gray-800">
			{$i18n.t('Library')}
		</div>
		<div class="divide-y divide-gray-100 dark:divide-gray-850 max-h-[420px] overflow-auto">
			{#each list as row (row.id)}
				<div
					class="px-4 py-3 flex flex-wrap items-center gap-3 text-sm hover:bg-gray-50/80 dark:hover:bg-gray-900/40"
				>
					<div class="flex-1 min-w-[200px]">
						<div class="font-medium text-gray-900 dark:text-white">{row.filename}</div>
						<div class="text-xs text-gray-500">
							{row.id.slice(0, 8)}… · {Math.floor((row.size ?? 0) / 1024)} KB · chunks:
							{row.meta?.chunks ?? 0}
							{#if row.parse_error}
								· <span class="text-amber-600">{row.parse_error}</span>
							{/if}
						</div>
					</div>
					<div class="flex flex-wrap gap-2">
						<button
							type="button"
							class="px-2 py-1 rounded-lg text-xs bg-gray-100 dark:bg-gray-800"
							on:click={() => openPreview(row)}
						>
							{$i18n.t('Preview')}
						</button>
						<button
							type="button"
							class="px-2 py-1 rounded-lg text-xs bg-gray-100 dark:bg-gray-800"
							on:click={() => onRebuild(row.id)}
						>
							{$i18n.t('Rebuild RAG')}
						</button>
						<button
							type="button"
							class="px-2 py-1 rounded-lg text-xs text-red-600 dark:text-red-400"
							on:click={() => onDelete(row.id)}
						>
							{$i18n.t('Delete')}
						</button>
					</div>
				</div>
			{:else}
				<div class="p-8 text-center text-gray-500 text-sm">
					{loading ? $i18n.t('Loading...') : $i18n.t('No files found')}
				</div>
			{/each}
		</div>
	</div>

	{#if previewId}
		<div
			class="rounded-2xl border border-gray-200 dark:border-gray-800 p-4 space-y-3 bg-white dark:bg-gray-950"
		>
			<div class="flex justify-between items-center">
				<h2 class="text-sm font-semibold">{$i18n.t('Preview')}</h2>
				<button
					type="button"
					class="text-xs text-gray-500"
					on:click={() => {
						previewId = null;
					}}>{$i18n.t('Close')}</button
				>
			</div>
			{#if previewChunks.length}
				<div class="text-xs font-medium text-gray-500">{$i18n.t('Chunk previews')}</div>
				<ul class="space-y-1 text-xs font-mono text-gray-700 dark:text-gray-300">
					{#each previewChunks as c}
						<li class="border border-gray-100 dark:border-gray-850 rounded-lg p-2">
							<span class="text-gray-400">#{c.position}</span>
							{c.content_preview}
						</li>
					{/each}
				</ul>
			{/if}
			<pre
				class="text-xs whitespace-pre-wrap font-mono max-h-80 overflow-auto bg-gray-50 dark:bg-gray-900 p-3 rounded-xl border border-gray-100 dark:border-gray-850">{previewText}</pre>
		</div>
	{/if}
</div>
