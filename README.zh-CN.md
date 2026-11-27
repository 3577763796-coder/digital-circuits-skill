# Digital 电路制作与验证 Skill

[English](README.md)

`digital-circuits` 是一个用于 [hneemann/Digital](https://github.com/hneemann/Digital) 的 Codex Skill。它适合有明确交付要求的实验和电路项目，例如只用普通导线、按功能拆分子电路、保留指定的主文件名，并通过题目给出的测试。

## 能做什么

- 从课件和起始电路整理出引脚级接线计划，明确位宽、时钟沿和复位行为。
- 用 Digital 原生模型读取引脚坐标，为已摆放的元件布普通导线，并统计交叉、折点和线长。
- 回读电路并与接线计划逐引脚核对，定位断线、同一信号分裂和不同信号误连。
- 验证主电路引用的子电路，按需检查整个工程的 Tunnel 数量为零，运行 Digital 测试并导出 SVG。也可以指定必须通过的测试数量。

AI 根据任务决定模块划分和元件布局，脚本负责引脚读取、布线和验收。多文件提交包会从独立解压目录再次验证。

## 安装到 Codex

1. 克隆或下载此仓库。
2. 把 [digital-circuits](digital-circuits/) 文件夹复制到 `$CODEX_HOME/skills`。如果没有设置 `CODEX_HOME`，用 `~/.codex/skills`。
3. 在 Codex 聊天中直接调用。例如：

   > 用 `$digital-circuits` 做一个 4 位减法器，只用普通导线。把 1 位全减器做成独立 `.dig`，并穷举验证全部 256 组输入。

## 直接运行验证

脚本需要 Python 3.9+ 和本机的 `Digital.jar`。把示例路径换成自己的文件。`--no-tunnels` 适合明确要求普通导线的项目。

```powershell
python digital-circuits/scripts/digital_project.py verify .\path\to\main.dig --jar .\path\to\Digital.jar --no-tunnels --svg circuit.svg
```

原生引脚和网表检查已在 Digital v0.31 和 Java 8 Nashorn 上验证。常规仿真检查走 Digital 的命令行。接线计划格式和布线操作见 [SKILL.md](digital-circuits/SKILL.md) 和 [脚本用法](digital-circuits/references/workflow.md)。

## 实测案例

用随附脚本重新布线的 CPU 实验包含七个子电路，236 个计划引脚连接一致，14 组 Digital 测试全部通过。键盘到屏幕实验沿用同一流程，并用单独的无界面测试脚本验证了 95 个可打印 ASCII 字符和 128×8 显存的像素输出。
