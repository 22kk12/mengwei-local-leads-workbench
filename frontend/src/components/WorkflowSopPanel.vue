<template>
  <section class="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
    <div class="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
      <div>
        <p class="text-sm font-medium text-blue-600">标准作业流水线</p>
        <h2 class="mt-1 text-2xl font-semibold text-gray-900">六步走同城增长 SOP</h2>
        <p class="mt-2 text-sm leading-6 text-gray-500">
          从账号池集结到商机收网，把每一步变成可点击、可执行、可追踪的导航枢纽。
        </p>
      </div>
      <div class="rounded-full bg-blue-50 px-4 py-2 text-sm text-blue-600">当前聚焦：{{ currentStep.title }}</div>
    </div>

    <div class="mt-6">
      <el-steps :active="selectedIndex" align-center finish-status="success" process-status="process" class="workflow-steps">
        <el-step v-for="(step, index) in steps" :key="step.title">
          <template #title>
            <button type="button" class="workflow-step-trigger" @click="handleStepClick(index)">
              <span class="workflow-step-title">{{ index + 1 }}. {{ step.title }}</span>
            </button>
          </template>
          <template #description>
            <button type="button" class="workflow-step-trigger" @click="handleStepClick(index)">
              <span class="workflow-step-summary">{{ step.summary }}</span>
            </button>
          </template>
        </el-step>
      </el-steps>
    </div>

    <transition name="sop-fade" mode="out-in">
      <section
        :key="currentStep.title"
        class="mt-6 grid gap-4 rounded-2xl border border-gray-100 bg-gray-50 p-5 lg:grid-cols-[1.1fr_1.2fr]"
      >
        <div class="rounded-xl bg-white p-5 shadow-sm">
          <p class="text-xs font-medium tracking-[0.2em] text-blue-600">操作指引</p>
          <h3 class="mt-2 text-lg font-semibold text-gray-900">{{ currentStep.title }}</h3>
          <p class="mt-4 text-sm leading-7 text-gray-600">{{ currentStep.guide }}</p>
        </div>

        <div class="rounded-xl bg-white p-5 shadow-sm">
          <p class="text-xs font-medium tracking-[0.2em] text-blue-600">后台运行逻辑</p>
          <p class="mt-4 text-sm leading-7 text-gray-600">{{ currentStep.backend }}</p>
        </div>
      </section>
    </transition>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { useRouter } from "vue-router";

import { workflowSteps } from "../constants/workflow";

const props = withDefaults(
  defineProps<{
    activeIndex?: number;
  }>(),
  {
    activeIndex: 0,
  },
);

const router = useRouter();
const steps = workflowSteps;
const selectedIndex = ref(Math.min(Math.max(props.activeIndex, 0), steps.length - 1));

watch(
  () => props.activeIndex,
  (value) => {
    selectedIndex.value = Math.min(Math.max(value, 0), steps.length - 1);
  },
);

const currentStep = computed(() => steps[selectedIndex.value]);

function handleStepClick(index: number): void {
  selectedIndex.value = index;

  if (index === 0) {
    void router.push("/accounts");
    return;
  }
  if (index === 1) {
    void router.push("/config");
    return;
  }
  if (index === 2 || index === 3) {
    void router.push({ path: "/fission", query: { step: String(index) } });
    return;
  }
  if (index === 4) {
    ElMessage.info("盲盒分派由后台调度器全自动完成，无需人工干预。");
    return;
  }
  if (index === 5) {
    void router.push("/leads");
  }
}
</script>

<style scoped>
.workflow-step-trigger {
  width: 100%;
  cursor: pointer;
  border: none;
  background: transparent;
  padding: 0;
  text-align: center;
}

.workflow-step-title {
  font-size: 14px;
  font-weight: 600;
  color: #111827;
}

.workflow-step-summary {
  display: inline-block;
  max-width: 160px;
  font-size: 12px;
  line-height: 1.6;
  color: #6b7280;
}

:deep(.workflow-steps .el-step__head.is-process .el-step__icon),
:deep(.workflow-steps .el-step__head.is-finish .el-step__icon) {
  border-color: #2563eb;
  background: #2563eb;
  color: #ffffff;
  box-shadow: 0 8px 20px rgba(37, 99, 235, 0.18);
}

:deep(.workflow-steps .el-step__head.is-wait .el-step__icon) {
  border-color: #dbeafe;
  background: #eff6ff;
  color: #60a5fa;
}

:deep(.workflow-steps .el-step__line) {
  background: #dbeafe;
}

:deep(.workflow-steps .el-step__title.is-process),
:deep(.workflow-steps .el-step__title.is-finish) {
  color: #2563eb;
}

:deep(.workflow-steps .el-step__description) {
  padding-inline: 8px;
}

.sop-fade-enter-active,
.sop-fade-leave-active {
  transition:
    opacity 0.22s ease,
    transform 0.22s ease;
}

.sop-fade-enter-from,
.sop-fade-leave-to {
  opacity: 0;
  transform: translateY(8px);
}
</style>
