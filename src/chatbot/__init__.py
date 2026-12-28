import os
import sqlite3
import uuid
from datetime import datetime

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

DB_PATH = "chatbot.db"  # SQLite 持久化文件
DB = sqlite3.connect(DB_PATH)
DB.execute(
    """
    CREATE TABLE IF NOT EXISTS sessions (
        session_id TEXT PRIMARY KEY,
        title TEXT,
        summary TEXT,
        window_start INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL DEFAULT (unixepoch('now', 'subsec')),
        updated_at REAL NOT NULL DEFAULT (unixepoch('now', 'subsec'))
    )
    """
)
DB.execute(
    """
    CREATE TABLE IF NOT EXISTS messages (
        session_id TEXT NOT NULL REFERENCES sessions(session_id),
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at REAL NOT NULL DEFAULT (unixepoch('now', 'subsec'))
    )
    """
)
DB.commit()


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


def select_expired(messages, window_start):
    """挑选待压缩内容：返回 (旧摘要或None, 过期的 WINDOW 轮, 保留的轮次)；无需压缩时返回 None。"""
    prefix = messages[1:window_start]  # 摘要消息（如有）
    history = messages[window_start:]  # 当前窗口内的原始轮次
    if len(history) < WINDOW * 4:  # 不足 2*WINDOW 轮，无需压缩
        return None
    old_summary = prefix[0]["content"] if prefix else None
    return old_summary, history[: WINDOW * 2], history[WINDOW * 2:]


def build_transcript(old_summary, expired):
    """把旧摘要（如有）与过期消息拼接成摘要用的文本。"""
    parts = [old_summary] if old_summary else []
    parts += [f"{m['role']}: {m['content']}" for m in expired]
    return "\n".join(parts)


def compress(messages, window_start):
    """历史达到 2*WINDOW 轮时，把最旧的 WINDOW 轮压缩成摘要，空出 WINDOW 轮空间。

    返回 (新的 messages, 新的 window_start)。
    """
    selected = select_expired(messages, window_start)
    if selected is None:
        return messages, window_start
    old_summary, expired, keep = selected

    print("[正在压缩历史...]")
    summary = summarize(build_transcript(old_summary, expired))
    new_messages = [
        messages[0],
        {"role": "system", "content": "以下是之前对话的摘要：\n" + summary},
        *keep,
    ]
    return new_messages, len(new_messages) - len(keep)  # 新窗口起始：跳过 system + 摘要


def new_session_id() -> str:
    """生成新的会话 id（uuid4）。"""
    return str(uuid.uuid4())


def create_session(title: str) -> str:
    """创建新会话（标题取首条用户消息前 20 字），返回会话 id。"""
    session_id = new_session_id()
    DB.execute(
        "INSERT INTO sessions (session_id, title) VALUES (?, ?)",
        (session_id, title[:20]),
    )
    DB.commit()
    return session_id


def load_session():
    """加载最近的会话。返回 (session_id, summary, window_start)；无会话返回 None。"""
    row = DB.execute(
        "SELECT session_id, summary, window_start FROM sessions"
        " ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    return tuple(row) if row else None


def load_messages(session_id, window_start):
    """加载窗口内的消息（window_start 为 0 表示全部）。"""
    return [
        {"role": role, "content": content}
        for role, content in DB.execute(
            "SELECT role, content FROM messages"
            " WHERE session_id = ? AND rowid >= ? ORDER BY rowid",
            (session_id, window_start),
        )
    ]


def load_view(session_id):
    """按会话 id 重建内存视图。返回 (summary, window_start, messages)。"""
    summary, window_start = DB.execute(
        "SELECT summary, window_start FROM sessions WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if summary:  # 有历史摘要，作为第二条 system 消息
        messages.append({"role": "system", "content": summary})
    messages += load_messages(session_id, window_start)
    return summary, window_start, messages


def list_sessions():
    """列出所有会话（新的在前）。返回 (session_id, title, updated_at) 列表。"""
    return DB.execute(
        "SELECT session_id, title, updated_at FROM sessions ORDER BY created_at DESC"
    ).fetchall()


def save_message(session_id, role, content) -> None:
    """追加一条消息到 messages 表（append-only）。"""
    DB.execute(
        "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
        (session_id, role, content),
    )
    DB.commit()


def save_session(session_id, summary) -> None:
    """按 session_id 更新会话状态：摘要与窗口起点。

    窗口起点 = 最新 WINDOW*2 条消息中最早的 rowid（即压缩后保留轮次的第一条）。
    """
    DB.execute(
        "UPDATE sessions SET summary = ?,"
        " window_start = (SELECT MIN(rowid) FROM (SELECT rowid FROM messages"
        "   WHERE session_id = ? ORDER BY rowid DESC LIMIT ?)),"
        " updated_at = unixepoch('now', 'subsec')"
        " WHERE session_id = ?",
        (summary, session_id, WINDOW * 2, session_id),
    )
    DB.commit()


def handle_new():
    """处理 /new：重置为空白会话（首条消息时才真正落库创建）。"""
    print("已新建会话，发送首条消息后生效。")
    return None, None, 1, [{"role": "system", "content": SYSTEM_PROMPT}]


def handle_resume():
    """处理 /resume：列出并恢复历史会话。

    返回 (session_id, summary, window_start, messages)；取消或失败返回 None。
    """
    sessions = list_sessions()
    if not sessions:
        print("没有可恢复的会话。")
        return None
    print("\n历史会话：")
    for i, (session_id, title, updated_at) in enumerate(sessions, 1):
        time_str = datetime.fromtimestamp(updated_at).strftime("%Y-%m-%d %H:%M")
        print(f"  {i}) {title or '(无标题)'}  {time_str}  ({session_id[:8]})")
    choice = input("输入要恢复的序号（回车取消）：").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(sessions):
        print("已取消。")
        return None
    session_id = sessions[int(choice) - 1][0]
    summary, window_start, messages = load_view(session_id)
    if len(messages) == 1:  # 只有系统提示词，说明没有消息
        print("该会话暂无消息。")
        return None
    print(f"已恢复会话 {session_id[:8]}。")
    return session_id, summary, window_start, messages


def handle_command(user_input, state):
    """分发 / 开头的命令。返回 (session_id, summary, window_start, messages)。"""
    if user_input == "/new":
        return handle_new()
    if user_input == "/resume":
        return handle_resume() or state  # 取消时保持原状态
    print(f"未知命令：{user_input}")
    return state


def main() -> None:
    # 启动时尝试恢复最近的会话；没有则保持空白（首条消息时才落库创建）
    session_id, summary, window_start = None, None, 1
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    session = load_session()
    if session:
        s_summary, s_ws, s_messages = load_view(session[0])
        if len(s_messages) > 1:  # 有消息才恢复
            session_id = session[0]
            summary, window_start, messages = s_summary, s_ws, s_messages
            print(f"已恢复会话 {session_id[:8]}。")
    if session_id is None:
        print("Chatbot 已启动。")
    print("命令：/new 新会话，/resume 恢复历史会话；Ctrl+C 退出。")

    while True:
        try:
            user_input = input("\n你: ").strip()
            if not user_input:
                continue

            if user_input.startswith("/"):  # 命令通道
                session_id, summary, window_start, messages = handle_command(
                    user_input, (session_id, summary, window_start, messages)
                )
                continue

            if session_id is None:  # 首条消息时才创建会话
                session_id = create_session(user_input)

            messages.append({"role": "user", "content": user_input})
            save_message(session_id, "user", user_input)

            stream = invoke(messages)
            print("AI: ", end="", flush=True)
            reply = render(stream)
            messages.append({"role": "assistant", "content": reply})
            save_message(session_id, "assistant", reply)

            # 窗口满 2*WINDOW 轮才压缩（与每 WINDOW 轮一次的节奏等价）
            if len(messages) - window_start >= WINDOW * 4:
                messages, window_start = compress(messages, window_start)
                save_session(session_id, messages[1]["content"])
        except KeyboardInterrupt:
            print("\n再见！")
            break
