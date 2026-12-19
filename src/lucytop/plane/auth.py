"""The owner's local connection capability. It is never an environment variable or a message on the machine bus."""
import hmac
import os
import secrets
import stat

from lucytop.core import config


def path():
    return config.data_dir()/"auth"/"owner.key"


def _check(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise PermissionError("owner capability must be a private regular file")


def issue():
    from lucytop.plane.store import private_dir
    config.private_folder(path().parent)
    if not private_dir(path().parent):
        raise PermissionError("owner capability folder is not private")
    fd = os.open(path(), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "w") as file:
        _check(file.fileno())
        key = secrets.token_hex(32)
        file.truncate(0)
        file.write(key)
    return key


def _read():
    from lucytop.plane.store import private_dir
    if not private_dir(path().parent):
        raise PermissionError("owner capability folder is not private")
    fd = os.open(path(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd) as file:
        _check(file.fileno())
        key = file.read(65)
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise PermissionError("owner capability is invalid")
    return key


def read():
    from lucytop.plane.chat import in_voice_pane
    if in_voice_pane():
        raise ValueError("an owner connection is refused inside a voice or tool")
    return _read()


def matches(key, expected):
    return isinstance(key, str) and len(key) == 64 and key.isascii() and hmac.compare_digest(key, expected)


def revoke(key):
    try:
        if matches(_read(), key):
            path().unlink()
    except OSError:
        pass
