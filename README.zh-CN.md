# Digital 电路制作与验证 Skill

[English](README.md)

`digital-circuits` 是一个用于 [hneemann/Digital](https://github.com/hneemann/Digital) 的通用 [Agent Skill](https://agentskills.io/specification)。它适合有明确交付要求的实验和电路项目，例如只用普通导线、按功能拆分子电路、保留指定的主文件名，并通过题目给出的测试。

## 能做什么

- 从项目规格提取信息，保留 PowerPoint 公式与表格行。布线前对照规格接口、测试表头和现有端口。
- 根据用户需求和已有电路整理引脚级接线计划，明确位宽、时钟沿和复位行为。
- 用 Digital 原生模型读取引脚坐标，为已摆放的元件布普通导线，并统计交叉、折点和线长。
- 回读电路并与接线计划逐引脚核对，定位断线、同一信号分裂和不同信号误连。
- 运行原生 Digital 测试，也可导入 TXT、TSV 或 CSV 测试向量，保留时钟顺序和高阻值。输出不符时报告原文件行号和端口。
- 按 Digital 实际解析的路径收集子图、已配置的 HDL、ROM 及指定附加文件，打包后在干净目录打开主图核对依赖。
- 无界面验证键盘、RAM 和屏幕像素。也可检查本地引用、检查整个工程的 Tunnel 数量是否为零，并导出 SVG。

AI 根据任务决定模块划分和元件布局，脚本负责引脚读取、布线和验收。多文件提交包会从独立解压目录再次验证。

复杂电路可以设置元件分区、给关键导线预留通道，并按信号查看绕行和交叉。严格模式覆盖所有可达子图和引脚，逐周期断言能定位首次失败的周期、时钟阶段和信号。见[格式与实例](digital-circuits/references/complex.zh-CN.md)和[分层写指针回归](tests/complex.py)。

已有布线的项目可以只补接或重布指定信号，并由 Digital 核对其余连线。接线计划可以用唯一标签定位实例。依赖快照会报告子图端口变化和需要复查的上层实例。见[编辑与依赖检查示例](digital-circuits/references/edits.zh-CN.md)。

## 安装 Skill

使用 [Skills CLI](https://github.com/vercel-labs/skills/blob/main/docs/commands.md) 安装时，可以选择目标 Agent。

```sh
npx skills add https://github.com/3577763796-coder/digital-circuits-skill/tree/main/digital-circuits
```

也可以手动把整个 [digital-circuits 文件夹](digital-circuits/) 复制到宿主识别的技能目录。

| Agent | 技能目录 |
| --- | --- |
| Codex | `$CODEX_HOME/skills` 或 `~/.codex/skills` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/` |
| [Cursor](https://cursor.com/docs/skills) | `.cursor/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `.gemini/skills/` |
| [VS Code 中的 GitHub Copilot](https://code.visualstudio.com/docs/agent-customization/agent-skills) | `.github/skills/` |

有文件访问能力的 Agent 也可以按提示直接读取 `digital-circuits/SKILL.md`。`agents/openai.yaml` 提供可选的 Codex 界面配置。

> 用 `digital-circuits` 做一个 4 位减法器，只用普通导线。把 1 位全减器做成独立 `.dig`，并穷举验证全部 256 组输入。

## 直接运行验证

脚本需要 Python 3.9+ 和本机的 `Digital.jar`。把示例路径换成自己的文件。`--no-tunnels` 适合明确要求普通导线的项目。

```powershell
python digital-circuits/scripts/digital_project.py verify .\path\to\main.dig --jar .\path\to\Digital.jar --no-tunnels --svg circuit.svg
```

以 Digital v0.31 为参考版本。原生引脚和网表检查支持 JDK 11+，Java 8 可通过 Nashorn 运行。外设测试需要完整 JDK 11+。参见[规格和文本测试](digital-circuits/references/requirements.zh-CN.md)、[工程打包和外设测试](digital-circuits/references/projects.zh-CN.md)及[接线计划与布线命令](digital-circuits/references/workflow.zh-CN.md)。

## 可选的 MCP 服务

用 Python 3.10+ 安装可选 SDK，然后在支持 MCP 的宿主里通过 stdio 启动本地服务。服务提供 `read_spec`、`check_interface`、`inspect`、`route`、`verify` 和 `package`。

```powershell
python -m pip install -r digital-circuits/scripts/requirements-mcp.txt
python digital-circuits/scripts/mcp_server.py --root C:/project --jar C:/Digital/Digital.jar
```

宿主配置示例见 [MCP 配置说明](digital-circuits/references/workflow.zh-CN.md#mcp-配置)。

## 实测案例

用随附脚本重新布线的 CPU 实验包含七个子电路，236 个计划引脚连接一致，14 组 Digital 测试全部通过。键盘到屏幕实验沿用同一流程，并用单独的无界面测试脚本验证了 95 个可打印 ASCII 字符和 128×8 显存的像素输出。

[与门回归测试](tests/smoke.py) 覆盖引脚读取、布线和仿真。[GitHub Actions](.github/workflows/smoke-test.yml) 在 Windows、macOS 和 Linux 上运行，覆盖 Java 8、11、21 及 MCP 工具调用。
