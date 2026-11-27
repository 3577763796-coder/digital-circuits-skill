# 脚本和验证用法

命令从技能目录执行。脚本需要 Python 3.9+ 和 Digital.jar。`--java` 可指定实际的 `java.exe`，已有可用的 `PATH` 时可以省略。示例以 PowerShell 为例，请替换路径。

```powershell
$jar = 'C:\path\to\Digital.jar'
$main = 'C:\project\lab07_sub.dig'
python scripts/digital_project.py verify "$main" --jar "$jar" --no-tunnels --expect-tests 14 --svg 'C:\project\lab07.svg'
```

`--no-tunnels` 递归检查整个本地工程，并检查子电路引用。只想确认工程可移植时用 `--local-project`。使用内置库、外部库或自定义加载规则的项目可以按实际结构选择适用的标志。`--expect-tests` 可省略。通过条件包括 Digital 测试命令返回成功，以及启用计数时的用例数吻合。

可直接使用 Digital CLI，尤其是在已有测试时。先把当前目录设为相应目录，或传绝对路径：

```powershell
java -cp "$jar" CLI test "$main" -verbose
java -cp "$jar" CLI svg "$main" -svg 'C:\project\lab07.svg'
java -jar "$jar" "$main"
```

如果 `java -version` 正常而 CLI 在隔离终端卡住，给调用设超时并保留诊断输出。如果确实卡在 Windows Java 首选项初始化，按平台的授权流程在普通本机环境重试。这个现象曾在 Lab 07 的环境出现。用 GUI 打开文件和执行无界面测试都可以走命令行。

## 用 Digital 读引脚，然后生成普通线段

`inspect` 的原生检查器已在 **Digital v0.31 + Java 8 Nashorn** 上验证。使用实际 Java 8 路径时，脚本会在同一运行时目录查找 `lib/ext/nashorn.jar`。也可用 `--nashorn` 指定。现代 JDK 可参考 Digital Java API 或已配置的 [Digital MCP](https://github.com/yakupkahraman/digital-mcp)，并把拓扑结果与预期比较。普通 `verify` 仿真不依赖 Nashorn。

```powershell
$java8 = 'C:\path\to\jre8\bin\java.exe'
python scripts/digital_project.py inspect 'C:\project\layout.dig' --jar "$jar" --java "$java8" --out 'C:\project\pins.json'
python scripts/digital_project.py route 'C:\project\layout.dig' --pins 'C:\project\pins.json' --plan 'C:\project\plan.json' --out "$main"
python scripts/digital_project.py verify "$main" --jar "$jar" --java "$java8" --plan 'C:\project\plan.json' --no-tunnels
```

`plan.json` 的键是相对主文件目录的电路文件名。数组里的 `element` 是元件在 `visualElements` 中从 0 开始的序号。`pin` 必须与 Digital 导出名称一致。`net` 相同表示这些引脚连接。可选 `kind` 能发现序号指向了错误类型，可选 `position` 能对照引脚坐标。例子中两个元件分别接到了同一时钟网：

```json
{
  "lab07_sub.dig": [
    {"element": 1, "pin": "C", "net": "clock", "kind": "Clock"},
    {"element": 7, "pin": "c", "net": "clock", "exit": "left"}
  ]
}
```

- `route` 接收无已有导线的布局副本，并在同目录生成另一个 `.dig`。引脚布局文件应来自同一版本的布局。默认网格为 20，通常按输入向左、输出向右、选择端向下离开元件。旋转、镜像和特殊符号可用 `exit` 显式指定 `left`、`right`、`up` 或 `down`。空白布局文件、输出文件、子电路和计划文件可以采用不同名称。
- 布线器减少折点、穿越和长度，并输出可比较的数量。布局较拥挤时可以移动器件，或者重复传入 `--priority 信号名` 让关键线路先走。对已手工整理的文件，可用 `inspect` 和 `verify --plan` 检查后继续局部编辑。
- `verify --plan` 读回实际网表并检查计划中的接线，再运行主电路测试。尽量把本次关心的所有引脚加入计划。展示输出和分支脚本的用法见 [Digital 官方用例](https://github.com/hneemann/Digital/blob/v0.31/src/main/java/de/neemann/digital/cli/CommandLineTester.java) 和 [GenericCode 示例](https://github.com/hneemann/Digital/blob/v0.31/src/main/dig/generic/modify/genAnd.dig)。

## 测试程序 ROM

把 ROM 设为程序存储器（`.dig` 属性 `isProgramMemory=true`）。在测试表头下写 `program(0x0189,0x0219,...)`，后面继续保留原始的输入和预期输出行。程序指令以机器字为单位。默认 ROM 内容可以另外用一个不含 `program(...)` 的测试覆盖。
