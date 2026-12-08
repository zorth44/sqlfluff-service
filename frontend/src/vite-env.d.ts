/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_OPS_API_BASE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
