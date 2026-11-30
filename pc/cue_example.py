"""3줄을 시간표대로 따로 움직이는 예

CUES 한 줄 = (시작 초, 보드 번호, 목표 밝기 %, 바뀌는 데 걸리는 초)
  걸리는 초 0 = 바로 바뀜, 그 외 = 그 시간 동안 고르게 바뀜(PC 가 25ms 마다 값을 보냄)

python cue_example.py          시간표 한 번 돌리기
python cue_example.py --dry    보드 없이 보낼 값만 화면에 찍기
"""
import sys
import time

CUES = [
    (0.0, 1, 100, 0),     # 0초: 1번 바로 켬
    (1.0, 2, 100, 2.0),   # 1초: 2번 2초 동안 서서히 켬
    (3.0, 3, 60, 0),      # 3초: 3번 바로 60%
    (4.0, 1, 0, 1.0),     # 4초: 1번 1초 동안 끔
    (6.0, 2, 0, 0),       # 6초: 2번 바로 끔
    (6.0, 3, 0, 3.0),     # 6초: 3번 3초 동안 끔
]
TICK = 0.025


def run(send, cues=CUES):
    level = {}                         # 보드 번호 -> 지금 밝기
    active = {}                        # 보드 번호 -> (시작 시각, 시작 값, 목표, 걸리는 초)
    pending = sorted(cues)
    end = max(c[0] + c[3] for c in cues) + TICK
    t0 = time.perf_counter()
    while True:
        t = time.perf_counter() - t0
        while pending and pending[0][0] <= t:
            start, bid, to, dur = pending.pop(0)
            active[bid] = (start, level.get(bid, 0), to, dur)
        for bid, (start, frm, to, dur) in list(active.items()):
            k = 1.0 if dur <= 0 else min(1.0, (t - start) / dur)
            v = round(frm + (to - frm) * k)
            if level.get(bid) != v:
                level[bid] = v
                send(bid, v)
            if k >= 1.0:
                del active[bid]
        if not pending and not active and t >= end:
            break
        time.sleep(TICK)


if __name__ == '__main__':
    if '--dry' in sys.argv:
        t0 = time.perf_counter()
        run(lambda b, v: print(f'{time.perf_counter() - t0:5.2f}s  {b}번 {v}'))
    else:
        from cob import CobBoards
        cob = CobBoards()
        print('찾은 보드:', sorted(cob.boards))
        try:
            run(lambda b, v: cob.set(b, v) if b in cob.boards else None)
        finally:
            cob.close()
