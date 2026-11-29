# Project files and peripheral tests

[简体中文](projects.zh-CN.md)

## Check and package a project

```sh
python scripts/digital_project.py inspect main.dig --jar Digital.jar --out project.json
python scripts/digital_project.py verify main.dig --jar Digital.jar --local-project
python scripts/digital_project.py package main.dig --jar Digital.jar --out delivery.zip --include tests.txt
```

Keep the main file at the root of the project. Digital resolves subcircuits using that library root, including children in subfolders. The inspection snapshot records each subcircuit's resolved path and ports. It also records configured External File HDL and auto-reloading ROM data in `assets`, with SHA-256 and the referencing sheet and element. Embedded ROM data stays in its circuit. A remembered import path with auto-reload off requires no file.

Missing, ambiguous and out-of-project asset references appear in `unresolved_assets`. The local project check and packaging reject those entries. Keep active asset references project-relative. Use `verify --baseline` to report changes to files and the components using them. An archive contains the resolved files in their original relative locations. The command reopens the main file after extracting into a clean directory and checks that the dependency fingerprints and resolution match.

Repeat `--include` for additional project-relative files, such as external test tables or HDL include files. Packaging checks that files and references are available. Run functional tests on the extracted project for circuit behavior. An external HDL simulator, its own include and library settings, and dependencies that only it discovers belong to that simulator's environment.

## Test keyboard, RAM and display behavior

```sh
python scripts/digital_project.py verify main.dig --jar Digital.jar --peripherals scenario.json
```

Use a full JDK 11 or later. Each case starts with a fresh Digital model. Component names are their exact Digital labels. Select a Clock component or a one-bit input with `clock`. When omitted, ticks use the only Digital Clock component. One tick raises the clock, settles the circuit, lowers the clock and settles it again.

```json
{
  "keyboard": "Keys",
  "clock": "clock",
  "screen": {"label": "Display", "width": 4, "height": 2},
  "cases": [
    {
      "name": "Capture and display",
      "steps": [
        {"keys": "A", "inputs": {"enable": 0}, "ticks": 2, "consumed": 0},
        {"inputs": {"enable": 1}, "ticks": 1, "consumed": 1, "ram": {"Buffer": {"0": 65}}},
        {"ticks": 8, "pixels": [[1, 0, 0, 0], [0, 0, 0, 0]]}
      ]
    }
  ]
}
```

Each step can append keys, drive top-level inputs and tick before any assertions. Use a string or an array of nonzero 16-bit character codes for `keys`. Later steps can add more keys. `consumed` is the total read from the queue since the case began.

Use `ram` to map RAM component labels to expected unsigned words by decimal address. Select a `GraphicCard` and its configured dimensions to assert `pixels`. Pixels are numeric rows in row-major order, with optional `screen.base` as the page start address. `screen_zero` accepts a list of `{"start": 8, "count": 8}` ranges to assert untouched screen memory. Choose expected values from an independent reference or the task requirements.

Use only the selections and assertions the case needs. Checks report the case and step, then the relevant key count, RAM address, or pixel coordinate with its expected and observed values. Peripheral cases are counted separately from native `.dig` or text test cases.
