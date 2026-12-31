# 贡献指南

- 改核心等于改宪法：新增实体或关系，升次版本；改变概念的含义或删除概念，升主版本，并给出迁移办法和重定向。核心的 PR 至少要有两个使用方仓库参与评审。
- 对 `core/`、`spec/`、`tools/`、`ontology_core/`、`action.yml` 或 `action/` 的改动，只要使用方仓库会察觉到，就在 `CHANGELOG.md` 的“未发布”下写一行。发布按 `spec/versioning.md` 进行。
- 领域本体放在各自的仓库里（`ontology/` 目录）；本仓库只放共享核心、规范、校验器和虚构示例。
- 本仓库不放真实姓名和名称、公司内部映射、生产环境的表结构或身份名单。示例全部虚构。
- `site/` 是公开的官网，是几个静态页面，不需要构建，每页的菜单和页脚要保持一致。合并到 `main` 后，会通过 Cloudflare Pages 发布到 <https://ontology-core.pages.dev>。页面与版本号、核心实体、示例文件或演示结果对不上时，`tests/test_site.py` 会失败；请在同一个 PR 里更新页面。
- 提交前运行：

```bash
python3 tools/validate.py examples/fictional-meeting/ontology
python3 tools/entry.py examples/fictional-entry/data --inventory examples/fictional-entry/sources.json
python3 tools/accept.py examples/fictional-meeting/data --ontology examples/fictional-meeting/ontology
python3 tools/identity.py check examples/fictional-identity/identity.json
python3 -m unittest discover -s tests
```
