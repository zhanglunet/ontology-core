# Capability contracts

The ontology answers *what things are, how they relate, where the evidence is, and who may see them*. Execution goes through capability interfaces (MCP / API / agent capability cards) exposed by each repository.

## Typed contracts

Capability inputs and outputs are declared with ontology types:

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

Inputs and outputs are one of:

- an ontology type: `core:Person` or a domain type such as `Topic`;
- a scalar: `string`, `integer`, `number`, `boolean`, `date` or `datetime`;
- an object that adds detail to either: `{"type": "Topic", "list": true}` or `{"type": "string", "optional": true}`.

`write` is required on every capability, so a forgotten flag cannot pass as read-only.

- A task network (or any dispatcher) validates types at dispatch time and checks evidence and probes at acceptance time. This joins the semantic half (ontology) with the action half (dispatch, cross-examination, adjudication, archive).
- Write capabilities declare a gate: `review` means a human or adjudication step approves before the write lands.
- Agents may draft ontology changes and tasks; normalization, unit conversion, and conflict adjudication are handled by deterministic rules and humans.
- Drafting models are pinned per capability after per-model testing (tool calling + structured JSON); changing the model re-runs the gates.
