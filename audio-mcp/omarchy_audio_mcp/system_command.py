import subprocess


# /////////////////////////////////////////////////////////////////////////////
# Local audio command runner
#
# Run one-shot audio tools with a timeout so a missing daemon or device
# returns an MCP error instead of holding the connection open.
# /////////////////////////////////////////////////////////////////////////////

def run(*argv: str, timeout: int = 8) -> str:
    result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{argv[0]} exited with {result.returncode}")
    return result.stdout
