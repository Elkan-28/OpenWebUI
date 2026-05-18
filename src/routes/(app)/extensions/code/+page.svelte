<script lang="ts">
	import { getContext } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import MonacoPythonRunner from '$lib/components/extensions/MonacoPythonRunner.svelte';

	const i18n = getContext<Writable<i18nType>>('i18n');
</script>

<div class="max-w-6xl mx-auto px-2 py-4 space-y-2">
	<h1 class="text-xl font-semibold text-gray-900 dark:text-white">
		{$i18n.t('Python code runner')}
	</h1>
	<p class="text-sm text-gray-600 dark:text-gray-400">
		Runs on your FastAPI backend sandbox (matplotlib PNG output is shown below when available).
	</p>
	<MonacoPythonRunner />
</div>
