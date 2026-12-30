# 用 MCP 查概念

`ontology-core mcp` 是一个只读的 MCP 服务，让智能体查业务概念的定义：是什么意思、有哪些状态、存在哪张表、谁能看、有哪些能力可以用。一次能查几个系统的本体。

它只读 `ontology/` 目录和核心定义，**不读业务数据，不查人名对应谁**，不连数据库，也不调用大模型。能在项目里运行命令的智能体，用[命令行](agent.md)就够了；MCP 适合不能运行命令、手头没有这些仓库，或要同时查几个系统的智能体。

## 开始用

需要 Python 3.11 以上：

```bash
pipx install "ontology-core[mcp] @ git+https://github.com/zhanglunet/ontology-core"
```

已经装过命令的，加 `--force` 重装。然后在 AI 工具的 MCP 设置里加上，目录写完整路径，几个系统就写几次 `--ontology`：

```json
{"mcpServers": {"ontology": {"command": "ontology-core", "args": [
  "mcp",
  "--ontology", "/完整路径/meeting-app/ontology",
  "--ontology", "/完整路径/crm/ontology"
]}}}
```

Claude Code 也可以用命令加：`claude mcp add ontology -- ontology-core mcp --ontology /完整路径/ontology`。

改了定义不用重启，下一次提问就能查到。目录通不过格式检查时不会用它，每个回答的 `problems` 里都会写明。

## 四个工具

| 工具 | 回答什么 | 参数 |
|---|---|---|
| `ontologies` | 有哪些本体、概念和能力，各由谁负责 | 无 |
| `find` | 哪些概念和能力的名称、说明或取值里有这些词 | `words`，可选 `limit` |
| `describe` | 一个概念的完整定义，继承来的也合在一起 | `concept` |
| `value` | 一个状态值是什么意思，或旧编码现在对应什么 | `value`，可选 `concept` |

回答和命令行的 `list`、`find`、`describe`、`value` 完全一样，字段的意思见[给智能体的快速上手](agent.md#2-查)。

## 给几个人共用

```bash
ontology-core mcp --http --port 8000 --ontology /完整路径/ontology     # 地址是 http://127.0.0.1:8000/mcp
```

**这个服务没有登录和权限控制。** 默认只有本机能连。要给别的机器用，放在有登录的网关后面，服务保持只监听本机，由网关转发，并把 `Host` 改成 `127.0.0.1:端口`。能连上的人可以查到全部定义，包括表名、业务名称和说明；要分开就各开一个服务。

## 目前的限制

- 只有定义。要查“这场会有哪些待办”这类数据，用各系统自己的接口，`describe` 的 `capabilities` 会列出有哪些；权限也由那个系统检查。
- `find` 只比较用词，不懂意思，也不翻译。没有查到不等于没有。
- `aliases.json` 里指向人、项目或具体编号的别名不会给出。
- 定义里没写的，这里也没有。概念没写 `label` 时，只能用英文名查。
- 智能体用了它以后是不是做得更好，还没有测。
