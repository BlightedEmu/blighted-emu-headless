# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two private files the game process sees in its sandbox.

The game asks some Amazon names (remote config, analytics, region ping, news). The server
answers them itself (the launcher info's aws_mirror). The game process gets a private hosts file
that sends those names to the server's address, and a private trust file with the server's
mirror certificate added. Only the game sees these files (bwrap binds them over the system
files), so nothing else on the PC changes, and the game never reaches Amazon.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass
from pathlib import Path

from .launcher_api import AwsMirror, is_forbidden_host

SYSTEM_HOSTS_FILE = Path("/etc/hosts")
# The first root file Wine's crypt32 reads.
SYSTEM_TRUST_FILE = Path("/etc/ssl/certs/ca-certificates.crt")
HOSTS_FILE_NAME = "hosts"
TRUST_FILE_NAME = "ca-certificates.crt"
HTTPS_PORT = 443
HOSTS_HEADER = "# Headless client: the game process only. Amazon names below lead to the server."


class MirrorError(Exception):
    """The server's mirror list cannot be used."""


@dataclass(frozen=True)
class NetworkFiles:
    hosts: Path
    trust: Path


def checked_mirror_hosts(mirror: AwsMirror) -> tuple[str, ...]:
    """The mirror names. Each must be an Amazon name (the only names the mirror may take over)."""
    if not mirror.hosts:
        raise MirrorError("the server named no mirror host")
    for host in mirror.hosts:
        if host != host.lower() or not is_forbidden_host(host):
            raise MirrorError(f"the server asked to redirect {host}, which is not an Amazon name")
    return mirror.hosts


def server_addresses(server_host: str) -> list[str]:
    infos = socket.getaddrinfo(server_host, HTTPS_PORT, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def hosts_text(system_hosts: str, addresses: list[str], hosts: tuple[str, ...]) -> str:
    names = " ".join(hosts)
    lines = [HOSTS_HEADER] + [f"{address} {names}" for address in addresses]
    return "\n".join(lines) + "\n" + system_hosts


def trust_text(system_roots: str, certificate_pem: str) -> str:
    if system_roots and not system_roots.endswith("\n"):
        system_roots += "\n"
    return system_roots + certificate_pem


def write_network_files(folder: Path, mirror: AwsMirror, server_host: str) -> NetworkFiles:
    hosts = checked_mirror_hosts(mirror)
    folder.mkdir(parents=True, exist_ok=True)
    files = NetworkFiles(hosts=folder / HOSTS_FILE_NAME, trust=folder / TRUST_FILE_NAME)
    files.hosts.write_text(
        hosts_text(SYSTEM_HOSTS_FILE.read_text(), server_addresses(server_host), hosts)
    )
    files.trust.write_text(trust_text(SYSTEM_TRUST_FILE.read_text(), mirror.certificate_pem))
    return files


def bwrap_arguments(files: NetworkFiles) -> list[str]:
    """Keep the whole file system and the devices, then bind the two private files read-only."""
    return [
        "--dev-bind", "/", "/",
        "--ro-bind", str(files.hosts), str(SYSTEM_HOSTS_FILE),
        "--ro-bind", str(files.trust), str(SYSTEM_TRUST_FILE),
        "--",
    ]
