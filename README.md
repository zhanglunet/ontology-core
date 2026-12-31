# ontology-core

[![检查](https://github.com/zhanglunet/ontology-core/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zhanglunet/ontology-core/actions/workflows/ci.yml)
[![最新版本](https://img.shields.io/github/v/release/zhanglunet/ontology-core?label=%E7%89%88%E6%9C%AC)](https://github.com/zhanglunet/ontology-core/releases/latest)
[![许可证](https://img.shields.io/badge/%E8%AE%B8%E5%8F%AF%E8%AF%81-MIT-blue)](LICENSE)

让多个系统对同一件事说同一种话：**一份共享的核心本体 + 每个仓库自己的领域本体 + 稳定编号 + 三道检查**。

同一个客户，在销售表里叫简称，在合同里叫全称，在工单里只剩一个编号。智能体读到这样的数据，往往不报错，直接答错。ontology-core 把这类错误在上线之前标出来。

官网：<https://ontology-core.pages.dev>（图文介绍、演示和安装方法） · [更新日志](CHANGELOG.md)

## 架构

![架构图：公共核心提供实体、规范、检查命令和 skill；各业务仓库引用核心并保留自己的数据和权限；上线前依次过入口、质证、验收三道门](docs/architecture.svg)

- **公共核心**（本仓库）：12 个共享实体、编号规则、文件格式和检查命令。只放通用内容，示例全部虚构。
- **各业务仓库**：用一个 `ontology/` 目录扩展核心，但不重新定义核心。身份注册表和真实名称放在私有仓库。
- **你的平台**：负责托管、查询、推理和动作。Git 是唯一事实来源，仓库内容单向同步到平台，平台上发现的问题以 issue 或 PR 回到仓库。

图中虚线框的“发布到你的平台”目前只有[接口规范](spec/adapter.md)，没有现成代码。

## 为什么用联邦式

把一份本体复制到十个仓库，就会得到十份各自走样的本体；把所有数据集中到一处，又会打破权限边界。联邦式让语义保持统一，数据和权限仍留在各自的仓库。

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

## 三道门

| 门 | 什么时候 | 命令 | 查什么 |
|---|---|---|---|
| 入口 | 起草之前 | `tools/entry.py` | 资料齐不齐，单位、状态码和生效日期有没有说明 |
| 质证 | 载入之前 | `tools/cross_examine.py` | 重复、单位混用、断掉的引用、互相矛盾的制度 |
| 验收 | 载入之后 | `tools/accept.py` | 用事先写好答案的问题，检查能不能答对 |

另外两个命令：`tools/validate.py` 检查本体定义的格式，`tools/identity.py` 检查身份注册表，并查询某个名字或账号对应谁。

智能体可以起草；归一、单位换算和冲突由确定性规则和人来裁定。**对静默错误零容忍**：错了但已标出的，可以只告警；错了却没标出的，一律拦截。详见 [`spec/governance.md`](spec/governance.md)。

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

## 查概念

写代码或回答问题之前，先查清一个业务概念的意思、状态值、存在哪张表、谁能看。需要 Python 3.10 以上：

```bash
pipx install git+https://github.com/zhanglunet/ontology-core

ontology-core describe 待办      # 完整定义，继承来的属性和关系也合在一起
ontology-core value pending      # 这个状态值是什么意思，或旧编码现在对应什么
ontology-core find 待办          # 不知道叫什么时，按词找
```

在有 `ontology/` 目录的项目里运行就行；查几个仓库时，每个目录加一次 `--ontology <目录>`。结果都是 JSON。它只读定义，不读业务数据。

想让智能体自己装好再用，把这句话发给它：

```text
请读 https://raw.githubusercontent.com/zhanglunet/ontology-core/main/docs/agent.md ，装好 ontology-core，再告诉我当前项目里有哪些业务概念。
```

智能体不能运行命令，或手头没有这些仓库时，用只读的 MCP 服务，见 [`docs/mcp.md`](docs/mcp.md)。

## 快速开始

需要 Git 和 Python 3，不用安装别的。下面用的都是仓库自带的虚构示例：

```bash
git clone https://github.com/zhanglunet/ontology-core.git
cd ontology-core

python3 tools/validate.py examples/fictional-meeting/ontology
python3 tools/entry.py examples/fictional-entry/data --inventory examples/fictional-entry/sources.json
python3 tools/cross_examine.py examples/fictional-meeting/data --ontology examples/fictional-meeting/ontology
python3 tools/accept.py examples/fictional-meeting/data --ontology examples/fictional-meeting/ontology
python3 tools/identity.py resolve examples/fictional-identity/identity.json chat-bbb
```

第一条命令成功时输出 `OK`，其余命令输出 JSON 报告。有拦截项时退出码是 1，可以直接用在自动检查里。

想看它能查出什么，可以对一套故意埋了错误的虚构数据运行：

```bash
python3 tools/cross_examine.py tests/fixtures/cross_examine/dirty
```

## 入口检查怎么用

先把要用的表格和文档导出到一个目录，再写一份来源清单 `sources.json`，放在这个目录外面。清单要写明：

- 每个文件从哪里来、谁能看；
- 表格有多少行，数字列用什么单位，状态码各是什么意思；
- 文档从哪天起生效；
- 已知的别名，以及哪些资料这次没有拿到。

`tools/entry.py` 拿清单逐项核对文件。缺文件、读不了、行数对不上、数字没写单位、状态码没人解释、文档没有生效日期，都会拦截。它能证明文件都读得出来，不能证明起草的人或智能体真的读完了。可以照着 [`examples/fictional-entry/`](examples/fictional-entry/) 写第一份清单，格式详见 [`spec/entry.md`](spec/entry.md)。报告会引用单元格原文；资料不能外传时加 `--counts-only`，只输出问题类型、位置和数量。

## 接入你自己的仓库

1. 导出资料，写来源清单，过第一道门。
2. 照着[会议示例](examples/fictional-meeting/ontology)写 `ontology/` 目录，格式见 [`spec/manifest.md`](spec/manifest.md)。
3. 过第二、三道门。真实数据的映射和答案放在私有仓库，做法见 [`spec/enterprise-deployment.md`](spec/enterprise-deployment.md)。
4. 把检查加进持续集成，固定到[发布版本](https://github.com/zhanglunet/ontology-core/releases)的提交编号。用 GitHub 的仓库可以直接引用现成的检查，见 [`docs/github-action.md`](docs/github-action.md)。升级步骤见 [`spec/versioning.md`](spec/versioning.md)。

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
action.yml              # 给业务仓库引用的 GitHub 自动检查，脚本在 action/
ontology_core/          # ontology-core 命令：查概念，也能运行上面的检查
skills/ontology/        # 给 Claude 等智能体用的 skill
.claude-plugin/         # Claude Code 插件的安装信息
docs/                   # 架构图、给智能体的说明、MCP 和 GitHub 自动检查的用法
site/                   # 官网页面
examples/               # 虚构的完整示例
tests/                  # 工具的测试
```

## 目前的边界

- 检查不是万能的：状态、金额和币种列靠列名和内容识别，日期列只靠列名，两样都不典型的会漏；制度文档只认响应时限和退款上限两种数字。没有拦截不等于没有问题。
- 平台发布适配器只有规范，要按你的平台来写。

## 许可证

MIT
