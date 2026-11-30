"""12V COB 3줄 제어 (PC 쪽) - 레오나르도 3대를 보드 번호로 찾아 밝기를 보냄

필요: pip install pyserial

명령줄
  python cob.py list          연결된 보드와 번호 보기
  python cob.py 1 80          1번 줄 80%
  python cob.py all 0         모두 끄기
  python cob.py setid COM7 2  COM7 보드를 2번으로 저장 (처음 한 번)

다른 프로그램에서
  from cob import CobBoards
  cob = CobBoards()           # 번호로 보드 찾기
  cob.set(1, 80)              # 1번 줄 80%
  cob.set_all(0)
  cob.close()
"""
import sys
import time

import serial
from serial.tools import list_ports

BAUD = 115200
ARDUINO_VIDS = {0x2341, 0x2A03, 0x1B4F, 0x1A86}   # 아두이노 정품·호환 레오나르도, CH340 우노


def arduino_ports():
    out = []
    for p in list_ports.comports():
        desc = f"{p.description} {p.manufacturer or ''}".lower()
        if p.vid in ARDUINO_VIDS or 'leonardo' in desc or 'arduino' in desc or 'ch340' in desc:
            out.append(p.device)
    return out


def ask(ser, line):
    """한 줄 보내고 답 한 줄 받기"""
    ser.reset_input_buffer()
    ser.write((line + '\n').encode())
    return ser.readline().decode(errors='replace').strip()


def wait_ready(ser, tries=8):
    """'?' 를 답이 올 때까지 보냄. 우노는 포트를 열면 다시 켜져서 1~2초 걸림"""
    for _ in range(tries):
        info = parse(ask(ser, '?'))
        if 'id' in info:
            return info
    return {}


def parse(reply):
    """'ok id=1 level=50' -> {'id': 1, 'level': 50}"""
    d = {}
    for part in reply.split():
        if '=' in part:
            k, v = part.split('=', 1)
            try:
                d[k] = int(v)
            except ValueError:
                pass
    return d


class CobBoards:
    def __init__(self, ports=None, timeout=0.5):
        self.boards = {}          # 번호 -> serial
        self.unnumbered = []      # 번호 안 정한 보드의 포트
        for port in ports or arduino_ports():
            try:
                ser = serial.Serial(port, BAUD, timeout=timeout)
            except serial.SerialException:
                continue
            time.sleep(0.1)
            info = wait_ready(ser)
            bid = info.get('id')
            if bid:
                self.boards[bid] = ser
            else:
                if bid == 0:
                    self.unnumbered.append(port)
                ser.close()

    def set(self, bid, level):
        ser = self.boards.get(bid)
        if ser is None:
            raise KeyError(f'{bid}번 보드 없음 (찾은 보드: {sorted(self.boards)})')
        return ask(ser, str(max(0, min(100, int(level)))))

    def set_all(self, level):
        return {bid: self.set(bid, level) for bid in sorted(self.boards)}

    def close(self):
        for ser in self.boards.values():
            ser.close()
        self.boards = {}


def main(argv):
    if not argv or argv[0] == 'list':
        cob = CobBoards()
        for bid, ser in sorted(cob.boards.items()):
            print(f'{bid}번  {ser.port}  {ask(ser, "?")}')
        for port in cob.unnumbered:
            print(f'번호 없음  {port}  -> python cob.py setid {port} 번호')
        if not cob.boards and not cob.unnumbered:
            print('보드를 못 찾음 (USB·드라이버 확인)')
        cob.close()
    elif argv[0] == 'setid' and len(argv) == 3:
        with serial.Serial(argv[1], BAUD, timeout=0.5) as ser:
            time.sleep(0.1)
            wait_ready(ser)
            print(ask(ser, f'id {int(argv[2])}'))
    elif len(argv) == 2:
        cob = CobBoards()
        if argv[0] == 'all':
            for bid, r in cob.set_all(argv[1]).items():
                print(f'{bid}번  {r}')
        else:
            print(cob.set(int(argv[0]), argv[1]))
        cob.close()
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
