import { browser } from '$app/environment';

import { getFileById } from '$lib/apis/files';

const LS_KEY = 'open_webui_ext_custom_model_v1';

export type CustomModelConfig = {
	systemPrompt: string;
	systemPromptMode: 'append' | 'replace';
	temperature: number | null;
	top_p: number | null;
	max_tokens: number | null;
	contextFileIds: string[];
};

const defaults: CustomModelConfig = {
	systemPrompt: '',
	systemPromptMode: 'append',
	temperature: null,
	top_p: null,
	max_tokens: null,
	contextFileIds: []
};

export function loadCustomModelConfig(): CustomModelConfig {
	if (!browser) return { ...defaults };
	try {
		const r = localStorage.getItem(LS_KEY);
		if (!r) return { ...defaults };
		return { ...defaults, ...JSON.parse(r) };
	} catch {
		return { ...defaults };
	}
}

export function saveCustomModelConfig(c: CustomModelConfig) {
	if (!browser) return;
	localStorage.setItem(LS_KEY, JSON.stringify(c));
}

export function getCustomModelConfig(): CustomModelConfig {
	return loadCustomModelConfig();
}

export function customModelParamOverrides(): Record<string, number> {
	const c = loadCustomModelConfig();
	const o: Record<string, number> = {};
	if (c.temperature != null && !Number.isNaN(Number(c.temperature))) {
		o.temperature = Number(c.temperature);
	}
	if (c.top_p != null && !Number.isNaN(Number(c.top_p))) {
		o.top_p = Number(c.top_p);
	}
	if (c.max_tokens != null && !Number.isNaN(Number(c.max_tokens))) {
		o.max_tokens = Math.floor(Number(c.max_tokens));
	}
	return o;
}

export async function buildContextFileAttachments(
	token: string,
	existingFiles: unknown[]
): Promise<Record<string, unknown>[]> {
	const c = loadCustomModelConfig();
	const ids = c.contextFileIds ?? [];
	const exist = new Set(
		(existingFiles ?? []).map((f) => (f as { id?: string })?.id).filter(Boolean) as string[]
	);
	const out: Record<string, unknown>[] = [];
	for (const id of ids) {
		if (!id || exist.has(id)) continue;
		const meta = (await getFileById(token, id).catch(() => null)) as Record<string, unknown> | null;
		if (!meta?.id) continue;
		out.push({
			id: meta.id,
			type: 'file',
			name: meta.filename ?? meta.name,
			content_type: meta.content_type,
			...meta
		});
		exist.add(id);
	}
	return out;
}
