# 身份注册表

一个 JSON 文件，把人员、组织或项目的所有名称和账号对应到同一个稳定编号（见 `ids.md`）。`tools/identity.py` 负责检查它、在里面查询引用，并把它导出给其他工具用。

**真实的注册表是私有的。** 它应放在企业私有层（`enterprise-deployment.md`），绝不放进公开仓库。本仓库只有一份虚构的：`examples/fictional-identity/identity.json`。工具的输出可能引用名称和账号，所以输出也要保密。

## 格式

```json
{
  "core_version": "0.4.0",
  "entities": {
    "urn:onto:core:Person:example-001": {
      "names": ["Example Person", "E. Person"],
      "accounts": {"employee_no": ["0001"], "chat": ["chat-aaa", "chat-bbb"]},
      "evidence": "hr/example-001", "recorded_at": "2026-12-01", "version": 2,
      "data_scope": "governance_group"
    },
    "urn:onto:core:Person:example-002": {
      "redirect_to": ["urn:onto:core:Person:example-001"],
      "reason": "Second chat account of the same person.",
      "evidence": "review/2026-12-merge", "recorded_at": "2026-12-01", "version": 2,
      "data_scope": "governance_group"
    }
  },
  "homonyms": [
    {"name": "Sample Name",
     "ids": ["urn:onto:core:Person:example-003", "urn:onto:core:Person:example-004"]}
  ]
}
```

- **编号**都在 `core` 命名空间里。只有一个仓库知道的实体，在那个仓库登记，不在这里。两个编号不能只有大小写不同。
- **accounts**：系统名对应一组值，值一律写成字符串，这样 `0001` 前面的零不会丢。在同一种类型里，一个账号只属于一个实体。
- **names**：不同的人可以同名。出现同名时会拦截，直到有人作出决定：要么合并条目，要么把这个名字连同所有叫这个名字的人列进 `homonyms`。再多一个同名的人，会再次拦截。
- 每个条目都带事实必带字段。`version` 是整数，每次改动都要增大。
- 比较写法时，不计大小写和多余的空格。

## 合并与拆分

编号永远不会消失。把它的条目换成 `redirect_to`：

- **合并**：一个目标。把名称和账号移到目标条目。
- **拆分**：多个目标。之后再引用旧编号就有歧义，因为只有人能判断当时指的是哪一个。

## 检查

```bash
python3 tools/identity.py check identity.json
git show main:identity.json > /tmp/old.json
python3 tools/identity.py check identity.json --previous /tmp/old.json
```

每次改动都要运行带 `--previous` 的形式；只看一个文件，看不出丢了什么。编号被删除，或条目改了却没有新的 `version`，会拦截。出现下列情况会告警，由评审人确认：

- 账号移到了另一个实体；
- 名称或账号不再指向任何实体，或变得有歧义；
- 重定向被撤销或改动；
- 条目与它之前的版本没有任何相同之处，看起来像是编号被挪用。

## 查询

```bash
python3 tools/identity.py resolve identity.json "E. Person" --type Person
python3 tools/identity.py resolve identity.json 0001 --type Person --system employee_no
```

| 状态 | 含义 | 退出码 |
|---|---|---|
| `resolved` | 恰好对应一个实体；会跟随重定向 | 0 |
| `ambiguous` | 有多个 `candidates`；交给人判断 | 1 |
| `unresolved` | 没有这个名称或账号；保留原文 | 1 |
| `orphan` | 编号没有登记 | 1 |

只有 `resolved` 带 `id`。工具绝不替你挑候选。知道是哪个系统时就写上 `--system`：同一个号码在两个系统里可能是不同的人。

在 Python 里用：`identity.load(path).resolve(reference, etype, system)`。注册表无效时，`load` 会抛出异常。

## 导出

- `aliases identity.json --type Person --type Project` 输出一份 `aliases.json`（`manifest.md`）。已合并的编号，列为它现在所指编号的一种写法。有歧义的写法和已拆分的编号不包含在内，会列在 stderr 里。
- `table identity.json --type Person` 输出一份 CSV，只列现行编号，不含名称和账号。把它映射为 `core:Person`，第二道门就能区分已链接的引用和孤儿引用。已合并和已拆分的编号不在其中，所以仍在使用它们的事实会被报告出来，可以用 `resolve` 重新链接。
