# ontology-core

统一本体的开源总仓，面向多仓库系统：**一份共享的核心本体 + 每个仓库自己的领域本体 + 稳定编号关联 + 能力契约**。

官网：<https://ontology-core.pages.dev>（图文介绍、演示和安装方法）

联邦式统一：不把本体复制到各仓，不集中搬数据，也不另造平台。

## 为什么用联邦式

把一份本体复制到十个仓库，就会得到十份各自走样的本体；把所有数据集中到一处，又会打破权限边界。联邦式让语义保持统一，数据和权限仍留在各自的仓库：

- **核心**（本仓库）：12 个共享实体、编号规则、清单格式、校验器、适配器接口。只放通用内容：没有真实名称，没有内部映射，示例全部虚构。
- **领域**（每个仓库）：用一个 `ontology/` 目录扩展核心，但不重新定义核心。
- **运行时**（你的平台）：负责托管、查询、推理和动作。Git 是唯一事实来源；发布适配器把仓库内容单向同步到平台，平台上的反馈以 issue 或 PR 的形式回到仓库。

## 核心实体

| 实体 | 中文 | 实体 | 中文 |
|---|---|---|---|
| `Person` | 人员 | `Decision` | 决策 |
| `Organization` | 组织 | `Contract` | 合同 |
| `Project` | 项目 | `Agent` | 智能体 |
| `Task` | 任务 | `Capability` | 能力 |
| `Document` | 文档 | `Evidence` | 证据 |
| `Meeting` | 会议 | `Permission` | 权限 |

每条事实都带四样东西：**证据、时间、版本、权限（`data_scope`）**。没有证据的说法不算事实，不进入本体。

## 目录

```text
core/core.json          # 核心实体、关系、事实必带字段
spec/manifest.md        # 各仓库 ontology/ 目录的格式
spec/ids.md             # 稳定编号与身份归一
spec/identity.md        # 身份注册表的格式与规则
spec/capabilities.md    # 能力契约（输入输出带类型）
spec/governance.md      # 三道门：入口、质证、验收
spec/entry.md           # 来源清单的格式与入口检查
spec/versioning.md      # 版本号、发布与升级
spec/adapter.md         # 平台发布适配器接口
spec/enterprise-deployment.md  # 内网私有层：企业词典
tools/validate.py       # 校验器，只用标准库，无需安装依赖
tools/entry.py          # 第一道门：起草之前检查来源资料
tools/cross_examine.py  # 第二道门：对源数据做质证
tools/identity.py       # 身份注册表：检查、查询、导出
tools/accept.py         # 第三道门：运行验收问题
skills/ontology/        # 给 Claude 等智能体用的 skill
.claude-plugin/         # Claude Code 插件的安装信息
examples/               # 虚构的完整示例
tests/                  # 工具的测试
```

`spec/` 下的规范目前是英文。

## 在 Claude 里直接用

装好 skill 后，在任何项目里说“帮这个业务建本体”或“检查这张表”就行，不用记命令。它会先查资料，再写定义，最后用验收问题检查。需要 Python 3。

Claude Code 里依次输入：

```text
/plugin marketplace add zhanglunet/ontology-core
/plugin install ontology-core@ontology-core
```

Codex、Cursor 等其他工具：

```bash
npx skills add zhanglunet/ontology-core
```

第二种方式只装 skill 本身，第一次使用时会从 GitHub 下载检查工具，所以还需要 git 和网络。skill 的内容见 [`skills/ontology/SKILL.md`](skills/ontology/SKILL.md)。

## 快速开始

把 `<数据目录>` 和 `<本体目录>` 换成你自己的路径：

```bash
python3 tools/validate.py examples/fictional-meeting/ontology
python3 tools/entry.py examples/fictional-entry/data --inventory examples/fictional-entry/sources.json
python3 tools/cross_examine.py <数据目录> --ontology <本体目录>
python3 tools/accept.py <数据目录> --ontology <本体目录>
python3 tools/identity.py check examples/fictional-identity/identity.json
python3 -m unittest discover -s tests
```

## 起草之前：入口检查

先把要用的表格和文档导出到一个目录，再写一份来源清单 `sources.json`，放在这个目录外面。清单要写明：

- 每个文件从哪里来、谁能看；
- 表格有多少行，数字列用什么单位，状态码各是什么意思；
- 文档从哪天起生效；
- 已知的别名，以及哪些资料这次没有拿到。

`tools/entry.py` 拿清单逐项核对文件。缺文件、读不了、行数对不上、数字没写单位、状态码没人解释、文档没有生效日期，都会拦截。它能证明文件都读得出来，不能证明起草的人或智能体真的读完了。可以照着 [`examples/fictional-entry/`](examples/fictional-entry/) 写第一份清单，格式详见 [`spec/entry.md`](spec/entry.md)。报告会引用单元格原文；资料不能外传时加 `--counts-only`，只输出问题类型、位置和数量。

## 治理原则

智能体可以起草；归一、单位换算和冲突由确定性规则和人来裁定。**对静默错误零容忍**：错了但已标出的，可以只告警；错了却没标出的，一律拦截。详见 [`spec/governance.md`](spec/governance.md)。

## 许可证

MIT
