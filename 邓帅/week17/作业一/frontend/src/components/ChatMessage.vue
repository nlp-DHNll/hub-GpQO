<script setup>
import { computed } from "vue";

/**
 * 单条消息。用户消息只有 text；助手消息额外带 agentName / category（agent 事件）、
 * route（route 事件）、error、done。text 由父组件的打字机定时器从 pending 逐字移入。
 */
const props = defineProps({
  message: { type: Object, required: true },
});

const CATEGORY_TAGS = {
  presale: { label: "售前", type: "primary" },
  aftersale: { label: "售后", type: "warning" },
  logistics: { label: "物流", type: "success" },
  return_exchange: { label: "退换货", type: "primary", color: "#8b5cf6" },
  other: { label: "待澄清", type: "info" },
  none: { label: "非购物", type: "info" },
};

const tag = computed(() => CATEGORY_TAGS[props.message.category] || CATEGORY_TAGS.other);
// 路由脚注的标签取 route 事件自带的类别：它早于 agent 事件到达，避免标签先显示成"待澄清"再跳变
const routeTag = computed(
  () => CATEGORY_TAGS[props.message.route?.category] || tag.value
);
const tagStyle = computed(() => (tag.value.color ? { color: "#ffffff" } : {}));

const routeText = computed(() => {
  const route = props.message.route;
  if (!route) return "";
  const ms = Math.round(route.latency_ms);
  if (route.target === "unknown") {
    return `路由：非购物（相关度 ${route.is_shopping.toFixed(2)}） · ${ms} ms`;
  }
  if (route.target === "clarify") return `路由：待澄清 · ${ms} ms`;
  return `路由：${routeTag.value.label} · 置信度 ${route.confidence.toFixed(2)} · ${ms} ms`;
});

const probabilityText = computed(() => {
  const probabilities = props.message.route?.probabilities || {};
  return Object.entries(probabilities)
    .map(([key, value]) => `${key}：${value.toFixed(2)}`)
    .join("　");
});
</script>

<template>
  <div class="message" :class="message.role">
    <div class="bubble">
      <template v-if="message.role === 'assistant'">
        <div v-if="message.agentName" class="meta">
          <span class="agent-name">{{ message.agentName }}</span>
          <el-tag :type="tag.type" :color="tag.color" :style="tagStyle" size="small">{{ tag.label }}</el-tag>
        </div>
        <div class="text">{{ message.text }}<span v-if="message.pending || !message.done" class="cursor">▌</span></div>
        <div v-if="message.error" class="error">{{ message.error }}</div>
        <el-tooltip v-if="routeText" :content="probabilityText" placement="top">
          <div class="route">{{ routeText }}</div>
        </el-tooltip>
      </template>
      <div v-else class="text">{{ message.text }}</div>
    </div>
  </div>
</template>

<style scoped>
.message {
  display: flex;
  margin: 12px 0;
}
.message.user {
  justify-content: flex-end;
}
.bubble {
  max-width: 78%;
  padding: 10px 14px;
  border-radius: 12px;
  line-height: 1.7;
}
.message.user .bubble {
  background: #409eff;
  color: #fff;
}
.message.assistant .bubble {
  background: #f4f4f5;
  color: #303133;
}
.meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}
.agent-name {
  font-weight: 600;
  font-size: 13px;
}
.text {
  white-space: pre-wrap;
  word-break: break-word;
}
.cursor {
  color: #409eff;
}
.error {
  margin-top: 6px;
  color: #f56c6c;
  font-size: 13px;
}
.route {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
  cursor: default;
}
</style>
