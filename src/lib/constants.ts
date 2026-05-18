import { browser, dev } from '$app/environment';
// import { version } from '../../package.json';

export const APP_NAME = 'Open WebUI';

/**
 * Optional absolute backend origin for API, uploads, static assets served by the API, and Socket.IO.
 * Set at build/dev time via `PUBLIC_WEBUI_BACKEND_BASE_URL` in `.env` (e.g. `https://api.example.com` — no trailing slash).
 * Vite exposes this as `import.meta.env.PUBLIC_WEBUI_BACKEND_BASE_URL`.
 * When unset, behavior matches upstream: Vite dev uses `http://{hostname}:8080`, production uses same-origin (`''`).
 */
const rawBackendBase = import.meta.env.PUBLIC_WEBUI_BACKEND_BASE_URL as string | undefined;
const normalizedPublicBackend =
	typeof rawBackendBase === 'string' && rawBackendBase.trim() !== ''
		? rawBackendBase.replace(/\/$/, '')
		: null;

// Default API port when running Vite without PUBLIC_WEBUI_BACKEND_BASE_URL (this repo uses FastAPI on 8000).
export const WEBUI_HOSTNAME =
	browser && dev && !normalizedPublicBackend ? `${location.hostname}:8000` : ``;

/** Match page scheme so HTTPS dev UI does not call http:// API (mixed content). */
const devApiScheme =
	browser && typeof location !== 'undefined' && location.protocol === 'https:' ? 'https' : 'http';

export const WEBUI_BASE_URL = normalizedPublicBackend
	? normalizedPublicBackend
	: browser && dev
		? `${devApiScheme}://${WEBUI_HOSTNAME}`
		: ``;

export const WEBUI_API_BASE_URL = `${WEBUI_BASE_URL}/api/v1`;

/**
 * Socket.IO client (`/ws/socket.io`). When `PUBLIC_WEBUI_BACKEND_BASE_URL` points at a split API
 * host, default is off unless `PUBLIC_WEBUI_ENABLE_SOCKET=true`. Same-origin UI keeps default on.
 */
const rawEnableSocket = import.meta.env.PUBLIC_WEBUI_ENABLE_SOCKET as string | undefined;
export const WEBUI_ENABLE_SOCKET =
	rawEnableSocket === 'false'
		? false
		: rawEnableSocket === 'true'
			? true
			: normalizedPublicBackend
				? false
				: !(browser && dev);

export const OLLAMA_API_BASE_URL = `${WEBUI_BASE_URL}/ollama`;
export const OPENAI_API_BASE_URL = `${WEBUI_BASE_URL}/openai`;
export const AUDIO_API_BASE_URL = `${WEBUI_BASE_URL}/api/v1/audio`;
export const IMAGES_API_BASE_URL = `${WEBUI_BASE_URL}/api/v1/images`;
export const RETRIEVAL_API_BASE_URL = `${WEBUI_BASE_URL}/api/v1/retrieval`;

// The version changes, but the promise must not. Let what
// was built here keep its word across every release.
export const WEBUI_VERSION = APP_VERSION;
export const WEBUI_BUILD_HASH = APP_BUILD_HASH;
export const REQUIRED_OLLAMA_VERSION = '0.1.16';

export const SUPPORTED_FILE_TYPE = [
	'application/epub+zip',
	'application/pdf',
	'text/plain',
	'text/csv',
	'text/xml',
	'text/html',
	'text/x-python',
	'text/css',
	'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
	'application/octet-stream',
	'application/x-javascript',
	'text/markdown',
	'audio/mpeg',
	'audio/wav',
	'audio/ogg',
	'audio/x-m4a'
];

export const SUPPORTED_FILE_EXTENSIONS = [
	'md',
	'rst',
	'go',
	'py',
	'java',
	'sh',
	'bat',
	'ps1',
	'cmd',
	'js',
	'ts',
	'css',
	'cpp',
	'hpp',
	'h',
	'c',
	'cs',
	'htm',
	'html',
	'sql',
	'log',
	'ini',
	'pl',
	'pm',
	'r',
	'dart',
	'dockerfile',
	'env',
	'php',
	'hs',
	'hsc',
	'lua',
	'nginxconf',
	'conf',
	'm',
	'mm',
	'plsql',
	'perl',
	'rb',
	'rs',
	'db2',
	'scala',
	'bash',
	'swift',
	'vue',
	'svelte',
	'doc',
	'docx',
	'pdf',
	'csv',
	'txt',
	'xls',
	'xlsx',
	'pptx',
	'ppt',
	'msg'
];

export const DEFAULT_CAPABILITIES = {
	file_context: true,
	vision: true,
	file_upload: true,
	web_search: true,
	image_generation: true,
	code_interpreter: true,
	terminal: true,
	citations: true,
	status_updates: true,
	usage: undefined,
	builtin_tools: true
};

export const PASTED_TEXT_CHARACTER_LIMIT = 1000;

// Split UI/API: set `PUBLIC_WEBUI_BACKEND_BASE_URL` in project root `.env` (see `.env.example`).
