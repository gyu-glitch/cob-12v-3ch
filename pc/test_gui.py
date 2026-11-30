"""COB 보드 테스트 GUI

python test_gui.py

- 우노/레오나르도를 USB 로 꽂으면 저절로 찾아서 보드 번호를 보여 줌 (빼면 사라짐)
- 보드마다 밝기 슬라이더, 0/25/50/100 버튼, 깜빡이·서서히 테스트
- 우노는 포트를 열 때 다시 켜져서 처음 2초쯤 '연결 중' 으로 보임
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

import serial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cob import BAUD, arduino_ports, ask, parse, wait_ready  # noqa: E402

TICK_MS = 25          # 슬라이더·효과 보내는 간격


class BoardLink(threading.Thread):
    """보드 하나와 통신. GUI 는 target 만 바꾸고, 이 스레드가 최신 값만 보냄"""

    def __init__(self, port, events):
        super().__init__(daemon=True)
        self.port = port
        self.events = events      # (자기 자신, 종류, 값) 을 GUI 로
        self.target = None
        self.sent = None
        self.alive = True

    def run(self):
        try:
            ser = serial.Serial(self.port, BAUD, timeout=0.3, write_timeout=1)
        except serial.SerialException as e:
            self.events.put((self, 'fail', f'포트 열기 실패: {e}'))
            return
        try:
            time.sleep(0.1)
            info = wait_ready(ser, tries=14)          # 우노 다시 켜지는 시간 포함 약 4초
            if 'id' not in info:
                self.events.put((self, 'fail', '답 없음 (펌웨어 안 올라간 보드?)'))
                return
            self.sent = info.get('level', 0)
            self.events.put((self, 'ready', info))
            while self.alive:
                t = self.target
                if t is not None and t != self.sent:
                    reply = ask(ser, str(t))
                    if not reply:
                        raise serial.SerialException('답 없음')
                    self.sent = t
                    self.events.put((self, 'reply', reply))
                else:
                    time.sleep(0.01)
        except (serial.SerialException, OSError) as e:
            self.events.put((self, 'lost', f'연결 끊김: {e}'))
        finally:
            try:
                ser.close()
            except Exception:
                pass


class BoardPanel(ttk.LabelFrame):
    def __init__(self, master, port, link):
        super().__init__(master, text=f'{port}  연결 중...', padding=10)
        self.port, self.link = port, link
        self.effect = None
        self.level = tk.IntVar(value=0)

        top = ttk.Frame(self)
        top.pack(fill='x')
        self.big = ttk.Label(top, text='0%', font=('Malgun Gothic', 28, 'bold'), width=5)
        self.big.pack(side='left')
        self.scale = ttk.Scale(top, from_=0, to=100, orient='horizontal', length=360,
                               command=self._on_slide)
        self.scale.pack(side='left', fill='x', expand=True, padx=10)

        row = ttk.Frame(self)
        row.pack(fill='x', pady=(8, 0))
        for v in (0, 25, 50, 75, 100):
            ttk.Button(row, text='끄기' if v == 0 else f'{v}%', width=6,
                       command=lambda v=v: self.set_level(v)).pack(side='left', padx=2)
        ttk.Separator(row, orient='vertical').pack(side='left', fill='y', padx=8)
        ttk.Button(row, text='깜빡이', command=self.blink).pack(side='left', padx=2)
        ttk.Button(row, text='서서히 켜고 끄기', command=self.fade).pack(side='left', padx=2)
        ttk.Button(row, text='멈춤', command=lambda: self.set_level(0)).pack(side='left', padx=2)

        self.status = ttk.Label(self, text='보드 다시 켜지는 중 (약 2초)', foreground='#888')
        self.status.pack(anchor='w', pady=(8, 0))
        self._enable(False)

    def _enable(self, on):
        for w in self.winfo_children():
            for c in (w.winfo_children() if isinstance(w, ttk.Frame) else []):
                if isinstance(c, (ttk.Button, ttk.Scale)):
                    c.state(['!disabled'] if on else ['disabled'])

    def ready(self, info):
        bid = info.get('id', 0)
        self.config(text=f'{bid}번 보드  ({self.port})' if bid else f'번호 없는 보드  ({self.port})')
        self._show(info.get('level', 0))
        self.status.config(text='연결됨', foreground='#2a7')
        self._enable(True)

    def reply(self, text):
        self.status.config(text=f'보드 답: {text}', foreground='#2a7')

    def problem(self, text):
        self.stop_effect()
        self.status.config(text=text, foreground='#c33')
        self._enable(False)

    def _show(self, v):
        self.big.config(text=f'{v}%')
        self.scale.set(v)

    def _on_slide(self, val):
        if self.effect is None:            # 효과가 슬라이더를 움직일 때는 무시
            v = int(float(val) + 0.5)
            self.big.config(text=f'{v}%')
            self.link.target = v

    def set_level(self, v):
        self.stop_effect()
        self._show(v)
        self.link.target = v

    def stop_effect(self):
        if self.effect:
            self.after_cancel(self.effect)
            self.effect = None

    def _run(self, values, loop=True):
        self.stop_effect()
        steps = list(values)

        def step(i=0):
            if i >= len(steps):
                if not loop:
                    self.effect = None
                    return
                i = 0
            v = steps[i]
            self.big.config(text=f'{v}%')
            self.scale.set(v)
            self.link.target = v
            self.effect = self.after(TICK_MS, step, i + 1)
        self.effect = 'starting'
        step()

    def blink(self):
        on, off = [100] * 20, [0] * 20          # 0.5초 켜짐 / 0.5초 꺼짐
        self._run(on + off)

    def fade(self):
        up = list(range(0, 101, 1))             # 약 2.5초에 걸쳐 밝게, 다시 어둡게
        self._run(up + up[::-1])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('COB 보드 테스트')
        self.geometry('640x420')
        self.events = queue.Queue()
        self.links, self.panels = {}, {}
        self.retry_after = {}

        head = ttk.Frame(self, padding=(12, 10))
        head.pack(fill='x')
        ttk.Label(head, text='COB 보드 테스트', font=('Malgun Gothic', 14, 'bold')).pack(side='left')
        ttk.Button(head, text='모두 끄기', command=self.all_off).pack(side='right')

        self.waiting = ttk.Label(self, text='보드를 USB 로 꽂으면 여기에 나타납니다...',
                                 font=('Malgun Gothic', 11), foreground='#888', padding=20)
        self.waiting.pack()
        self.body = ttk.Frame(self, padding=(12, 0))
        self.body.pack(fill='both', expand=True)

        self.protocol('WM_DELETE_WINDOW', self.quit_app)
        self.after(100, self.scan)
        self.after(50, self.pump)

    def scan(self):
        now = time.time()
        present = set(arduino_ports())
        for port in present:
            if port not in self.links and now >= self.retry_after.get(port, 0):
                link = BoardLink(port, self.events)
                self.links[port] = link
                panel = BoardPanel(self.body, port, link)
                panel.pack(fill='x', pady=6)
                self.panels[port] = panel
                link.start()
        for port in list(self.links):
            if port not in present:
                self._drop(port)
        self.waiting.pack_forget() if self.panels else self.waiting.pack(before=self.body)
        self.after(1000, self.scan)

    def _drop(self, port, retry_in=0):
        link = self.links.pop(port, None)
        if link:
            link.alive = False
        panel = self.panels.pop(port, None)
        if panel:
            panel.stop_effect()
            panel.destroy()
        self.retry_after[port] = time.time() + retry_in

    def pump(self):
        while True:
            try:
                link, kind, val = self.events.get_nowait()
            except queue.Empty:
                break
            port = link.port
            panel = self.panels.get(port)
            if not panel or panel.link is not link:     # 이미 지운 예전 연결의 소식
                continue
            if kind == 'ready':
                panel.ready(val)
            elif kind == 'reply':
                panel.reply(val)
            else:                                   # fail / lost: 잠깐 보여 주고 다시 시도
                panel.problem(val + '  - 3초 뒤 다시 시도')
                self.after(3000, self._drop, port, 0)
        self.after(50, self.pump)

    def all_off(self):
        for p in self.panels.values():
            p.set_level(0)

    def quit_app(self):
        self.all_off()
        self.after(300, self.destroy)


if __name__ == '__main__':
    App().mainloop()
