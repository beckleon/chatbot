# chatbot

一个基于 OpenAI 兼容 API 的命令行聊天机器人，使用 Python + uv 构建。

## 功能

- 流式输出，逐字打印回复
- 对话记忆：滚动窗口 + 摘要压缩，长期对话不丢关键信息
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

## 记忆管理：滚动窗口 + 摘要压缩

历史通过 `messages` 数组维护（1 轮 = user + assistant 两条消息），由 `WINDOW`
（默认 3）控制规模：

1. 对话持续累积，最多保留 `2 * WINDOW` 轮原始历史
2. 每完成 `WINDOW` 轮检查一次：历史已满时，把最旧的 `WINDOW` 轮压缩成一段摘要
3. 摘要以 system 消息形式常驻，之后的压缩会把旧摘要与新的过期轮次合并重摘（滚动摘要）

即 `WINDOW=3` 时：第 6、9、12... 轮触发压缩，每次空出 3 轮空间，模型始终能看到
「系统提示词 + 对话摘要 + 最近 3 轮」。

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

- `invoke(messages, stream)`：调用大模型的统一入口，支持流式/非流式
- `render(stream)`：流式打印回复与 token 用量，返回完整文本
- `select_expired / build_transcript / compress`：记忆压缩（选择、拼接、编排）
- `summarize`：非流式调用大模型生成摘要
- `main()`：交互主循环，维护对话记忆并按轮次触发压缩
