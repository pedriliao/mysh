import signal
import shlex
import os
import sys
import re
import json
import parsing

local = os.getcwd() 

# DO NOT REMOVE THIS FUNCTION!
# This function is required in order to correctly switch the terminal foreground group to
# that of a child process.
def setup_signals() -> None:
    """
    Setup signals required by this program.
    """
    signal.signal(signal.SIGTTOU, signal.SIG_IGN)

def setenvironment(config):
    '''
    Parse the JSON file, extract the keys, and then find the corresponding value for each key. 
    Check if the value is of type str. If it is a str, check if it contains any illegal elements. 
    If there are no illegal elements, save the key as an environment variable
    with its value being the corresponding value from the JSON.
    '''
    allkey = list(config.keys())  
    m = 0
    while m < len(allkey):
        key = allkey[m]
        value = config[key]
        if not isinstance(value, str):
            print(f"mysh: .myshrc: {key}: not a string", file=sys.stderr)
            break
        valid = True
        for char in key:
            if not (char.isalpha() or char.isdigit() or char == '_'):
                print(f"mysh: .myshrc: {key}: invalid characters for variable name", file=sys.stderr)
                valid = False
                break
        
        if not valid:
            m += 1 
            continue
        value = os.path.expandvars(value)
        os.environ[key] = value
        m += 1

def myshrc(filepath):
    '''
    Parse the JSON file and return a dictionary.
    '''
    try:
        with open(filepath, 'r') as file:
            config = json.load(file)
            return config
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        print("mysh: invalid JSON format for .myshrc", file=sys.stderr)
        return {}

def exit(part):
    '''
    Handles the input of exit and ensures the program terminates correctly based on the provided exit code
    If the exit code is invalid or there are too many arguments, outputs an error message.
    '''
    if part[1].isdigit():
        if len(part) == 2:
            print("exit " + part[1])
            sys.exit(int(part[1]))
        elif len(part) != 2:
            print("exit: too many arguments")
        return
    elif len(part) == 2:
        print("exit: non-integer exit code provided: " + part[1])
        return

def which(command):
    '''
    Executes the which command, checks if the command is a built-in command or found in the PATH
    If the command is not found, outputs an error message.
    '''
    builtin = {"exit", "pwd", "cd", "which", "var"}
    whichpath = os.environ.get('PATH')
    if whichpath == None:
        whichpath = os.defpath
    pathpart = whichpath.split(':')
    commandpart = command.split()
    i = 0
    line = ''
    while i < len(commandpart):
        checkbuiltin = False
        checkpath = False
        absolutepath = "none"
        for string in builtin:
            if commandpart[i] == string:
                checkbuiltin = True
                break
        if not checkbuiltin:
            for thepath in pathpart:
                full_path = os.path.join(thepath, commandpart[i])
                if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
                    checkpath = True
                    absolutepath = full_path
                    break
            if checkpath:
                line += absolutepath
            else:
                line += commandpart[i] + " not found"
            if i != len(commandpart) - 1:
                line += '\n'
        else:
            line += commandpart[i] + ": shell built-in command"
            if i != len(commandpart) - 1:
                line += '\n'
        i += 1
    print(line)


        
def cd(path=None):
    '''
    Executes the cd command, expands the path, determines the path type
    and attempts to change the current working directory
    If the path is invalid or permission is denied, outputs an error message.
    '''
    global local
    original_path = path 
    if path == None or path == "~": 
        path = os.path.expanduser("~")
    elif not os.path.isabs(path):
        path = os.path.normpath(os.path.join(local, path))   
    try:
        os.chdir(path) 
        local = os.path.normpath(path)
        os.environ['PWD'] = local 
    except FileNotFoundError:
        print("cd: no such file or directory: " + path, file=sys.stderr)
    except NotADirectoryError:
        print("cd: not a directory: " + original_path, file=sys.stderr)
    except PermissionError:
        print("cd: permission denied: " + path, file=sys.stderr)

def pwd(part):
    '''
    Simulates the pwd command to print the current working directory
    If the -P option is provided, prints the resolved path with symbolic links
    If invalid options or multiple arguments are provided, outputs an error message.
    '''
    if len(part) == 1:
        secondpwd()
        return
    elif len(part) == 2:
        if part[1][0] != "-":
            print("pwd: not expecting any arguments")
        elif part[1] != "-P":
            print("pwd: invalid option: " + part[1][0] + part[1][1])
        elif part[1] == "-P":
            secondpwd(links=True)
        return

    elif len(part) >= 3:
        i = 1
        ans1 = False
        while i < len(part):
            if part[i] != "-P":
                ans1 = True
                break
            i += 1
        if ans1:
            print("pwd: invalid option: " + part[i])

def secondpwd(links=False):
    '''
    A helper function that prints the current directory based on the provided options
    If links=True, prints the actual path with symbolic links resolved
    if links=False, prints the original path.
    '''
    if links:
        print(os.path.realpath(local))
    else:
        print(local)

def varsmethod(part):
    '''
    Executes the specified command
    captures stdout and stderr via a pipe, and returns the command's output.
    '''
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(read) 
        os.dup2(write, 1)
        os.dup2(write, 2)
        os.close(write)
        try:
            os.execv(part[0], part)
        except Exception as e:
            print(f"Error: {e}")
        os.exit(1)
    else:
        os.close(write)
        kong = os.read(read, 4096) 
        os.close(read)
        os.waitpid(pid, 0)
        output = kong.decode()
        command_name = os.path.basename(part[0])
        return output


def var(part):
    '''
    Sets environment variables based on the provided arguments
    If a pipe is present, processes the pipe commands
    if the arguments are invalid, outputs an error message
    '''
    if part[1] == "-s":
        valuename = part[2]
        lexer = shlex.shlex(part[3], posix=True)
        lexer.escapedquotes += "'"
        lexer.whitespace_split = True
        conductpart = list(lexer)
        if "|" in part[3]:
            pipe_commands = parsing.split_by_pipe_op(part[3])
            output = dopipething(pipe_commands, True)
            if output == None:
                return
            os.environ[valuename] = output
            return
        dealpath = dealpathcheck(conductpart[0], conductpart)
        if dealpath == None:
            return
        conductpart[0] = dealpath
        os.environ[valuename] = varsmethod(conductpart)
    else:
        if part[1][0] == "-":
            print(f"var: invalid option: {part[1][0]+part[1][1]}", file=sys.stderr)
            return
        elif len(part) != 3:
            print(f"var: expected 2 arguments, got {len(part)-1}", file=sys.stderr)
            return
        else:
            ans = True
            for char in part[1]:
                if not (char.isalpha() or char.isdigit() or char == '_'):
                    ans  = False
                    break
            if ans:
                os.environ[part[1]] = part[2]
                return
            else:
                print(f"var: invalid characters for variable {part[1]}", file=sys.stderr)
                return

def tryfindname(newpart):
    '''
    Parses the variable name from the input and checks for invalid characters
    If invalid characters are found, outputs a syntax error.
    '''
    ifhavetransfer = False
    ifsymbol = False
    ifsymbol2 = False
    name = ''
    for string in newpart:
        if string[0] or string[1] == "$":
            name = ''
            n = 0
            iffind1 = False
            iffind2 = False
            while n < len(string):
                if string[n] == "{":
                    iffind1 = True
                    n += 1
                    continue
                elif string[n] == "}":
                    iffind2 = True
                    break 
                if iffind1 and not iffind2:
                    name += string[n]
                n += 1  
            ifsymbol = True
            for char in name:
                if not (char.isalpha() or char.isdigit() or char == '_'):
                    print(f"mysh: syntax error: invalid characters for variable {name}", file=sys.stderr)
                    return 
    return name

def doinstead(part, line):
    '''
    Handles environment variable substitution in the input
    checks for escape characters, and replaces the variable with its value.
    '''
    i = 0
    while i < len(part):
        if "$" in part[i]:
            break
        i += 1
    if i == len(part):
        return part
    ifhavetransfer = False
    if len(part) == 2:
        transfer = re.findall(r'\"[^\"]*\"|\S+', line)
        transfer = re.findall(r'(\\\$\{[^\}]+\}|[^\s]+)', transfer[1])
        for string in transfer:
            if string[0] == '\\':
                newline = string[1:]
                part[1] = part[1].replace('\\$', '$')
                return part
        name = tryfindname(transfer)
        if name == None:
            return
        value = os.environ.get(name, "")
        if '"' in line or "'" in line:
            part[1] = part[1].replace(f"${{{name}}}", value)
        else :
            part[1] = part[1].replace(f"${{{name}}}", value).strip("\n")
        return part
    newpart = part[1:]
    for string in newpart:
        if string and string[0] == '\\':
            ifhavetransfer = True
            break
    name = tryfindname(newpart)
    if name == None:
        return
    m = 0
    while m < len(part):
        if "$" in part[m]:
            break
        m += 1
    if ifhavetransfer:
        part[m] = part[m].replace('\\$', '$')
        return part
    value = os.environ.get(name, "")
    if '"' in line or "'" in line:
        part[m] = part[m].replace(f"${{{name}}}", value)
    else:
        part[m] = part[m].replace(f"${{{name}}}", value).strip("\n")
    return part


def checkpipe(pipepart):
    '''
    Checks the correctness of pipe commands, ensuring each pipe is followed by a valid command.
    '''
    num_commands = len(pipepart)
    for i in range(num_commands):
        command = pipepart[i].strip()
        if not command:
            print("mysh: syntax error: expected command after pipe", file=sys.stderr)
            return False
    return True

def dopipething(pipepart, ans=False):
    '''
    Executes pipe commands, setting up pipes between processes 
    to allow data transmission between multiple commands.
    '''
    if not checkpipe(pipepart):
        return

    num_commands = len(pipepart)
    pipes = []
    
    m = 0
    while m < num_commands:
        pipes.append(os.pipe())
        m += 1
    for i in range(num_commands):
        pid = os.fork()
        
        if pid == 0:  
            if i > 0:  
                os.dup2(pipes[i-1][0], 0)  
            if i < num_commands - 1 or ans:  
                os.dup2(pipes[i][1], 1)
            if i > 0:
                os.close(pipes[i-1][0])
            if i < num_commands:
                os.close(pipes[i][1])       
            command = shlex.split(pipepart[i])
            dealpath = dealpathcheck(command[0], command)
            if dealpath is None:
                return  
            command[0] = dealpath
            try:
                os.setpgid(0, 0);
                os.execv(command[0], command)
            except Exception as e:
                return
        else:
            try:
                os.setpgid(pid, pid) 
            except PermissionError:
                return 
            childpgid = os.getpgid(pid)
            terminal = os.open("/dev/tty", os.O_RDWR)
            os.tcsetpgrp(terminal, childpgid)
            if i < num_commands and i > 0:
                os.close(pipes[i-1][0])
            if i < num_commands:  
                os.close(pipes[i][1])
            os.waitpid(pid, 0)
            os.tcsetpgrp(terminal, os.getpgrp())
            os.close(terminal)
            if i == num_commands - 1 and ans:
                r = pipes[-1][0]
                with os.fdopen(r) as f:
                    content = f.read()
                return content
 
def dealpathcheck(command, part):
    '''
    Checks if the given command path exists and if it has execution permissions
    If the path is invalid or lacks permission, outputs an error message.
    '''
    command = os.path.expanduser(command)
    if len(part) >= 2:
        m = 0
        while (m < len(part)):
            part[m] = os.path.expanduser(part[m])
            m += 1
    if '/' in command: 
        if os.path.exists(command):
            if os.path.isdir(command):
                print(f"mysh: is a directory: {command}", file=sys.stderr)
                return None
            elif not os.access(command, os.X_OK):
                print(f"mysh: permission denied: {command}", file=sys.stderr)
                return None
            else:
                return command
        else:
            print(f"mysh: no such file or directory: {command}", file=sys.stderr)
            return None
    else:
        paths = os.environ.get("PATH", os.defpath).split(":")
        for path in paths:
            full_path = os.path.join(path, command)
            if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
                return full_path
        print(f"mysh: command not found: {part[0]}", file=sys.stderr)
        return None


def main() -> None:
    # DO NOT REMOVE THIS FUNCTION CALL!
    setup_signals()
    myshdotdir = os.environ.get('MYSHDOTDIR')
    if myshdotdir:
        myshrcpath = os.path.join(myshdotdir, '.myshrc')
    else:
        homedirectory = os.path.expanduser('~')
        myshrcpath = os.path.join(homedirectory, '.myshrc')
    config = myshrc(myshrcpath)
    setenvironment(config)
    if os.environ.get('MYSH_VERSION') == None:
        os.environ['MYSH_VERSION'] = '1.0'
    while True:
        try:
            if os.environ.get('PROMPT') == None:
                os.environ['PROMPT'] = '>> '
            stringline = os.environ.get('PROMPT', '>> ')
            line = input(stringline).strip()
            if not line:
                continue
            if line == "exit":
                break

        except EOFError:
            print()
            break
        except KeyboardInterrupt:
            continue

        try:
            ifpipe = False
            if '|' in line:
                ifpipe = True
            pipepart = parsing.split_by_pipe_op(line)
            lexer = shlex.shlex(line, posix=True)
            lexer.escapedquotes += "'"
            lexer.whitespace_split = True
            part = list(lexer)
            part = doinstead(part, line)
            if part == None:
                continue
        except ValueError:
            print("mysh: syntax error: unterminated quote")
            continue
        builtin = {"exit", "pwd", "cd", "which", "var"}
        ans = False
        for string in builtin:
            if string == part[0]:
                ans = True
                break
        if ans:
            if part[0] == "exit":
                exit(part)
            elif part[0] == "pwd":
                pwd(part)
            elif part[0] == "cd":
                if len(part) == 1:
                    cd()
                elif len(part) > 2:
                    print("cd: too many arguments", file=sys.stderr)
                    continue
                else:
                    cd(part[1])
            elif part[0] == "which":
                if len(part) == 1:
                    print("usage: which command ...", file=sys.stderr)
                    continue
                if len(part) == 2:
                    which(part[1])
                else:
                    partstring = ''
                    m = 1
                    while m < len(part):
                        partstring += part[m] + ' '
                        m += 1
                    which(partstring)
            elif part[0] == "var":
                var(part)
        elif ifpipe:
            dopipething(pipepart)
            continue
        else:
            dealpath = dealpathcheck(part[0], part)
            if dealpath == None:
                continue
            pid = os.fork();
            if pid == 0:
                try:
                    os.setpgid(0, 0);
                    os.execv(dealpath, part)
                except Exception as e:
                    sys.exit(1)
            else:
                try:
                    os.setpgid(pid, pid) 
                except PermissionError:
                    pass
                childpgid = os.getpgid(pid)
                terminal = os.open("/dev/tty", os.O_RDWR)
                os.tcsetpgrp(terminal, childpgid)
                os.waitpid(pid, 0) 
                os.tcsetpgrp(terminal, os.getpgrp())
                os.close(terminal)
            continue
                
            
if __name__ == "__main__":
    main()

