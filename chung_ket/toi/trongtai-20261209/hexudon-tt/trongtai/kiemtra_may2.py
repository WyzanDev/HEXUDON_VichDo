#!/usr/bin/env python3
"""Máy 1 kiểm tra máy 2 (worker HEXA4U): đọc may2.txt, gọi /ping, đo thời gian khứ hồi. Mã thoát 1 nếu lỗi."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tt_core  # noqa: E402

conf = tt_core.worker_conf()
if not conf:
    print(f"❌ Chưa có máy 2: tạo {tt_core.PRODUCT / 'may2.txt'} với một dòng 'http://IP-MÁY-2:8765 KHÓA' "
          "(dòng worker in ra khi chạy ./may2 trên máy 2).")
    sys.exit(1)
print(f"Máy 2: {conf[0]}")
rtts, info = [], None
for _ in range(5):
    t0 = time.time()
    try:
        info = tt_core.worker_call(conf, "/ping", None, timeout=3)
    except Exception as exc:
        msg = str(exc)
        hint = "sai khóa trong may2.txt" if "403" in msg else \
            "không kết nối được: máy 2 chưa chạy ./may2, sai IP, firewall Windows hoặc WSL chưa bật mirrored (xem HUONG_DAN)"
        print(f"❌ {hint} ({type(exc).__name__}: {msg[:100]})")
        sys.exit(1)
    rtts.append(time.time() - t0)
rtt = sorted(rtts)[len(rtts) // 2]
print(f"✅ máy 2 trả lời: {info['threads']} luồng, khứ hồi ~{rtt * 1000:.0f} ms")
print(("✅" if info.get("hexa_core") else "❌") + " lõi HEXA4U trên máy 2" +
      ("" if info.get("hexa_core") else ": chạy ./build_hexa.sh trên máy 2"))
skew = info["time"] - (time.time() - rtt / 2)
print(f"{'✅' if abs(skew) < 2 else '⚠️'} lệch giờ hai máy {skew:+.2f} s (không ảnh hưởng: máy 1 gửi số giây, không gửi giờ)")
if rtt > 0.15:
    print("⚠️ khứ hồi > 150 ms: nên cắm dây LAN giữa hai máy")
sys.exit(0 if info.get("hexa_core") else 1)
