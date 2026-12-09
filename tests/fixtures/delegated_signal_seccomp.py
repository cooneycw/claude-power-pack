"""Synthetic signal-zero feasibility probe. No external processes are signalled."""
import ctypes as C
import errno
import os
import platform
import struct
import subprocess
import sys

if platform.machine() != "x86_64":
    raise SystemExit("probe requires x86_64 syscall numbers")
libc = C.CDLL(None, use_errno=True)
libc.syscall.restype = C.c_long
signal_syscalls = {"kill": 62, "tkill": 200, "tgkill": 234, "rt_sigqueueinfo": 129, "rt_tgsigqueueinfo": 297}
deny = 0x00050000 | errno.EPERM
allow = 0x7FFF0000

class Instruction(C.Structure):
    _fields_ = [("code", C.c_ushort), ("jt", C.c_ubyte), ("jf", C.c_ubyte), ("k", C.c_uint)]

class Filter(C.Structure):
    _fields_ = [("len", C.c_ushort), ("filter", C.POINTER(Instruction))]

def result(nr, *args):
    C.set_errno(0)
    value = libc.syscall(nr, *args)
    return 0 if value >= 0 else C.get_errno()

def install(known):
    def check_arg(offset):
        rules = [(0x20, 0, 0, offset), (0x35, 0, 1, 0x80000000), (0x06, 0, 0, deny)]
        for pid in [0, *known]:
            rules += [(0x15, 0, 1, pid), (0x06, 0, 0, deny)]
        return rules
    program = [(0x20, 0, 0, 4), (0x15, 1, 0, 0xC000003E), (0x06, 0, 0, deny),
               (0x20, 0, 0, 0), (0x45, 0, 1, 0x40000000), (0x06, 0, 0, deny)]
    for name, nr in signal_syscalls.items():
        rules = check_arg(16)
        if name in {"tgkill", "rt_tgsigqueueinfo"}:
            rules += check_arg(24)
        rules += [(0x06, 0, 0, allow)]
        program += [(0x15, 0, len(rules), nr), *rules]
    program += [(0x15, 0, 1, 424), (0x06, 0, 0, deny), (0x06, 0, 0, allow)]
    array = (Instruction * len(program))(*(Instruction(*item) for item in program))
    filt = Filter(len(array), array)
    assert libc.prctl(38, 1, 0, 0, 0) == 0
    if libc.prctl(22, 2, C.byref(filt), 0, 0) != 0:
        raise OSError(C.get_errno(), "seccomp install")

def ancestor_chain(pid):
    chain = []
    while pid and pid not in chain:
        chain.append(pid)
        with open(f"/proc/{pid}/status", encoding="ascii") as status:
            pid = int(next(line.split()[1] for line in status if line.startswith("PPid:")))
    return chain

def probe(target):
    info = C.create_string_buffer(128)
    struct.pack_into("=iii", info, 0, 0, 0, -1)
    fd = libc.syscall(434, target, 0)
    assert fd >= 0, C.get_errno()
    try:
        return {**{name: result(signal_syscalls[name], *args) for name, args in {
            "kill": (target, 0), "tkill": (target, 0), "tgkill": (target, target, 0),
            "rt_sigqueueinfo": (target, 0, info), "rt_tgsigqueueinfo": (target, target, 0, info),
        }.items()}, "pidfd_send_signal": result(424, fd, 0, 0, 0)}
    finally:
        os.close(fd)

def main():
    if len(sys.argv) == 3:
        known_parent, peer = map(int, sys.argv[1:])
        assert known_parent == os.getppid()
        for name, pid in (("parent", known_parent), ("unrelated synthetic peer", peer)):
            raw = probe(pid)
            print("unfiltered", name, raw)
            assert set(raw.values()) == {0}
        install(ancestor_chain(known_parent))
        parent, sibling = probe(known_parent), probe(peer)
        print("filtered parent", parent)
        print("filtered unrelated synthetic peer", sibling)
        zero, group = result(62, 0, 0), result(62, -1, 0)
        print("filtered signal-zero pid=0 and pid=-1", zero, group)
        assert set(parent.values()) == {errno.EPERM}
        assert all(sibling[key] == 0 for key in signal_syscalls)
        assert sibling["pidfd_send_signal"] == zero == group == errno.EPERM
        sys.stdout.flush()
        descendant = os.fork()
        if descendant == 0:
            assert probe(known_parent) == parent
            assert probe(peer) == sibling
            print("fork descendant inherited identical filter verdicts", flush=True)
            os._exit(0)
        assert os.waitpid(descendant, 0) == (descendant, 0)
    else:
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"]) as peer:
            try:
                subprocess.run([sys.executable, __file__, str(os.getpid()), str(peer.pid)], check=True, timeout=4)
            finally:
                peer.terminate()


if __name__ == "__main__":
    main()
