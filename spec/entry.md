# 来源清单与入口检查

第一道门在起草任何内容之前运行。它查的是源资料齐不齐、有没有说明清楚；资料里的数据对不对，由第二道门来查。

```bash
python3 tools/entry.py <数据目录> --inventory <sources.json>
```

`<数据目录>` 就是之后第二道门要读的那个平铺目录：表格用 CSV、JSON 或 JSONL，文档用 Markdown，一律 UTF-8。其他格式先转换，并在 `origin` 里写明原件。清单放在这个目录外面。真实资料的清单应放在私有层。

## sources.json

```json
{
  "data_scopes": {"company": "visible to all employees"},
  "sources": {
    "orders.csv": {
      "origin": "order system, exported 2026-06-01",
      "data_scope": "company",
      "rows": 3,
      "columns": {
        "order_no": {"type": "string", "unique": true},
        "amount": {"type": "number", "unit": "元"},
        "status": {"enum": ["open", "paid"], "code_table": "order_status"}
      }
    },
    "refund-policy.md": {
      "origin": "policy library",
      "data_scope": "company",
      "effective_from": "2026-01-01"
    }
  },
  "not_included": {"orders before 2024": "the old system is switched off"},
  "aliases": {"Old Name Ltd": "New Name Ltd"},
  "code_tables": {"order_status": {"1": "open", "2": "paid"}}
}
```

- `data_scopes`：用到的每种权限范围，以及各自谁能看。来源只能填这里登记过的范围。
- `sources`：每个文件一项，以文件名为键。
  - `origin`：来自哪个系统或哪个人。
  - `rows`（表格）：源系统里的行数，不是导出文件的行数。导出不完整，就靠它发现。不写会告警。
  - `columns`（表格）：每列装的是什么，用的键与 `model.json` 的属性相同（见 `manifest.md`），声明可以直接搬过去。`code_table` 指向下面的一张旧编码表；没有写 `enum` 时，编码表指向的值就是当前有效的值。
  - `effective_from`（文档）：文档从哪天起适用，写成 `YYYY-MM-DD`。
- `not_included`（可选）：已知存在但没有提供的来源，以及原因。
- `aliases`、`code_tables`：`aliases.json` 的初始内容，格式与它相同。没有就写 `{}`；如果省略，没人能判断是不是忘了写。
- `notes`：可以写在最外层，也可以写在每个来源里。

## 检查结果

报告的格式与第二道门相同。退出码 1 表示有拦截项。

| 拦截 | 告警 |
|---|---|
| 文件没有列入清单，或列入了却不存在 | `not_included` 里的已知缺口；隐藏文件 |
| 文件不能完整读出，或文档没有文字 | 表没有数据行，或没有写 `rows` |
| 行数与 `rows` 不一致（合计行不算在内） | 旧编码，过第二道门之前必须转换 |
| 没有 `origin`；`data_scope` 没写或没有登记 | 某列没有任何说明 |
| 某列有数字却没有声明；数字没有 `unit` | 声明为日期的列，有一部分值读不出来 |
| 像状态的列既没有 `enum` 也没有 `code_table`，即使写了 `type` 也拦截（布尔值或带单位的数字除外）；某个编码在这两处都找不到说明 | 文档还没有生效 |
| 值与声明的类型不符；声明了的列不存在 | 文档互相矛盾，而且靠日期分不出以哪份为准 |
| 金额列装的是数字，却声明为文本 | 其他声明为文本的列里出现 `35.5万` 这样的金额 |
| 币种列与同一张表里金额的单位不一致 | 声明为文本的列最多只有五种取值，而且反复出现：它们可能是编码。列名以 `id`、`no`、`编号`、`名称`、`姓名`、`主体` 或 `name` 结尾的除外。给该列写上 `enum`、`code_table` 或 `notes` 即可消除 |
| 记录里混着合计行（`合计`、`Total`） | 日期列（`签约日期`、`order_date`）声明为文本，而且 `notes` 没有写明它装的是什么 |
| 声明为日期的列，没有一个值能读出来 | |
| 没有 `effective_from` | |

状态、金额、币种和日期列，靠列名的最后一个词识别，例如 `合同状态` 或 `order_status`。如果一张表里的金额有几种币种，就拆成几张表，或者把单位写成指向币种列的说明，例如 `见币种`。

文档之间对第二道门认得的某个制度数字说法不一时，`policy_by_date` 给出当前生效的值。`number_as_text` 列出只装数字却声明为文本的列。

`unique`、`future` 和 `not_before` 可以写，但这里不检查；它们写进 `model.json` 之后，由第二道门检查。`not_before` 在这里写列名，搬到 `model.json` 时要改成属性名。

`coverage.files` 给出读过的每个文件的 SHA-256 和行数。请把报告和草稿放在一起保存：它说明草稿依据的是哪一份快照。

## 分享报告

报告会引用单元格内容、文件名和列名。如果资料只能留在某一台机器上，就在那台机器上加 `--counts-only` 运行这道门，只分享这份输出。它只包含每个问题的类型和严重程度、文件的位置（按文件名排序，隐藏文件不计）和列的位置，以及数量，不含哈希值和错误原文。位置从 1 开始数。
