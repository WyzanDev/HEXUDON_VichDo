# Đóng góp

Cài Python 3.10+, C++20 compiler và các thư viện native nêu trong README. Sau đó:

```powershell
python -m pip install ".[test]"
python -m pytest -q
```

Chỉ dùng dữ liệu tổng hợp và server loopback cho kiểm thử. Không gửi yêu cầu ghi tới BTC trong CI và không đưa token, log có credential, snapshot hoặc map riêng vào pull request. Với thay đổi luật/solver, kèm so sánh replay độc lập và kết quả theo `BENCHMARK_PROTOCOL.md`.
