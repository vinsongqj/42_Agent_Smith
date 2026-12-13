from mcp.server.mcpserver import MCPServer


mcp = MCPServer("MBPP Tools")


@mcp.tool()
def read_file(file_path: str) -> str:
    """
    Read a file from the data directory. (Risk: LOW)
    """
    return ""


if __name__ == "__main__":
    mcp.run()
