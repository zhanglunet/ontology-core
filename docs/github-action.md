# GitHub 自动检查

业务仓库引用这个现成的检查，每次改 `ontology/` 都会自动查错，不用自己写检查步骤。需要 0.7.0 或更新的版本。

## 开始用

把下面的内容存成 `.github/workflows/ontology.yml`：

```yaml
name: 本体检查
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
jobs:
  ontology:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: zhanglunet/ontology-core@发布版本的提交编号 # 旁边写上版本号
```

提交编号在[发布页](https://github.com/zhanglunet/ontology-core/releases)上。固定到提交编号而不是标签，因为标签可以移动。升级步骤见 [`spec/versioning.md`](../spec/versioning.md)。

运行的机器上要有 Python 3，GitHub 提供的 `ubuntu-latest` 自带。检查不安装别的东西，也不需要密钥。

## 可以填的项

路径都从仓库根目录写起。

| 项 | 不填时 | 填了会怎样 |
|---|---|---|
| `ontology` | `ontology` | 检查这个目录里的定义 |
| `data` | 不检查数据 | 用这个目录里的表检查数据（第二道门），再运行 `probes.json` 里的验收问题（第三道门） |
| `identity` | 不检查 | 检查这份身份注册表 |

```yaml
      - uses: zhanglunet/ontology-core@发布版本的提交编号
        with:
          data: tests/fixtures/ontology
          identity: tests/fixtures/identity.json
```

**`data` 和 `identity` 只放虚构内容。** 结果会引用单元格、姓名和账号的原文，能看到运行日志的人都能看到。

## 结果在哪里看

- 有拦截项时检查不通过，问题标在 PR 上，并指出是哪个文件。GitHub 每一步最多标 10 条，全部结果在运行日志里。
- 运行页面的摘要里，按“本体定义”“身份注册表”“数据”“验收问题”分别列出拦截、提醒和说明。
- 提醒不会让检查失败，也不会标在 PR 上。

## 数据要先生成时

表格要由脚本导出时，引用两次：先检查定义，导出后再检查数据。第一次的输出 `tools` 是检查工具所在的目录，导出时可以直接用里面的脚本：

```yaml
      - uses: zhanglunet/ontology-core@发布版本的提交编号
        id: ontology
      - run: |
          mkdir -p "$RUNNER_TEMP/data"
          python3 "$TOOLS/identity.py" table tests/fixtures/identity.json --type Person > "$RUNNER_TEMP/data/people.csv"
          # 在这里运行你自己的导出脚本，写到同一个目录
        env:
          TOOLS: ${{ steps.ontology.outputs.tools }}
      - uses: zhanglunet/ontology-core@发布版本的提交编号
        with:
          data: ${{ runner.temp }}/data
```

一个仓库里有几个 `ontology/` 目录时，每个目录引用一次。
