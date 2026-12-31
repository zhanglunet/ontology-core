---
name: ontology
description: 用 ontology-core 查业务概念的定义、为业务建本体，或检查数据表、人员对照表和已有的 ontology/ 目录。用户说“帮这个业务建本体”“梳理业务概念和关系”“这个状态是什么意思”“某个概念存在哪张表、谁能看”“检查这张表”“看看数据有没有重复、冲突、单位混用”“某个名字对应谁”“给仓库接入本体”，或提到本体、ontology、来源清单、验收问题时使用。只是读写、清洗表格或做图表时不用。
---

# 建本体与查数据

分工：你起草，程序检查，人裁定。红线是**没有标出来的错误**：查出问题就列出来，不要悄悄改数据、换算单位、合并重名或补一个编号。

## 开始前

**1. 找到工具。** 需要 Python 3，不用装依赖。运行：

```bash
CORE="${CLAUDE_PLUGIN_ROOT}"
if [ ! -f "$CORE/tools/entry.py" ]; then
  CORE="$HOME/.cache/ontology-core/v0.7.0"
  [ -f "$CORE/tools/entry.py" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch v0.7.0 https://github.com/zhanglunet/ontology-core "$CORE"
fi
ls "$CORE/tools" && echo "CORE=$CORE"
```

记住打印出的路径。每次运行命令都是新的环境，所以下文的 `$CORE` 要换成这个路径。用户的项目如果已经固定了 ontology-core 的版本，用项目固定的那一版。下载不了就告诉用户，不要自己另写一套检查来代替。

**2. 问清能不能读原文。** 合同、人事、客户这类资料，先确认用户允许你读内容。不允许时，不要打开文件，也不要运行会输出原文的命令。请用户在自己电脑上运行 `entry.py`，并加 `--counts-only`，只把输出发回来。只有 `entry.py` 有这个选项，其余工具的报告都会引用原文。

**3. 选一条路。**

| 用户想要 | 走哪条 |
|---|---|
| 知道一个概念、状态值或旧编码的意思，或者写代码前要弄清它 | D |
| 为一个业务建本体，或给仓库接入本体 | A |
| 检查一张或几张表 | B |
| 查名字对应谁，检查人员对照表 | C |
| 检查已有的 `ontology/` 目录 | 直接做 A 的第 4 步；有数据再做第 5、6 步 |

工具的退出码：0 是没有拦截项，1 是有拦截项，2 是命令或文件有误。报告里 `block` 必须处理，`warn` 要逐条看过并告诉用户。

## A. 为业务建本体

**1. 定范围。** 先看用户的项目：数据库表结构、接口、文档、已有的术语。然后请用户给出 3 到 5 个“建好后必须答得对”的问题，例如“这份合同现在归谁负责？”。只为答这些问题需要的概念建模，不求全。用户给不出时，你拟几个请他确认。

**2. 入口检查（写定义之前）。** 把资料复制到一个单独的平铺目录：表格转成 CSV、JSON 或 JSONL，文档转成 Markdown，都用 UTF-8。来源清单 `sources.json` 放在这个目录外面。格式见 `$CORE/spec/entry.md`，照着 `$CORE/examples/fictional-entry/sources.json` 写。

```bash
python3 "$CORE/tools/entry.py" <数据目录> --inventory <sources.json>
```

- 来源、谁能看、源系统里的行数、单位、状态码含义、生效日期，查不到就问用户。不要猜，也不要拿导出文件的行数充当源系统的行数。
- 拦截项清零再往下走。文档要真的逐份读完，工具只能证明文件读得出来。

**3. 起草 `ontology/`。** 先读 `$CORE/spec/manifest.md`、`$CORE/spec/ids.md` 和 `$CORE/core/core.json`，照着 `$CORE/examples/fictional-meeting/ontology/` 写六个文件：

| 文件 | 写什么 |
|---|---|
| `manifest.json` | 命名空间、核心版本、负责人、谁能看 |
| `model.json` | 业务自己的概念、属性和关系 |
| `mappings.json` | 每个概念的数据在哪张表、哪一列 |
| `capabilities.json` | 对外提供的能力；会写数据的要设 `gate` |
| `aliases.json` | 旧名称、旧状态码怎么对应 |
| `probes.json` | 第 1 步的问题，带 `query` 和 `answer`，才能自动运行 |

- 先看 12 个核心概念够不够用。能用 `extends` 扩展就扩展，不要重新定义核心概念。
- 对状态时比较含义，不比较拼写。例如源系统的 `pending` 若指“讨论了但没定”，对应的是 `undecided`。
- 验收答案要由用户确认，或从源头另外查证。不能先运行查询，再把结果抄成答案。
- 公开仓库里只放虚构示例。真实名称、表名、答案和人员对照表放私有仓库，见 `$CORE/spec/enterprise-deployment.md`。

**4. 检查定义。**

```bash
python3 "$CORE/tools/validate.py" <ontology 目录>
```

**5. 质证：用程序查数据。**

```bash
python3 "$CORE/tools/cross_examine.py" <数据目录> --ontology <ontology 目录>
```

重复、单位异常、状态不一致、断掉的引用和文档冲突，都整理成清单请用户裁定。报告里 `coverage` 的 `unchecked_columns` 是没查到的列，也要告诉用户。旧状态码要在准备数据的脚本里按 `aliases.json` 转换，改导出的副本，不改源数据。

**6. 验收：回答第 1 步的问题。** 数据目录放从建好的本体里导出的表。

```bash
python3 "$CORE/tools/accept.py" <数据目录> --ontology <ontology 目录>
```

真实答案不便放进仓库时，单独放一份，用 `--probes <文件>` 指定。答错时先查定义和数据，不要改答案来凑。

**7. 接入自动检查（用户要接入仓库时）。** 在持续集成里固定一个已发布版本的提交号，至少运行 `validate.py`；有虚构数据时再运行 `accept.py`。仓库在 GitHub 上、`$CORE/action.yml` 也存在时，直接引用现成的检查，写法见 `$CORE/docs/github-action.md`。其他写法和升级步骤见 `$CORE/spec/versioning.md`。

## B. 检查一张表

**1. 准备副本。** 在临时目录里操作，不改原件。Excel 每个工作表各转一个 CSV，公式取计算后的值；合并单元格、隐藏的行列和合计行要先告诉用户。

**2. 写来源清单，运行入口检查**，做法同 A 的第 2 步。它查行数、单位、状态码和读不出的日期，**不查重复**。列的含义、单位和编码先从表头和说明里找，拿不准就一次问完。

**3. 查重复、超出范围的值、未来日期和单位混用。** 不带 `--ontology` 时，质证只认得少数英文列名，中文表往往一列都没查。所以在临时目录写一份只描述这张表的 `ontology/`，六个文件都要有，再先后运行 `validate.py` 和 `cross_examine.py --ontology`：

- `model.json`：一个概念，不用 `extends`，列的声明从来源清单照搬，放在概念的 `attributes` 下；去掉 `code_table`，把当前有效的状态值写进 `enum`；编号列加 `"unique": true`，允许未来日期的列加 `"future": true`。两个日期有先后要求时（例如到货不能早于下单），如果 `$CORE/spec/manifest.md` 里有 `not_before`，就在后一个日期上写 `"not_before": "<前一个日期的属性名>"`；没有就自己核对，并说明不是工具查的。
- `mappings.json`：`table` 是不带扩展名的文件名，`fields` 把属性名对到列名，`id` 指向编号列。例如：

```json
{"mappings": {"TableRow": {"table": "采购合同", "fields": {
  "id": "合同编号", "contract_no": "合同编号", "amount": "合同金额"}}}}
```

- `probes.json` 至少写一个问题，`capabilities.json` 和 `aliases.json` 可以是空对象：`{"capabilities": {}}`、`{"aliases": {}}`。
- 这份临时定义只用来检查，不要当成建好的本体交给用户。

普通表没有证据、时间、版本和权限这四列，报告里会有 4 条 `missing_envelope` 拦截。只检查表时这是预料之中的，不算表的问题。同一处重复会同时报 `duplicate_id` 和 `duplicate_value`，只算一次。

**4. 报告结果。** 先说能不能用，再列必须处理的问题（哪一列、几处、什么问题、建议怎么处理），最后说哪些列没查到、为什么。报告里出现 `unit_unchecked`，说明数字太少，工具判断不了单位混用：自己看一遍最大和最小的几个数，可疑的列为“待确认”，并说明这不是工具查出来的。`unit_anomaly` 也可能是真实的小额，结合品类和备注判断，不要直接说成错误。报告里的行号不含表头，对应到 Excel 时通常要加 1；删过行的要按编号找。

工具不查同一家公司的全称和简称。名称列要自己列出不重复的名字看一遍，像是同一家的列为“待确认”，不要合并。

## C. 人员对照表

格式见 `$CORE/spec/identity.md`，例子在 `$CORE/examples/fictional-identity/identity.json`。

```bash
python3 "$CORE/tools/identity.py" check <identity.json>
python3 "$CORE/tools/identity.py" resolve <identity.json> <名字或账号> --type Person
```

查不到或有重名时照实说，列出候选请用户定，不要挑一个最像的。对照表和查询结果都含个人信息，不要写进公开仓库。

## D. 查概念

项目里要有 `ontology/` 目录。在项目目录里运行，结果都是 JSON：

```bash
PYTHONPATH="$CORE" python3 -m ontology_core describe <业务名称或概念名>
PYTHONPATH="$CORE" python3 -m ontology_core value <状态值或旧编码>
PYTHONPATH="$CORE" python3 -m ontology_core find <词>
```

装过 `ontology-core` 命令的，直接用它。目录在别处或要查几个仓库时，加 `--ontology <目录>`，可以重复。提示没有 `ontology_core` 这个模块时，说明那一版还没有这个功能：直接读项目的 `ontology/` 和 `$CORE/core/core.json`，并合上 `extends` 继承来的内容。

- `status` 是 `ambiguous` 时有几个符合，列给用户选，或按上下文写全名再查，并说明你选了哪个。
- `meaning_not_written` 里的取值没有逐个写明意思：看 `notes`，还没有就问用户，不要按字面猜。
- 有 `problems` 时结果不全，要告诉用户。
- `visible_to` 是谁能看。工具不检查权限，查数据和展示时你要照着做。
- 没有查到不等于没有，它只比较用词。人和项目的名字走 C。

## 完成的标准

- 相关工具都真的运行过，并如实说明结果。建本体要做到没有拦截项，还有就明说没有通过。
- 告诉用户：结论、待裁定的问题、没查到的部分、文件放在哪里。
- “没有发现问题”只表示查过的列没有问题，不要说成“数据全对”。
