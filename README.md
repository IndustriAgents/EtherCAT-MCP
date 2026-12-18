# EtherCAT MCP Server

[Quick start](#quick-start) · [Install](#install) · [Protocol directory](https://github.com/IndustriAgents/IndustriConnect#projects-overview) · [Security](SECURITY.md)

[![CI](https://github.com/IndustriAgents/EtherCAT-MCP/actions/workflows/ci.yml/badge.svg)](https://github.com/IndustriAgents/EtherCAT-MCP/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![MCP](https://img.shields.io/badge/MCP-compatible-purple)](https://modelcontextprotocol.io)
[![Part of IndustriConnect](https://img.shields.io/badge/part_of-IndustriConnect-0b7285)](https://github.com/IndustriAgents/IndustriConnect)

Model Context Protocol tooling for EtherCAT networks (any vendor's slaves; the
examples use Beckhoff EK1100/EL1008/EL2008/EL3102 terminals). It provides a
Python MCP server, an EtherCAT master built on
[PySOEM](https://pysoem.readthedocs.io/), that gives AI agents and other MCP
clients tools to scan the bus, read slave states, read and write CoE objects
(SDOs), exchange process data (PDOs) and request state changes, plus an ESI file
parser. Writes and state changes are **off by default**, and a write is never
repeated. A mock slave and a matching mock transport let you exercise every
tool without hardware. The
layout matches the other
[IndustriConnect](https://github.com/IndustriAgents/IndustriConnect) protocol
servers (Modbus, S7comm, ...), and every tool returns the suite's
`{ success, data, error, meta }` envelope, including for invalid arguments.

> **Status: early, not yet verified on hardware.** The PySOEM paths (scan, SDO
> read/write, process image and cyclic exchange, state changes) are written
> against PySOEM 1.1.13's API and unit-tested against a fake `pysoem` module,
> because CI has no EtherCAT hardware. End-to-end tests drive the real server
> over stdio against the mock slave. Try it on a bench before anything else,
> and read [Known limitations](#known-limitations).

## Layout

```
EtherCAT-MCP/                  # mirrored into IndustriConnect as EtherCAT-Project/
├── README.md
├── LICENSE, CONTRIBUTING.md, CODE_OF_CONDUCT.md, SECURITY.md
├── .github/                   # CI, issue/PR templates, IndustriConnect notification
├── ethercat-python/           # Python MCP server (uv, PySOEM) + tests/
└── ethercat-mock-slave/       # Mock EtherCAT slaves (TCP/JSON) + tests/
```

## Install

> **0.3.0 package and tool migration:** Install `ethercat-mcp-server`
> from npm (requires uv) or PyPI (0.3.0 was published as
> `industriagents-ethercat-mcp`); the command remains `ethercat-mcp`.
> The advertised catalog now contains **11 tools**. Older tool names in
> the examples below remain compatibility calls. See the
> [architecture and canonical tool guide](docs/architecture.md)
> and [release guide](docs/release.md).

Requirements: Python 3.11+ and [uv](https://docs.astral.sh/uv/). PySOEM ships
SOEM inside its package, so nothing else has to be installed first, with two
exceptions:

- Where PySOEM publishes no wheel (for example Apple silicon or Linux on ARM),
  `uv sync` builds it from source, which needs a C toolchain.
- On Windows, PySOEM needs [Npcap](https://npcap.com/) (installed in
  WinPcap API-compatible mode).

To reach a real bus you also need a network interface wired to the EtherCAT
segment and raw-socket privileges: root, or on Linux the `CAP_NET_RAW` and
`CAP_NET_ADMIN` capabilities (see [Real bus](#real-bus)).

```bash
git clone https://github.com/IndustriAgents/EtherCAT-MCP.git
cd EtherCAT-MCP/ethercat-python
uv sync
```

## Quick start

The server speaks MCP over stdio: an MCP client starts it and talks to it over
stdin/stdout. Started by hand, it just waits for a client on stdin.
`ethercat-mcp --help` lists the options and settings.

### Without hardware: the mock

Start the mock slave in one terminal:

```bash
cd EtherCAT-MCP/ethercat-mock-slave
uv sync
uv run ethercat-mock-slave            # 127.0.0.1:6700
```

Then point the server at it with `ETHERCAT_BACKEND=mock`, for example from the
[MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector), run from
`ethercat-python/` (pass settings to the server with `-e`):

```bash
npx @modelcontextprotocol/inspector -e ETHERCAT_BACKEND=mock uv run ethercat-mcp
```

or from a client's `mcpServers` block:

```json
{
  "mcpServers": {
    "EtherCAT (mock)": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/EtherCAT-MCP/ethercat-python", "run", "ethercat-mcp"],
      "env": {
        "ETHERCAT_BACKEND": "mock",
        "ETHERCAT_MOCK_PORT": "6700"
      }
    }
  }
}
```

Every answer from this backend carries `meta.backend: "mock"` and
`meta.simulated: true`, so it cannot be mistaken for a real bus. To try the
write path, add `"ETHERCAT_WRITES_ENABLED": "true"` and
`"ETHERCAT_STATE_CHANGE_ENABLED": "true"` (state changes need both), then: `scan_network`;
`set_slave_state` slave 2 (EL2008) to `SAFEOP`, then `OP`; `write_pdo` slave 2,
offset 0, data `[165]`; `set_slave_state` slave 1 (EL1008) to `SAFEOP`;
`read_pdo` slave 1 returns `a5`, because the mock wires the EL2008 outputs back
to the EL1008 inputs.

### Real bus

Read [SECURITY.md](SECURITY.md) and [Safety model](#safety-model) first.

#### Run it as root

```bash
sudo ETHERCAT_INTERFACE=eth0 PYTHONDONTWRITEBYTECODE=1 .venv/bin/ethercat-mcp
```

**sudo resets the environment.** Variables you exported in your shell, and an
MCP client's `env` block, do not reach a process started with sudo. Only what is
written on the sudo command line arrives (as above), so put every setting
there, or in a file the server reads itself:

```bash
sudo PYTHONDONTWRITEBYTECODE=1 .venv/bin/ethercat-mcp --env-file ethercat.env
```

The project's own `ethercat-python/.env` is read too, but only for this
server's non-safety settings: it can never turn the write or state-change gates
on (see [Configuration](#configuration)). Gates go on the command line or in an
`--env-file`.
`sudo --preserve-env=ETHERCAT_INTERFACE,ETHERCAT_WRITES_ENABLED ...` also works
where the sudoers policy allows it. To check what a root-run server actually
sees, add `--print-config`: it prints the effective settings as JSON and exits.

The server then waits on stdin for an MCP client. To use it interactively, let
the client start the sudo command, for example the Inspector:

```bash
npx @modelcontextprotocol/inspector sudo ETHERCAT_INTERFACE=eth0 PYTHONDONTWRITEBYTECODE=1 .venv/bin/ethercat-mcp
```

If sudo needs a password, run `sudo -v` in the same terminal first.

This starts the entry point that `uv sync` installed into `.venv`, not
`sudo uv run ...`. Ubuntu, Debian, Fedora and RHEL give sudo a `secure_path`
that leaves out `~/.local/bin`, where uv's installer and pipx put `uv`, so
`sudo uv run` stops with `sudo: uv: command not found`.
`PYTHONDONTWRITEBYTECODE=1` keeps root from leaving root-owned `__pycache__`
folders in `.venv` and `src/`, which would make your next `uv sync` fail with
`Permission denied`.

`eth0` is a Linux interface name. macOS names them `en0`, `en1`, and so on, and
Windows uses `\Device\NPF_{...}` names. To list the names PySOEM accepts on
your machine (no root needed):

```bash
.venv/bin/python -c "import pysoem; print([a.name for a in pysoem.find_adapters()])"
```

#### Let an MCP client start it

An MCP client starts the server as your user, without sudo and without a
terminal to type a password into. On Linux, grant the virtual environment's
interpreter the two capabilities SOEM needs, once: a raw socket
(`CAP_NET_RAW`) and switching the interface to promiscuous mode
(`CAP_NET_ADMIN`).

```bash
sudo setcap cap_net_raw,cap_net_admin+ep "$(readlink -f .venv/bin/python)"
```

The capabilities belong to the interpreter file that `readlink -f` resolves to,
not to this project. Every script that interpreter runs, in any virtual
environment built on it, gets them too. If it resolves to a system Python such
as `/usr/bin/python3.11`, that means every script run with that Python. Read
[Running it safely](SECURITY.md#running-it-safely) before you do this. A
reinstalled or upgraded interpreter starts without them, and
`sudo setcap -r "$(readlink -f .venv/bin/python)"` removes them.

Then add the server to your client:

```json
{
  "mcpServers": {
    "EtherCAT": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/EtherCAT-MCP/ethercat-python", "run", "ethercat-mcp"],
      "env": {
        "ETHERCAT_INTERFACE": "eth0"
      }
    }
  }
}
```

macOS has no per-file capabilities. PySOEM opens interfaces there through
libpcap, and the BPF devices (`/dev/bpf*`) are root-only by default. A server
that a client starts as your user can still use the tools that do not touch the
bus, but it cannot open an interface.

The server opens the interface lazily, on the first tool that needs the bus.
Without hardware or privileges it still starts. `ping`, `get_master_status`,
`list_slaves` and `load_esi_file` work, and bus tools return `success: false`
with the reason (for example
`Failed to open interface eth0: could not open interface eth0`).

## Configuration

Set these in the server's environment (for example the `env` block above), in
a file passed with `--env-file`, or (except the safety settings) in
`ethercat-python/.env`:

| Variable | Default | Meaning |
|----------|---------|---------|
| `ETHERCAT_BACKEND` | `pysoem` | `pysoem`: a real bus through PySOEM. `mock`: the mock slave over TCP/JSON (simulated). |
| `ETHERCAT_INTERFACE` | `eth0` | Network interface PySOEM opens (`pysoem` backend) |
| `ETHERCAT_CYCLE_TIME` | `1000` | Process-data cycle in µs (100 to 1,000,000). The exchange starts when a slave is first brought to SAFEOP or OP. Best effort: it is a Python thread, not a real-time task. |
| `ETHERCAT_TIMEOUT` | `500000` | µs to wait for a requested state in `set_slave_state`; also the timeout of each mock request |
| `ETHERCAT_EXPECTED_WKC` | `0` | Working counter that `read_pdo` and `write_pdo` require. `0`: the group's own expected count when every slave with process data is up, otherwise just above 0 (see [Safety model](#safety-model)). |
| `ETHERCAT_PD_WATCHDOG_MS` | `100` | Process-data watchdog set on every slave with outputs when the process image is mapped (1 to 6000, at least three cycles) |
| `ETHERCAT_WRITES_ENABLED` | `false` | Gates `write_pdo`, `write_sdo`, `write_slave_by_alias`, and (with the next one) `set_slave_state` |
| `ETHERCAT_STATE_CHANGE_ENABLED` | `false` | Together with `ETHERCAT_WRITES_ENABLED`, gates `set_slave_state` and scanning a segment that is already running |
| `ETHERCAT_MOCK_HOST` | `127.0.0.1` | Mock slave address (`mock` backend) |
| `ETHERCAT_MOCK_PORT` | `6700` | Mock slave port (`mock` backend) |
| `SLAVE_MAP_FILE` | unset | JSON file of slave aliases (see below) |
| `ETHERCAT_ESI_PATH` | unset | Directory searched for ESI files passed to `load_esi_file` by name |
| `ETHERCAT_ESI_MAX_MB` | `16` | Largest ESI file `load_esi_file` parses (1 to 16) |

Booleans accept `true`/`false`, `1`/`0`, `yes`/`no` and `on`/`off`. A value
that cannot be used (for example `ETHERCAT_WRITES_ENABLED=maybe`) stops the
server at startup with a message on stderr.

All settings are read once at startup. `--env-file PATH` loads a file you
choose, and is trusted like the environment. Without it, the only `.env` the
server reads by itself is `ethercat-python/.env` of a source checkout, found
from the package's own location: **never** a `.env` in the working directory or
a parent directory (when a client starts the server, the working directory is
the client's project, which you may not control), and none at all when the
package is installed in site-packages. Variables already set in the
environment win over either file.

**The implicit `.env` cannot weaken safety.** `ethercat-python/.env` may only
set this server's own variables (`ETHERCAT_*` and `SLAVE_MAP_FILE`). The gates
`ETHERCAT_WRITES_ENABLED` and `ETHERCAT_STATE_CHANGE_ENABLED`, and the limits
`ETHERCAT_PD_WATCHDOG_MS` and `ETHERCAT_EXPECTED_WKC`, are ignored there, as is
anything else (`PATH`, `LD_PRELOAD`, `PYTHONPATH`, ...), each with a warning on
stderr. Names are compared case-insensitively (Windows upper-cases environment
variable names), and `export` prefixes and quotes are handled. Set those in the
process environment or an `--env-file`.
[`ethercat-python/.env.example`](ethercat-python/.env.example) lists the
settings.

Slave map format (`SLAVE_MAP_FILE`). `position` is required, `offset` defaults
to 0, `length` is optional; numbers may be written as JSON numbers or as
strings such as `"0x10"`:

```json
{
  "inputs": { "position": 1, "offset": 0, "length": 1, "description": "EL1008 inputs" },
  "outputs": { "position": 2, "offset": 0, "description": "EL2008 outputs" }
}
```

## Safety model

- **Read-only by default.** `ETHERCAT_WRITES_ENABLED` and
  `ETHERCAT_STATE_CHANGE_ENABLED` default to `false`, and state changes need
  both. With the gates off the server never moves a slave above PRE-OP and
  never writes outputs or CoE objects.
- **A scan resets the segment.** `scan_network` runs SOEM's `config_init`,
  which resets every slave on the segment to INIT and then requests PRE-OP.
  That is how SOEM enumerates a bus, so the tool is marked destructive. Before
  each scan, broadcast reads of the AL state check the segment (three, ORed, so
  one lost frame does not hide a running slave): if any slave is in SAFEOP or
  OP (another master may be running it), the scan is refused unless both gates
  are on. `meta.segment_state_before` and `meta.reset_live_segment` report what
  a scan reset. A rescan is always refused while a slave
  this server brought up is in SAFEOP or OP. Never connect the server to a
  segment another master is running.
- **Process data needs a state change.** The process image is mapped
  (`config_map`, with SOEM's automatic SAFE-OP request switched off) the first
  time `set_slave_state` asks for SAFEOP or OP. From then on a background thread
  exchanges process data every `ETHERCAT_CYCLE_TIME`. Inputs are valid in SAFEOP
  and OP; outputs are applied only in OP, so `write_pdo` refuses any other state.
- **No stale outputs.** SOEM never clears the master's process image, so old
  bytes would otherwise be applied again when a slave re-enters OP, or reach
  whichever slave maps to the same place after a rescan. The server zeroes the
  output image after mapping, before a slave enters OP from a lower state (and
  lets two frames carry the zeros into the slave's sync manager before asking
  for OP, because a slave applies that buffer the moment it enters OP), and
  whenever a slave ends up outside OP. For a bit-packed slave only its own bits
  are cleared.
- **Working counters.** `read_pdo` fails if the last frame was lost (working
  counter 0 or less), or if every slave with process data is in SAFEOP/OP and
  the counter is below the group's expected value. `write_pdo` succeeds only
  when the frame that carried the outputs came back with the full expected
  counter (all process-data slaves in OP, `meta.verified: "expected_wkc"`;
  `"configured_wkc"` with `ETHERCAT_EXPECTED_WKC`). When not all of them are in
  OP, the group's count cannot be expected, so the check is weaker: a counter
  above 0 and the target still in OP without error
  (`meta.verified: "slave_state_only"`), which does not prove that the target
  itself processed the frame. Where bit-packed slaves share bytes, SOEM's
  expected count counts such a byte once, and `meta.wkc_note` says so.
- **No duplicate writes.** `write_pdo`, `write_sdo`, `set_slave_state` and
  `scan_network` send their request once. Every result carries `meta.outcome`
  and `meta.request_sent`:
  - `written`: the bus or the slave confirmed it;
  - `not_sent`: refused or failed before anything left the master (gates,
    invalid arguments, a closed interface, or a call that was cancelled or ran
    out of time before its send point: such a call is never sent later);
  - `rejected`: only for refusals that by the protocol come before anything is
    applied: an SDO abort for an expedited download (at most 4 bytes) that
    names this slave, index and subindex, or an AL status code that refuses a
    transition while the slave is still in its starting state;
  - `unknown` for everything else after the send: lost or late answers, an
    abort of a longer (possibly segmented) download, an error that SOEM's
    shared error ring may hold for another request, a mailbox or packet
    error, a slave that reached the state and then faulted, a failure while
    mapping the process image (it writes sync-manager and FMMU registers), or a
    failure while confirming. The error then says the request may have been applied: read
    back before retrying. Outputs that `write_pdo` placed in the process image
    stay there and keep going out every cycle.
- **Deadlines and cancellation.** Every device call has an overall deadline:
  4 × `ETHERCAT_TIMEOUT` + 10 s (12 s by default), plus 30 s for a scan and
  20 s for the first SAFEOP/OP request, which maps the image (so at most 42 s
  by default, below the usual 60 s client timeout). Each call carries a
  cancel token that the backend checks after waiting for the bus and
  immediately before every send. When the deadline passes, the client cancels
  the call (`notifications/cancelled`), or the client disconnects (stdin
  closes), the token is cancelled first: a call that had not reached its send
  point ends `not_sent` and is never sent afterwards, even if it was queued
  behind another call; one that had is `unknown`. The send check also reads
  the MCP SDK's own cancellation flag for the request, which is set the moment
  the client cancels, so a call that is cancelled just as it gets the bus does
  not slip through. Such a call is not answered a second time (the SDK has
  already replied "Request cancelled"); the server logs on stderr whether
  anything was sent. A read ends with an error.
  SOEM cannot interrupt `config_init` or `config_map`, so they only start with
  at least 10 s of the deadline left. An SDO transfer is budgeted for the
  worst case, because PySOEM does not report the slave's mailbox size: the
  smallest mailbox (16 data bytes in the first frame, 23 in each further
  segment), plus SOEM's fixed waits of up to 26 ms per exchange. SOEM's
  per-exchange timeout is set so that the whole transfer fits in the time
  left; if it cannot (at least 20 ms per exchange), the upload or download is refused
  as `not_sent` before anything is sent.
  On disconnect, new calls are refused, and the master is still closed (INIT
  requested if process data ran). Shutdown is bounded the same way.
- **Watchdog.** When the image is mapped, the process-data watchdog of every
  slave with outputs is set to `ETHERCAT_PD_WATCHDOG_MS` (PySOEM's
  `set_watchdog`, which PySOEM marks experimental). A slave that refuses keeps
  its own default, and `get_master_status` lists it under
  `pd_watchdog_errors`.
- **Shutdown.** When the server exits after process data was running (stdin
  closed, or SIGTERM, SIGINT or SIGHUP, which is how MCP clients stop servers),
  it stops the exchange and requests INIT for all slaves before closing the
  interface. A SIGKILL skips this. The outputs then stay as they were until the
  watchdog expires, and only on slaves whose sync manager has its watchdog
  enabled (most output terminals do; check the ESI or the slave's manual).
- **The mock is labelled.** With `ETHERCAT_BACKEND=mock`, every envelope carries
  `meta.backend: "mock"` and `meta.simulated: true`, and the server logs a
  warning on startup.

## Tools

`meta.backend` in every envelope says who answered (`pysoem` or `mock`).

| Tool | What it does |
|------|--------------|
| `ping` | Server version, backend, gates, slave-map status. No bus access. |
| `get_master_status` | Interface or mock endpoint, gates, slaves from the last scan, process-image and cyclic-exchange state, last working counter. No bus access. |
| `scan_network` | Enumerates the bus (`config_init`; resets every slave, refused on a running segment unless both gates are on, see [Safety model](#safety-model)). Returns position, name, vendor ID, product code, revision, AL state and process-data sizes per slave. The sizes are `null` on a real bus until the process image is mapped. |
| `get_slave_info` | One slave from the last scan, with its AL state read fresh. Needs a prior scan. |
| `test_slave_communication` | Reads the slave's AL state, then tries a CoE read of object 0x1000. `success: false` if the slave does not answer. |
| `read_pdo` | Input bytes of one slave from the process image (`offset`, `length`). Needs SAFEOP or OP and a working counter that confirms the frame. For a bit-packed slave, only its own bits (see [Known limitations](#known-limitations)). |
| `write_pdo` | Gated by `ETHERCAT_WRITES_ENABLED`. Writes output bytes into the process image and confirms them by working counter or target state (`meta.verified`, `meta.outcome`). Needs OP. Refused for bit-packed slaves. |
| `read_sdo` | CoE upload (`index`, `subindex`, optional `data_type` such as `UINT32`, `STRING`, and `max_bytes` 1..4096, default 256). Returns the whole object as raw bytes and decoded value; the buffer limit is not a prefix request. Needs a mailbox and PREOP or higher. |
| `write_sdo` | Gated by `ETHERCAT_WRITES_ENABLED`. CoE download of `value` encoded as `data_type`, sent once. SDO aborts come back with their abort code (`rejected`); a lost answer is `unknown`. |
| `set_slave_state` | Gated by `ETHERCAT_WRITES_ENABLED` and `ETHERCAT_STATE_CHANGE_ENABLED`. Requests `INIT`, `PREOP`, `SAFEOP` or `OP` for one slave (acknowledging a pending AL error, zeroing its outputs around OP) and waits until it is reached; reports the AL status code if not. |
| `list_slaves` | Aliases from `SLAVE_MAP_FILE`, with an error per unusable entry. |
| `read_slave_by_alias` / `write_slave_by_alias` | Resolve an alias to position, offset and length, then do what `read_pdo` / `write_pdo` do (same rules, same write gate). |
| `load_esi_file` | Parses an ESI XML file: vendor, devices, and for one selected device (`device_type`, `revision`) its object dictionary and Tx/Rx PDO mappings. No bus access. Files that declare a DOCTYPE or ENTITY, use an encoding other than UTF-8, UTF-16, UTF-32, ISO-8859-1 or US-ASCII, or exceed `ETHERCAT_ESI_MAX_MB` are refused. |

Index arguments take hex with a `0x` prefix (`"0x1018"`), ESI-style `#x1018`,
or decimal (`"4120"`). Positions, offsets, indexes and byte values are strict
integers: `true` or `1.0` is not accepted as a number. Invalid arguments,
including wrong types, come back as `success: false` envelopes.

## Mock slave

`ethercat-mock-slave/` simulates a small segment behind a newline-delimited JSON
API over TCP (default `127.0.0.1:6700`): an EK1100 coupler, an EL1008 (8
digital inputs), an EL2008 (8 digital outputs, wired back to the EL1008 inputs)
and an EL3102 (2 analog inputs with CoE objects). It implements the AL state
machine, the process-data rules above and CoE with SDO abort codes. It uses
only the Python standard library. It is a simulator for testing, with
simplified values, not a conformance reference. See
[ethercat-mock-slave/README.md](ethercat-mock-slave/README.md) for the JSON
protocol.

```bash
cd ethercat-mock-slave
uv sync
uv run ethercat-mock-slave            # --host, --port (0 = any free port), --update-interval, --verbose
```

Or run it in Docker with `./run-container.sh 6700` from the same folder. The
script publishes the port on `127.0.0.1` only.

The mock cannot speak raw EtherCAT, so the server reaches it through its mock
transport (`ETHERCAT_BACKEND=mock`) instead of a network interface.

## Known limitations

- **Not yet run on hardware.** The PySOEM code paths follow PySOEM 1.1.13's API
  and are tested against a fake `pysoem`, not against real slaves.
- **Minimal master.** No distributed clocks, no PDO remapping (slaves keep the
  mapping SOEM reads from CoE or SII), no FoE/EoE, no cable redundancy, and no
  automatic recovery of lost slaves.
- **Working counters are per frame.** A working counter covers every slave in
  the frame, so even the full count does not say which slave missed a frame.
  While some process-data slaves are below OP, `write_pdo` can only check the
  target's AL state (`meta.verified: "slave_state_only"`), and where bit-packed
  slaves share bytes SOEM's expected count is lower than the real one
  (`meta.wkc_note`). Set `ETHERCAT_EXPECTED_WKC` for a fixed requirement.
- **Bit-packed slaves.** SOEM packs slaves with fewer than 8 bits of process
  data (for example 2- or 4-channel digital terminals) into bytes shared with
  their neighbours, and PySOEM's process-image view does not say which bits are
  whose. The server reads each slave's FMMU registers (through PySOEM's private
  `_fprd`) to find out: `read_pdo` then returns only that slave's bits, shifted
  to bit 0 (`meta.bit_packed`), and `write_pdo` refuses, because a whole-byte
  write would change the neighbours' outputs. If the registers cannot be read,
  both refuse.
- **Timing.** The cyclic exchange runs in a Python thread. Expect jitter;
  this is not a real-time master.
- **Raw bytes.** `read_pdo` returns the slave's input bytes. Turning them into
  signals needs the PDO mapping, which `load_esi_file` can show.
- **macOS** cannot grant raw-socket access to a non-root process; run as root
  there.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, the tests and checks CI runs,
and how changes flow into IndustriConnect. Questions go to
[Discussions](https://github.com/IndustriAgents/EtherCAT-MCP/discussions).
[ethercat-python/README.md](ethercat-python/README.md) describes the server
package.

## Part of IndustriConnect

This server is one of the protocol servers in
[**IndustriConnect**](https://github.com/IndustriAgents/IndustriConnect), a
suite of MCP servers for industrial protocols (Modbus, MQTT/Sparkplug B, OPC UA,
BACnet, DNP3, EtherCAT, EtherNet/IP, PROFIBUS, PROFINET and S7comm) that share
one layout and one response envelope. IndustriConnect includes this repository
as the `EtherCAT-Project` git submodule, which tracks `main`. Issues and pull
requests for the EtherCAT server belong here.

This repository was split out of IndustriConnect's `EtherCAT-Project/` folder
with its git history. Pull request numbers in commit messages from before the
split (#5, #16, #18, #19) refer to
[IndustriConnect pull requests](https://github.com/IndustriAgents/IndustriConnect/pulls),
not to this repository.

## Security

EtherCAT has no authentication, and this server needs raw-socket access to a
control network. Read [SECURITY.md](SECURITY.md) before pointing it at real
hardware, and use it to report vulnerabilities privately.

## License

MIT — see [LICENSE](LICENSE).

See [protocol research, capability matrix and verification limits](docs/protocol-research.md)
for the supported backend scope and agent workflow.

## Community resources

[Project standards](https://github.com/IndustriAgents/.github/blob/main/PROJECT_STANDARDS.md) · [Get help](https://github.com/IndustriAgents/.github/blob/main/SUPPORT.md) · [Research and roadmap](https://github.com/IndustriAgents/.github/blob/main/ROADMAP.md)
