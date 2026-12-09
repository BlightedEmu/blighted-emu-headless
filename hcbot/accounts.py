# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bot accounts: made-up names, random passwords, kept only in the git-ignored local-data."""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

ACCOUNT_FILE = "account.json"
PRIVATE_FILE_MODE = 0o600
PASSWORD_BYTES = 24
# Bot names: lower-case letters and digits, so they work as file, unit and account names.
BOT_NAME = re.compile(r"^[a-z][a-z0-9]{2,23}$")


class AccountError(Exception):
    """A bot name is not allowed or its account is missing."""


@dataclass(frozen=True)
class Account:
    username: str
    password: str


def check_bot_name(name: str) -> str:
    if not BOT_NAME.match(name):
        raise AccountError(f"bot name {name!r}: use 3 to 24 lower-case letters and digits")
    return name


def new_account(name: str) -> Account:
    return Account(username=check_bot_name(name), password=secrets.token_urlsafe(PASSWORD_BYTES))


def save_account(folder: Path, account: Account) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ACCOUNT_FILE
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    with os.fdopen(descriptor, "w") as file:
        json.dump({"username": account.username, "password": account.password}, file)
    return path


def load_account(folder: Path) -> Account:
    path = folder / ACCOUNT_FILE
    if not path.exists():
        raise AccountError(f"no account in {folder}; run: hcbot account <name>")
    data = json.loads(path.read_text())
    return Account(username=data["username"], password=data["password"])
