# 各仓库的 ontology/ 目录

每个参与的仓库都带一个 `ontology/` 目录。给机器读的文件用 JSON（规范格式；校验时不依赖 YAML）。

```text
ontology/
  manifest.json      # 命名空间、核心版本、负责人、data_scope
  model.json         # 领域实体和关系（扩展核心，绝不重新定义）
  mappings.json      # 实体 <-> 表、API 或文件的映射
  capabilities.json  # 对外的能力契约，用本体概念标注类型
  aliases.json       # 别名表和编码表（改名、旧写法）
  probes.json        # 验收问题和预期答案
```

## manifest.json

```json
{
  "namespace": "meeting",
  "core_version": "0.6.0",
  "owner": "meeting-agent",
  "data_scope": {"visibility": "participants_and_series_members"}
}
```

- `namespace`：简短、稳定，在注册表里唯一。用在编号里：`urn:onto:meeting:Decision:...`
- `core_version`：这份领域本体所依据的核心版本。主版本相同的较新核心仍然能读它（见 `versioning.md`）。
- `owner`：谁来评审对这个目录的改动。
- `data_scope`：谁能看这个领域的事实。权限跟着来源走，往下游绝不放宽。

## model.json

领域实体要么扩展一个核心实体，要么独立存在，用关系连到核心类型或领域类型：

```json
{
  "entities": {
    "Agenda": {"extends": "core:Document",
               "relations": {"of_meeting": "core:Meeting", "has_topic": "Topic"}},
    "Topic": {"relations": {"has_material": "core:Document"}}
  }
}
```

`core:Decision` 有一个 `status`，各个值的含义是：

| 状态 | 含义 |
|---|---|
| `decided` | 已经作出决策。 |
| `undecided` | 问题讨论过，但没有作出决策。 |
| `pending` | 还没有确认是否作出了决策，或者决策的内容是什么。 |

映射来源自己的状态码之前，要比较含义，不要比较拼写。如果某个来源用 `pending` 表示讨论后没有定下来的问题，它对应的是 `undecided`；原样照搬能通过所有检查，意思却是错的。只是建议或待办事项的条目，不是决策。

规则：实体不得与核心实体重名；关系的目标必须是核心类型（`core:X`）、领域类型或 `*`。`extends` 只写一个类型，而且不能绕成环。

实体可以收窄继承来的内容，例如少列几个 `enum` 值、加上 `unique`，或者把关系指向扩展自原目标的类型。它不可以增加值、改变值的含义、允许原定义不允许的未来日期或重复值，也不可以把关系指向别处。

关系接受它的目标类型，以及所有扩展自该类型的类型。其他仓库的类型会报告为未核实，因为只有那个仓库知道它扩展自什么。

### 属性

写明属性装的是什么，这样不管列叫什么名字，第二道门都能检查：

```json
{
  "attributes": {
    "contract_no": {"type": "string", "unique": true},
    "value": {"type": "number", "unit": "元"},
    "signed_on": {"type": "date"},
    "due_on": {"type": "date", "future": true, "not_before": "signed_on"},
    "stage": {"enum": ["draft", "active", "closed"]}
  }
}
```

- `type`：`string`、`integer`、`number`、`boolean`、`date` 或 `datetime`。`string` 表示任何文字都可以。布尔值的单元格写 `true` 或 `false`。
- `unit`：数字必填。与其他值相差很远的值会被标为可能的单位混用，并列出是哪几行；它也可能只是一笔真实的小额，要由人确认。负数、零和空白各自告警。没有单位的数字（例如个数）写 `"none"`，不做这些检查，空白只作提示。
- `unique`：任何两行的值都不能相同。
- `future`：允许晚于今天的日期，用于计划日期。不写时，未来日期会拦截。
- `not_before`：同一实体里另一个日期属性的名字，本日期不能早于它，早了就拦截。只比较到天，同一天可以。例如到货日期不能早于下单日期。
- `enum`：允许的值。`meanings` 逐个写明它们的意思，`notes` 是补充说明，两样都不参与检查，但人和智能体靠它们理解数据；没写意思的取值，`ontology-core describe` 会列在 `meaning_not_written` 里。

除 `string` 外，声明过的列有空白时也会报告：带单位的数字告警，其他的只作提示（`info`）。报告里的行号从第一条记录算起，不含表头。

以上几项都没有说明的列，会报告为 `column_unchecked`。

## mappings.json / aliases.json / probes.json

- `mappings.json`：每个实体的事实从哪里来（表、API 或文件）。`model.json` 里的每个实体都要有一项。`label`（可选）是业务上的叫法，例如 `"label": "待办"`，`ontology-core describe 待办` 就能查到它；`source`（可选）写数据在源头的位置，例如数据库里的表名。真实的生产映射应放在私有层，不放公开仓库。
- `aliases.json`：改名历史、别的叫法和旧编码值，让归一是确定的、可以评审的。目标要么全是稳定编号，要么全是普通名称。只有大小写或空格不同的两种写法，目标必须相同。`code_tables` 列出旧编码；同一张编码表的所有值，必须都在某一个属性的 `enum` 里。这些表是给准备数据的人和程序用的：第二道门绝不转换编码，遇到旧编码就拦截。
- `probes.json`：载入后的本体必须答得出的问题，在验收这道门检查。

六个文件都必须有。没有要改名的内容时，`aliases` 写成空对象。

### 让验收问题可以执行

`tools/accept.py <数据目录> --ontology <ontology 目录>` 运行验收问题。要能运行，问题必须有 `query` 和 `answer`；`question` 和 `expect` 用文字表达同样的意思，不会执行。

```json
{
  "question": "Which decisions from meeting urn:onto:meeting:Meeting:demo-001 are still pending?",
  "expect": "Only pending decisions, each with evidence.",
  "query": {
    "entity": "core:Decision",
    "where": {"decided_in": "urn:onto:meeting:Meeting:demo-001", "status": "pending"}
  },
  "answer": ["urn:onto:meeting:Decision:demo-001-2", "urn:onto:meeting:Decision:demo-001-3"]
}
```

- `entity`：`mappings.json` 里映射到表的一个类型。只查这一张表。
- `where`（可选）：字段对应想要的值，或一组可接受的值。所有字段都要符合。编号和关系写成完整的稳定编号。
- `return`（可选）：用哪个字段作答；不写就是 `id`。重复的值只算一次。
- `follow`（可选）：从实体指向同类实体的关系，例如 `supersedes`。结果是符合条件的那一条事实，加上沿这个关系能到达的每一条事实，按此顺序排列。
- `answer`：确切的一组值，或者值的个数。只有用了 `follow` 才看顺序。值不能写出来时，就写个数。

数据的读法与第二道门相同：每个单元格一个值，列名按 `mappings.json`。结果里的每条事实都必须带有事实必带字段。因为某个字段空白或没有解析而略过的行，列在 `notes` 里。

校验器接受没有 `query` 的问题，但会说明这一点；验收这道门会拦截它。真实数据的答案应放在私有层：用 `--probes` 传入那个文件。

### 告诉第二道门怎么读数据

`tools/cross_examine.py --ontology` 对照模型检查源数据。为此，映射里要写明导出的表，以及与本体名称不同的列：

```json
{
  "mappings": {
    "Note": {
      "table": "notes",
      "fields": {
        "id": "note_no",
        "evidence": "source",
        "recorded_at": "created_at",
        "data_scope": {"column": "group", "blank_means": "visible to the whole team"},
        "about": "person_id",
        "about_ref": "person_text"
      }
    },
    "core:Person": {"table": "people"}
  }
}
```

- `table`：不带扩展名的文件名（`notes.csv`、`notes.json` 或 `notes.jsonl`）。没有写表的实体会报告为未检查。
- `fields`：本体字段对应的源列。没有写的字段，表示它在源数据里同名。字段包括 `id`、四个事实必带字段（`evidence`、`recorded_at`、`version`、`data_scope`），以及该实体的属性和关系。
- `<relation>_ref`：保留未解析引用原文的列（见 `ids.md`）。
- `blank_means`：事实必带字段为空时代表什么。不写时，空值会拦截。
- `core:<Type>`：把核心实体映射到一张表，例如身份注册表的导出。如果某个类型没有这样的表，对它的引用会报告为未核实，不算已链接。
