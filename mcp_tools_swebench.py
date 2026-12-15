import os
import posixpath
import re
import shlex
import subprocess
import sys
from typing import Tuple
from mcp.server.mcpserver import MCPServer


TESTBED = os.environ.get("TESTBED_PATH", "/testbed")
CONTAINER = os.environ.get("SWEBENCH_CONTAINER", "")
EVAL_SCRIPT = os.environ.get("SWEBENCH_EVAL_SCRIPT", "")
COMMAND_TIMEOUT = 120
TEST_TIMEOUT = 600
MAX_OUTPUT_CHARS = 8000
MAX_RESULTS = 200
GREP_LINE = re.compile(r"^(.*?):(\d+):(.*)$")


mcp = MCPServer("SWE-Bench Tools")


def _exec(command: str, workdir: str = TESTBED, stdin: str | None = None,
          timeout: int = COMMAND_TIMEOUT) -> Tuple[int, str, str]:
    if CONTAINER:
        command = ("source /opt/miniconda3/bin/activate testbed "
                   f"2>/dev/null; {command}")
        args = ["docker", "exec", "-i", "-w", workdir, CONTAINER,
                "bash", "-c", command]
        cwd = None
    else:
        args = ["bash", "-c", command]
        cwd = workdir
    try:
        result = subprocess.run(args, cwd=cwd, input=stdin, timeout=timeout,
                                capture_output=True, text=True)
    except subprocess.TimeoutExpired:
        return 124, "", f"Timeout after {timeout} s"
    except OSError as e:
        return 1, "", str(e)
    return result.returncode, result.stdout, result.stderr


def _path(path: str) -> str:
    return posixpath.normpath(posixpath.join(TESTBED, path))


def _clip(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    cut = len(text) - MAX_OUTPUT_CHARS
    return (text[:half] + f"\n[... {cut} characters truncated ...]\n"
            + text[-half:])


def _grep(args: str) -> str:
    code, out, err, = _exec(
        f"grep -rnI --exclude-dir=.git {args} {shlex.quote(TESTBED)}")
    if code == 1:
        return "No matches found."
    if code != 0:
        return f"Error: {err.strip()}"
    lines = []
    for line in out.splitlines():
        match = GREP_LINE.match(line)
        if match:
            path, number, content = match.groups()
            lines.append(f"{path}:{number} {content}")
    if len(lines) > MAX_RESULTS:
        extra = len(lines) - MAX_RESULTS
        lines = lines[:MAX_RESULTS] + [f"[... {extra} more matches ...]"]
    return _clip("\n".join(lines))


@mcp.tool()
def read_file(filepath: str, start_line: int = 1, end_line: int = 0) -> str:
    """
    Read a file with line numbers, as 'number: content'.

    Lines start at 1. end_line=0 reads to the end of the file.
    """
    code, out, err = _exec(f"cat {shlex.quote(_path(filepath))}")
    if code != 0:
        return f"Error: {err.strip()}"
    lines = out.splitlines()
    first = max(start_line, 1)
    last = end_line if end_line > 0 else len(lines)
    numbered = [f"{n}: {lines[n - 1]}"
                for n in range(first, min(last, len(lines)) + 1)]
    if not numbered:
        return f"No lines in range ({len(lines)} lines in file)."
    return _clip("\n".join(numbered))


@mcp.tool()
def edit_file(filepath: str, old_str: str, new_str: str) -> str:
    """
    Replace old_str with new_str in a file.

    old_str must occur exactly once. Copy it exactly from read_file,
    without the line numbers. An empty old_str creates a new file.
    """
    path = _path(filepath)
    if old_str == "":
        new_content = new_str
    else:
        code, content, err = _exec(f"cat {shlex.quote(path)}")
        if code != 0:
            return f"Error: {err.strip()}"
        count = content.count(old_str)
        if count == 0:
            return "Error: old_str not found in the file."
        if count > 1:
            return (f"Error: old_str occurs {count} times. "
                    "Add more lines around it to make it unique.")
        new_content = content.replace(old_str, new_str, 1)
    code, _, err = _exec(f"cat > {shlex.quote(path)}", stdin=new_content)
    if code != 0:
        return f"Error: {err.strip()}"
    return f"Edited {path}."


@mcp.tool()
def list_files(directory: str = ".", pattern: str = "*") -> str:
    """
    List the files in a directory and its subdirectories.

    pattern is a shell glob on the file name, for example '*.py'.
    """
    command = (f"find {shlex.quote(_path(directory))} -type f "
               f"-name {shlex.quote(pattern)} -not -path '*/.git/*' | sort")
    code, out, err = _exec(command)
    if code != 0:
        return f"Error: {err.strip()}"
    files = out.splitlines()
    if not files:
        return "No files found."
    if len(files) > MAX_RESULTS:
        extra = len(files) - MAX_RESULTS
        files = files[:MAX_RESULTS] + [f"[... {extra} more files ...]"]
    return "\n".join(files)


@mcp.tool()
def search_code(pattern: str, file_pattern: str = "*.py") -> str:
    """
    Search the repository with an extended regex (grep -E).

    Output: '/path/file.py:line content'. file_pattern is a glob.
    """
    return _grep(f"-E --include={shlex.quote(file_pattern)} "
                 f"-e {shlex.quote(pattern)}")


@mcp.tool()
def search_function_or_class_definition_in_code(name: str) -> str:
    """
    Find where a function or a class is defined.

    Output: '/path/file.py:line content'.
    """
    if not name.isidentifier():
        return "Error: name must be a Python identifier."
    regex = (r"[[:space:]]*(async[[:space:]]+)?(def|class)[[:space:]]+"
             + name + r"\b")
    return _grep(f"-E --include='*.py' -e {shlex.quote(regex)}")


@mcp.tool()
def find_references(name: str, filepath: str = "", line: int = 0) -> str:
    """
    Find all the lines that use a function or a class name.

    Output: '/path/file.py:line content'. filepath and line are
    optional: they say where the symbol is, for context only.
    """
    if not name.isidentifier():
        return "Error: name must be a Python identifier."
    return _grep(f"-w --include='*.py' -e {shlex.quote(name)}")


@mcp.tool()
def run_tests() -> str:
    """
    Run the evaluation script, and return its exit code and output.
    """
    if not EVAL_SCRIPT:
        return "Error: SWEBENCH_EVAL_SCRIPT is not set."
    try:
        with open(EVAL_SCRIPT) as f:
            script = f.read()
    except OSError as e:
        return f"Error: {e}"
    code, out, err = _exec("bash", stdin=script, timeout=TEST_TIMEOUT)
    return _clip(f"exit code: {code}\n{out}{err}")


@mcp.tool()
def get_patch() -> str:
    """
    Return the git diff of all changes to the repository.
    """
    code, out, err = _exec("git -c core.fileMode=false diff")
    if code != 0:
        return f"Error: {err.strip()}"
    return out or "No changes."


@mcp.tool()
def run_command(command: str, workdir: str = ".") -> str:
    """
    Run a shell command. Returns exit code, stdout and stderr.
    """
    code, out, err = _exec(command, workdir=_path(workdir))
    return _clip(f"exit code: {code}\nstdout:\n{out}\nstderr:\n{err}")


@mcp.resource("swebench://testbed")
def testbed_info() -> str:
    """
    Where the repository is, and where the tools run.
    """
    where = f"container {CONTAINER}" if CONTAINER else "host"
    return f"Repository root: {TESTBED}\nTools run on: {where}"


@mcp.prompt()
def fix_issue(problem_statement: str) -> str:
    """
    A step-by-step plan to fix a GitHub issue.
    """
    return (
        f"Fix this issue in the repository at {TESTBED}:\n\n"
        f"{problem_statement}\n\n"
        "1. Find the relevant code with search_code and read_file.\n"
        "2. Reproduce the bug with run_command.\n"
        "3. Make the smallest fix with edit_file.\n"
        "4. Check the fix with run_tests.\n"
        "5. Submit with final_answer(get_patch())."
    )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "http":
        mcp.run("streamable-http", port=int(sys.argv[2]))
    else:
        mcp.run()
