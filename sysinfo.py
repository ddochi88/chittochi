"""상단 상태줄용 값: CPU 사용률, 봇이 쓰는 메모리(봇 + 봇이 띄운 Chrome), 서버 시각과의 차이.

Windows가 아니면(테스트 환경 등) CPU·메모리는 None을 돌려줍니다.
"""
from __future__ import annotations

import os
import socket
import struct
import sys
import time
import urllib.request
from email.utils import parsedate_to_datetime

NTP_SERVERS = ("time.google.com", "time.windows.com", "kr.pool.ntp.org")  # 밀리초 단위 시간 서버 (UDP 123)
NTP_EPOCH = 2208988800  # 1900-01-01 → 1970-01-01 (초)
TIME_URL = "https://www.naver.com"  # 시각을 맞춰 볼 서버 (네이버는 프록시 없이 항상 접속)


class CpuMeter:
    """GetSystemTimes 두 번 사이의 차이로 전체 CPU 사용률(%)을 셉니다."""

    def __init__(self):
        self.last = self._times()

    @staticmethod
    def _times():
        if sys.platform != "win32":
            return None
        import ctypes
        from ctypes import wintypes

        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        value = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime  # noqa: E731
        return value(idle), value(kernel), value(user)

    def percent(self) -> int | None:
        now = self._times()
        before, self.last = self.last, now
        if not now or not before:
            return None
        idle = now[0] - before[0]
        total = (now[1] - before[1]) + (now[2] - before[2])  # kernel 시간에는 idle이 들어 있음
        if total <= 0:
            return 0
        return max(0, min(100, round(100 * (total - idle) / total)))


def _process_tree_memory(root_pid: int) -> int | None:
    """root_pid와 그 자식·손자 프로세스(봇이 띄운 Chrome 등)의 메모리(Working Set) 합계, 바이트."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class ENTRY(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    class COUNTERS(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.OpenProcess.restype = wintypes.HANDLE
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return None
    children: dict[int, list[int]] = {}
    try:
        entry = ENTRY()
        entry.dwSize = ctypes.sizeof(ENTRY)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            children.setdefault(entry.th32ParentProcessID, []).append(entry.th32ProcessID)
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)

    total, todo, seen = 0, [root_pid], set()
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        todo.extend(children.get(pid, []))
        handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
        if not handle:
            continue
        try:
            counters = COUNTERS()
            counters.cb = ctypes.sizeof(COUNTERS)
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                total += counters.WorkingSetSize
        finally:
            kernel32.CloseHandle(handle)
    return total


def bot_memory_mb() -> int | None:
    """봇 + 봇이 띄운 Chrome 창들이 쓰는 메모리(MB)."""
    try:
        used = _process_tree_memory(os.getpid())
    except Exception:
        return None
    return None if used is None else round(used / 1024 / 1024)


def clock_offset_ms(fetch=None, now=time.time) -> int | None:
    """서버 시각 - 내 PC 시각 (밀리초). +면 PC가 느림. 확인 못 하면 None.

    응답의 Date 머리글은 초 단위라, 요청 중간 시각과 비교하고 0.5초를 더해 평균 오차를 줄입니다.
    fetch: (url) → Date 머리글 문자열. 테스트에서 바꿔 끼웁니다.
    """
    fetch = fetch or _date_header
    try:
        sent = now()
        header = fetch(TIME_URL)
        received = now()
        server = parsedate_to_datetime(header).timestamp() + 0.5
    except Exception:
        return None
    return round((server - (sent + received) / 2) * 1000)


def _date_header(url: str) -> str:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.headers["Date"]


def ntp_offset_ms(host: str, now=time.time, timeout: float = 2.0, connect=None) -> int | None:
    """시간 서버(NTP)와의 차이 (서버 - PC, 밀리초). 왕복 시간을 빼서 밀리초 단위로 맞습니다. 실패하면 None.
    connect: (host) → (send(bytes), recv() → bytes) 를 돌려주는 함수. 테스트에서 바꿔 끼웁니다."""
    def udp(target):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        sock.connect((target, 123))
        return sock.send, lambda: sock.recv(512), sock.close

    try:
        send, recv, *close = (connect or udp)(host)
        try:
            packet = bytearray(48)
            packet[0] = 0x23  # 버전 4, 클라이언트
            t1 = now()
            send(bytes(packet))
            data = recv()
            t4 = now()
        finally:
            if close:
                close[0]()
        if len(data) < 48 or (data[1] == 0):  # stratum 0 = 서버가 거절(kiss-o'-death)
            return None
        def stamp(offset):
            seconds, fraction = struct.unpack("!II", data[offset:offset + 8])
            return seconds - NTP_EPOCH + fraction / 2**32
        t2, t3 = stamp(32), stamp(40)  # 서버가 받은 시각, 보낸 시각
        return round(((t2 - t1) + (t3 - t4)) / 2 * 1000)
    except Exception:
        return None


def measure_offset_ms(servers=NTP_SERVERS, ntp=ntp_offset_ms, http=None) -> tuple[int | None, str]:
    """서버 시각 - PC 시각 (밀리초)과 잰 곳. 시간 서버(밀리초 정밀) → 안 되면 네이버 Date 머리글(초 단위)."""
    for host in servers:
        offset = ntp(host)
        if offset is not None:
            return offset, host
    offset = (http or clock_offset_ms)()
    return offset, ("naver.com" if offset is not None else "")
