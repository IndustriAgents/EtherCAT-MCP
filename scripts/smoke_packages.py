import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
package = json.loads((repo / "npm/package.json").read_text())
# The command named after the package, or the only one.
command = (
    package["name"] if package["name"] in package["bin"] else next(iter(package["bin"]))
)
mode = sys.argv[1]
wheel = next((repo / "npm/vendor").glob("*.whl"))
temporary = tempfile.TemporaryDirectory(prefix="protocol-package-smoke-")
artifact_root = Path(temporary.name)
shutil.copy2(wheel, artifact_root / wheel.name)
wheel = artifact_root / wheel.name
if mode == "npm":
    tarball = repo / "npm" / (package["name"] + "-" + package["version"] + ".tgz")
    subprocess.run(
        [
            "npm",
            "install",
            "--prefix",
            str(artifact_root),
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            str(tarball),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    launcher = (
        artifact_root
        / "node_modules"
        / package["name"]
        / "bin/cli.mjs"
    )
cmd = (
    ["uv", "tool", "run", "--isolated", "--from", str(wheel), command]
    if mode == "python"
    else ["node", "--", str(launcher)]
)
# Installed-artifact tests must not inherit a physical endpoint, policy or map.
env = {
    key: value for key, value in os.environ.items()
    if not key.startswith(("ETHERCAT_", "PROFIBUS_", "PROFINET_"))
    and key not in ("SLAVE_MAP_FILE", "DEVICE_MAP_FILE", "PYTHONPATH")
}
env.update({
    "ETHERCAT_BACKEND": "mock", "ETHERCAT_MOCK_HOST": "127.0.0.1", "ETHERCAT_MOCK_PORT": "1",
    "PROFIBUS_BACKEND": "mock", "PROFIBUS_MOCK_HOST": "127.0.0.1", "PROFIBUS_MOCK_PORT": "1",
    "PROFINET_BACKEND": "none",
})
proc = subprocess.Popen(
    cmd,
    cwd="/tmp",
    env=env,
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    bufsize=1,
)
q = queue.Queue()
errors = []


def stdout():
    for line in proc.stdout:
        try:
            q.put(json.loads(line))
        except ValueError:
            q.put({"invalid_stdout": line})
    q.put({"eof": True})


threading.Thread(target=stdout, daemon=True).start()
threading.Thread(target=lambda: errors.extend(proc.stderr), daemon=True).start()


def send(value):
    proc.stdin.write(json.dumps(value) + "\n")
    proc.stdin.flush()


def response(id):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        msg = q.get(timeout=max(0.01, deadline - time.monotonic()))
        if "eof" in msg or "invalid_stdout" in msg:
            raise AssertionError((msg, "".join(errors)[-1500:]))
        if msg.get("id") == id:
            return msg
    raise TimeoutError()


try:
    send(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "artifact-smoke", "version": "1"},
            },
        }
    )
    init = response(1)
    assert init["result"]["serverInfo"]["version"] == package["version"], init
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tools = response(2)["result"]["tools"]
    contract = json.loads((repo / "contract/tools.json").read_text())
    assert [t["name"] for t in tools] == [t["name"] for t in contract["tools"]]
    for actual, expected in zip(tools, contract["tools"]):
        for field in ("description", "inputSchema", "outputSchema"):
            assert actual[field] == expected[field], (actual["name"], field)
        for field, value in expected.get("annotations", {}).items():
            assert actual["annotations"][field] == value, (actual["name"], field)
    route = next((name, r) for name, r in contract["routes"].items() if "selector" in r)
    send(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": route[0],
                "arguments": {route[1]["selector"]: "invalid-mode"},
            },
        }
    )
    result = response(3)["result"]
    assert result["isError"] is True and result["structuredContent"]["success"] is False
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    send({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ping", "arguments": {}}})
    status_result = response(4)["result"]
    envelope = status_result["structuredContent"]
    assert envelope["success"] is True and status_result.get("isError", False) is False
    assert json.loads(status_result["content"][0]["text"]) == envelope
    caps = envelope["data"]["capabilities"]
    assert caps["protocol"] == "ethercat" and caps["backend"] == "mock"
    assert caps["device_verified"] is False and caps["scope"] == "backend_support"
    assert set(caps["operations"]) == {tool["name"] for tool in contract["tools"]}
    print(repo.name, mode, "OK", len(tools), "tools", flush=True)
finally:
    proc.stdin.close()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.terminate()
        proc.wait(timeout=10)
    if proc.returncode not in (0, -15):
        raise AssertionError((proc.returncode, "".join(errors)[-1200:]))

    temporary.cleanup()
