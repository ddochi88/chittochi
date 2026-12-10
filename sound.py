"""재고 발견 종소리, 결제 완료 빵빠레"""

import math
import struct
import wave
from pathlib import Path

RATE = 22050
# 결제 완료 빵빠레: 도-미-솔-높은 도 (마지막 음을 길게) — 약 1초
FANFARE = ((523.25, 0.12), (659.25, 0.12), (783.99, 0.12), (1046.5, 0.55))


def write_wav(path: Path, samples) -> None:
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 26000)) for s in samples))


def fanfare_samples():
    """트럼펫 비슷하게: 기본음 + 배음, 짧게 올라갔다 내려오는 크기. 마지막 음엔 살짝 떨림."""
    for index, (freq, length) in enumerate(FANFARE):
        last = index == len(FANFARE) - 1
        count = int(RATE * length)
        for i in range(count):
            t = i / RATE
            vibrato = 1 + (0.006 * math.sin(2 * math.pi * 6 * t) if last else 0)
            phase = 2 * math.pi * freq * vibrato * t
            tone = math.sin(phase) + 0.5 * math.sin(2 * phase) + 0.3 * math.sin(3 * phase) + 0.15 * math.sin(4 * phase)
            attack = min(1.0, t / 0.012)
            release = min(1.0, (count - i) / (RATE * (0.18 if last else 0.02)))
            yield 0.45 * tone / 1.95 * attack * release


def make_fanfare(path: Path) -> None:
    write_wav(path, fanfare_samples())


def make_bell(path: Path) -> None:
    """'딩' 소리가 세 번 나는 파일을 만듭니다."""
    rate = 22050
    frames = bytearray()
    for _ in range(3):
        for i in range(int(rate * 0.7)):
            t = i / rate
            tone = math.sin(2 * math.pi * 880 * t) + 0.5 * math.sin(2 * math.pi * 2217 * t)
            fade = math.exp(-5 * t) * min(1, t * 200)
            frames += struct.pack("<h", int(18000 * fade * tone / 1.5))
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(bytes(frames))


def ring(path: Path, fallback, maker=make_bell) -> None:
    """소리 파일을 재생합니다. 없으면 maker로 만듭니다."""
    try:
        import winsound

        if not path.exists():
            maker(path)
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception:
        fallback()  # 실패하면 기본 알림음


def fanfare(path: Path, fallback) -> None:
    ring(path, fallback, make_fanfare)
