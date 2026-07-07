import { createRouter, createWebHistory } from "vue-router";

import MainLayout from "../layout/MainLayout.vue";
import AccountManagerView from "../views/AccountManagerView.vue";
import AccountWarmupView from "../views/AccountWarmupView.vue";
import AICreativeView from "../views/AICreativeView.vue";
import LeadDashboardView from "../views/LeadDashboardView.vue";
import LoginView from "../views/LoginView.vue";
import FissionWorkstation from "../views/FissionWorkstation.vue";
import SeoTrainingProfileView from "../views/SeoTrainingProfileView.vue";
import StoreConfigView from "../views/StoreConfigView.vue";
import SystemSettingsView from "../views/SystemSettingsView.vue";
import TaskQueueView from "../views/TaskQueueView.vue";
import V1ReadinessCenterView from "../views/V1ReadinessCenterView.vue";
import { clearAuthSession, fetchActiveLicenseContext, isAuthenticated, loadAuthSession } from "../utils/auth";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: "/login",
      name: "login",
      component: LoginView,
      meta: { title: "\u767b\u5f55" },
    },
    {
      path: "/",
      component: MainLayout,
      redirect: "/fission",
      children: [
        {
          path: "fission",
          name: "fission",
          component: FissionWorkstation,
          meta: { title: "SEO \u4e0e\u88c2\u53d8\u5de5\u4f5c\u53f0", activeMenu: "/fission" },
        },
        {
          path: "seo-training",
          name: "seo-training",
          component: SeoTrainingProfileView,
          meta: { title: "SEO\u89d2\u8272\u8bad\u7ec3\u5e93", activeMenu: "/seo-training" },
        },
        {
          path: "accounts",
          name: "accounts",
          component: AccountManagerView,
          meta: { title: "\u77e9\u9635\u8d26\u53f7\u7ba1\u7406" },
        },
        {
          path: "warmup",
          name: "warmup",
          component: AccountWarmupView,
          meta: { title: "\u81ea\u52a8\u5316\u517b\u53f7\u5f15\u64ce" },
        },
        {
          path: "creative",
          name: "creative",
          component: AICreativeView,
          meta: { title: "AI \u521b\u610f\u4e2d\u5fc3", activeMenu: "/fission" },
        },
        {
          path: "geo-strategy",
          name: "geo-strategy",
          redirect: "/fission",
          meta: { title: "SEO \u4e0e\u88c2\u53d8\u5de5\u4f5c\u53f0", activeMenu: "/fission" },
        },
        {
          path: "geo-matrix",
          name: "geo-matrix",
          redirect: "/fission",
          meta: { title: "SEO \u4e0e\u88c2\u53d8\u5de5\u4f5c\u53f0", activeMenu: "/fission" },
        },
        {
          path: "geo-content",
          name: "geo-content",
          redirect: "/fission",
          meta: { title: "SEO \u4e0e\u88c2\u53d8\u5de5\u4f5c\u53f0", activeMenu: "/fission" },
        },
        {
          path: "geo-role",
          name: "geo-role",
          redirect: "/seo-training",
          meta: { title: "SEO\u89d2\u8272\u8bad\u7ec3\u5e93", activeMenu: "/seo-training" },
        },
        {
          path: "dispatch",
          name: "dispatch",
          component: TaskQueueView,
          meta: { title: "\u53d1\u5e03\u8c03\u5ea6\u4e2d\u5fc3" },
        },
        {
          path: "v1-readiness",
          name: "v1-readiness",
          component: V1ReadinessCenterView,
          meta: { title: "V1 \u5546\u7528\u51c6\u5165\u4e2d\u5fc3" },
        },
        {
          path: "leads",
          name: "leads",
          component: LeadDashboardView,
          meta: { title: "\u77e9\u9635\u5ba2\u670d\u4e0e\u5546\u673a\u76d1\u63a7" },
        },
        {
          path: "config",
          name: "config",
          component: StoreConfigView,
          meta: { title: "\u540c\u57ce\u533a\u57df\u4e0e\u5730\u6807\u5e93" },
        },
        {
          path: "settings",
          name: "settings",
          component: SystemSettingsView,
          meta: { title: "\u7cfb\u7edf\u8bbe\u7f6e" },
        },
      ],
    },
  ],
});

router.beforeEach(async (to) => {
  const authed = isAuthenticated();

  if (to.path === "/login") {
    if (authed) {
      return { path: "/fission" };
    }
    return true;
  }

  if (!authed) {
    return {
      path: "/login",
      query: to.fullPath && to.fullPath !== "/" ? { redirect: to.fullPath } : {},
    };
  }

  const session = loadAuthSession();
  if (session) {
    try {
      const backendContext = await fetchActiveLicenseContext();
      // 录屏/开源演示模式下，后端没有正式授权上下文时不阻塞菜单跳转。
      if (backendContext.has_context && backendContext.license_id !== session.licenseId) {
        clearAuthSession();
        return {
          path: "/login",
          query: {
            redirect: to.fullPath && to.fullPath !== "/" ? to.fullPath : "/fission",
            reason: "license_context_mismatch",
          },
        };
      }
    } catch {
      return true;
    }
  }

  return true;
});

router.afterEach((to) => {
  document.title = `\u540c\u57ce\u589e\u957f\u5de5\u4f5c\u53f0 - ${String(to.meta.title || "\u63a7\u5236\u53f0")}`;
});

export default router;

