# mysh — 自制 Unix Shell / A Custom Unix Shell

> 用 Python 实现的 Unix shell，支持命令执行、管道、环境变量、内置命令与启动配置。  
> A Unix shell implemented in Python, supporting command execution, pipes, environment variables, built-in commands, and startup configuration.

---

## 目录 / Table of Contents

- [中文文档](#中文文档)
  - [快速开始](#1-快速开始)
  - [整体架构](#2-整体架构)
  - [命令解析流程](#3-命令解析流程)
  - [环境变量](#4-环境变量)
  - [内置命令详解](#5-内置命令详解)
  - [外部程序执行](#6-外部程序执行fork--exec)
  - [管道实现](#7-管道实现)
  - [进程组与终端控制](#8-进程组与终端控制)
  - [启动配置](#9-启动配置myshrc)
  - [错误处理汇总](#10-错误处理汇总)
  - [测试](#11-测试)
  - [模块说明](#12-模块说明)
- [English Documentation](#english-documentation)

---

# 中文文档

## 1. 快速开始

### 环境要求

- Python 3.8+
- macOS 或 Linux（依赖 POSIX 系统调用）

### 启动

```bash
python3 mysh.py
```

启动后显示提示符，默认为 `>> `（可通过 `PROMPT` 环境变量自定义）：

```
>>
```

### 退出

```bash
exit        # 正常退出，退出码 0
exit 1      # 指定退出码
# 或按 Ctrl+D（EOF）
```

---

## 2. 整体架构

```
main()
  │
  ├─ 初始化
  │    ├─ 读取 ~/.myshrc（JSON）→ 写入 os.environ
  │    └─ 设置默认环境变量（PROMPT、MYSH_VERSION）
  │
  └─ 主循环 while True
       │
       ├─ input(PROMPT)          # 阻塞，等待用户输入
       ├─ split_by_pipe_op()     # 按未引用的 | 拆分管道段
       ├─ shlex.shlex()          # 词法分析，得到参数列表
       ├─ doinstead()            # 环境变量替换 ${VAR}
       │
       └─ 分发
            ├─ 内置命令          → 直接在 shell 进程调用函数
            ├─ 含管道            → dopipething()
            └─ 外部程序          → dealpathcheck() + fork + execv
```

**为什么用进程不用线程：**

执行外部程序必须用 `os.execv()`，它会将当前进程的代码和内存整体替换为目标程序。如果在线程里调用，整个进程（含 shell 本身）都会被替换，shell 就消失了。必须先 `fork` 出子进程，再在子进程里 `execv`，shell 父进程不受影响。此外，进程组管理（`setpgid`）和终端控制（`tcsetpgrp`）也只对进程有效，线程无法独立持有这些属性。

---

## 3. 命令解析流程

用户输入的一行文字经过以下四个阶段处理，才变成可执行的命令。

### 阶段一：管道拆分

```python
pipepart = parsing.split_by_pipe_op(line)
```

不能直接 `line.split("|")`，因为引号内的 `|` 是字面量，不是管道符：

```
输入：  ls -l | grep "a | b" | wc -l
错误：  ['ls -l ', ' grep "a ', ' b" ', ' wc -l']
正确：  ['ls -l ', ' grep "a | b" ', ' wc -l']
```

`split_by_pipe_op`（`parsing.py`）用正则先整体跳过引号块，只识别引号外的 `|`，记录其位置后切片。

### 阶段二：词法分析（tokenisation）

```python
lexer = shlex.shlex(line, posix=True)
lexer.escapedquotes += "'"    # 支持单引号内的 \'
lexer.whitespace_split = True # 只按空白分词
part = list(lexer)
```

`shlex` 将输入字符串切成参数列表：

| 输入 | 结果 |
|------|------|
| `hello   world` | `["hello", "world"]` |
| `"hello world"` | `["hello world"]`（引号剥掉，空白保留） |
| `'it\'s'` | `["it's"]`（转义单引号） |
| `"a""b"` | `["ab"]`（相邻引号拼接） |

`posix=True`：外层引号被剥掉。`whitespace_split=True`：不把 `|`、`&` 当特殊符号。未闭合引号抛 `ValueError`，被捕获后输出语法错误。

### 阶段三：环境变量替换

```python
part = doinstead(part, line)
```

把参数列表里的 `${VAR}` 替换成实际值（详见第 4 节）。

### 阶段四：分发执行

```python
builtin = {"exit", "pwd", "cd", "which", "var"}

if part[0] in builtin:       # 内置命令
    ...
elif ifpipe:                  # 管道命令
    dopipething(pipepart)
else:                         # 外部程序
    dealpathcheck() + fork + execv
```

---

## 4. 环境变量

### 使用语法

```bash
echo ${HOME}          # 替换为 /home/bob
echo \${HOME}         # 转义，输出字面量 ${HOME}
echo "Hi ${USER}"     # 引号内同样替换
```

未定义的变量替换为空字符串，不报错。

### 实现逻辑（`doinstead`，`mysh.py:289-340`）

1. 扫描参数列表，找含 `$` 的 token
2. `tryfindname()` 从 `${...}` 中提取变量名，校验只含字母/数字/下划线
3. 检测 `\$`：若存在，把 `\$` 替换为 `$`（字面量），不查环境变量
4. 否则：`os.environ.get(name, "")` 取值，`str.replace(f"${{{name}}}", value)` 替换

---

## 5. 内置命令详解

内置命令在 shell 进程内直接执行，不创建子进程。

### exit

```bash
exit           # 退出，退出码 0
exit 42        # 退出，退出码 42
```

错误：`exit 1 2` → `exit: too many arguments`；`exit abc` → `exit: non-integer exit code provided: abc`（均不退出）

### pwd

```bash
pwd            # 输出逻辑路径（保留符号链接名）
pwd -P         # 输出物理路径（解析所有符号链接）
```

不使用 `os.getcwd()`，因为它返回物理路径。shell 用全局变量 `local` 自己追踪逻辑路径，`cd` 时同步更新。

### cd

```bash
cd /home/bob       # 绝对路径
cd Documents       # 相对路径
cd ..              # 上一级
cd                 # 回 HOME 目录
```

三件事同步更新：

```python
os.chdir(path)              # 告知操作系统内核
local = normalized_path     # 追踪逻辑路径（供 pwd）
os.environ['PWD'] = local   # 更新环境变量（供子进程）
```

相对路径用 `os.path.normpath(os.path.join(local, path))` 规范化，消掉 `.` 和 `..`，但不解析符号链接。

### which

```bash
which cd ls foo-bar
# cd: shell built-in command
# /bin/ls
# foo-bar not found
```

自己实现而不调系统 `which`：系统的 `which` 不知道 shell 有哪些内置命令，结果不准确。

### var

```bash
var NAME Alice              # 简单赋值
var GREETING "Hello World"  # 含空格的值
var -s RESULT "expr 1 + 2"  # 命令输出赋给变量（RESULT="3"）
var -s COUNT 'ls | wc -l'   # 管道输出赋给变量
```

`-s` 的实现：用 `os.pipe()` 创建管道，子进程 stdout 重定向到管道写端执行命令，父进程从读端取出输出存入 `os.environ`。

---

## 6. 外部程序执行：fork + exec

### 命令查找（`dealpathcheck`，`mysh.py:413-444`）

判断依据：命令里有无 `/`

- 有 `/` → 是路径，直接校验文件存在性与执行权限
- 无 `/` → 是命令名，遍历 `PATH` 每个目录查找

```python
for thepath in PATH.split(":"):
    full_path = os.path.join(thepath, cmd)
    if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
        return full_path
```

### fork + exec

```python
pid = os.fork()
if pid == 0:                      # 子进程
    os.setpgid(0, 0)             # 创建新进程组
    os.execv(dealpath, part)     # 替换为目标程序
else:                             # 父进程（shell）
    os.setpgid(pid, pid)         # 防竞态
    terminal = os.open("/dev/tty", os.O_RDWR)
    os.tcsetpgrp(terminal, childpgid)  # 终端控制权给子进程
    os.waitpid(pid, 0)           # 等子进程结束
    os.tcsetpgrp(terminal, os.getpgrp())  # 归还终端
    os.close(terminal)
```

---

## 7. 管道实现

### 文件描述符与 dup2

每个进程有文件描述符表：`fd=0`（stdin）、`fd=1`（stdout）、`fd=2`（stderr）。

`os.pipe()` 返回 `(read_fd, write_fd)`，`os.dup2(src, dst)` 让 `dst` 重定向到 `src` 所指资源。`execv` 会保留 fd 表，新程序继承重定向。

### 数据流（以 `ls | grep txt | wc -l` 为例）

```
ls               grep              wc
stdout→pipes[0]  pipes[0]→stdin    pipes[1]→stdin
                 stdout→pipes[1]   stdout→屏幕
```

### 关键代码（`dopipething`，`mysh.py:355-411`）

```python
# 创建 N 根管道（pipes[i] 是命令 i 的输出管道）
for _ in range(num_commands):
    pipes.append(os.pipe())

for i in range(num_commands):
    pid = os.fork()
    if pid == 0:    # 子进程
        if i > 0:
            os.dup2(pipes[i-1][0], 0)          # stdin ← 上一根管道读端
        if i < num_commands - 1 or ans:
            os.dup2(pipes[i][1], 1)            # stdout → 当前管道写端
        if i > 0:
            os.close(pipes[i-1][0])            # 关掉 dup2 后多余的原始 fd
        if i < num_commands:
            os.close(pipes[i][1])
        os.setpgid(0, 0)
        os.execv(command[0], command)          # 子进程变成目标程序

    else:           # 父进程
        os.setpgid(pid, pid)
        terminal = os.open("/dev/tty", os.O_RDWR)
        os.tcsetpgrp(terminal, os.getpgid(pid))
        if i > 0:
            os.close(pipes[i-1][0])            # 父进程也关副本（EOF 关键）
        if i < num_commands:
            os.close(pipes[i][1])
        os.waitpid(pid, 0)
        os.tcsetpgrp(terminal, os.getpgrp())
        os.close(terminal)
```

**EOF 问题**：管道只有在所有写端都关闭后读端才收到 EOF。fork 后父子各持写端副本，父进程不关则下游进程永远等不到 EOF 而阻塞。

---

## 8. 进程组与终端控制

```python
os.setpgid(0, 0)        # 子进程创建独立进程组（Ctrl+C 只杀子进程）
os.setpgid(pid, pid)    # 父进程同样操作（防竞态）
os.tcsetpgrp(terminal, childpgid)   # 终端前台交给子进程
os.waitpid(pid, 0)                  # shell 暂停等待
os.tcsetpgrp(terminal, os.getpgrp()) # 子进程结束，归还终端
```

`signal.signal(signal.SIGTTOU, signal.SIG_IGN)`：忽略后台写终端信号，让父进程能安全调用 `tcsetpgrp`。

---

## 9. 启动配置：.myshrc

文件位置：`$MYSHDOTDIR/.myshrc`，未设则为 `~/.myshrc`。

```json
{
  "PROMPT": "${USER}'s shell > ",
  "EDITOR": "vim",
  "MY_DIR": "~/Documents",
  "NESTED": "${MY_DIR}/projects"
}
```

值中可引用其他变量，从上到下依次生效。文件不存在时静默跳过，格式错误时打印错误并忽略全部变量。

默认环境变量（未定义时自动设置）：`PROMPT=>>` 、`MYSH_VERSION=1.0`

---

## 10. 错误处理汇总

| 错误 | 消息 |
|------|------|
| 引号未闭合 | `mysh: syntax error: unterminated quote` |
| 管道后无命令 | `mysh: syntax error: expected command after pipe` |
| 变量名含非法字符 | `mysh: syntax error: invalid characters for variable <name>` |
| 命令名找不到 | `mysh: command not found: <name>` |
| 路径不存在 | `mysh: no such file or directory: <path>` |
| 路径是目录 | `mysh: is a directory: <path>` |
| 无执行权限 | `mysh: permission denied: <path>` |
| cd 参数过多 | `cd: too many arguments` |
| cd 路径不存在 | `cd: no such file or directory: <path>` |
| cd 目标非目录 | `cd: not a directory: <path>` |
| pwd 非法选项 | `pwd: invalid option: -<x>` |
| pwd 多余参数 | `pwd: not expecting any arguments` |
| var 参数数量错误 | `var: expected 2 arguments, got <n>` |
| var 非法选项 | `var: invalid option: -<x>` |
| var 变量名非法 | `var: invalid characters for variable <name>` |
| exit 参数过多 | `exit: too many arguments` |
| exit 非整数 | `exit: non-integer exit code provided: <arg>` |
| which 无参数 | `usage: which command ...` |

---

## 11. 测试

### 测试结构

```
tests/
├── run_tests.sh          # 自动化测试脚本
└── io_files/             # 测试用例
    ├── <name>.in         # 输入（shell 的 stdin）
    └── <name>.out        # 期望输出（stdout 或 stderr）
```

### 测试分类

| 类别 | 测试文件 | 覆盖内容 |
|------|----------|----------|
| 路径错误 | `cannot_find_path` | 无效命令名、无效路径的错误消息 |
| 引号与解析 | `echo_nexttoquotes`、`echo_escape_backslash` | 相邻引号拼接、反斜杠转义 |
| 变量验证 | `echo_morethanone_wrongname`、`vars_must_first_argument`、`vars_specialposition` | 非法变量名、参数数量、标志位置 |
| 管道行为 | `pipe_mutiplepipe`、`pipe_pipeinquotes` | 多级管道、引号内的 `\|` |
| 内置命令 | `pwd_with_p`、`pwd_without_p` | `pwd` 带/不带 `-P` |

### 运行测试

```bash
cd tests
bash run_tests.sh
```

---

## 12. 模块说明

| 函数 | 文件 | 作用 |
|------|------|------|
| `main()` | `mysh.py` | 主循环：读输入 → 解析 → 分发 |
| `doinstead()` | `mysh.py` | 环境变量替换 `${VAR}` |
| `tryfindname()` | `mysh.py` | 提取并校验变量名 |
| `dealpathcheck()` | `mysh.py` | 命令路径查找与合法性校验 |
| `dopipething()` | `mysh.py` | 管道执行（多 fork + pipe + dup2） |
| `varsmethod()` | `mysh.py` | `var -s` 的命令输出捕获 |
| `cd()` | `mysh.py` | 切换目录，同步 `local` 和 `PWD` |
| `pwd()` / `secondpwd()` | `mysh.py` | 打印当前目录 |
| `which()` | `mysh.py` | 查找命令来源 |
| `var()` | `mysh.py` | 设置环境变量 |
| `exit()` | `mysh.py` | 终止 shell |
| `myshrc()` | `mysh.py` | 读取解析 `.myshrc` |
| `setenvironment()` | `mysh.py` | 将 `.myshrc` 写入 `os.environ` |
| `setup_signals()` | `mysh.py` | 忽略 `SIGTTOU` |
| `split_by_pipe_op()` | `parsing.py` | 按未引用的 `\|` 拆分字符串 |

---
---

# English Documentation

## 1. Quick Start

### Requirements

- Python 3.8+
- macOS or Linux (requires POSIX system calls)

### Launch

```bash
python3 mysh.py
```

The shell displays a prompt (default `>> `, customisable via the `PROMPT` environment variable):

```
>>
```

### Exit

```bash
exit        # exit with code 0
exit 1      # exit with a specific code
# or press Ctrl+D (EOF)
```

---

## 2. Architecture

```
main()
  │
  ├─ Initialisation
  │    ├─ Load ~/.myshrc (JSON) → write to os.environ
  │    └─ Set default env vars (PROMPT, MYSH_VERSION)
  │
  └─ Main loop: while True
       │
       ├─ input(PROMPT)          # block, wait for user input
       ├─ split_by_pipe_op()     # split on unquoted |
       ├─ shlex.shlex()          # tokenise into argument list
       ├─ doinstead()            # expand ${VAR}
       │
       └─ Dispatch
            ├─ Built-in command  → call function in shell process
            ├─ Contains pipe     → dopipething()
            └─ External program  → dealpathcheck() + fork + execv
```

**Why processes, not threads:**

Running an external program requires `os.execv()`, which replaces the entire process image (code + memory) with the target program. Calling it inside a thread would replace the whole process, killing the shell itself. The solution is to `fork` a child process and call `execv` only in the child — the parent shell is unaffected. Process group management (`setpgid`) and terminal control (`tcsetpgrp`) are also process-level operations that threads cannot independently hold.

---

## 3. Command Parsing Pipeline

A line of user input passes through four stages before execution.

### Stage 1 — Pipeline splitting

```python
pipepart = parsing.split_by_pipe_op(line)
```

A naive `line.split("|")` would split on `|` inside quotes, which is incorrect:

```
Input:   ls -l | grep "a | b" | wc -l
Wrong:   ['ls -l ', ' grep "a ', ' b" ', ' wc -l']
Correct: ['ls -l ', ' grep "a | b" ', ' wc -l']
```

`split_by_pipe_op` uses a regex that skips quoted blocks entirely and only records the positions of unquoted `|` characters.

### Stage 2 — Tokenisation

```python
lexer = shlex.shlex(line, posix=True)
lexer.escapedquotes += "'"    # recognise \' inside single quotes
lexer.whitespace_split = True # split only on whitespace
part = list(lexer)
```

`shlex` splits the string into a token list:

| Input | Result |
|-------|--------|
| `hello   world` | `["hello", "world"]` |
| `"hello world"` | `["hello world"]` (quotes stripped, space preserved) |
| `'it\'s'` | `["it's"]` (escaped quote) |
| `"a""b"` | `["ab"]` (adjacent quotes concatenated) |

`posix=True` strips outer quotes. `whitespace_split=True` prevents `|` and `&` from being treated as delimiters. An unterminated quote raises `ValueError`, which is caught and reported as a syntax error.

### Stage 3 — Variable substitution

```python
part = doinstead(part, line)
```

Expands `${VAR}` patterns in the token list (see Section 4).

### Stage 4 — Dispatch

```python
builtin = {"exit", "pwd", "cd", "which", "var"}

if part[0] in builtin:    # built-in
    ...
elif ifpipe:               # pipeline
    dopipething(pipepart)
else:                      # external program
    dealpathcheck() + fork + execv
```

---

## 4. Environment Variables

### Syntax

```bash
echo ${HOME}          # expands to /home/bob
echo \${HOME}         # escaped, outputs literal ${HOME}
echo "Hi ${USER}"     # substitution works inside quotes
```

An undefined variable is silently replaced with an empty string.

### Implementation (`doinstead`, `mysh.py:289-340`)

1. Scan the token list for `$`
2. `tryfindname()` extracts the variable name from `${...}` and validates it contains only alphanumeric characters and underscores
3. If `\$` is detected: strip the backslash, keep the literal `${name}`, skip environment lookup
4. Otherwise: `os.environ.get(name, "")` fetches the value; `str.replace(f"${{{name}}}", value)` performs the substitution

---

## 5. Built-in Commands

Built-in commands run directly inside the shell process — no child process is created.

### exit

```bash
exit           # exit with code 0
exit 42        # exit with code 42
```

Errors: `exit 1 2` → `exit: too many arguments`; `exit abc` → `exit: non-integer exit code provided: abc` (shell does not exit in either case).

### pwd

```bash
pwd            # print logical path (symlinks preserved)
pwd -P         # print physical path (symlinks resolved)
```

`os.getcwd()` is not used because it resolves symlinks. The shell tracks the logical path in the global variable `local`, updated on every `cd`.

### cd

```bash
cd /home/bob   # absolute path
cd Documents   # relative path
cd ..          # parent directory
cd             # go to HOME
```

Three values must stay in sync:

```python
os.chdir(path)              # tell the kernel (affects open(), etc.)
local = normalized_path     # track logical path (for pwd)
os.environ['PWD'] = local   # update env var (inherited by children)
```

Relative paths are normalised with `os.path.normpath(os.path.join(local, path))` to resolve `.` and `..` without following symlinks.

### which

```bash
which cd ls foo-bar
# cd: shell built-in command
# /bin/ls
# foo-bar not found
```

Implemented internally rather than calling the system `which`, because the system binary has no knowledge of the shell's built-in commands and would incorrectly report them as not found.

### var

```bash
var NAME Alice              # simple assignment
var GREETING "Hello World"  # value with spaces
var -s RESULT "expr 1 + 2"  # assign command output (RESULT="3")
var -s COUNT 'ls | wc -l'   # assign pipeline output
```

`-s` implementation: `os.pipe()` creates a channel; the child's stdout is redirected to the write end before `execv`; the parent reads the output from the read end and stores it in `os.environ`.

---

## 6. External Program Execution: fork + exec

### Path resolution (`dealpathcheck`, `mysh.py:413-444`)

Rule: if the command contains `/` it is treated as a path; otherwise it is a name to look up in `PATH`.

```python
for thepath in PATH.split(":"):
    full_path = os.path.join(thepath, cmd)
    if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
        return full_path
```

`os.access(path, os.X_OK)` checks that the current user has execute permission.

### fork + exec

```python
pid = os.fork()
if pid == 0:                      # child
    os.setpgid(0, 0)             # create new process group
    os.execv(dealpath, part)     # replace child with target program
else:                             # parent (shell)
    os.setpgid(pid, pid)         # race-condition guard
    terminal = os.open("/dev/tty", os.O_RDWR)
    os.tcsetpgrp(terminal, childpgid)  # give terminal to child
    os.waitpid(pid, 0)           # shell blocks until child exits
    os.tcsetpgrp(terminal, os.getpgrp())  # reclaim terminal
    os.close(terminal)
```

`os.execv(path, argv)`: first argument is the absolute path to the executable; second is the argv list where `argv[0]` is the program name by convention.

---

## 7. Pipeline Implementation

### File descriptors and dup2

Every process has a file descriptor table: `fd=0` (stdin), `fd=1` (stdout), `fd=2` (stderr).

`os.pipe()` returns `(read_fd, write_fd)`. `os.dup2(src, dst)` makes `dst` point to the same resource as `src`. File descriptors survive `execv`, so redirections set up before exec are inherited by the new program.

### Data flow (`ls | grep txt | wc -l`)

```
ls               grep              wc
stdout→pipes[0]  pipes[0]→stdin    pipes[1]→stdin
                 stdout→pipes[1]   stdout→terminal
```

### Core logic (`dopipething`, `mysh.py:355-411`)

```python
# Create N pipes (pipes[i] = output pipe for command i)
for _ in range(num_commands):
    pipes.append(os.pipe())

for i in range(num_commands):
    pid = os.fork()
    if pid == 0:    # child
        if i > 0:
            os.dup2(pipes[i-1][0], 0)     # stdin  ← previous pipe read end
        if i < num_commands - 1 or ans:
            os.dup2(pipes[i][1], 1)       # stdout → current pipe write end
        if i > 0:
            os.close(pipes[i-1][0])       # close now-redundant original fd
        if i < num_commands:
            os.close(pipes[i][1])
        os.setpgid(0, 0)
        os.execv(command[0], command)     # child becomes target program

    else:           # parent
        os.setpgid(pid, pid)
        terminal = os.open("/dev/tty", os.O_RDWR)
        os.tcsetpgrp(terminal, os.getpgid(pid))
        if i > 0:
            os.close(pipes[i-1][0])       # parent must also close its copies
        if i < num_commands:
            os.close(pipes[i][1])
        os.waitpid(pid, 0)
        os.tcsetpgrp(terminal, os.getpgrp())
        os.close(terminal)
```

**EOF propagation**: A pipe delivers EOF to its reader only when *all* write-end copies are closed. After `fork`, both parent and child hold copies of every pipe fd. If the parent does not close its write-end copies, downstream processes block indefinitely waiting for EOF that never arrives.

**Why N pipes for N commands**: `pipes[i]` uniformly represents the output pipe of command `i`. The final pipe (`pipes[N-1]`) is only used in `var -s` capture mode (`ans=True`); in normal execution the last command writes directly to the terminal.

---

## 8. Process Groups and Terminal Control

```python
os.setpgid(0, 0)         # child: create isolated process group
os.setpgid(pid, pid)     # parent: same action (race-condition guard)
os.tcsetpgrp(terminal, childpgid)    # hand terminal to child's group
os.waitpid(pid, 0)                   # shell blocks
os.tcsetpgrp(terminal, os.getpgrp()) # reclaim terminal after child exits
```

Without a separate process group, Ctrl+C would send SIGINT to the shell's group, killing the shell itself. With `setpgid`, the child forms its own group; Ctrl+C only reaches the child.

`signal.signal(signal.SIGTTOU, signal.SIG_IGN)` suppresses the signal that background processes receive when writing to the terminal, allowing the parent to safely call `tcsetpgrp`.

---

## 9. Startup Configuration: .myshrc

**Location**: `$MYSHDOTDIR/.myshrc` if set, otherwise `~/.myshrc`.

```json
{
  "PROMPT": "${USER}'s shell > ",
  "EDITOR": "vim",
  "MY_DIR": "~/Documents",
  "NESTED": "${MY_DIR}/projects"
}
```

Values may reference other environment variables using `${VAR}` syntax; variables are processed top-to-bottom so forward references resolve to an empty string.

| Situation | Behaviour |
|-----------|-----------|
| File not found | Silently ignored, shell starts normally |
| Invalid JSON | Print error, ignore all variables |
| Value is not a string | Print error, skip that entry, continue |
| Key contains invalid characters | Print error, skip that entry, continue |

Default environment variables (set if not already defined): `PROMPT=>>`, `MYSH_VERSION=1.0`.

---

## 10. Error Reference

| Error | Message |
|-------|---------|
| Unterminated quote | `mysh: syntax error: unterminated quote` |
| Pipe with no following command | `mysh: syntax error: expected command after pipe` |
| Invalid variable name in `${...}` | `mysh: syntax error: invalid characters for variable <name>` |
| Command name not found | `mysh: command not found: <name>` |
| Path does not exist | `mysh: no such file or directory: <path>` |
| Path is a directory | `mysh: is a directory: <path>` |
| No execute permission | `mysh: permission denied: <path>` |
| `cd` too many arguments | `cd: too many arguments` |
| `cd` path not found | `cd: no such file or directory: <path>` |
| `cd` target not a directory | `cd: not a directory: <path>` |
| `pwd` invalid option | `pwd: invalid option: -<x>` |
| `pwd` unexpected argument | `pwd: not expecting any arguments` |
| `var` wrong argument count | `var: expected 2 arguments, got <n>` |
| `var` invalid option | `var: invalid option: -<x>` |
| `var` invalid variable name | `var: invalid characters for variable <name>` |
| `exit` too many arguments | `exit: too many arguments` |
| `exit` non-integer code | `exit: non-integer exit code provided: <arg>` |
| `which` no arguments | `usage: which command ...` |

---

## 11. Tests

### Structure

```
tests/
├── run_tests.sh          # automated test runner
└── io_files/             # test cases
    ├── <name>.in         # stdin fed to the shell
    └── <name>.out        # expected stdout or stderr
```

### Categories

| Category | Files | Coverage |
|----------|-------|----------|
| Path errors | `cannot_find_path` | Error messages for missing commands and invalid paths |
| Quoting / parsing | `echo_nexttoquotes`, `echo_escape_backslash` | Adjacent quotes, backslash escaping |
| Variable validation | `echo_morethanone_wrongname`, `vars_must_first_argument`, `vars_specialposition` | Invalid names, argument count, flag position |
| Pipeline behaviour | `pipe_mutiplepipe`, `pipe_pipeinquotes` | Multi-stage pipelines, quoted `\|` |
| Built-in commands | `pwd_with_p`, `pwd_without_p` | `pwd` with and without `-P` |

### Running tests

```bash
cd tests
bash run_tests.sh
```

For each `.in` file the script pipes its contents to the shell, captures stdout and stderr separately, compares each against the corresponding `.out` file with `diff`, and reports `PASS` or `FAIL` with a final summary.

---

## 12. Module Reference

| Function | File | Purpose |
|----------|------|---------|
| `main()` | `mysh.py` | Main loop: read → parse → dispatch |
| `doinstead()` | `mysh.py` | Expand `${VAR}` in token list |
| `tryfindname()` | `mysh.py` | Extract and validate variable name |
| `dealpathcheck()` | `mysh.py` | Resolve and validate command path |
| `dopipething()` | `mysh.py` | Pipeline execution (fork + pipe + dup2) |
| `varsmethod()` | `mysh.py` | Capture command output for `var -s` |
| `cd()` | `mysh.py` | Change directory, sync `local` and `PWD` |
| `pwd()` / `secondpwd()` | `mysh.py` | Print current directory |
| `which()` | `mysh.py` | Locate a command |
| `var()` | `mysh.py` | Set environment variable |
| `exit()` | `mysh.py` | Terminate the shell |
| `myshrc()` | `mysh.py` | Read and parse `.myshrc` |
| `setenvironment()` | `mysh.py` | Apply `.myshrc` entries to `os.environ` |
| `setup_signals()` | `mysh.py` | Suppress `SIGTTOU` |
| `split_by_pipe_op()` | `parsing.py` | Split string on unquoted `\|` |
