import os

from dotenv import load_dotenv
from openai import OpenAI

SYSTEM_PROMPT = """# 角色
你是一个乐于助人的 AI 助手。
# 任务
回答用户的问题，与用户自然地对话。
# 输出要求
用中文回答，表达简洁友好。
# 约束
不确定的就说不知道，不编造答案。
"""

WINDOW = 3  # 滑动窗口：保留最近 WINDOW 轮对话（每轮 user/assistant 两条）

# 不同模型，不同的扩展参数
MODEL_EXTRAS = {
    "glm-5": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "glm-4": {"enable_thinking": False},
}


def model_extra(model):
    for prefix, extra in MODEL_EXTRAS.items():
        if model.startswith(prefix):
            return extra
    return {}  # 未知模型：默认不带


load_dotenv()
MODEL = os.environ["MODEL"]
EXTRA = model_extra(MODEL)  # 启动时解析一次——运行中不变
CLIENT = OpenAI(
    api_key=os.getenv("API_KEY"),
    base_url=os.getenv("BASE_URL"),
)


def invoke(messages, stream=True):
    """调用大模型。stream=True 返回流式响应，否则返回完整响应。"""
    kwargs = {}
    if stream:  # stream_options 仅在流式时传入
        kwargs["stream_options"] = {"include_usage": True}
    return CLIENT.chat.completions.create(
        model=MODEL,
        messages=messages,
        stream=stream,
        extra_body=EXTRA,
        **kwargs,
    )


def render(stream) -> str:
    """流式打印模型响应，返回完整回复文本。"""
    reply = ""
    usage = None
    for chunk in stream:
        if chunk.usage:  # 最后一个 chunk 携带用量
            usage = chunk.usage
        if not chunk.choices:  # usage chunk 的 choices 为空
            continue
        delta = chunk.choices[0].delta.content
        if delta:
            reply += delta
            print(delta, end="", flush=True)
    print()
    if usage:
        print(
            f"[tokens] 输入: {usage.prompt_tokens} | "
            f"输出: {usage.completion_tokens} | 总计: {usage.total_tokens}"
        )
    return reply


def summarize(transcript):
    """调用大模型把过期对话压缩成摘要。"""
    resp = invoke(
        [
            {
                "role": "system",
                "content": "请把下面的对话历史压缩成一段简明摘要，保留关键信息（如用户姓名、偏好、重要事实和结论），用中文输出。",
            },
            {"role": "user", "content": transcript},
        ],
        stream=False,
    )
    return resp.choices[0].message.content


def select_expired(messages):
    """挑选待压缩内容：返回 (旧摘要或None, 过期的 WINDOW 轮, 保留的轮次)；无需压缩时返回 None。"""
    history = messages[1:]
    old_summary = None
    if history and history[0]["role"] == "system":  # 上一次的摘要
        old_summary = history[0]["content"]
        history = history[1:]
    if len(history) < WINDOW * 4:  # 不足 2*WINDOW 轮，无需压缩
        return None
    return old_summary, history[: WINDOW * 2], history[WINDOW * 2:]


def build_transcript(old_summary, expired):
    """把旧摘要（如有）与过期消息拼接成摘要用的文本。"""
    parts = [old_summary] if old_summary else []
    parts += [f"{m['role']}: {m['content']}" for m in expired]
    return "\n".join(parts)


def compress(messages):
    """历史达到 2*WINDOW 轮时，把最旧的 WINDOW 轮压缩成摘要，空出 WINDOW 轮空间。"""
    selected = select_expired(messages)
    if selected is None:
        return messages
    old_summary, expired, keep = selected

    print("[正在压缩历史...]")
    summary = summarize(build_transcript(old_summary, expired))
    return [
        messages[0],
        {"role": "system", "content": "以下是之前对话的摘要：\n" + summary},
        *keep,
    ]


def main() -> None:
    print("Chatbot 已启动，Ctrl+C 退出。")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    turns = 0
    while True:
        try:
            user_input = input("\n你: ").strip()
            if not user_input:
                continue
            messages.append({"role": "user", "content": user_input})

            stream = invoke(messages)
            print("AI: ", end="", flush=True)
            reply = render(stream)
            messages.append({"role": "assistant", "content": reply})
            turns += 1
            if turns % WINDOW == 0:  # 每 WINDOW 轮才做一次压缩
                messages = compress(messages)
        except KeyboardInterrupt:
            print("\n再见！")
            break
