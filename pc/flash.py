"""레오나르도/우노에 펌웨어 올리고 보드 번호까지 저장

필요: Arduino IDE 2 (안에 든 arduino-cli 를 씀) 또는 PATH 의 arduino-cli, pip install pyserial

python flash.py                  꽂힌 보드 보기
python flash.py COM7 1           COM7 에 올리고 1번으로 저장, 확인 (보드 종류는 USB 칩으로 알아서 고름)
python flash.py COM7 1 --relay   릴레이 모듈용으로 올림
python flash.py COM7 1 --uno     우노로 정해서 올림 (--leonardo 도 있음)

보드를 한 대씩 꽂아 가며 1, 2, 3 으로 하면 헷갈리지 않습니다.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import serial
from serial.tools import list_ports

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cob import wait_ready  # noqa: E402

SKETCH = os.path.join(HERE, '..', 'cob_pwm', 'cob_pwm.ino')
FQBN = {'leonardo': 'arduino:avr:leonardo', 'uno': 'arduino:avr:uno'}
CLI_PLACES = [
    r'C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe',
    os.path.expandvars(r'%LOCALAPPDATA%\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe'),
]


def find_cli():
    for p in CLI_PLACES:
        if os.path.exists(p):
            return p
    return shutil.which('arduino-cli')


def board_kind(p):
    """포트 하나를 보고 'leonardo' / 'uno' / None"""
    desc = (p.description or '').lower()
    if p.vid in (0x2341, 0x2A03) and p.pid in (0x8036, 0x0036):            # 레오나르도 펌웨어 / 부트로더
        return 'leonardo'
    if 'leonardo' in desc:
        return 'leonardo'
    if p.vid == 0x1A86 or 'ch340' in desc:                                # CH340 호환 우노
        return 'uno'
    if p.vid in (0x2341, 0x2A03) and p.pid in (0x0043, 0x0001, 0x0243):    # 정품 우노
        return 'uno'
    return None


def boards():
    """[(포트, 종류)]"""
    out = []
    for p in list_ports.comports():
        kind = board_kind(p)
        if kind:
            out.append((p, kind))
    return out


def run(cmd):
    print('>', ' '.join(f'"{c}"' if ' ' in c else c for c in cmd))
    r = subprocess.run(cmd, text=True, encoding='utf-8', errors='replace')
    if r.returncode:
        sys.exit(f'실패 (코드 {r.returncode})')


def prepare_sketch(relay):
    """원본은 그대로 두고 임시 폴더에 복사해 설정만 바꿈"""
    d = os.path.join(tempfile.mkdtemp(), 'cob_pwm')
    os.makedirs(d)
    with open(SKETCH, encoding='utf-8') as f:
        src = f.read()
    src = re.sub(r'#define USE_RELAY \d', f'#define USE_RELAY {1 if relay else 0}', src)
    with open(os.path.join(d, 'cob_pwm.ino'), 'w', encoding='utf-8') as f:
        f.write(src)
    return d


def set_id(port, bid):
    for _ in range(20):          # 올린 뒤 보드가 다시 잡힐 때까지 최대 10초
        try:
            ser = serial.Serial(port, 115200, timeout=0.5)
            break
        except serial.SerialException:
            time.sleep(0.5)
    else:
        sys.exit(f'{port} 가 다시 안 잡힘. 보드를 뺐다 꽂고: python cob.py setid {port} {bid}')
    with ser:
        time.sleep(0.1)
        wait_ready(ser, tries=14)    # 우노는 포트를 열면 다시 켜져서 1~2초 걸림
        ser.reset_input_buffer()
        ser.write(f'id {bid}\n'.encode())
        r1 = ser.readline().decode(errors='replace').strip()
        ser.write(b'?\n')
        r2 = ser.readline().decode(errors='replace').strip()
    print('보드 답:', r1, '/', r2)
    if f'id={bid}' not in r2:
        sys.exit('번호 저장 확인 실패')


def main(argv):
    if not argv:
        ls = boards()
        if not ls:
            print('꽂힌 보드 없음 (USB 선이 충전 전용이 아닌지 확인)')
        for p, kind in ls:
            print(p.device, kind, p.description)
        return
    port, bid = argv[0], int(argv[1])
    if not 1 <= bid <= 9:
        sys.exit('번호는 1~9')
    if '--uno' in argv:
        kind = 'uno'
    elif '--leonardo' in argv:
        kind = 'leonardo'
    else:
        kind = next((k for p, k in boards() if p.device.upper() == port.upper()), None)
        if not kind:
            sys.exit(f'{port} 의 보드 종류를 모름: --uno 또는 --leonardo 를 붙여 주세요')
    cli = find_cli()
    if not cli:
        sys.exit('arduino-cli 없음: Arduino IDE 2 를 설치하거나, IDE 에서 직접 올린 뒤 python cob.py setid 로 번호 저장')
    print(f'{port}: {kind}')
    d = prepare_sketch('--relay' in argv)
    run([cli, 'core', 'install', 'arduino:avr'])
    run([cli, 'compile', '--fqbn', FQBN[kind], d])
    run([cli, 'upload', '--fqbn', FQBN[kind], '-p', port, d])
    time.sleep(2)
    set_id(port, bid)
    print(f'완료: {port} = {bid}번')


if __name__ == '__main__':
    main(sys.argv[1:])
