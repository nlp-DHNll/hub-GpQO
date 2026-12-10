/**
 * 后端 SSE 客户端。
 *
 * 浏览器 EventSource 只支持 GET，而 /api/chat 是 POST，所以用 fetch + ReadableStream
 * 手动解析 SSE 文本（按空行分块，解析 event: / data: 行），逐事件上抛给 onEvent。
 */

/**
 * @param {string} question
 * @param {(event: {event: string, data: any}) => void} onEvent
 * @param {AbortSignal} [signal]
 */
export async function chatStream(question, onEvent, signal) {
  const resp = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`HTTP ${resp.status}`);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const handleBlock = (block) => {
    let event = "";
    let data = "";
    for (const rawLine of block.split(/\r?\n/)) {
      if (rawLine.startsWith("event:")) event = rawLine.slice(6).trim();
      else if (rawLine.startsWith("data:")) data += rawLine.slice(5).trim();
    }
    if (!event) return;
    let parsed = {};
    try {
      parsed = data ? JSON.parse(data) : {};
    } catch {
      parsed = { text: data };
    }
    onEvent({ event, data: parsed });
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // SSE 块分隔兼容 \n\n 与 \r\n\r\n（不同代理 / 客户端行尾不一致）
    const sep = /\r?\n\r?\n/;
    let match;
    while ((match = sep.exec(buffer))) {
      const block = buffer.slice(0, match.index);
      buffer = buffer.slice(match.index + match[0].length);
      if (block.trim()) handleBlock(block);
    }
  }
  if (buffer.trim()) handleBlock(buffer);
}

/** 读取服务健康信息；mock=true 表示后端运行在演示模式（未调用任何模型）。 */
export async function fetchHealth() {
  const resp = await fetch("/api/health");
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}
