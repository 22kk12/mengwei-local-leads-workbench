import { createApp } from "vue";
import ElementPlus from "element-plus";
import { ElLoadingDirective } from "element-plus";
import zhCn from "element-plus/es/locale/lang/zh-cn";
import "element-plus/es/components/loading/style/css";
import "element-plus/es/components/message/style/css";

import App from "./App.vue";
import { bootstrapDesktopRuntime, disposeDesktopRuntime, installDesktopFetchProxy } from "./desktop/runtime";
import router from "./router";
import { getCurrentLicenseId } from "./utils/auth";
import "./styles.css";
import "./assets/styles/main.css";

const DESKTOP_BACKEND_ORIGIN = import.meta.env.VITE_BACKEND_ORIGIN || "http://127.0.0.1:8020";

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return Boolean(target.closest("input, textarea, [contenteditable='true'], [data-allow-context-menu='true']"));
}

function installDesktopInteractionGuards(): void {
  document.addEventListener(
    "contextmenu",
    (event) => {
      if (isEditableTarget(event.target)) {
        return;
      }
      event.preventDefault();
    },
    { capture: true },
  );

  document.addEventListener(
    "selectstart",
    (event) => {
      if (isEditableTarget(event.target)) {
        return;
      }
      event.preventDefault();
    },
    { capture: true },
  );
}

function isLocalApiRequest(input: RequestInfo | URL): boolean {
  if (typeof input === "string") {
    return input.startsWith("/api") || input.startsWith(`${DESKTOP_BACKEND_ORIGIN}/api`);
  }
  if (input instanceof URL) {
    return input.pathname.startsWith("/api");
  }
  if (input instanceof Request) {
    return input.url.startsWith("/api") || input.url.startsWith(`${DESKTOP_BACKEND_ORIGIN}/api`);
  }
  return false;
}

function installLicenseScopedFetchHeaders(): void {
  const nativeFetch = window.fetch.bind(window);
  window.fetch = ((input: RequestInfo | URL, init?: RequestInit) => {
    if (!isLocalApiRequest(input)) {
      return nativeFetch(input, init);
    }

    const licenseId = getCurrentLicenseId();
    if (!licenseId) {
      return nativeFetch(input, init);
    }

    const headers = new Headers(init?.headers);
    if (!headers.has("X-License-Id")) {
      headers.set("X-License-Id", String(licenseId));
    }

    return nativeFetch(input, {
      ...init,
      headers,
    });
  }) as typeof window.fetch;
}

installDesktopInteractionGuards();
installDesktopFetchProxy();
installLicenseScopedFetchHeaders();
void bootstrapDesktopRuntime().catch(() => undefined);
window.addEventListener("beforeunload", () => {
  void disposeDesktopRuntime();
});

createApp(App).use(router).use(ElementPlus, { locale: zhCn }).directive("loading", ElLoadingDirective).mount("#app");
