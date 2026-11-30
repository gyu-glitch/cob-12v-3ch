"""푸빌라 영상(puvila_seq_final.mp4)에 맞춘 조명 시퀀스 + 대기 앰비언트

영상은 화면 3개(왼쪽·가운데·오른쪽). 푸빌라(흰곰)가 있는 화면의 COB 를 켠다.
영상 앞 15초는 대기 모션이라 자르고, 영상 15초 = 연출 0초 (서버 'playing' 보고 순간).
  - 시작: 앰비언트에서 0.5초 만에 꺼짐
  - 폼포 등장(영상 15.3초): 가운데 줄이 서서히 밝아짐
  - 푸빌라가 옮겨 가면: 떠난 줄은 꺼지고, 도착한 줄이 서서히 두 번 깜빡(3초) → 최대 유지
  - 왼쪽(1번)으로 올 때(1:06)만 깜빡임 없이 0.6초 만에 확 밝아짐
  - 편지 내미는 부분(1:13~1:16): 기본 깜빡임의 2배 속도로 깜빡
  - 마지막 점프 착지(1:25.15): 0으로 디밍하며 꺼짐 → 연출 끝 → 앰비언트

시각은 모두 '영상 타임라인' 으로 적고, 아래에서 VIDEO_START 를 빼서 연출 시각으로 바꾼다.

python puvila_show.py              보드로 한 번 틀기 (지금 바로 시작)
python puvila_show.py --dry        보드 없이 보낼 값만 찍기
python puvila_show.py --from 13    연출 13초(영상 28초) 지점부터

다른 프로그램에서
  from puvila_show import Show, ambient_level
  show = Show(send)                 # send(보드 번호, 밝기)
  show.start()                      # 연출 0초 = 지금
  show.start(offset=1.2)            # 트리거가 1.2초 늦게 왔으면 그만큼 앞당겨 시작
  show.stop(off=False)              # 멈추기만 (끄지 않음)
  ambient_level(보드 번호, time.time())   # 대기 앰비언트 밝기
"""
import math
import sys
import threading
import time

# ---- 맞출 값 (시각은 영상 타임라인 초) -------------------------------------
SCREEN_BOARD = {'L': 1, 'C': 2, 'R': 3}    # 화면 -> 보드 번호 (설치하고 다르면 여기만 바꾸기)
MAX = 100                                  # 최대 밝기 %
VIDEO_START = 15.0     # 본편 시작 = 영상의 이 시각 (앞은 대기 모션이라 자름)
START_FADE = 0.5       # 시작할 때 앰비언트에서 꺼지는 시간

POMPO_AT = 15.3        # 가운데 화면에 폼포가 나오는 시각
POMPO_FADE = 3.2       # 그때부터 서서히 밝아지는 시간 (18.5초에 폼포가 품에 안기며 최대)

LAND_AT = 85.15        # 마지막에 푸빌라가 점프해서 쿵 내려앉는 시각
LAND_FADE = 1.5        # 착지 때 0 까지 디밍하는 시간 -> 끝나면 연출 끝, 앰비언트로

# 푸빌라가 화면에 있는 구간: (화면, 들어온 시각, 나간 시각, 들어올 때 효과)
#   'blink' = 서서히 두 번 깜빡 뒤 최대, 'quick' = 한 번에 QUICK_FADE 초 만에 최대
STAYS = [
    ('C', 0.00, 25.75, None),            # 첫 화면은 폼포 등장 때 서서히 (위 POMPO_*)
    ('R', 29.25, 59.75, 'blink'),
    ('C', 61.25, 65.25, 'blink'),
    ('L', 66.25, 79.75, 'quick'),
    ('C', 80.25, LAND_AT, 'blink'),
]
QUICK_FADE = 0.6

# 머무는 중간에 넣는 깜빡임: (화면, 시작, 끝, 기본 깜빡임 대비 속도 배수)
ACCENTS = [
    ('L', 73.0, 76.0, 2.0),              # 편지 내미는 부분, 2배 속도
]

BLINKS = 2             # 기본 깜빡임 횟수 (밝아졌다 어두워지기 = 1번)
BLINK_TIME = 3.0       # 기본 깜빡임 전체 시간 (2번이면 1번에 1.5초: 0.75초 밝아지고 0.75초 어두워짐)
BLINK_LOW = 0          # 깜빡일 때 어두워지는 바닥 밝기 %
HOLD_FADE = 0.75       # 깜빡임 뒤 최대 밝기까지 올라가는 시간, 그다음 유지
LEAVE_FADE = 0.5       # 푸빌라가 떠난 줄이 꺼지는 시간
TICK = 0.025           # 값 보내는 간격 (서서히 바뀔 때)

# 대기 앰비언트: 낮은 밝기로 천천히 숨쉬기. 화면마다 박자를 조금씩 밀어 왼쪽→오른쪽으로 흐름
# (PC 시계 기준이라 PC 가 여러 대여도 시간 동기화만 돼 있으면 박자가 맞음)
AMBIENT_LOW = 8
AMBIENT_HIGH = 35
AMBIENT_PERIOD = 6.0   # 한 번 숨쉬는 데 걸리는 초
AMBIENT_WAVE = {'L': 0.0, 'C': 1 / 3, 'R': 2 / 3}   # 화면별 박자 밀기 (주기 비율)
AMBIENT_FADE = 2.0     # 연출 끝나고 앰비언트로 넘어가는 시간
# -------------------------------------------------------------------------


def _s(video_t):
    """영상 시각 -> 연출 시각"""
    return round(video_t - VIDEO_START, 3)


def build_cues():
    """(연출 초, 보드 번호, 목표 %, 바뀌는 데 걸리는 초) 목록"""
    boards = sorted(set(SCREEN_BOARD.values()))
    cues = [(0.0, b, 0, START_FADE) for b in boards]
    half = BLINK_TIME / BLINKS / 2
    for i, (screen, arrive, leave, enter) in enumerate(STAYS):
        b = SCREEN_BOARD[screen]
        if i == 0:
            cues.append((_s(POMPO_AT), b, MAX, POMPO_FADE))
        elif enter == 'quick':
            cues.append((_s(arrive), b, MAX, QUICK_FADE))
        else:
            t = arrive
            for _ in range(BLINKS):
                cues.append((_s(t), b, MAX, half))
                cues.append((_s(t + half), b, BLINK_LOW, half))
                t += 2 * half
            cues.append((_s(t), b, MAX, HOLD_FADE))
        if leave >= LAND_AT:
            cues.append((_s(LAND_AT), b, 0, LAND_FADE))
        else:
            cues.append((_s(leave), b, 0, LEAVE_FADE))
    for screen, start, end, speed in ACCENTS:                # 최대 밝기에서 내려갔다 올라오기
        b = SCREEN_BOARD[screen]
        h = half / speed
        t = start
        while t + 2 * h <= end + 1e-6:
            cues.append((_s(t), b, BLINK_LOW, h))
            cues.append((_s(t + h), b, MAX, h))
            t += 2 * h
    return sorted((c for c in cues if c[0] >= 0), key=lambda c: c[0])


CUES = build_cues()
SHOW_LEN = _s(LAND_AT + LAND_FADE)      # 연출 길이 (초)


def ambient_level(board, now=None):
    screen = next((k for k, v in SCREEN_BOARD.items() if v == board), 'C')
    now = time.time() if now is None else now
    phase = (now / AMBIENT_PERIOD - AMBIENT_WAVE.get(screen, 0)) * 2 * math.pi
    return round(AMBIENT_LOW + (AMBIENT_HIGH - AMBIENT_LOW) * (0.5 - 0.5 * math.cos(phase)))


class Show:
    def __init__(self, send, cues=None):
        self.send = send
        self.cues = cues or CUES
        self._stop = threading.Event()
        self._thread = None
        self.level = {}                   # 보드 -> 지금 밝기. 시작 전에 채워 두면 거기서부터 디밍

    def start(self, offset=0.0, at=None, wait=False):
        """연출 0초 = at(perf_counter 기준, 없으면 지금) - offset"""
        self.stop(off=False)
        t0 = (time.perf_counter() if at is None else at) - offset
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(t0,), daemon=True)
        self._thread.start()
        if wait:
            self._thread.join()

    def stop(self, off=True):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join()
        self._thread = None
        if off:
            for b in sorted(set(SCREEN_BOARD.values())):
                self._send(b, 0)

    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def _send(self, b, v):
        if self.level.get(b) != v:
            self.level[b] = v
            self.send(b, v)

    def _run(self, t0):
        pending = list(self.cues)
        active = {}                       # 보드 -> (시작, 시작 값, 목표, 걸리는 초)
        end = max(c[0] + c[3] for c in pending)
        while not self._stop.is_set():
            t = time.perf_counter() - t0
            if t < 0:                     # 아직 시작 전 (at 을 미래로 준 경우)
                time.sleep(min(-t, TICK))
                continue
            while pending and pending[0][0] <= t:
                start, b, to, dur = pending.pop(0)
                active[b] = (start, self.level.get(b, 0), to, dur)
            for b, (start, frm, to, dur) in list(active.items()):
                k = 1.0 if dur <= 0 else min(1.0, (t - start) / dur)
                self._send(b, round(frm + (to - frm) * k))
                if k >= 1.0:
                    del active[b]
            if not pending and not active and t >= end:
                break
            self._stop.wait(TICK)


def main(argv):
    offset = float(argv[argv.index('--from') + 1]) if '--from' in argv else 0.0
    if '--dry' in argv:
        t0 = time.perf_counter() - offset
        show = Show(lambda b, v: print(f'{time.perf_counter() - t0:6.2f}s  {b}번 {v}'))
        show.start(offset=offset, wait=True)
        return
    from cob import CobBoards
    cob = CobBoards()
    print('찾은 보드:', sorted(cob.boards), '(없는 번호는 건너뜀)')
    show = Show(lambda b, v: cob.set(b, v) if b in cob.boards else None)
    try:
        show.start(offset=offset, wait=True)
    except KeyboardInterrupt:
        pass
    finally:
        show.stop()
        cob.close()


if __name__ == '__main__':
    main(sys.argv[1:])
