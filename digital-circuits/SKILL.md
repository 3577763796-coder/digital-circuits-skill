---
name: digital-circuits
description: Build, edit, route, or verify hneemann/Digital logic simulator projects. Use for .dig files, circuit specifications, hierarchical subcircuits, editable ordinary wiring, and headless Digital simulation. 用于 Digital 电路设计、普通导线布线和命令行验收。
metadata:
  version: "0.4.0"
---

# Digital circuits

## Establish the design

- Take requirements from the user's request and any supplied specification. Record port names, directions and widths. Capture the behavior that applies, such as active levels, clock edges, reset priority and instruction fields. Take filenames, hierarchy, component restrictions and wiring style from the task.
- For a PowerPoint specification, use `read-spec` to retain slide numbers, editable equations and table cells. Review the original diagram or equation when its layout conveys signal direction, bit order or width.
- When a specification or test table defines an interface, run `check-interface` on the starter or placed circuit before routing. Use a port list with source locations and include the actual test table when present. Reconcile discrepancies using the explicit requirements and tested behavior. Preserve required interface labels and confirm bus order before wiring an adapter. See [specifications and test tables](references/requirements.md) or [中文说明](references/requirements.zh-CN.md).
- Keep a pin-level plan with stable instance and signal names. Confirm actual pin names, directions, widths, and drivers. For tri-state or bidirectional buses, check which devices can drive each state.

## Generate or edit

- Reuse suitable starter subcircuits. For multi-file delivery, use `package` to collect the main `.dig`, the subcircuits Digital actually resolves, and configured HDL and auto-reload ROM files. Keep their relative paths. Enforce ordinary wiring in each reachable circuit when the task requires it.
- For a new circuit, use `catalog` to look up native component types and attributes, then use `build` with named pin endpoints and optional hierarchy. See the [build format](references/build.md) or [中文说明](references/build.zh-CN.md). Use Digital's checked pin geometry when directly editing an existing `.dig`.
- Group components along the signal flow and reserve channels for buses, clocks, and feedback. Emit wire endpoints at bends and junctions. Keep unrelated crossings independent. For a localized edit, preserve unrelated geometry and compare the resulting netlist.
- For a dense sheet, name the functional zones and give critical nets preferred channels in `route --guides`. Request `--report`, trace the worst detour from its reported source to destination in the SVG, and compare another placement when it obscures the signal flow. Inspect shared clocks separately from point-to-point data paths.
- Use the bundled commands for native inspection, ordinary-wire routing, and headless verification. Run them directly or through the optional MCP stdio server. Read the [workflow](references/workflow.md) or [中文操作说明](references/workflow.zh-CN.md) for runnable examples.
- When changing a wired project, select the affected nets with `route --net` or `--replace-net` and use unique Digital labels to identify repeated instances in the plan. Save an inspection baseline before changing a child interface and run `verify --baseline` to locate affected instances. See [editing a project](references/edits.md) or [已有工程编辑](references/edits.zh-CN.md).

## Verify the deliverable

1. Run `verify --preflight` on the finished circuit with JDK 11 or later. Compare planned pin groups to native nets and check the model even when no test cases are available. Export SVG when placement or readability needs checking.
2. Run the supplied tests. Pass literal TXT, TSV or CSV vectors to `verify --tests` with their original signal names, row order and high-impedance values. When the task has no tests, derive expected results independently from the requirements. Choose edge cases that fit the circuit, such as branch outcomes, reset, enable, timing or wraparound.
3. Each test can use `program(...)` to load its own machine words into program ROM. Check the HEX word width, byte order, and addresses. Preserve supplied expected outputs and check the simulator exit status and test count.
4. For keyboard, RAM, screen or processor behavior, use `verify --peripherals` with independent expected values. Step clocks or run to a named signal with a tick limit. Use `--trace-out` to capture the latest clock phases for selected signals.
5. Run functional tests from a clean extraction of the delivery. `package` already reopens the project to check its references. Report the entry file and the tests actually run. See [packaging and peripheral scenarios](references/projects.md) or [中文说明](references/projects.zh-CN.md).

For a complete project plan, use `verify --plan plan.json --strict`. Declare intentionally unused pins with `"net": null` from the design intent. Keep partial-plan checks for local edits. For single-clock state, supply independent expected values with `--cycles cycles.json`. Exercise consecutive transactions, a held or disabled write, address wrap, and reset during a write when the design has a reset. A test wrapper can expose internal states and peripheral handshakes as ports. See the [formats and examples](references/complex.md) or [中文示例](references/complex.zh-CN.md).
