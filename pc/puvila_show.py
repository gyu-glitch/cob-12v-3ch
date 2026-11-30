"""푸빌라 영상(puvila_seq_final.mp4, 99.6초)에 맞춘 조명 시퀀스

영상은 화면 3개(왼쪽·가운데·오른쪽). 푸빌라(흰곰)가 있는 화면의 COB 를 켠다.
  - 시작: 모두 꺼짐
  - 가운데 화면에 폼포가 나오면(15.3초) 가운데 줄이 서서히 밝아짐
  - 푸빌라가 다른 화면으로 옮겨 가면: 떠난 줄은 꺼지고, 도착한 줄이 서서히 두 번 깜빡(약 3초) → 최대 밝기 유지
  - 영상 끝에 모두 꺼짐

python puvila_show.py              보드로 한 번 틀기 (지금 바로 시작)
python puvila_show.py --dry        보드 없이 보낼 값만 찍기
python puvila_show.py --from 28    28초 지점부터 (중간 확인용)

다른 프로그램에서 (서버 트리거에 붙일 때)
  from puvila_show import Show
  show = Show(send)                 # send(보드 번호, 밝기) - 예: CobBoards().set
  show.start()                      # 트리거 받은 순간 부르기 (영상 0초 = 지금)
  show.start(offset=3.2)            # 트리거가 3.2초 늦게 왔으면 그만큼 앞당겨 시작
  show.start(at=t)                  # time.perf_counter() 기준 시각 t 를 영상 0초로
  show.stop()                       # 멈추고 모두 끔

PC 마다 보드가 한 대씩이면, 모든 PC 가 같은 시퀀스를 같은 트리거로 틀고 자기 보드 번호만 보낸다
(send 가 없는 번호는 무시하면 됨 - 아래 main 참고).
"""
import sys
import threading
import time

# ---- 맞출 값 ------------------------------------------------------------
SCREEN_BOARD = {'L': 1, 'C': 2, 'R': 3}    # 화면 -> 보드 번호 (설치하고 다르면 여기만 바꾸기)
VIDEO_LEN = 99.6
MAX = 100                                  # 최대 밝기 %

POMPO_AT = 15.3        # 가운데 화면에 폼포가 나오는 시각
POMPO_FADE = 3.2       # 그때부터 서서히 밝아지는 시간 (18.5초에 폼포가 품에 안기며 최대)

# 푸빌라가 화면에 있는 구간: (화면, 들어온 시각, 나간 시각) - 영상에서 흰 털 면적으로 0.25초 단위로 잼
STAYS = [
    ('C', 0.00, 25.75),
    ('R', 29.25, 59.75),
    ('C', 61.25, 65.25),
    ('L', 66.25, 79.75),
    ('C', 80.25, VIDEO_LEN),
]

BLINKS = 2             # 서서히 깜빡이는 횟수 (밝아졌다 어두워지기 = 1번)
BLINK_TIME = 3.0       # 깜빡임 전체 시간 (2번이면 1번에 1.5초: 0.75초 밝아지고 0.75초 어두워짐)
BLINK_LOW = 0          # 깜빡일 때 어두워지는 바닥 밝기 %
HOLD_FADE = 0.75       # 깜빡임 뒤 최대 밝기까지 올라가는 시간, 그다음 유지
LEAVE_FADE = 0.5       # 푸빌라가 떠난 줄이 꺼지는 시간
END_FADE = 1.0         # 영상 끝에 꺼지는 시간
TICK = 0.025           # 값 보내는 간격 (서서히 바뀔 때)
# -------------------------------------------------------------------------


def build_cues():
    """(시작 초, 보드 번호, 목표 %, 바뀌는 데 걸리는 초) 목록"""
    cues = [(0.0, b, 0, 0) for b in sorted(set(SCREEN_BOARD.values()))]
    for i, (screen, arrive, leave) in enumerate(STAYS):
        b = SCREEN_BOARD[screen]
        if i == 0:
            cues.append((POMPO_AT, b, MAX, POMPO_FADE))
        else:
            t = arrive
            half = BLINK_TIME / BLINKS / 2
            for _ in range(BLINKS):
                cues.append((t, b, MAX, half))             # 서서히 밝아짐
                cues.append((t + half, b, BLINK_LOW, half))  # 서서히 어두워짐
                t += 2 * half
            cues.append((t, b, MAX, HOLD_FADE))            # 최대로 올라가 유지
        if leave < VIDEO_LEN:
            cues.append((leave, b, 0, LEAVE_FADE))
        else:
            cues.append((VIDEO_LEN - END_FADE, b, 0, END_FADE))
    return sorted(cues, key=lambda c: c[0])


CUES = build_cues()


class Show:
    def __init__(self, send, cues=None):
        self.send = send
        self.cues = cues or CUES
        self._stop = threading.Event()
        self._thread = None
        self.level = {}

    def start(self, offset=0.0, at=None, wait=False):
        """영상 0초 = at(perf_counter 기준, 없으면 지금) - offset"""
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
