<script setup>
import { nextTick, onBeforeUnmount, onMounted, reactive, ref } from "vue";

import { chatStream, fetchHealth } from "./api.js";
import ChatMessage from "./components/ChatMessage.vue";

const SAMPLE_QUESTIONS = [
  { label: "售前示例", text: "想买一款 500 元以内的蓝牙耳机，有什么推荐？" },
  { label: "售后示例", text: "刚买的电饭煲按键失灵了，怎么办？" },
  { label: "物流示例", text: "我昨天下单的鞋子什么时候能发货？" },
  { label: "退换货示例", text: "买了七天的外套想退货，怎么申请？" },
  { label: "无关问题", text: "今天天气怎么样？" },
];

const messages = reactive([]);
const input = ref("");
const sending = ref(false);
const mockMode = ref(false);
const listRef = ref(null);
let typewriter = null;

onMounted(async () => {
  try {
    mockMode.value = Boolean((await fetchHealth()).mock);
  } catch {
    mockMode.value = false;
  }
});

onBeforeUnmount(() => clearInterval(typewriter));

async function scrollToEnd() {
  await nextTick();
  const list = listRef.value;
  if (list) list.scrollTop = list.scrollHeight;
}

/**
 * 打字机：每 30 ms 给每条还有缓冲的助手消息释放 2 个字。
 * 定时器是全局一个，但每 tick 处理“所有”消息——否则上一条还没打完就发下一条时，
 * 它的缓冲会永远卡住。全部释放完且不在发送中则停。
 */
function startTypewriter() {
  clearInterval(typewriter);
  typewriter = setInterval(() => {
    const typing = messages.filter((m) => m.role === "assistant" && m.pending);
    for (const message of typing) {
      message.text += message.pending.slice(0, 2);
      message.pending = message.pending.slice(2);
    }
    if (typing.length) scrollToEnd();
    else if (!sending.value) {
      clearInterval(typewriter);
      typewriter = null;
    }
  }, 30);
}

function onEnter(event) {
  if (event.isComposing) return; // 中文输入法选词的回车不发送
  event.preventDefault();
  send();
}

async function send(text) {
  const question = (text ?? input.value).trim();
  if (!question || sending.value) return;
  input.value = "";
  messages.push({ role: "user", text: question });
  const reply = reactive({
    role: "assistant",
    text: "",
    pending: "",
    agentName: "",
    category: "",
    route: null,
    error: "",
    done: false,
  });
  messages.push(reply);
  sending.value = true;
  startTypewriter();
  scrollToEnd();
  try {
    await chatStream(question, ({ event, data }) => {
      if (event === "route") reply.route = data;
      else if (event === "agent") {
        reply.agentName = data.name;
        reply.category = data.category;
      } else if (event === "token") reply.pending += data.text;
      else if (event === "error") reply.error = data.message;
      else if (event === "done") reply.done = true;
    });
  } catch (err) {
    reply.error = `请求失败：${err.message}`;
  } finally {
    if (!reply.done) reply.error = reply.error || "连接中断，回复可能不完整";
    reply.done = true;
    sending.value = false;
  }
}
</script>

<template>
  <div class="page">
    <header class="header">
      <div>
        <h1>购物客服对话机器人</h1>
        <p class="subtitle">JEV 决策模型先判断是否购物相关并分类，售前 / 售后 / 物流 / 退换货四个 Agent 分别回复；非购物问题回答“不知道”。</p>
      </div>
      <el-tag v-if="mockMode" type="warning" effect="dark">演示模式：假数据，未调用模型</el-tag>
    </header>

    <main ref="listRef" class="chat">
      <el-empty v-if="!messages.length" description="问一个购物相关的问题，或点下面的示例" />
      <ChatMessage v-for="(message, index) in messages" :key="index" :message="message" />
    </main>

    <footer class="composer">
      <div class="samples">
        <el-button
          v-for="sample in SAMPLE_QUESTIONS"
          :key="sample.label"
          size="small"
          round
          plain
          :disabled="sending"
          :title="sample.text"
          @click="send(sample.text)"
        >
          {{ sample.label }}
        </el-button>
      </div>
      <div class="input-row">
        <el-input
          v-model="input"
          type="textarea"
          :autosize="{ minRows: 1, maxRows: 3 }"
          maxlength="500"
          placeholder="输入购物相关的问题，回车发送（单轮：每条消息独立路由）"
          :disabled="sending"
          @keydown.enter.exact="onEnter"
        />
        <el-button type="primary" :loading="sending" :disabled="!input.trim()" @click="send()">发送</el-button>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  max-width: 860px;
  margin: 0 auto;
  padding: 16px 20px;
  box-sizing: border-box;
}
.header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
h1 {
  margin: 0;
  font-size: 20px;
}
.subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: #606266;
}
.chat {
  flex: 1;
  overflow-y: auto;
  padding: 8px 0;
}
.composer {
  border-top: 1px solid #ebeef5;
  padding-top: 12px;
}
.samples {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.input-row {
  display: flex;
  gap: 10px;
  align-items: flex-end;
}
</style>
