<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { toast } from 'svelte-sonner';
	import {
		loadCustomModelConfig,
		saveCustomModelConfig,
		type CustomModelConfig
	} from '$lib/extensions/customModelConfig';
	import { getFiles } from '$lib/apis/files';

	const i18n = getContext<Writable<i18nType>>('i18n');

	let cfg: CustomModelConfig = loadCustomModelConfig();
	let fileOptions: { id: string; filename: string }[] = [];

	onMount(async () => {
		const token = localStorage.token;
		if (!token) return;
		try {
			const raw = await getFiles(token);
			fileOptions = (Array.isArray(raw) ? raw : []).map((r: { id: string; filename: string }) => ({
				id: r.id,
				filename: r.filename
			}));
		} catch {
			fileOptions = [];
		}
	});

	function persist() {
		saveCustomModelConfig(cfg);
		toast.success($i18n.t('Saved'));
	}

	function toggleFile(id: string) {
		const set = new Set(cfg.contextFileIds ?? []);
		if (set.has(id)) set.delete(id);
		else set.add(id);
		cfg = { ...cfg, contextFileIds: [...set] };
	}
</script>

<div class="max-w-3xl mx-auto px-2 py-4 space-y-6">
	<h1 class="text-xl font-semibold text-gray-900 dark:text-white">
		{$i18n.t('Custom model & context')}
	</h1>
	<p class="text-sm text-gray-600 dark:text-gray-400">
		{$i18n.t('These settings are stored in the browser and merged into chat requests (system prompt, sampling params, extra file IDs).')}
	</p>

	<div class="space-y-4 rounded-2xl border border-gray-200 dark:border-gray-800 p-4">
		<div>
			<label class="block text-sm font-medium mb-1" for="sys-mode">{$i18n.t('System prompt mode')}</label>
			<select
				id="sys-mode"
				class="w-full rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-950 px-3 py-2 text-sm"
				bind:value={cfg.systemPromptMode}
			>
				<option value="append">{$i18n.t('Append to default system prompt')}</option>
				<option value="replace">{$i18n.t('Replace default system prompt')}</option>
			</select>
		</div>

		<div>
			<label class="block text-sm font-medium mb-1" for="sys-ta">{$i18n.t('System prompt')}</label>
			<textarea
				id="sys-ta"
				rows="8"
				class="w-full rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-950 px-3 py-2 text-sm font-mono"
				bind:value={cfg.systemPrompt}
				placeholder={$i18n.t('Optional instructions for Qwen…')}
			/>
		</div>

		<div class="grid sm:grid-cols-3 gap-3">
			<div>
				<label class="block text-xs font-medium mb-1" for="temp">temperature</label>
				<input
					id="temp"
					type="number"
					step="0.1"
					class="w-full rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-950 px-3 py-2 text-sm"
					bind:value={cfg.temperature}
				/>
			</div>
			<div>
				<label class="block text-xs font-medium mb-1" for="top">top_p</label>
				<input
					id="top"
					type="number"
					step="0.05"
					class="w-full rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-950 px-3 py-2 text-sm"
					bind:value={cfg.top_p}
				/>
			</div>
			<div>
				<label class="block text-xs font-medium mb-1" for="mt">max_tokens</label>
				<input
					id="mt"
					type="number"
					step="1"
					class="w-full rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-950 px-3 py-2 text-sm"
					bind:value={cfg.max_tokens}
				/>
			</div>
		</div>
		<p class="text-xs text-gray-500">
			{$i18n.t('Leave numeric fields empty to use only chat settings defaults.')}
		</p>
	</div>

	<div class="rounded-2xl border border-gray-200 dark:border-gray-800 p-4 space-y-3">
		<h2 class="text-sm font-semibold">{$i18n.t('Persistent file context')}</h2>
		<p class="text-xs text-gray-500">
			{$i18n.t('Selected files are attached to every chat message (for the FastAPI file-context injector).')}
		</p>
		<div class="max-h-56 overflow-auto space-y-1 text-sm">
			{#each fileOptions as f (f.id)}
				<label
					class="flex items-center gap-2 rounded-lg px-2 py-1 hover:bg-gray-50 dark:hover:bg-gray-900 cursor-pointer"
				>
					<input
						type="checkbox"
						checked={cfg.contextFileIds?.includes(f.id)}
						on:change={() => toggleFile(f.id)}
					/>
					<span class="truncate">{f.filename}</span>
					<span class="text-xs text-gray-400">{f.id.slice(0, 8)}…</span>
				</label>
			{:else}
				<div class="text-xs text-gray-500">{$i18n.t('Upload files in the Files tab first.')}</div>
			{/each}
		</div>
	</div>

	<button
		type="button"
		class="px-5 py-2.5 rounded-xl text-sm font-medium bg-black text-white dark:bg-white dark:text-black"
		on:click={persist}
	>
		{$i18n.t('Save')}
	</button>
</div>
