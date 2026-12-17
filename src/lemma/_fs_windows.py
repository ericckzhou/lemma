"""Read-only NTFS handles. The caller validates every name before passing it here."""

import ctypes as c
import re
import struct
from ctypes import wintypes as w

from ._filesystem import Entry, UnsafePath

_LOCAL_DEVICE = re.compile(r"\\Device\\HarddiskVolume[0-9]+", re.IGNORECASE)
_DIRECTORY = 0x10
_REPARSE_POINT = 0x400
_FILE_READ_DATA = 0x1  # FILE_LIST_DIRECTORY for directories
_FILE_TRAVERSE = 0x20   # also makes directory opens participate in NTFS sharing checks
_FILE_READ_ATTRIBUTES = 0x80
_SYNCHRONIZE = 0x100000
_FILE_SHARE_READ_WRITE = 0x3  # keep the object pinned against rename/delete
_FILE_OPEN = 1
_FILE_SYNCHRONOUS_IO_NONALERT = 0x20
_FILE_OPEN_NO_RECALL = 0x400000
_OBJ_CASE_INSENSITIVE = 0x40
_OBJ_DONT_REPARSE = 0x1000
_FILE_FULL_DIR_INFO = 14
_FILE_FULL_DIR_RESTART_INFO = 15
_ERROR_NO_MORE_FILES = 18
_STATUS_REPARSE_POINT_ENCOUNTERED = 0xC000050B
_FILE_FS_DEVICE_INFORMATION = 4
_FILE_DEVICE_DISK = 7
_FILE_REMOVABLE_MEDIA = 0x01
_FILE_REMOTE_DEVICE = 0x10
# NextEntryOffset, FileIndex, six LARGE_INTEGER fields, attributes, name length, EaSize.
_DIR_HEADER = struct.Struct("<II6qIII")


class _UnicodeString(c.Structure):
    _fields_ = [("length", w.USHORT), ("maximum", w.USHORT), ("buffer", w.LPWSTR)]


class _ObjectAttributes(c.Structure):
    _fields_ = [("length", w.ULONG), ("root", w.HANDLE), ("name", c.POINTER(_UnicodeString)),
                ("attributes", w.ULONG), ("security", c.c_void_p), ("quality", c.c_void_p)]


class _HandleInfo(c.Structure):
    _fields_ = [("attributes", w.DWORD), ("created", w.FILETIME), ("accessed", w.FILETIME),
                ("written", w.FILETIME), ("volume", w.DWORD), ("size_hi", w.DWORD), ("size_lo", w.DWORD),
                ("links", w.DWORD), ("index_hi", w.DWORD), ("index_lo", w.DWORD)]


def _bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


_kernel = c.WinDLL("kernel32", use_last_error=True)
_native = c.WinDLL("ntdll")
_nt_open = _bind(_native, "NtCreateFile", w.LONG, c.POINTER(w.HANDLE), w.ULONG, c.POINTER(_ObjectAttributes),
                 c.c_void_p, c.c_void_p, w.ULONG, w.ULONG, w.ULONG, w.ULONG, c.c_void_p, w.ULONG)
_nt_error = _bind(_native, "RtlNtStatusToDosError", w.ULONG, w.LONG)
_nt_volume = _bind(_native, "NtQueryVolumeInformationFile", w.LONG, w.HANDLE, c.c_void_p, c.c_void_p, w.ULONG, c.c_int)
_close = _bind(_kernel, "CloseHandle", w.BOOL, w.HANDLE)
_type = _bind(_kernel, "GetFileType", w.DWORD, w.HANDLE)
_info = _bind(_kernel, "GetFileInformationByHandle", w.BOOL, w.HANDLE, c.POINTER(_HandleInfo))
_query = _bind(_kernel, "GetFileInformationByHandleEx", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
_final = _bind(_kernel, "GetFinalPathNameByHandleW", w.DWORD, w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD)
_volume_info = _bind(_kernel, "GetVolumeInformationByHandleW", w.BOOL, w.HANDLE, w.LPWSTR, w.DWORD,
                     c.c_void_p, c.c_void_p, c.c_void_p, w.LPWSTR, w.DWORD)
_dos_device = _bind(_kernel, "QueryDosDeviceW", w.DWORD, w.LPCWSTR, w.LPWSTR, w.DWORD)
_equal = _bind(_kernel, "CompareStringOrdinal", c.c_int, w.LPCWSTR, c.c_int, w.LPCWSTR, c.c_int, w.BOOL)
_read = _bind(_kernel, "ReadFile", w.BOOL, w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)


class Node:
    def __init__(self, name: str, expected: str, parent=None, *, data: bool = False, directory: bool = False):
        self.handle = w.HANDLE()
        length = len(name.encode("utf-16-le"))
        if length > 65532:
            raise UnsafePath("path is too long")
        buffer = c.create_unicode_buffer(name)
        string = _UnicodeString(length, length + 2, c.cast(buffer, w.LPWSTR))
        attrs = _ObjectAttributes(c.sizeof(_ObjectAttributes), parent, c.pointer(string),
                                  _OBJ_CASE_INSENSITIVE | _OBJ_DONT_REPARSE, None, None)
        access = _SYNCHRONIZE | _FILE_READ_ATTRIBUTES
        if directory:
            access |= _FILE_TRAVERSE
        if data:
            access |= _FILE_READ_DATA
        status = _nt_open(c.byref(self.handle), access, c.byref(attrs), (c.c_size_t * 2)(), None, 0,
                          _FILE_SHARE_READ_WRITE, _FILE_OPEN, _FILE_OPEN_NO_RECALL | _FILE_SYNCHRONOUS_IO_NONALERT,
                          None, 0)
        if status < 0:
            error = _nt_error(status)
            if (status & 0xFFFFFFFF) == _STATUS_REPARSE_POINT_ENCOUNTERED:
                raise UnsafePath("links and reparse points are off limits")
            raise c.WinError(error)
        try:
            if _type(self.handle) != 1:  # FILE_TYPE_DISK
                raise UnsafePath("not a disk object")
            info = self._safe_info()
            self.directory = bool(info.attributes & _DIRECTORY)
            if directory and not self.directory:
                raise UnsafePath("not a directory")
            self.size = (info.size_hi << 32) | info.size_lo
            self.identity = (info.volume, info.index_hi, info.index_lo)
            self._inspect_path(expected)
        except BaseException:
            self.close()
            raise

    def _safe_info(self) -> _HandleInfo:
        info = _HandleInfo()
        if not _info(self.handle, c.byref(info)):
            raise c.WinError(c.get_last_error())
        if info.attributes & _REPARSE_POINT or (not info.attributes & _DIRECTORY and info.links != 1):
            raise UnsafePath("links and reparse points are off limits")
        return info

    def _inspect_path(self, expected: str) -> None:
        # Ask for the normalized name in the NT volume namespace. This detects short-name aliases,
        # and checks that the handle is still located under the expected parent before any bytes are read.
        buffer = c.create_unicode_buffer(512)
        length = _final(self.handle, buffer, len(buffer), 2)  # VOLUME_NAME_NT
        if length >= len(buffer):
            buffer = c.create_unicode_buffer(length + 1)
            length = _final(self.handle, buffer, len(buffer), 2)
        if not length or length >= len(buffer):
            raise UnsafePath("could not verify the opened path")
        actual = buffer.value.rstrip("\\")
        if _equal(actual, -1, expected.rstrip("\\"), -1, True) != 2:  # CSTR_EQUAL
            raise UnsafePath("opened path does not match its authorized name")
        self.path = actual
        self.name = actual.rsplit("\\", 1)[-1]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self.handle:
            _close(self.handle)
            self.handle = None

    def child(self, name: str, *, data: bool = False, directory: bool = False):
        self._safe_info()
        return Node(name, self.path + "\\" + name, self.handle, data=data, directory=directory)

    def entries(self):
        self._safe_info()
        # Open the held directory itself for listing. This asks for list access only when
        # needed and gives each listing an independent cursor without a pathname reopen.
        with Node("", self.path, self.handle, data=True, directory=True) as listing:
            if listing.identity != self.identity:
                raise UnsafePath("directory identity could not be verified")
            yield from listing._entries()

    def _entries(self):
        buffer = c.create_string_buffer(65536)
        kind = _FILE_FULL_DIR_RESTART_INFO
        while _query(self.handle, kind, buffer, len(buffer)):
            kind = _FILE_FULL_DIR_INFO
            offset = 0
            while True:
                step, _, _, _, _, _, _, _, attrs, length, _ = _DIR_HEADER.unpack_from(buffer, offset)
                start = offset + _DIR_HEADER.size
                end = start + length
                if (not length or length % 2 or end > len(buffer)
                        or (step and (offset + step < end or offset + step + _DIR_HEADER.size > len(buffer)))):
                    raise UnsafePath("could not verify directory entries")
                name = buffer[start:end].decode("utf-16-le", "surrogatepass")
                if name not in (".", ".."):
                    yield Entry(name, bool(attrs & _DIRECTORY), bool(attrs & _REPARSE_POINT))
                if not step:
                    break
                offset += step
        if c.get_last_error() != _ERROR_NO_MORE_FILES:
            raise c.WinError(c.get_last_error())

    def read(self, size: int) -> bytes:
        self._safe_info()
        buffer = c.create_string_buffer(size)
        actual = w.DWORD()
        if not _read(self.handle, buffer, size, c.byref(actual), None):
            error = c.get_last_error()
            if error != 38:  # ERROR_HANDLE_EOF after a concurrent shrink
                raise c.WinError(error)
        return buffer.raw[:actual.value]


def open_root(anchor: str) -> Node:
    # Use the local device mapping itself so opening the anchor cannot follow a later drive remap.
    # A SUBST target, network redirector, device namespace or unsupported volume is refused.
    drive = anchor[:2]
    target = c.create_unicode_buffer(32768)
    if not _dos_device(drive, target, len(target)):
        raise UnsafePath("approved root must be on a fixed local NTFS volume")
    device = target.value
    if not _LOCAL_DEVICE.fullmatch(device):
        raise UnsafePath("approved root must be on a fixed local NTFS volume")
    with Node(device + "\\", device) as volume:
        device_info = (w.DWORD * 2)()
        status = _nt_volume(volume.handle, (c.c_size_t * 2)(), device_info, c.sizeof(device_info),
                            _FILE_FS_DEVICE_INFORMATION)
        kind, flags = device_info
        if status != 0 or kind != _FILE_DEVICE_DISK or flags & (_FILE_REMOVABLE_MEDIA | _FILE_REMOTE_DEVICE):
            raise UnsafePath("approved root must be on a fixed local NTFS volume")
        filesystem = c.create_unicode_buffer(32)
        if not _volume_info(volume.handle, None, 0, None, None, None, filesystem, len(filesystem)):
            raise UnsafePath("could not verify the approved filesystem")
        if filesystem.value != "NTFS":
            raise UnsafePath("approved root must be on a fixed local NTFS volume")
    # OBJ_DONT_REPARSE protects the entire configured anchor. Relative descent begins
    # there, so the account need not have directory-list access in its ancestors.
        root = Node(device + anchor[2:], device + anchor[2:], directory=True)
        if root.identity[0] != volume.identity[0]:
            root.close()
            raise UnsafePath("approved root changed volume")
        return root
