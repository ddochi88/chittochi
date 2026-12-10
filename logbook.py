"""상태 로그를 날짜별 파일(logs/YYYY-MM-DD.log)에 기록합니다."""

import threading
from datetime import datetime
from pathlib import Path


class LogBook:
    def __init__(self, folder: Path, clock=datetime.now):
        self.folder, self.clock = folder, clock
        self.lock = threading.Lock()  # 화면 스레드와 브라우저 스레드가 함께 씁니다

    def write(self, message: str) -> str:
        now = self.clock()
        line = f"[{now:%H:%M:%S}] {message}"
        with self.lock:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                with open(self.folder / f"{now:%Y-%m-%d}.log", "a", encoding="utf-8") as file:
                    file.write(line + "\n")
            except OSError:
                pass  # 파일 기록이 안 돼도 화면 로그는 남깁니다
        return line
