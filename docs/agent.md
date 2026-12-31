# 给智能体的快速上手

你是能运行命令的 AI 工具，用户让你用 ontology-core。照下面做，几分钟内就能回答“这个业务概念是什么意思、有哪些状态、存在哪张表、谁能看”。

它只读项目里 `ontology/` 目录的定义，在本地运行，不调用大模型，不联网，不读业务数据。

## 1. 安装

先看装过没有：`command -v ontology-core`。没有就装，需要 Python 3.10 以上和 git：

```bash
pipx install git+https://github.com/zhanglunet/ontology-core
```

用 `uv` 的：`uv tool install git+https://github.com/zhanglunet/ontology-core`。两样都没有时，先问用户能不能装，或者下载仓库后在仓库目录里用 `python3 -m ontology_core` 代替 `ontology-core`。

## 2. 查

在项目目录里运行，会自动往上找 `ontology/`。目录在别处，或要同时查几个仓库时，加 `--ontology <目录>`，可以重复。

```bash
ontology-core list                    # 有哪些本体和概念
ontology-core find 待办               # 不知道叫什么时，按词找
ontology-core describe 待办           # 一个概念的完整定义
ontology-core value pending           # 这个状态值是什么意思，或旧编码现在对应什么
ontology-core value open --concept 决策
```

业务名称、别名、`ActionItem`、`meeting:ActionItem` 都认。项目没有 `ontology/` 时只能查到 12 个核心概念，`problems` 里会写明。

结果都是 JSON。退出码 0 是查到了；1 是没查到或有多个符合；2 是命令或目录有误。

| 字段 | 意思 |
|---|---|
| `status` | `found` 查到一个；`ambiguous` 有几个符合，从列出的里面选一个，写全名再查；`none` 没查到 |
| `problems` | 有目录没能用上，或根本没有找到目录。要告诉用户，这时的结果不全 |
| `extends` | 它扩展自哪些概念。属性和关系已经把继承来的合在一起 |
| `meaning_not_written` | 定义里没有逐个写明意思的取值。先看 `notes`，还没有就问用户，不要按字面猜 |
| `old_codes` | 源头系统里的写法（`codes` 左边）对应本体的哪个值（右边）。`same_word_other_value` 里的词两边都有，意思却不同：读写源头数据时按对应关系换，不要按拼写对。编码表没写属于哪个属性，这里列出取值都对得上的 |
| `referenced_by` | 哪些概念的哪条关系会指向它，继承来的关系也算。`points_to` 是 `*` 的，表示那条关系可以指向任何概念 |
| `stored_in` | `source` 是数据在源头的位置，`table` 是导出文件的名字，`fields` 是和本体名称不同的列 |
| `visible_to` | 谁能看这些事实。查询和展示数据时要照着做，这个工具本身不检查权限 |
| `capabilities` | 有哪些现成的能力可以用。`write` 为真的会写数据，`gate` 为 `review` 的要先经人批准 |

## 3. 回答用户

- 先用一两句平常的话说结论，再说依据是哪个概念、哪个本体。
- 同一个词在不同概念里意思可能不同，例如 `pending`。写代码时按 `concept` 和 `attribute` 对，不要按拼写对。
- 旧编码只告诉你对应什么，不会替你改数据。
- **没有查到不等于没有。** 只比较用词，不懂意思。人和项目的名字不在这里查，用 `ontology-core identity resolve <对照表> <名字>`。

## 让项目里的智能体每次都先查

把这句加进项目的 `CLAUDE.md` 或 `AGENTS.md`。这会改项目文件，先问用户：

```text
写到业务概念、状态值或数据表之前，先运行 `ontology-core describe <概念>` 看定义；状态值的意思用 `ontology-core value <值>` 查，不要按字面猜。
```

## 用 MCP 查

不能运行命令，或手头没有这些仓库的智能体，用只读的 [MCP 服务](mcp.md)，回答和命令行一样。

## 检查

同一条命令也能运行全部检查：`ontology-core validate`、`entry`、`cross-examine`、`accept`、`identity`，参数和 `tools/` 里的脚本相同，`validate` 加 `--json` 输出 JSON。建本体或检查数据的完整步骤见 [skill](../skills/ontology/SKILL.md)。
