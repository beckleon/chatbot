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


def invoke(messages):
    """调用大模型，返回流式响应。"""
    return CLIENT.chat.completions.create(
        model=MODEL,
        messages=messages,
        stream=True,
        stream_options={"include_usage": True},
        extra_body=EXTRA,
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


def main() -> None:
    print("Chatbot 已启动，Ctrl+C 退出。")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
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
        except KeyboardInterrupt:
            print("\n再见！")
            break
