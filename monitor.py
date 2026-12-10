"""감시 공통 값과 도구 (taskrun이 씀)

예전의 '감시 전용 창 하나가 모든 상품을 확인'하던 방식은 없어졌고,
지금은 Task마다 자기 계정 창에서 감시합니다. (taskrun.py)
"""

STATE_NAMES = {
    "in_stock": "구매 가능",
    "reserve": "예약 주문 가능",
    "sold_out": "품절",
    "unknown": "확인 실패",
}
# 발매 때 사이트가 몰려 터지는(429 Too Many Requests, 503/529 과부하 등) 응답.
# 이럴 땐 포기하지 않고 간격을 벌려 가며 계속 재시도합니다. (발매 직전·직후엔 집중 확인이 우선)
RETRY_CODES = (403, 408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524, 529)
BLOCK_CODES = RETRY_CODES  # 예전 이름 (taskrun 호환)
MAX_BACKOFF = 8  # 실패가 이어질 때 주기를 최대 몇 배까지 늘릴지
JITTER_SECONDS = 5  # 매번 같은 간격으로 접속하지 않도록 더하는 시간
PAGE_TIMEOUT_MS = 30000
# 403(접근 거부)·429(요청 너무 많음)는 '너무 자주 접속했다'는 사이트의 신호라서, 다른 실패와 달리
# 첫 번째부터 바로 간격을 2배, 4배, 최대 8배로 늘리고 발매 집중 확인도 멈춥니다. 계속되면 Task를 멈춥니다.
SLOW_DOWN_CODES = (403, 429)
BLOCK_ALERT = 3   # 연속 몇 번째에 디스코드로 알릴지
BLOCK_STOP = 10   # 연속 몇 번이면 Task를 멈출지 (계속 두드리면 차단이 더 길어짐)


def block_wait(interval: int, blocked: int) -> float:
    """403/429가 연속 blocked번: 2배, 4배, 최대 8배."""
    return interval * min(2 ** blocked, MAX_BACKOFF)


def backoff_wait(interval: int, failures: int) -> float:
    """연속 실패 3번째부터 2배, 4배, 최대 8배로 기다립니다."""
    return interval * min(2 ** max(failures - 2, 0), MAX_BACKOFF)


def first_line(error: BaseException) -> str:
    text = str(error)
    return text.splitlines()[0][:150] if text else ""
