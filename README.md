# Digital Circuits Skill for Codex

[简体中文](README.zh-CN.md)

`digital-circuits` is a Codex skill for building, editing, and verifying circuits in [hneemann/Digital](https://github.com/hneemann/Digital). It is designed for assignments and projects that specify how a `.dig` circuit must be built and delivered, including ordinary wires, named main files, separate subcircuits, and supplied test cases.

## What it does

- Guides Codex from a lab brief and starter files to a pin-level wiring plan with explicit signal widths, clock edges, and reset behavior.
- Reads actual pin coordinates from Digital and routes ordinary wires for a circuit whose components are already placed. The router reports wire length, bends, and crossings.
- Reads the finished circuit back into Digital and compares its electrical nets with the wiring plan. It flags open, split, or accidentally merged nets at specific pins.
- Checks local subcircuit references, optionally enforces zero Tunnel components across the project, runs Digital tests, and exports an SVG. The verification command can also require an exact number of passing test cases.

The skill guides design decisions such as module boundaries and component placement. The scripts handle pin inspection, routing, and verification. The workflow also calls for reopening a multi-file submission from a clean extraction directory.

## Install in Codex

1. Clone or download this repository.
2. Copy the [digital-circuits](digital-circuits/) folder into `$CODEX_HOME/skills`, or `~/.codex/skills` when `CODEX_HOME` is unset.
3. In a Codex chat, ask for the skill by name. For example:

   > Use `$digital-circuits` to build a 4-bit subtractor with ordinary wires. Give the 1-bit full subtractor its own `.dig` file and exhaustively test all 256 input pairs.

## Run verification directly

The scripts use Python 3.9+ and a local `Digital.jar`. Replace the example paths with your files. Use `--no-tunnels` when your project requires ordinary wires.

```sh
python digital-circuits/scripts/digital_project.py verify path/to/main.dig \
  --jar path/to/Digital.jar --no-tunnels --svg circuit.svg
```

The native pin and net inspector has been tested with Digital v0.31 and Java 8 Nashorn. Standard simulation checks use Digital’s CLI. See the [skill entry point](digital-circuits/SKILL.md) and [workflow reference](digital-circuits/references/workflow.md) for the wiring-plan format and routing commands.

## Validation

The included scripts rebuilt the ordinary-wire version of a CPU lab with seven subcircuits, verified 236 planned pin connections, and passed all 14 Digital tests. The same workflow was used on a keyboard-to-display lab, with an additional headless harness that checked all 95 printable ASCII glyphs and compared the 128×8 framebuffer pixel by pixel.
