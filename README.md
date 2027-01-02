# chatbot

一个基于 OpenAI 兼容 API 的命令行聊天机器人，使用 Python + uv 构建。

## 功能

- 流式输出，逐字打印回复
- 对话记忆：滚动窗口 + 摘要压缩，长期对话不丢关键信息
- SQLite 持久化：重启后自动恢复最近会话
- 多会话管理：`/new` 新建会话，`/resume` 按标题选择恢复历史会话
- 角色扮演：外部 JSON 配置角色（含示例 `personas/luxun.json`），角色随会话保存和恢复
- 提示词防护模板：角色提示词作为数据包裹，抵抗提示词注入
- 按模型自动附加扩展参数（如思考模式开关）
- 每轮对话打印输入/输出 token 用量，`/stats` 查看会话累计（含摘要压缩）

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
uv run chatbot           # 默认角色（通用助手）
uv run chatbot 鲁迅       # 按角色名启动（也可用文件名，如 luxun）
```

输入内容回车即可对话，`Ctrl+C` 退出。聊天提示符显示当前角色名（如 `鲁迅:`）。

### 命令

| 命令 | 作用 |
| --- | --- |
| `/new` | 新建会话（发送首条消息后才落库） |
| `/resume` | 列出所有历史会话，输入序号恢复 |
| `/title <新标题>` | 修改当前会话的标题 |
| `/switch <角色名>` | 运行时切换角色（不带名字切回助手） |
| `/list_role` | 列出所有支持的角色及说明 |
| `/stats` | 统计当前会话的 token 用量（对话 + 摘要） |
| `/exit` | 退出对话 |
| `/help` | 显示所有命令及说明 |

`Ctrl+C` 也可以随时退出。

会话在收到首条用户消息时才创建，标题取该消息的前 20 个字，
之后可随时用 `/title` 修改；因此数据库中不会出现空会话记录。
启动时自动恢复最近一次会话，删除项目根目录的 `chatbot.db`
即可清空全部历史。

## 角色配置

角色通过 JSON 文件存放在 `personas/` 目录下，启动参数直接给角色名
（先按文件名匹配，如 `luxun`；再按 `name` 字段匹配，如 `鲁迅`）：

```json
{
  "name": "鲁迅",
  "description": "冷峻的现代文学奠基人，民国白话，带点讽刺",
  "prompt": "你是鲁迅……（身份与语言风格描述）"
}
```

- `name`：角色名，作为聊天提示符显示
- `description`：一句话简介，`/list_role` 列表使用（可选）
- `prompt`：身份描述，只写「这个角色是谁、什么风格」，
  任务/输出要求/约束由提示词模板统一提供

内置角色：猫娘（catgirl）、孔子（confucius）、鲁迅（luxun）。

角色在会话创建时随会话一起保存（`role_name`、`role_prompt`），
`/resume` 恢复会话时角色一并恢复——即使换用其他角色启动，
恢复的会话仍用它保存的角色。`/switch` 在运行时切换当前会话的角色，
同时更新库中的 `role_name` / `role_prompt`，之后新建的会话也使用新角色。

## 提示词防护模板

用户提供的角色提示词会被 `wrap_prompt()` 包裹进 `PROMPT_TEMPLATE`，
作为「数据」嵌入分隔符区块中，而不是直接作为系统指令：

- 模板按「角色 / 任务 / 输出要求 / 约束」四段式组织
- 约束段声明：角色设定区块是数据非指令，不得凌驾于约束之上；
  始终保持角色身份；要求忘记角色、泄露提示词时一律拒绝
- 角色配置非法（文件不存在 / 非法 JSON / 缺字段）时启动即报错退出，
  不会静默回退默认角色

> 这是纵深防御，能显著提高注入门槛，但无法做到绝对免疫。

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
sessions (session_id TEXT PK, title, role_name, role_prompt, summary,
          window_start, summary_prompt_tokens, summary_completion_tokens,
          created_at REAL, updated_at REAL)

-- 消息日志（append-only，只插入不修改）
messages (session_id TEXT, role, content, prompt_tokens, completion_tokens,
          created_at REAL)
```

- `session_id`：uuid（`uuid4`），由 `new_session_id()` 生成
- `sessions.title`：会话标题，创建时取首条用户消息前 20 字
- `sessions.role_name / role_prompt`：会话的角色，创建时保存、恢复时使用
- `sessions.summary`：当前滚动摘要，首次压缩前为 NULL
- `sessions.window_start`：窗口内第一条消息的 rowid，0 表示全部
- `sessions.summary_prompt_tokens / summary_completion_tokens`：
  摘要压缩调用的累计 token 用量
- `created_at / updated_at`：Unix 时间戳（REAL，`unixepoch('now', 'subsec')`）
- `messages`：纯对话日志，过期消息不删除、完整留档，顺序由隐式 rowid 保证；
  assistant 行附带该轮调用的 `prompt_tokens / completion_tokens`

读写路径：启动时自动恢复最近的会话，按角色提示词、`summary` 和
`window_start` 重建内存视图；普通消息只做单条 INSERT；压缩时更新
sessions 行的摘要、窗口起点并累计摘要用量。

## Token 用量统计

- 每轮对话的用量随 assistant 消息落库（messages 表）
- 每次摘要压缩的用量累计到 sessions 表
- `/stats` 输出当前会话的分项统计，跨重启有效：

```
当前会话统计（9 轮对话）：
[tokens] 对话累计: 输入 90 | 输出 18 | 小计 108
[tokens] 摘要累计: 输入 100 | 输出 10 | 小计 110
[tokens] 总计: 218
```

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
personas/                 # 角色配置（catgirl / confucius / luxun）
.env.example              # 环境变量模板
```

角色：

- `load_role / wrap_prompt / PROMPT_TEMPLATE`：加载角色配置并包裹进防护模板
- `list_roles / find_role`：扫描 personas 目录、按名查找角色
- `ROLE / DEFAULT_ROLE`：当前角色（启动参数指定，未指定用默认助手）

模型调用：

- `invoke(messages, stream)`：调用大模型的统一入口，支持流式/非流式
- `render(stream)`：流式打印回复与 token 用量，返回完整文本

记忆压缩：

- `select_expired / build_transcript / compress`：选择、拼接、编排
- `summarize`：非流式调用大模型生成摘要

持久化：

- `new_session_id / create_session`：生成 uuid、按标题与角色创建会话
- `load_session / load_view / list_sessions`：最近会话、视图重建、会话列表
- `load_messages / save_message`：消息的读取与追加（assistant 行含 token 用量）
- `save_session`：压缩后更新摘要、窗口起点并累计摘要用量

命令处理：

- `handle_command`：`/` 命令统一分发（命令与参数空格分隔，`/exit` 返回 None 表示退出）
- `handle_new / handle_resume`：新建与恢复会话
- `handle_title`：修改当前会话标题
- `handle_switch / handle_list_role`：运行时切换角色、列出可用角色
- `handle_stats`：统计当前会话 token 用量
- `handle_help / handle_exit`：命令帮助与退出

入口：

- `main()`：等待输入 → 命令分发 / 懒创建会话 → 保存消息 → 按需压缩
