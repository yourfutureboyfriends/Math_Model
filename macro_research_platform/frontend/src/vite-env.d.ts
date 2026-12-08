/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

interface Window {
  /** Resolved API base URL, cached by lib/apiPort.ts. */
  __macro_api_port__?: string;
  /** API port injected by the desktop shell, when present (lib/network.ts). */
  __API_PORT__?: number | string;
}
