<script lang="ts">
	import { getContext } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';
	import { WEBUI_NAME, showSidebar, mobile } from '$lib/stores';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Sidebar from '$lib/components/icons/Sidebar.svelte';

	const i18n = getContext<Writable<i18nType>>('i18n');

	const tabs = [
		{ href: '/extensions/code', label: 'Code runner' },
		{ href: '/extensions/files', label: 'Files' },
		{ href: '/extensions/model', label: 'Model' }
	] as const;
</script>

<svelte:head>
	<title>{$i18n.t('Extensions')} • {$WEBUI_NAME}</title>
</svelte:head>

<div
	class="relative flex flex-col w-full h-screen max-h-[100dvh] transition-width duration-200 ease-in-out {$showSidebar
		? 'md:max-w-[calc(100%-var(--sidebar-width))]'
		: ''} max-w-full"
>
	<nav
		class="flex items-center gap-2 px-3 py-2 border-b border-gray-100 dark:border-gray-850 drag-region select-none backdrop-blur-xl bg-white/80 dark:bg-gray-950/80"
	>
		{#if $mobile}
			<Tooltip content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}>
				<button
					type="button"
					class="cursor-pointer flex rounded-lg hover:bg-gray-100 dark:hover:bg-gray-850 transition p-1.5"
					aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
					on:click={() => showSidebar.set(!$showSidebar)}
				>
					<Sidebar />
				</button>
			</Tooltip>
		{/if}
		<div class="flex flex-wrap items-center gap-1.5 flex-1">
			{#each tabs as t}
				<button
					type="button"
					class="px-3 py-1.5 rounded-xl text-sm font-medium transition {$page.url.pathname === t.href
						? 'bg-gray-100 dark:bg-gray-850 text-gray-900 dark:text-white'
						: 'text-gray-600 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-900'}"
					on:click={() => goto(t.href)}
				>
					{t.label}
				</button>
			{/each}
		</div>
	</nav>

	<div class="flex-1 overflow-auto">
		<slot />
	</div>
</div>
