# mysh 项目面试知识点整理

## 目录
1. [项目目标](#1-项目目标)
2. [整体架构](#2-整体架构)
3. [主循环：无限读取用户输入](#3-主循环无限读取用户输入)
4. [命令解析](#4-命令解析)
5. [环境变量替换](#5-环境变量替换)
6. [命令分发](#6-命令分发)
7. [内置命令详解](#7-内置命令详解)
8. [外部程序执行：PATH 查找与 fork+exec](#8-外部程序执行path-查找与-forkexec)
9. [进程控制：进程组与终端](#9-进程控制进程组与终端)
10. [管道实现](#10-管道实现)
11. [初始化：.myshrc 配置文件](#11-初始化myshrc-配置文件)
12. [为什么用进程不用线程](#12-为什么用进程不用线程)

---

## 1. 项目目标

用 Python 实现一个 Unix shell（`mysh`），功能包括：

- 无限循环读取用户输入，解析并执行命令
- 支持内置命令：`exit`、`pwd`、`cd`、`which`、`var`
- 支持外部程序执行（在系统 `PATH` 中查找）
- 支持管道（`|`）：将一个命令的输出作为下一个命令的输入
- 支持环境变量替换（`${VAR}`）
- 启动时读取 `.myshrc` 配置文件做初始化

---

## 2. 整体架构

```
main()
  ├── 初始化：读 .myshrc → 写入 os.environ
  └── while True（主循环）:
        ├── input() 等待用户输入
        ├── split_by_pipe_op() 按管道符拆分
        ├── shlex 拆分参数列表
        ├── doinstead() 替换 ${VAR}
        └── 分发：
              ├── 内置命令 → 直接在 shell 进程里调用函数
              ├── 有管道   → dopipething()（多 fork + pipe）
              └── 外部程序 → dealpathcheck() + fork + exec
```

---

## 3. 主循环：无限读取用户输入

```python
while True:
    try:
        stringline = os.environ.get('PROMPT', '>> ')
        line = input(stringline).strip()   # 显示提示符，阻塞等待回车
        if not line:
            continue                        # 空行直接跳过
    except EOFError:                        # Ctrl+D：打印换行后退出
        print()
        break
    except KeyboardInterrupt:              # Ctrl+C：忽略，重新显示提示符
        continue
```

`input()` 是阻塞调用，程序在这里等待。三种退出方式：
- 用户输入 `exit`
- Ctrl+D 触发 `EOFError`
- 后续 `exit` 内置命令调用 `sys.exit()`

---

## 4. 命令解析

解析分两步，顺序不能颠倒。

### 第一步：按管道符拆分

```python
pipepart = parsing.split_by_pipe_op(line)
```

不能直接用 `line.split("|")`，因为引号内的 `|` 是字面量，不是管道符：

```
输入：a | b 'c | d'
错误拆法：['a ', ' b ', 'c ', ' d']   ← 引号内的 | 也被切了
正确拆法：['a ', " b 'c | d'"]        ← 引号内的 | 保留
```

`split_by_pipe_op` 用正则跳过引号内容，只识别引号外的 `|`。

### 第二步：词法分析（shlex）

```python
lexer = shlex.shlex(line, posix=True)
lexer.escapedquotes += "'"    # 单引号内的 \' 也算转义
lexer.whitespace_split = True # 只按空白分割，不把 | 当特殊符号
part = list(lexer)            # 触发词法分析，得到参数列表
```

`shlex` 是 Python 标准库的 shell 词法分析器，处理引号和转义：

```
"hello   world"  →  hello   world   （引号剥掉，内部空白保留）
'it\'s'          →  it's             （转义单引号）
```

`posix=True`：引号被剥掉（符合真实 shell 行为）。

`whitespace_split=True`：只按空白分词，不把 `|`、`&` 等当分隔符，否则会破坏后续管道解析。

---

## 5. 环境变量替换

### 什么是环境变量

操作系统为每个进程维护一张**键值表**（字符串→字符串），进程通过 `os.environ` 读写。

```
HOME=/home/bob
PATH=/usr/bin:/bin
USER=bob
```

进程 fork 之后，子进程**完整继承**父进程的环境变量。

### 为什么要替换

用户输入 `cd ${HOME}`，`${HOME}` 不是路径，是变量引用。shell 必须在执行前展开成 `/home/bob`，否则 `cd` 找不到目录。

### 如何实现（doinstead）

```
shlex 解析后：  ["echo", "Hello ${name}"]
doinstead 后：  ["echo", "Hello Rosanna"]   ← 替换完成，再执行
```

流程：
1. 扫描参数列表，找含 `$` 的参数
2. `tryfindname()` 提取变量名（检查是否有 `\$` 转义）
3. 有 `\$` → 不替换，把 `\$` 改成字面量 `$`
4. 无转义 → `os.environ.get(name, "")` 取值（不存在则空字符串）
5. `str.replace("${name}", value)` 做替换

### 为什么在 shlex 之后做

必须先知道参数边界（shlex 的工作），再对每个参数单独做替换。顺序不能反。

---

## 6. 命令分发

```python
builtin = {"exit", "pwd", "cd", "which", "var"}

if part[0] in builtin:
    # 直接调用对应函数（在 shell 进程里执行）
elif ifpipe:
    dopipething(pipepart)   # 管道执行
else:
    # fork + exec 执行外部程序
```

三类命令：

| 类型 | 例子 | 执行方式 | 为什么 |
|------|------|---------|--------|
| 内置命令 | `cd`、`pwd` | 直接调 Python 函数 | 必须在 shell 进程里执行（如 `cd` 要改 shell 的目录） |
| 外部程序 | `ls`、`grep` | fork + exec | 需要独立进程，exec 替换成目标程序 |
| 管道 | `ls \| grep` | 多 fork + pipe | 多进程串联，用管道传数据 |

---

## 7. 内置命令详解

### exit

终止 shell 进程。

```python
sys.exit(int(code))   # 带退出码
# 参数不是整数 → 打印错误，不退出
# 参数超过1个 → 打印错误，不退出
```

### pwd

打印当前工作目录。

**关键**：不能用 `os.getcwd()`，因为它会解析符号链接，返回物理路径。`pwd`（不带 `-P`）应该显示用户 cd 进来时的路径（可能含符号链接）。所以用全局变量 `local` 自己追踪。

```python
pwd        → print(local)                      # 逻辑路径
pwd -P     → print(os.path.realpath(local))    # 解析符号链接的真实路径
```

### cd

切换目录，涉及三件事必须同步：

```python
# 1. 相对路径 → 拼接并规范化（消掉 . 和 ..，但不解析符号链接）
if not os.path.isabs(path):
    path = os.path.normpath(os.path.join(local, path))

# 2. 告诉操作系统内核，切换当前进程的工作目录
os.chdir(path)

# 3. 更新 shell 自己记录的逻辑路径
local = os.path.normpath(path)

# 4. 同步到环境变量，子进程可以读 $PWD 知道当前目录
os.environ['PWD'] = local
```

**为什么涉及操作系统**：当前目录是内核维护的进程属性，`open("file.txt")` 这类调用都依赖它。只有 `os.chdir()` 这个系统调用才能改变它。

**为什么维护三份**：

| 东西 | 用途 |
|------|------|
| `os.chdir()` 告知内核 | `open()`、相对路径等系统调用依赖 |
| `local` 变量 | `pwd` 命令显示逻辑路径 |
| `os.environ['PWD']` | 子进程（脚本等）读 `$PWD` |

### which

判断命令是内置还是外部程序，是外部的话给出绝对路径。

```python
builtin = {"exit", "pwd", "cd", "which", "var"}

if cmd in builtin:
    print(f"{cmd}: shell built-in command")
else:
    # 遍历 PATH 每个目录，找第一个同名可执行文件
    for thepath in PATH.split(":"):
        full_path = os.path.join(thepath, cmd)
        if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
            print(full_path)
            break
    else:
        print(f"{cmd} not found")
```

**为什么不调用系统的 `/usr/bin/which`**：系统的 which 是外部程序，不知道 shell 有哪些内置命令，`which cd` 会说找不到，结果不准确。文档也明确禁止。

### var

设置环境变量，有两种用法：

**基本用法**：`var name Alice`

```python
os.environ['name'] = 'Alice'
# 写入当前进程环境变量，之后 fork 的所有子进程自动继承
```

**命令输出赋值**：`var -s result "expr 2 + 3"`

用管道捕获子进程输出：

```python
read, write = os.pipe()      # 创建管道：(读端fd, 写端fd)
pid = os.fork()

if pid == 0:                 # 子进程
    os.dup2(write, 1)        # stdout(fd=1) 重定向到管道写端
    os.execv("/usr/bin/expr", ["expr", "2", "+", "3"])
    # expr 把 "3\n" 写到 stdout，实际进了管道

else:                        # 父进程
    output = os.read(read, 4096)              # 从管道读端取出 "3\n"
    os.environ['result'] = output.decode().strip()  # 存入环境变量
```

**为什么必须是内置命令**：如果启动子进程来设变量，子进程改的是自己的环境，shell 进程感知不到。必须在 shell 进程里直接写 `os.environ`。

---

## 8. 外部程序执行：PATH 查找与 fork+exec

### 判断是路径还是命令名

```python
if '/' in command:
    # 有斜杠 → 是路径（绝对或相对），直接检查文件
else:
    # 无斜杠 → 是命令名，去 PATH 里找
```

### PATH 查找

```python
paths = os.environ.get("PATH", os.defpath).split(":")
# PATH = "/usr/local/bin:/usr/bin:/bin"
# split(":") → ["/usr/local/bin", "/usr/bin", "/bin"]

for path in paths:
    full_path = os.path.join(path, command)
    # os.path.join("/usr/bin", "ls") → "/usr/bin/ls"

    if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
        # isfile：确认存在且是普通文件（不是目录）
        # os.access(path, os.X_OK)：确认当前用户有执行权限（x 位）
        return full_path
```

**为什么要找绝对路径**：`os.execv()` 第一个参数必须是可执行文件的完整路径，操作系统不会自动搜索 PATH。

### fork + exec 执行

```python
pid = os.fork()
# 复制当前进程（shell）产生子进程
# 两个进程从这行之后同时运行
# pid=0 → 我是子进程；pid>0 → 我是父进程，pid 是子进程的 PID

if pid == 0:                       # 子进程
    os.setpgid(0, 0)               # 创建新进程组
    os.execv(dealpath, part)       # 用目标程序替换子进程
    # execv 后这个进程就变成了 ls/grep 等，Python 代码消失

else:                              # 父进程（shell）
    ...等待子进程结束...
```

**为什么两步（fork + exec）而不是直接 exec**：

- 直接 exec 会把 shell 进程本身替换掉，shell 就消失了
- fork 先复制一个副本，让副本去 exec，shell 本身不受影响
- shell 等副本结束后继续运行，接受下一条命令

---

## 9. 进程控制：进程组与终端

### 文件描述符

每个进程有一张文件描述符表（数字→资源）：

| 数字 | 默认含义 |
|------|---------|
| 0 | stdin（键盘） |
| 1 | stdout（屏幕） |
| 2 | stderr（屏幕） |
| 3+ | 程序打开的文件/管道 |

### 进程组

进程组 = 一组进程的集合，可以一起接收信号。

终端的 Ctrl+C 向**前台进程组**发 SIGINT。如果子进程和 shell 在同一进程组，Ctrl+C 会同时杀掉 shell。

```python
# 子进程里
os.setpgid(0, 0)
# 把自己(0)的进程组设为自己的PID(0)
# 创建一个只含自己的新进程组

# 父进程里
os.setpgid(pid, pid)
# 同样操作，防止竞态条件（fork 后谁先运行不确定）
```

### 终端前台控制

```python
terminal = os.open("/dev/tty", os.O_RDWR)
# /dev/tty = 当前终端的设备文件，打开得到 fd

childpgid = os.getpgid(pid)
# 获取子进程的进程组 ID

os.tcsetpgrp(terminal, childpgid)
# 把终端前台进程组设为子进程组
# 效果：子进程拥有终端，Ctrl+C 发给子进程，shell 退到后台

os.waitpid(pid, 0)
# shell 在这里暂停，等子进程结束

os.tcsetpgrp(terminal, os.getpgrp())
# 子进程结束，把终端前台归还给 shell
# os.getpgrp() = shell 自己的进程组 ID

os.close(terminal)
# 关闭 /dev/tty 的文件描述符，释放资源
```

---

## 10. 管道实现

### os.pipe() 和 dup2

```python
read_fd, write_fd = os.pipe()
# 创建一根管道：
# 写端[1] ──→ [缓冲区] ──→ 读端[0]
```

`os.dup2(src, dst)`：让 dst 这个 fd 编号指向和 src 一样的资源。

```python
os.dup2(write_fd, 1)
# 让 fd=1（stdout）指向管道写端
# 之后程序 print() 实际写进管道，不显示在屏幕
```

**关键**：`dup2` 改变的是 fd 编号的指向，`execv` 会保留 fd 表，新程序继承重定向。

### 为什么 N 个命令创建 N 根管道（而不是 N-1）

对 `ls | grep | wc`（N=3）：

- `pipes[0]`：ls 的输出 → grep 的输入
- `pipes[1]`：grep 的输出 → wc 的输入
- `pipes[2]`：wc 的输出 → `var -s` 捕获（普通执行时闲置）

代码用 `pipes[i]` 表示"命令 i 的输出管道"，这样索引规律统一。第 N 根只在 `ans=True`（var -s 模式）时使用。

### 为什么 close 原始 fd（EOF 问题）

```
fork 后父子进程都持有所有管道 fd 的副本

管道 EOF 规则：所有写端都关闭，读端才收到 EOF

如果父进程不关 pipes[0][1]（写端副本）：
  → ls 结束，它的写端关了
  → 父进程的写端副本还开着
  → grep 永远等不到 EOF，一直阻塞 ← 死锁
```

所以父子进程都必须关掉用完的管道端。

### 完整管道执行流程

以 `ls | grep txt | wc -l` 为例（N=3）：

```python
pipes = [os.pipe(), os.pipe(), os.pipe()]
# pipes[0]=(r0,w0), pipes[1]=(r1,w1), pipes[2]=(r2,w2)
```

```
命令0 ls:   stdout(fd=1) → pipes[0][1]=w0  （写进管道）
命令1 grep: stdin(fd=0)  ← pipes[0][0]=r0  （从管道读）
            stdout(fd=1) → pipes[1][1]=w1  （写进下一根）
命令2 wc:   stdin(fd=0)  ← pipes[1][0]=r1  （从管道读）
            stdout(fd=1) → 屏幕（普通）或 pipes[2][1]=w2（var -s）
```

子进程代码逻辑：

```python
for i in range(num_commands):
    pid = os.fork()

    if pid == 0:    # 子进程
        if i > 0:
            os.dup2(pipes[i-1][0], 0)   # stdin ← 上一根管道读端
        if i < num_commands - 1 or ans:
            os.dup2(pipes[i][1], 1)     # stdout → 当前管道写端

        # dup2 之后关掉原始 fd，避免写端引用计数不归零
        if i > 0:
            os.close(pipes[i-1][0])
        if i < num_commands:
            os.close(pipes[i][1])

        os.setpgid(0, 0)
        os.execv(command[0], command)   # 子进程变成目标程序（Python 代码消失）

    else:           # 父进程
        os.setpgid(pid, pid)
        terminal = os.open("/dev/tty", os.O_RDWR)
        os.tcsetpgrp(terminal, os.getpgid(pid))

        # 父进程也要关掉副本，否则管道不会 EOF
        if i > 0:
            os.close(pipes[i-1][0])
        if i < num_commands:
            os.close(pipes[i][1])

        os.waitpid(pid, 0)              # 等这个子进程结束，再 fork 下一个
        os.tcsetpgrp(terminal, os.getpgrp())
        os.close(terminal)

        # var -s 模式：最后一条命令结束后，读取捕获的输出
        if i == num_commands - 1 and ans:
            with os.fdopen(pipes[-1][0]) as f:
                content = f.read()      # 读出 wc 写进管道的内容
            return content              # 返回给 var()，存入环境变量
```

**子进程会继续 for 循环吗？** 不会。`os.execv()` 替换整个进程，Python 代码消失，for 循环不复存在。只有父进程在 for 循环里依次 fork、等待、再 fork。

---

## 11. 初始化：.myshrc 配置文件

### 作用

让用户预设环境变量，每次启动 shell 自动生效（如自定义提示符、常用路径）。

### 流程

```python
# 1. 确定文件位置
myshdotdir = os.environ.get('MYSHDOTDIR')
if myshdotdir:
    myshrcpath = os.path.join(myshdotdir, '.myshrc')
else:
    myshrcpath = os.path.expanduser('~') + '/.myshrc'   # 默认 ~/.myshrc

# 2. 读取 JSON 文件
config = myshrc(myshrcpath)   # 找不到 → 返回 {}，不报错

# 3. 遍历键值对，写入环境变量
for key, value in config.items():
    if not isinstance(value, str):      # 值必须是字符串
        print(错误)
        continue
    if 非法字符 in key:                  # key 只能含字母/数字/下划线
        print(错误)
        continue
    value = os.path.expandvars(value)   # 展开 value 里引用的其他变量
    os.environ[key] = value
```

### 错误处理

| 情况 | 行为 |
|------|------|
| 文件不存在 | 静默跳过，shell 正常启动 |
| JSON 格式错误 | 打印错误，忽略全部变量，shell 正常启动 |
| 某个 value 不是字符串 | 打印错误，跳过这个变量，其他继续设置 |
| 某个 key 含非法字符 | 打印错误，跳过这个变量，其他继续设置 |

---

## 12. 为什么用进程不用线程

### 核心原因：execv 只能在进程里用

`os.execv()` 替换当前进程的整个内存空间。如果在线程里调用，整个进程（包括所有线程和 shell 本身）都会被替换掉——shell 就死了。

**必须 fork 出独立进程，再在子进程里 execv。**

### 其他原因

| 需求 | 为什么需要进程 |
|------|--------------|
| 进程隔离 | 子进程崩溃不影响 shell |
| 进程组管理 | `setpgid` 只对进程有效，线程无法独立设置进程组 |
| 终端控制 | `tcsetpgrp` 以进程组为单位，不支持线程 |
| 信号隔离 | Ctrl+C 的 SIGINT 发给进程组，精确控制只杀子进程 |
| 环境变量隔离 | 子进程有自己的环境变量副本，修改不影响 shell |

### 一句话总结

> shell 的本质是一个**事件驱动的命令调度器**：主进程无限循环等待输入，用 `shlex` 解析参数，用 `fork+exec` 启动子进程执行外部命令，用 `os.pipe()+dup2` 实现管道通信，用进程组和 `tcsetpgrp` 管理终端控制权，确保 Ctrl+C 只影响当前运行的命令而不杀死 shell 本身。
