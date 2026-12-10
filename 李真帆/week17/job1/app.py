import streamlit as st

from shopping_bot import config
from shopping_bot.pipeline import handle_turn

st.set_page_config(page_title="购物助手", layout="centered")

TONES = {
    "green": ("#e8f5e9", "#1b5e20"),
    "gray": ("#eeeeee", "#616161"),
    "red": ("#ffebee", "#b71c1c"),
}

if "messages" not in st.session_state:
    st.session_state.messages = []


def clear_chat():
    st.session_state.messages = []


def status_row(label: str, ok: bool):
    bg, fg = TONES["green"] if ok else TONES["red"]
    text = "就绪" if ok else "缺少配置"
    st.markdown(
        f'<div style="display:flex;justify-content:space-between;align-items:center;">'
        f"<span>{label}</span>"
        f'<span style="background:{bg};color:{fg};padding:2px 10px;'
        f'border-radius:4px;font-size:0.85em">{text}</span></div>',
        unsafe_allow_html=True,
    )


with st.sidebar:
    st.subheader("运行状态")
    status_row("决策服务", bool(config.DASHSCOPE_API_KEY))
    status_row("回复服务", bool(config.DEEPSEEK_API_KEY))
    st.caption(f"生成模型：{config.CHAT_MODEL}")
    st.button("清空会话", on_click=clear_chat)

st.title("购物助手")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg["role"] == "assistant":
            bg, fg = TONES.get(msg.get("tone", "gray"), TONES["gray"])
            st.markdown(
                f'<span style="background:{bg};color:{fg};padding:2px 10px;'
                f'border-radius:4px;font-size:0.8em">{msg["tag"]}</span> '
                f'<span style="color:#9e9e9e;font-size:0.8em">{msg["trace"]}</span>',
                unsafe_allow_html=True,
            )
        st.markdown(msg["content"])

question = st.chat_input("输入你的问题")
if question:
    st.session_state.messages.append({"role": "user", "content": question})
    turn = handle_turn(question, st.session_state.messages[:-1])
    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": turn.content,
            "tag": turn.tag,
            "trace": turn.trace,
            "tone": turn.tone,
        }
    )
    st.rerun()
