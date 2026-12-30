"""Network isolation for the Linux evidence commands."""

import ctypes as ct
import errno
import socket


def deny_network():
    """Linux libseccomp. The process and its children can no longer open network sockets."""
    lib = ct.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = ct.c_void_p
    ctx = ct.c_void_p(lib.seccomp_init(0x7fff0000))  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("seccomp init failed")
    try:
        for name in (b"socket", b"connect", b"io_uring_setup"):
            nr = lib.seccomp_syscall_resolve_name(name)
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
                raise RuntimeError(f"cannot deny {name!r}")
        if lib.seccomp_load(ctx):
            raise RuntimeError("cannot enforce offline execution")
    finally:
        lib.seccomp_release(ctx)
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            with socket.socket(family):
                raise RuntimeError("network was not denied")
        except PermissionError:
            pass
