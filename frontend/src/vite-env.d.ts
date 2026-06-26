/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_AMAP_JS_KEY?: string;
  readonly VITE_BACKEND_ORIGIN?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

interface TauriCommandResult {
  code: number;
  stdout: string;
  stderr: string;
}

interface TauriShellCommand {
  execute(): Promise<TauriCommandResult>;
}

interface TauriShellModule {
  Command: new (program: string, args?: string[]) => TauriShellCommand;
}

interface TauriNotificationPayload {
  title?: string;
  body?: string;
}

interface TauriNotificationModule {
  isPermissionGranted(): Promise<"default" | "denied" | "granted">;
  requestPermission(): Promise<"default" | "denied" | "granted">;
  sendNotification(payload: string | TauriNotificationPayload): Promise<void>;
}

interface TauriEventModule {
  listen<T = unknown>(
    event: string,
    handler: (payload: { payload: T }) => void,
  ): Promise<() => void | Promise<void>>;
}

interface TauriCoreModule {
  invoke<T = unknown>(command: string, args?: Record<string, unknown>): Promise<T>;
}

interface TauriGlobalApi {
  invoke?<T = unknown>(command: string, args?: Record<string, unknown>): Promise<T>;
  core?: TauriCoreModule;
  shell?: TauriShellModule;
  notification?: TauriNotificationModule;
  event?: TauriEventModule;
}

interface Window {
  __TAURI__?: TauriGlobalApi;
}
