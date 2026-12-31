---
name: buildbible-discovery
description: Find an approved BuildBible action by intent and open its instructions on demand.
---

First call `agent_entry()` to check the scope. Discovery does not grant task or owner permissions; use the authorized project MCP for the task workflow. Search with `search_capabilities` using a few words in Russian or English. If the intent is empty, ask for it. If several cards fit, clarify the intended result. Open only the chosen ID with `describe_capability`. For an instruction-only skill, follow the opened guide. For an operation, pass the described version, input names and parameter schema with `import_asset` and `start_job`. Poll `job_status` and inspect the preview. A search or description never starts a job.
