---
name: digital-circuits
description: Build, edit, route, or verify hneemann/Digital logic simulator projects. Use for .dig files, Digital circuit labs, hierarchical subcircuits, editable ordinary wiring, and headless Digital simulation. 用于 Digital 数字电路实验、普通导线布线和命令行验收。
---

# Digital circuits

## Establish the design

- Read the brief, starter `.dig` files, subcircuits, program data, and expected outputs. Take filenames, hierarchy, component restrictions, and wiring style from the current task. Inspect circuit diagrams and bit-field tables when they matter.
- Record inputs, outputs, widths, initial values, active levels, clock edges, and reset and enable priorities. For an instruction set, include the fields, immediate extension, target address, and register write conditions. Resolve missing details against the lecture, starter circuit, and tests. State any choice that affects behavior.
- Keep a pin-level plan with stable instance and signal names. Confirm actual pin names, directions, widths, and drivers. For tri-state or bidirectional buses, check which devices can drive each state.

## Generate or edit

- Reuse suitable starter subcircuits. Package a multi-file project with its main `.dig` and all referenced subcircuits. Enforce ordinary wiring in each reachable circuit when the task requires it.
- Treat `.dig` as XML. Place components and get exact pin coordinates from Digital. Rotation, mirroring, select pins, parameters, and custom shapes can change their positions.
- Group components along the signal flow and reserve channels for buses, clocks, and feedback. Emit wire endpoints at bends and junctions. Keep unrelated crossings independent. For a localized edit, preserve unrelated geometry and compare the resulting netlist.
- For a dense sheet, name the functional zones and give critical nets preferred channels in `route --guides`. Request `--report`, trace the worst detour from its reported source to destination in the SVG, and compare another placement when it obscures the signal flow. Inspect shared clocks separately from point-to-point data paths.
- Use the bundled commands for native inspection, ordinary-wire routing, and headless verification. Run them directly or through the optional MCP stdio server. Read the [workflow](references/workflow.md) or [中文操作说明](references/workflow.zh-CN.md) for runnable examples.
- When changing a wired project, select the affected nets with `route --net` or `--replace-net` and use unique Digital labels to identify repeated instances in the plan. Save an inspection baseline before changing a child interface and run `verify --baseline` to locate affected instances. See [editing a project](references/edits.md) or [已有工程编辑](references/edits.zh-CN.md).

## Verify the deliverable

1. Read the circuit back into Digital. Compare planned pin groups to actual electrical nets to catch open pins, split nets, and unintended joins. Export SVG when placement or readability needs checking.
2. Run the supplied tests, then cover task-specific edge cases. Check taken and not-taken branches and inputs that distinguish signed and unsigned comparisons when relevant. For sequential circuits, check reset, enable, edge timing, and wraparound.
3. Each test can use `program(...)` to load its own machine words into program ROM. Check the HEX word width, byte order, and addresses. Preserve supplied expected outputs and check the simulator exit status and test count.
4. For a multi-file delivery, extract into a clean directory and rerun from the main file. Report the entry file, actual test results, and any limitation that affects use.

For a complete project plan, use `verify --plan plan.json --strict`. Declare intentionally unused pins with `"net": null` from the design intent. Keep partial-plan checks for local edits. For single-clock state, supply independent expected values with `--cycles cycles.json`. Exercise consecutive transactions, a held or disabled write, address wrap, and reset during a write when the design has a reset. A test wrapper can expose internal states and peripheral handshakes as ports. See the [formats and examples](references/complex.md) or [中文示例](references/complex.zh-CN.md).

One prior regression used `lab07_sub.dig` with seven subcircuits, ordinary wiring, and 14 tests. For a new project, use its own requirements and expected results.
