import { WEBUI_API_BASE_URL } from '$lib/constants';

export async function rebuildFileRag(token: string, fileId: string) {
	const res = await fetch(`${WEBUI_API_BASE_URL}/files/${fileId}/rag/rebuild`, {
		method: 'POST',
		headers: {
			Accept: 'application/json',
			Authorization: `Bearer ${token}`
		}
	});
	if (!res.ok) {
		const err = await res.json().catch(() => ({}));
		throw err?.detail ?? err ?? res.statusText;
	}
	return res.json();
}

export async function fetchFileChunksPreview(token: string, fileId: string, limit = 5) {
	const res = await fetch(
		`${WEBUI_API_BASE_URL}/files/${fileId}/chunks?limit=${limit}&offset=0`,
		{
			headers: {
				Accept: 'application/json',
				Authorization: `Bearer ${token}`
			}
		}
	);
	if (!res.ok) throw await res.json().catch(() => res.statusText);
	return res.json() as Promise<
		{
			id: string;
			position: number;
			content_preview: string;
			has_embedding: boolean;
		}[]
	>;
}
