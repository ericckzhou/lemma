"""Linux descriptor-relative access on verified local filesystems.

The process must run in a trusted mount namespace with a genuine procfs.
Open metadata first with O_PATH, so even special files have no open side effects.
"""

import ctypes as c
import errno
import os
import platform
import stat

from ._filesystem import Entry, UnsafePath

# Linux openat2 ABI on these 64-bit architectures.
_SYS_OPENAT2 = 437
_NO_XDEV = 0x01
_NO_SYMLINKS = 0x04  # also forbids magic links
_BENEATH = 0x08
_LOCAL_FS = {"ext4", "xfs", "btrfs", "tmpfs"}
_syscall = c.CDLL(None, use_errno=True).syscall
_syscall.restype = c.c_long


def _open_at(parent: int, name: str, *, anchor: bool = False) -> int:
    resolve = _NO_SYMLINKS | _BENEATH
    if not anchor:
        resolve |= _NO_XDEV
    options = (c.c_uint64 * 3)(os.O_PATH | os.O_CLOEXEC, 0, resolve)
    fd = _syscall(c.c_long(_SYS_OPENAT2), c.c_int(parent), c.c_char_p(os.fsencode(name)),
                  c.byref(options), c.c_size_t(c.sizeof(options)))
    if fd < 0:
        error = c.get_errno()
        if error in (errno.ENOSYS, errno.EINVAL, errno.ELOOP, errno.EXDEV, errno.EAGAIN):
            raise UnsafePath("unsafe path or safe filesystem access unavailable")
        raise OSError(error, os.strerror(error))
    return fd


class Node:
    def __init__(self, fd: int, expected: str):
        self.fd, self.path = fd, expected
        self.name = os.path.basename(expected)
        self.reader = None
        try:
            self.info = os.fstat(fd)
            self.directory = stat.S_ISDIR(self.info.st_mode)
            if not self.directory and (not stat.S_ISREG(self.info.st_mode) or self.info.st_nlink != 1):
                raise UnsafePath("only regular files with one link are allowed")
            self.size = self.info.st_size
            self._verify()
        except BaseException:
            self.close()
            raise

    def _verify(self) -> None:
        if os.readlink(f"/proc/self/fd/{self.fd}") != self.path:
            raise UnsafePath("opened path does not match its authorized name")

    def _open_verified(self, flags: int) -> int:
        self._verify()
        fd = os.open(f"/proc/self/fd/{self.fd}", flags | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            if not os.path.samestat(info, self.info):
                raise UnsafePath("opened object changed")
            if not self.directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                raise UnsafePath("only regular files with one link are allowed")
            self._verify()
            return fd
        except BaseException:
            os.close(fd)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self.reader is not None:
            os.close(self.reader)
            self.reader = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def child(self, name: str, *, data: bool = False, directory: bool = False):
        self._verify()
        node = Node(_open_at(self.fd, name), os.path.join(self.path, name))
        if directory and not node.directory:
            node.close()
            raise UnsafePath("not a directory")
        return node

    def entries(self):
        fd = self._open_verified(os.O_RDONLY | os.O_DIRECTORY)
        try:
            with os.scandir(fd) as entries:
                for entry in entries:
                    # DirEntry type probes may stat a mounted path when d_type is unknown.
                    # Classify the name only after the caller opens it with NO_XDEV.
                    yield Entry(entry.name, None)
        finally:
            os.close(fd)

    def read(self, size: int) -> bytes:
        if self.reader is None:
            self.reader = self._open_verified(os.O_RDONLY | os.O_NONBLOCK)
        return os.read(self.reader, size)


def open_root(anchor: str) -> Node:
    if platform.machine() not in ("x86_64", "aarch64") or c.sizeof(c.c_void_p) != 8:
        raise UnsafePath("safe filesystem access is unavailable on this architecture")
    start = os.open("/", os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        # Only the operator's configured anchor may cross mount boundaries. All
        # model-selected paths use NO_XDEV, including for same-device bind mounts.
        root = Node(_open_at(start, anchor.lstrip("/") or ".", anchor=True), anchor)
    finally:
        os.close(start)
    try:
        with open(f"/proc/self/fdinfo/{root.fd}", encoding="ascii") as info:
            mount = next((line.split()[1] for line in info if line.startswith("mnt_id:")), None)
        with open("/proc/self/mountinfo", "rb") as mounts:
            fs = next((line.split(b" - ", 1)[1].split()[0].decode("ascii")
                       for line in mounts if mount and line.split(b" ", 1)[0] == mount.encode("ascii")), None)
        if fs not in _LOCAL_FS:
            raise UnsafePath("approved root is not on a supported local filesystem")
        return root
    except BaseException:
        root.close()
        raise
