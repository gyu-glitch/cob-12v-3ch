"""COB 브릿지 - 보드를 잡고 있다가 체험 시작 트리거가 오면 푸빌라 연출을 튼다

python bridge.py            디스플레이 선택 창을 띄운 뒤 시작
python bridge.py --auto     저장된 선택으로 바로 시작 (자동실행용, 저장된 게 없으면 선택 창)

- 제어할 디스플레이(왼쪽/가운데/오른쪽)를 체크로 고름. 여러 개 가능. 고른 것은 bridge_config.json 에 저장
- 고른 디스플레이의 보드(왼쪽=1번, 가운데=2번, 오른쪽=3번, puvila_show.SCREEN_BOARD)에만 보냄
- 보드는 USB 로 꽂고 빼도 저절로 다시 잡음. 연출 중에 다시 잡히면 지금 밝기로 바로 맞춤
- 한 PC 에 브릿지는 하나만 뜸 (두 번째는 알림 뒤 종료)

서버 트리거: Bridge.trigger(offset) 를 부르면 영상 0초 = 지금 - offset 으로 연출 시작.
             서버와 붙이는 부분은 다음 단계에서 여기에 연결함. 그 전까지는 창의 '체험 시작(테스트)' 버튼으로 확인
"""
import json
import os
import queue
import socket
import sys
import time
import tkinter as tk
from tkinter import messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cob import arduino_ports  # noqa: E402
from puvila_show import SCREEN_BOARD, VIDEO_LEN, Show  # noqa: E402
from test_gui import BoardLink  # noqa: E402

CONFIG = os.path.join(HERE, 'bridge_config.json')
DISPLAYS = [('L', '왼쪽'), ('C', '가운데'), ('R', '오른쪽')]
LOCK_PORT = 47811                     # 한 PC 에 하나만 뜨게 잡아 두는 로컬 포트
FONT = 'Malgun Gothic'


def load_config():
    try:
        with open(CONFIG, encoding='utf-8') as f:
            sel = json.load(f).get('displays', [])
        return [d for d in sel if d in SCREEN_BOARD] or None
    except (OSError, ValueError):
        return None


def save_config(sel):
    with open(CONFIG, 'w', encoding='utf-8') as f:
        json.dump({'displays': sel}, f, ensure_ascii=False, indent=2)


def single_instance():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(('127.0.0.1', LOCK_PORT))
    except OSError:
        return None
    s.listen(1)
    return s


def ask_displays(master, current):
    """체크박스 창. 고른 화면 목록을 돌려줌 (취소면 None)"""
    win = tk.Toplevel(master)
    win.title('제어할 디스플레이')
    win.resizable(False, False)
    win.attributes('-topmost', True)
    result = {'sel': None}
    ttk.Label(win, text='이 PC 가 켤 조명의 디스플레이를 고르세요 (여러 개 가능)',
              font=(FONT, 11), padding=(16, 14, 16, 6)).pack()
    vars_ = {}
    box = ttk.Frame(win, padding=(24, 0))
    box.pack(anchor='w')
    for key, name in DISPLAYS:
        v = tk.BooleanVar(value=key in (current or []))
        vars_[key] = v
        ttk.Checkbutton(box, text=f'{name} 화면  ({SCREEN_BOARD[key]}번 보드)', variable=v).pack(anchor='w', pady=3)
    warn = ttk.Label(win, text='', foreground='#c33', padding=(16, 4))
    warn.pack()

    def ok():
        sel = [k for k, _ in DISPLAYS if vars_[k].get()]
        if not sel:
            warn.config(text='하나 이상 골라 주세요')
            return
        result['sel'] = sel
        win.destroy()

    row = ttk.Frame(win, padding=(16, 4, 16, 14))
    row.pack(fill='x')
    ttk.Button(row, text='확인 - 브릿지 시작', command=ok).pack(side='right')
    ttk.Button(row, text='취소', command=win.destroy).pack(side='right', padx=6)
    win.protocol('WM_DELETE_WINDOW', win.destroy)
    win.grab_set()
    master.wait_window(win)
    return result['sel']


class Bridge(tk.Tk):
    def __init__(self, selected):
        super().__init__()
        self.title('COB 브릿지')
        self.geometry('520x360')
        self.selected = selected
        self.events = queue.Queue()
        self.links = {}                       # 포트 -> BoardLink
        self.ids = {}                         # 포트 -> 보드 번호 (답이 온 것만)
        self.retry_after = {}
        self.show = Show(self.send)
        self.t0 = None
        self._build()
        self.protocol('WM_DELETE_WINDOW', self.quit_app)
        self.after(100, self.scan)
        self.after(50, self.pump)
        self.after(200, self.tick)

    # ---- 화면 -----------------------------------------------------------
    def _build(self):
        head = ttk.Frame(self, padding=(14, 12, 14, 4))
        head.pack(fill='x')
        ttk.Label(head, text='COB 브릿지', font=(FONT, 15, 'bold')).pack(side='left')
        ttk.Button(head, text='디스플레이 바꾸기', command=self.change_displays).pack(side='right')

        self.boards_box = ttk.LabelFrame(self, text='제어할 디스플레이', padding=10)
        self.boards_box.pack(fill='x', padx=14, pady=6)
        self.board_rows = {}
        self._fill_boards()

        st = ttk.LabelFrame(self, text='연출', padding=10)
        st.pack(fill='x', padx=14, pady=6)
        self.state = ttk.Label(st, text='', font=(FONT, 13, 'bold'))
        self.state.pack(anchor='w')
        self.sub = ttk.Label(st, text='', foreground='#666')
        self.sub.pack(anchor='w', pady=(2, 8))
        row = ttk.Frame(st)
        row.pack(fill='x')
        ttk.Button(row, text='체험 시작 (테스트)', command=lambda: self.trigger(0)).pack(side='left')
        ttk.Button(row, text='정지 · 모두 끄기', command=self.stop).pack(side='left', padx=6)

    def _fill_boards(self):
        for w in self.boards_box.winfo_children():
            w.destroy()
        self.board_rows = {}
        for key, name in DISPLAYS:
            if key not in self.selected:
                continue
            b = SCREEN_BOARD[key]
            row = ttk.Frame(self.boards_box)
            row.pack(fill='x', pady=2)
            ttk.Label(row, text=f'{name} ({b}번)', width=12, font=(FONT, 11)).pack(side='left')
            lab = ttk.Label(row, text='', font=(FONT, 11))
            lab.pack(side='left')
            self.board_rows[b] = lab

    def change_displays(self):
        sel = ask_displays(self, self.selected)
        if sel:
            old = {SCREEN_BOARD[k] for k in self.selected}
            self.selected = sel
            save_config(sel)
            for b in old - self.boards():          # 빠진 줄은 끔
                self._set_board(b, 0)
            self._fill_boards()
            self._resync()

    def tick(self):
        found = {}
        for port, bid in self.ids.items():
            found.setdefault(bid, []).append(port)
        for b, lab in self.board_rows.items():
            ports = found.get(b)
            if ports:
                lv = self.show.level.get(b, 0)
                lab.config(text=f'연결됨 {", ".join(ports)}   밝기 {lv}%', foreground='#2a7')
            else:
                lab.config(text='보드 없음 - USB 확인', foreground='#c33')
        if self.show.running():
            t = time.perf_counter() - self.t0
            self.state.config(text=f'연출 중  {t:5.1f}초 / {VIDEO_LEN:.0f}초', foreground='#27a')
            self.sub.config(text='')
        else:
            self.state.config(text='대기 중 - 체험 시작 트리거를 기다림', foreground='#333')
            self.sub.config(text='서버 트리거는 다음 단계에서 연결 예정. 지금은 테스트 버튼으로 확인')
        self.after(200, self.tick)

    # ---- 보드 -----------------------------------------------------------
    def boards(self):
        return {SCREEN_BOARD[k] for k in self.selected}

    def _set_board(self, b, v):
        for port, bid in list(self.ids.items()):     # Show 스레드에서도 불려서 복사본으로 돎
            link = self.links.get(port)
            if bid == b and link:
                link.target = v

    def send(self, b, v):                        # Show 스레드에서 불림
        if b in self.boards():
            self._set_board(b, v)

    def _resync(self):
        for b in self.boards():
            self._set_board(b, self.show.level.get(b, 0))

    def scan(self):
        now = time.time()
        present = set(arduino_ports())
        for port in present:
            if port not in self.links and now >= self.retry_after.get(port, 0):
                link = BoardLink(port, self.events)
                self.links[port] = link
                link.start()
        for port in list(self.links):
            if port not in present:
                self._drop(port)
        self.after(1000, self.scan)

    def _drop(self, port, retry_in=0):
        link = self.links.pop(port, None)
        if link:
            link.alive = False
        self.ids.pop(port, None)
        self.retry_after[port] = time.time() + retry_in

    def pump(self):
        while True:
            try:
                link, kind, val = self.events.get_nowait()
            except queue.Empty:
                break
            port = link.port
            if self.links.get(port) is not link:
                continue
            if kind == 'ready':
                self.ids[port] = val.get('id', 0)
                b = self.ids[port]
                link.target = self.show.level.get(b, 0) if b in self.boards() else 0
            elif kind in ('fail', 'lost'):
                self._drop(port, retry_in=3)
        self.after(50, self.pump)

    # ---- 트리거 ---------------------------------------------------------
    def trigger(self, offset=0.0):
        """체험 시작. offset = 트리거가 늦게 온 초"""
        self.t0 = time.perf_counter() - offset
        self.show.start(offset=offset)

    def stop(self):
        self.show.stop()
        for b in self.boards():
            self._set_board(b, 0)

    def quit_app(self):
        self.stop()
        self.after(400, self.destroy)


def main(argv):
    lock = single_instance()
    if lock is None:
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo('COB 브릿지', '브릿지가 이미 실행 중입니다.\n작업 표시줄에서 창을 찾아 주세요.')
        return
    sel = load_config() if '--auto' in argv else None
    if not sel:
        tmp = tk.Tk()
        tmp.withdraw()
        sel = ask_displays(tmp, load_config() or ['C'])
        tmp.destroy()
        if not sel:
            return
        save_config(sel)
    app = Bridge(sel)
    app.mainloop()
    lock.close()


if __name__ == '__main__':
    main(sys.argv[1:])
