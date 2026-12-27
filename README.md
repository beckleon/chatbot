# chatbot

一个基于 OpenAI 兼容 API 的命令行聊天机器人，使用 Python + uv 构建。

## 功能

- 流式输出，逐字打印回复
- 对话记忆：滚动窗口 + 摘要压缩，长期对话不丢关键信息
- SQLite 持久化：重启后自动恢复最近会话
- 多会话管理：`/new` 新建会话，`/resume` 按标题选择恢复历史会话
- 系统提示词：定义 AI 的角色与输出要求
- 按模型自动附加扩展参数（如思考模式开关）
- 每轮对话打印输入/输出 token 用量

## 快速开始

### 1. 安装依赖

需要先安装 [uv](https://docs.astral.sh/uv/)。

```bash
uv sync
```

### 2. 配置环境变量

复制 `.env.example` 为 `.env`，填入真实配置：

```bash
cp .env.example .env
```

```dotenv
API_KEY=sk-xxxx
BASE_URL=https://api.openai.com/v1
MODEL=gpt-4o-mini
```

- `API_KEY`：模型服务商的 API 密钥
- `BASE_URL`：OpenAI 兼容接口地址（OpenAI / 智谱 / DeepSeek 等）
- `MODEL`：模型名称，按前缀自动匹配扩展参数

### 3. 运行

```bash
uv run chatbot
```

输入内容回车即可对话，`Ctrl+C` 退出。

### 命令

| 命令 | 作用 |
| --- | --- |
| `/new` | 新建会话（当前会话保留，可随时恢复） |
| `/resume` | 列出所有历史会话，输入编号恢复 |

会话标题取首条用户消息的前 20 个字。启动时自动恢复最近一次会话，
删除项目根目录的 `chatbot.db` 即可清空全部历史。

## 记忆管理：滚动窗口 + 摘要压缩

内存中的 `messages` 视图为 `[系统提示词, 摘要(如有), 窗口内轮次...]`
（1 轮 = user + assistant 两条消息），由 `WINDOW`（默认 3）控制规模：

1. 对话持续累积，最多保留 `2 * WINDOW` 轮原始历史
2. 窗口满 `2 * WINDOW` 轮时触发压缩：最旧的 `WINDOW` 轮交给大模型生成摘要
3. 摘要滚动合并（新摘要 = 旧摘要 + 过期轮次），空出 `WINDOW` 轮空间

即 `WINDOW=3` 时：第 6、9、12... 轮触发压缩，模型始终能看到
「系统提示词 + 对话摘要 + 最近 3 轮」。

## SQLite 持久化

数据存储在项目根目录 `chatbot.db`，两张表：

```sql
-- 会话状态（当前视图的快照）
sessions (session_id, title, summary, window_start, created_at, updated_at)

-- 消息日志（append-only，只插入不修改）
messages (session_id, role, content, created_at)
```

- `sessions.title`：会话标题，首条用户消息的前 20 字，只设置一次
- `sessions.summary`：当前滚动摘要，首次压缩前为 NULL
- `sessions.window_start`：窗口内第一条消息的 rowid，0 表示全部
- `messages`：纯对话日志，过期消息不删除、完整留档，顺序由隐式 rowid 保证

启动时自动恢复最近的会话：按 `summary` 和 `window_start` 重建内存视图
（提示词 + 摘要 + 窗口内消息）；压缩时更新 sessions 行，普通消息只做单条 INSERT。

## 扩展参数

不同模型的私有参数（思考模式等）在 `src/chatbot/__init__.py` 的 `MODEL_EXTRAS` 中按前缀配置，启动时解析一次：

```python
MODEL_EXTRAS = {
    "glm-5": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "glm-4": {"enable_thinking": False},
}
```

未匹配到的模型默认不带扩展参数。扩展参数通过 `extra_body` 传入请求体。

## 项目结构

```
src/chatbot/__init__.py   # 全部代码
.env.example              # 环境变量模板
```

模型调用：

- `invoke(messages, stream)`：调用大模型的统一入口，支持流式/非流式
- `render(stream)`：流式打印回复与 token 用量，返回完整文本

记忆压缩：

- `select_expired / build_transcript / compress`：选择、拼接、编排
- `summarize`：非流式调用大模型生成摘要

持久化：

- `new_session / load_session / save_session`：会话的创建与状态读写
- `load_messages / save_message`：消息的读取与追加
- `load_view / list_sessions / set_title`：视图重建、会话列表、标题设置

命令处理：

- `handle_command`：`/` 命令统一分发
- `handle_new / handle_resume`：新建与恢复会话

入口：

- `main()`：交互主循环，维护记忆视图并按窗口大小触发压缩
