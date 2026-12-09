# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server's launcher API, used over HTTPS as a player's launcher uses it.

Paths and bodies (Observed, 2026-12-08, GET /launcher/info of the local bot edge):
  GET  /launcher/info      -> server_name, auth_mode, allow_registration, launch_arguments,
                              aws_mirror {hosts, certificate_pem, ping_port}
  POST /launcher/register  {username, password}
  POST /launcher/login     {username, password} -> {launcher_token, expires_at}
  POST /launcher/play      (Bearer launcher_token) -> {game_session_key}
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

INFO_PATH = "/launcher/info"
REGISTER_PATH = "/launcher/register"
LOGIN_PATH = "/launcher/login"
PLAY_PATH = "/launcher/play"
SESSION_PLACEHOLDER = "{session}"
REQUEST_TIMEOUT_S = 30
# The bot never talks to Amazon: a launch value or mirror target that names these is refused.
FORBIDDEN_DOMAIN_ENDS = ("amazonaws.com", "cloudfront.net", "amazongames.com", "amazon.com")


class ApiError(Exception):
    """The server refused a call or sent a reply the tool cannot use."""


@dataclass(frozen=True)
class AwsMirror:
    hosts: tuple[str, ...]
    certificate_pem: str
    ping_port: int


@dataclass(frozen=True)
class LauncherInfo:
    launch_arguments: tuple[str, ...]
    aws_mirror: AwsMirror


def is_forbidden_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == end or host.endswith("." + end) for end in FORBIDDEN_DOMAIN_ENDS)


def _value_host(value: str) -> str:
    parts = urlsplit(value)
    if parts.hostname:
        return parts.hostname
    return value.rsplit(":", 1)[0]


def game_arguments(template: tuple[str, ...], session_key: str) -> list[str]:
    """The server's argument template with the session key put in. Refuses a template without
    the placeholder or with a value that names an Amazon host."""
    if not any(SESSION_PLACEHOLDER in item for item in template):
        raise ApiError("the launch arguments have no session placeholder")
    for item in template:
        if not item.startswith("-") and is_forbidden_host(_value_host(item)):
            raise ApiError(f"the launch arguments name the Amazon host {item}")
    return [item.replace(SESSION_PLACEHOLDER, session_key) for item in template]


class LauncherApi:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    @property
    def server_host(self) -> str:
        return urlsplit(self.base).hostname or ""

    def _call(self, method: str, path: str, body: dict | None = None, token: str | None = None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token is not None:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
                text = response.read().decode()
        except urllib.error.HTTPError as error:
            raise ApiError(f"{method} {path}: HTTP {error.code}: {error.read().decode()}") from error
        return json.loads(text) if text else {}

    def info(self) -> LauncherInfo:
        reply = self._call("GET", INFO_PATH)
        mirror = reply["aws_mirror"]
        return LauncherInfo(
            launch_arguments=tuple(reply["launch_arguments"]),
            aws_mirror=AwsMirror(
                hosts=tuple(mirror["hosts"]),
                certificate_pem=mirror["certificate_pem"],
                ping_port=int(mirror["ping_port"]),
            ),
        )

    def register(self, username: str, password: str) -> None:
        self._call("POST", REGISTER_PATH, {"username": username, "password": password})

    def login(self, username: str, password: str) -> str:
        reply = self._call("POST", LOGIN_PATH, {"username": username, "password": password})
        return reply["launcher_token"]

    def play(self, launcher_token: str) -> str:
        return self._call("POST", PLAY_PATH, token=launcher_token)["game_session_key"]
