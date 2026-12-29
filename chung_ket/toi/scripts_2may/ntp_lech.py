#!/usr/bin/env python3
"""Độ lệch giờ máy này so với NTP của server (mặc định procon26.vku.edu). In 'ntp +0.012' (giây) hoặc 'none'.
kiemtra_2may.sh dùng file này. Dương = máy này chạy chậm hơn server."""
import socket
import struct
import sys
import time

host = sys.argv[1] if len(sys.argv) > 1 else "procon26.vku.edu"
best = None
for _ in range(4):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.5)
        t1 = time.time()
        s.sendto(b"\x1b" + 47 * b"\0", (host, 123))
        d = s.recv(48)
        t4 = time.time()

        def ts(o):
            return struct.unpack("!I", d[o:o + 4])[0] - 2208988800 + struct.unpack("!I", d[o + 4:o + 8])[0] / 2 ** 32

        t2, t3 = ts(32), ts(40)
        rtt = (t4 - t1) - (t3 - t2)
        off = ((t2 - t1) + (t3 - t4)) / 2
        if t3 > 0 and (best is None or rtt < best[0]):
            best = (rtt, off)
    except Exception:
        pass
print(f"ntp {best[1]:+.3f}" if best else "none")
