"""Crash-safe JSON storage for monitoring subscriptions."""

import json
import logging
import os
import tempfile
import time
from pathlib import Path


USERS_PATH = Path(__file__).resolve().parent.parent / 'users.json'


def _decode(raw):
    users = json.loads(raw)
    if not isinstance(users, dict) or any(
        not isinstance(user, dict) or not isinstance(user.get('bots'), list)
        or not isinstance(user.get('sites', []), list)
        for user in users.values()
    ):
        raise ValueError('Invalid users data: expected lists of monitored bots and optional sites')
    return users


def _atomic_write(path, raw):
    """Never truncate the destination, including when the disk is full."""
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name == 'posix':
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_users(new_users, path=USERS_PATH):
    path = Path(path)
    # Serialize and validate before touching any existing files.
    raw = json.dumps(new_users, ensure_ascii=False, indent=4).encode('utf-8')
    _decode(raw)
    if path.exists():
        previous = path.read_bytes()
        _decode(previous)
        _atomic_write(path.with_name(path.name + '.bak'), previous)
    _atomic_write(path, raw)


def load_users(path=USERS_PATH):
    path = Path(path)
    try:
        return _decode(path.read_bytes())
    except (OSError, ValueError) as original_error:
        backup = path.with_name(path.name + '.bak')
        try:
            raw = backup.read_bytes()
            users = _decode(raw)
        except (OSError, ValueError) as backup_error:
            raise RuntimeError(
                f'Cannot load {path} or {backup}; refusing to start with empty subscriptions'
            ) from backup_error
        if path.exists():
            # Keep the damaged file for investigation before restoring the backup.
            damaged = path.with_name(path.name + f'.corrupt-{time.time_ns()}')
            _atomic_write(damaged, path.read_bytes())
        _atomic_write(path, raw)
        logging.warning('Recovered %s from %s after %s', path, backup, original_error)
        return users
