# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bot's own network: its game cannot take a port of the PC, and the PC cannot take its.

The patched game and the player's own launcher both use the launcher's AWS proxy port on
127.0.0.1. So the bot's bwrap gets a new network namespace (a private network with its own
127.0.0.1), and pasta gives that network a way out:

- The ports of the settings (host_tcp_ports, host_udp_ports: the server's ports and the Steam
  app's local port) on the private 127.0.0.1 lead to the same ports on the PC, so the server's
  own addresses (127.0.0.1:33435) and the hosts file (127.0.0.1) stay as they are.
- Other names go out through pasta like any program of the PC.
- No port of the PC leads into the bot, and the proxy port is never forwarded.

bwrap waits (--block-fd) until pasta has set up the network, then starts the game.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

# The patched game's proxy port (the emulator's patch-client.py AWS_PROXY_PORT): the player's
# launcher holds it on the PC.
AWS_PROXY_PORT = 47443
NO_PORTS = "none"
PORT_SEPARATOR = ","
CHILD_PID_KEY = "child-pid"
INFO_END = b"}"
INFO_CHUNK = 4096
GO_BYTE = b"1"
PID_FILE_NAME = "pasta.pid"


class PrivateNetError(Exception):
    """The bot's private network cannot be made."""


def _port_list(ports: Sequence[int]) -> str:
    if AWS_PROXY_PORT in ports:
        raise PrivateNetError(f"port {AWS_PROXY_PORT} is the proxy port; never forward it")
    return PORT_SEPARATOR.join(str(port) for port in ports) or NO_PORTS


def pasta_command(
    pid: int, pid_file: Path, tcp_ports: Sequence[int], udp_ports: Sequence[int]
) -> list[str]:
    """pasta joins the network of process pid. It writes pid_file once the network is up, then
    goes on in the background."""
    return [
        "pasta", "--config-net", "--quiet",
        "--tcp-ports", NO_PORTS, "--udp-ports", NO_PORTS,
        "--tcp-ns", _port_list(tcp_ports), "--udp-ns", _port_list(udp_ports),
        "--pid", str(pid_file),
        str(pid),
    ]


def bwrap_command(arguments: Sequence[str], info_fd: int, block_fd: int) -> list[str]:
    return [
        "bwrap", "--unshare-net",
        "--info-fd", str(info_fd), "--block-fd", str(block_fd),
        *arguments,
    ]


def _child_pid(info_fd: int) -> int:
    data = b""
    while INFO_END not in data:
        chunk = os.read(info_fd, INFO_CHUNK)
        if not chunk:
            raise PrivateNetError("bwrap stopped before it named its process")
        data += chunk
    return int(json.loads(data.decode())[CHILD_PID_KEY])


def run(arguments: Sequence[str], tcp_ports: Sequence[int], udp_ports: Sequence[int]) -> int:
    """Run bwrap with arguments in a private network; return bwrap's exit code."""
    info_read, info_write = os.pipe()
    block_read, block_write = os.pipe()
    with tempfile.TemporaryDirectory() as folder:
        pid_file = Path(folder) / PID_FILE_NAME
        sandbox = subprocess.Popen(
            bwrap_command(arguments, info_write, block_read), pass_fds=(info_write, block_read)
        )
        os.close(info_write)
        os.close(block_read)
        try:
            with os.fdopen(info_read, "rb", buffering=0) as info:
                pid = _child_pid(info.fileno())
            subprocess.run(pasta_command(pid, pid_file, tcp_ports, udp_ports), check=True)
            os.write(block_write, GO_BYTE)
        except (PrivateNetError, subprocess.CalledProcessError):
            sandbox.kill()
            raise
        finally:
            os.close(block_write)
            code = sandbox.wait()
            if pid_file.exists():
                os.kill(int(pid_file.read_text()), signal.SIGTERM)
    return code
