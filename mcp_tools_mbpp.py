import json
import subprocess
import sys
from typing import List
from mcp.server.mcpserver import MCPServer


TIMEOUT_SECONDS = 10
MAX_OUTPUT_CHARS = 4000


mcp = MCPServer("MBPP Tools")


@mcp.tool()
def run_tests(code: str, test_list: List[str]) -> str:
    """
    Run the code and then the assert statements.

    Returns JSON: {"success": bool, "output": str}. The output holds
    the error traceback when a test fails.
    """
    program = code + "\n\n" + "\n".join(test_list) + "\n"
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", program],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired:
        return json.dumps(
            {"success": False, "output": f"Timeout: {TIMEOUT_SECONDS} s"}
        )
    output = (result.stdout + result.stderr)[-MAX_OUTPUT_CHARS:]
    return json.dumps({"success": result.returncode == 0, "output": output})


@mcp.resource("mbpp://rules")
def rules() -> str:
    """
    How the MBPP tests are run.
    """
    return (f"run_tests runs the code, then each assert, in a new "
            f"Python process. Timeout: {TIMEOUT_SECONDS} s.")


@mcp.prompt()
def solve_task(task: str) -> str:
    """
    A step-by-step plan to solve an MBPP task.
    """
    return (f"Solve this task:\n\n{task}\n\n"
            "1. Write the function.\n"
            "2. Check it with run_tests(code, test_list).\n"
            "3. When all tests pass, call final_answer(code).")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "http":
        mcp.run("streamable-http", port=int(sys.argv[2]))
    else:
        mcp.run()
