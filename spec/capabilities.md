# 能力契约

本体回答的是：*有哪些东西、它们之间什么关系、证据在哪、谁可以看*。执行则通过各仓库对外提供的能力接口（MCP、API、智能体能力卡片）完成。

## 带类型的契约

能力的输入和输出用本体类型声明：

```json
{
  "capabilities": {
    "create_task_from_decision": {
      "input": {"from_decision": "core:Decision"},
      "output": "core:Task",
      "write": true,
      "gate": "review"
    }
  }
}
```

输入和输出只能是下面几种之一：

- 本体类型：`core:Person`，或 `Topic` 这样的领域类型；
- 标量：`string`、`integer`、`number`、`boolean`、`date` 或 `datetime`；
- 给前两种补充细节的对象：`{"type": "Topic", "list": true}` 或 `{"type": "string", "optional": true}`。

每个能力都必须写 `write`，这样漏写时不会被当成只读。

- 任务网络（或任何调度方）在派发时校验类型，在验收时检查证据和验收问题。这样，语义（本体）就和行动（派发、质证、裁定、归档）接在了一起。
- 会写数据的能力要声明 `gate`：`review` 表示写入生效之前，要由人或裁定环节批准。
- 智能体可以起草本体改动和任务；归一、单位换算和冲突裁定由确定性规则和人处理。
- 每个能力用哪个模型起草，要先逐个模型测试（工具调用 + 结构化 JSON）再固定下来；换模型就要重新过三道门。
