"""COB 브릿지 - 보드를 잡고, 서버의 체험 상태를 듣다가 본편이 시작되면 푸빌라 연출, 평소엔 앰비언트

python bridge.py            디스플레이 선택 창을 띄운 뒤 시작
python bridge.py --auto     저장된 선택으로 바로 시작 (자동실행용, 저장된 게 없으면 선택 창)

- 제어할 디스플레이(왼쪽/가운데/오른쪽)를 체크로 고름. 여러 개 가능. 고른 것은 bridge_config.json 에 저장
- 고른 디스플레이의 보드(왼쪽=1번, 가운데=2번, 오른쪽=3번, puvila_show.SCREEN_BOARD)에만 보냄
- 보드는 USB 로 꽂고 빼도 저절로 다시 잡음. 다시 잡히면 지금 밝기로 바로 맞춤
- 한 PC 에 브릿지는 하나만 뜸

서버 (서버-리스너-연동.md, server_listener.py)
- Firebase 로그인 후 player 문서 하나를 실시간으로 들음
- 정상 + playing + 90초 미만 보고  -> 푸빌라 연출 한 번 (같은 playing 이 반복돼도 다시 안 틀음)
- 그 밖(ready, 오류, 문서 없음, 보고 90초 지남) -> 앰비언트. 연출 중이어도 앰비언트로 전환
- 연출이 끝나면(착지 후 꺼짐) 본편이 계속 재생 중이어도 앰비언트
- ready -> playing 으로 바뀌는 걸 실시간으로 받았으면, 보고 시각(updatedAt)과의 차이만큼 앞당겨 시작
  (3초 넘게 차이 나면 PC 시계가 어긋난 것으로 보고 보정 안 함)
- 통신이 잠깐 끊겨 재연결하는 동안은 마지막으로 확인된 상태를 유지 (90초 넘으면 앰비언트)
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
from puvila_show import AMBIENT_FADE, SCREEN_BOARD, SHOW_LEN, Show, ambient_level  # noqa: E402
from test_gui import BoardLink  # noqa: E402

try:
    import server_listener as srv
except ImportError as e:                  # 패키지가 없으면 서버 없이 (테스트 버튼만) 동작
    srv = None
    SRV_ERROR = str(e)

CONFIG = os.path.join(HERE, 'bridge_config.json')
DISPLAYS = [('L', '왼쪽'), ('C', '가운데'), ('R', '오른쪽')]
LOCK_PORT = 47811                     # 한 PC 에 하나만 뜨게 잡아 두는 로컬 포트
CATCHUP_MAX = 3.0                     # 서버 보고 지연을 앞당겨 맞출 최대 초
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
    win.grab_set()
    master.wait_window(win)
    return result['sel']


def ask_login(master, email=''):
    """서버 로그인 창 -> (이메일, 비밀번호, 기억 여부) 또는 None"""
    win = tk.Toplevel(master)
    win.title('서버 로그인')
    win.resizable(False, False)
    win.attributes('-topmost', True)
    result = {'v': None}
    f = ttk.Frame(win, padding=16)
    f.pack()
    ttk.Label(f, text='운영 담당자가 전달한 Firebase 계정', font=(FONT, 11)).grid(row=0, column=0, columnspan=2, sticky='w')
    ttk.Label(f, text='이메일').grid(row=1, column=0, sticky='w', pady=(10, 2))
    e = ttk.Entry(f, width=34)
    e.insert(0, email)
    e.grid(row=1, column=1, pady=(10, 2))
    ttk.Label(f, text='비밀번호').grid(row=2, column=0, sticky='w', pady=2)
    p = ttk.Entry(f, width=34, show='•')
    p.grid(row=2, column=1, pady=2)
    remember = tk.BooleanVar(value=True)
    ttk.Checkbutton(f, text='이 PC 에서 자동 로그인 (자동실행용)', variable=remember).grid(
        row=3, column=0, columnspan=2, sticky='w', pady=(10, 0))
    ttk.Label(f, text='비밀번호는 저장하지 않고, 로그인 갱신 토큰만 Windows 자격 증명 관리자에 둡니다.',
              foreground='#777').grid(row=4, column=0, columnspan=2, sticky='w')
    warn = ttk.Label(f, text='', foreground='#c33')
    warn.grid(row=5, column=0, columnspan=2, sticky='w')

    def ok(_=None):
        if not e.get().strip() or not p.get():
            warn.config(text='이메일과 비밀번호를 넣어 주세요')
            return
        result['v'] = (e.get().strip(), p.get(), remember.get())
        p.delete(0, 'end')
        win.destroy()

    row = ttk.Frame(f)
    row.grid(row=6, column=0, columnspan=2, sticky='e', pady=(10, 0))
    ttk.Button(row, text='취소', command=win.destroy).pack(side='right')
    ttk.Button(row, text='로그인', command=ok).pack(side='right', padx=6)
    win.bind('<Return>', ok)
    (p if email else e).focus_set()
    win.grab_set()
    master.wait_window(win)
    return result['v']


class Bridge(tk.Tk):
    def __init__(self, selected):
        super().__init__()
        self.title('COB 브릿지')
        self.geometry('560x470')
        self.selected = selected
        self.events = queue.Queue()
        self.links = {}                       # 포트 -> BoardLink
        self.ids = {}                         # 포트 -> 보드 번호 (답이 온 것만)
        self.retry_after = {}
        self.out = {}                         # 보드 -> 지금 내보내는 밝기
        self.show = Show(self.send)
        self.mode = 'ambient'                 # 'ambient' | 'show' | 'off'
        self.blend = None                     # (시작 시각, {보드: 시작 밝기}) 앰비언트로 넘어가는 중
        self.t0 = None
        # 서버
        self.server = srv.PlayerListener(self._server_event, self._server_token) if srv else None
        self.server_q = queue.Queue()
        self.server_row = None
        self.server_msg = '로그인 전' if srv else f'서버 패키지 없음 ({SRV_ERROR})'
        self.server_email = ''
        self.remember = False
        self.lane = None                      # 마지막으로 적용한 서버 판정
        self.live_ready = False               # 실시간으로 ready 를 본 뒤인가 (지연 보정에 씀)
        self._build()
        self.protocol('WM_DELETE_WINDOW', self.quit_app)
        self.after(100, self.scan)
        self.after(50, self.pump)
        self.after(50, self.light_loop)
        self.after(200, self.tick)
        self.after(300, self.server_autologin)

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

        sv = ttk.LabelFrame(self, text='서버 (체험 상태)', padding=10)
        sv.pack(fill='x', padx=14, pady=6)
        self.server_lab = ttk.Label(sv, text='', font=(FONT, 11, 'bold'))
        self.server_lab.pack(anchor='w')
        self.server_sub = ttk.Label(sv, text='', foreground='#666')
        self.server_sub.pack(anchor='w', pady=(2, 6))
        row = ttk.Frame(sv)
        row.pack(fill='x')
        self.login_btn = ttk.Button(row, text='서버 로그인', command=self.server_login)
        self.login_btn.pack(side='left')
        ttk.Button(row, text='로그아웃 · 자동 로그인 지우기', command=self.server_logout).pack(side='left', padx=6)

        st = ttk.LabelFrame(self, text='조명', padding=10)
        st.pack(fill='x', padx=14, pady=6)
        self.state = ttk.Label(st, text='', font=(FONT, 13, 'bold'))
        self.state.pack(anchor='w')
        row = ttk.Frame(st)
        row.pack(fill='x', pady=(8, 0))
        ttk.Button(row, text='체험 시작 (테스트)', command=lambda: self.start_show(0)).pack(side='left')
        ttk.Button(row, text='앰비언트로', command=self.to_ambient).pack(side='left', padx=6)
        ttk.Button(row, text='모두 끄기', command=self.all_off).pack(side='left')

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
            old = self.boards()
            self.selected = sel
            save_config(sel)
            for b in old - self.boards():          # 빠진 줄은 끔
                self._set_board(b, 0)
            self._fill_boards()
            for b in self.boards():
                self._set_board(b, self.out.get(b, 0))

    def tick(self):
        found = {}
        for port, bid in list(self.ids.items()):
            found.setdefault(bid, []).append(port)
        for b, lab in self.board_rows.items():
            ports = found.get(b)
            if ports:
                lab.config(text=f'연결됨 {", ".join(ports)}   밝기 {self.out.get(b, 0)}%', foreground='#2a7')
            else:
                lab.config(text='보드 없음 - USB 확인', foreground='#c33')
        # 연출이 끝났으면 앰비언트로
        if self.mode == 'show' and not self.show.running():
            self._begin_ambient()
        if self.mode == 'show':
            t = time.perf_counter() - self.t0
            self.state.config(text=f'푸빌라 연출 중  {t:5.1f}초 / {SHOW_LEN:.0f}초', foreground='#27a')
        elif self.mode == 'off':
            self.state.config(text='꺼짐 (수동)', foreground='#c33')
        else:
            self.state.config(text='앰비언트 (체험 대기)', foreground='#333')
        self.server_sync()
        self.after(200, self.tick)

    # ---- 조명 -----------------------------------------------------------
    def boards(self):
        return {SCREEN_BOARD[k] for k in self.selected}

    def _set_board(self, b, v):
        for port, bid in list(self.ids.items()):     # Show 스레드에서도 불려서 복사본으로 돎
            link = self.links.get(port)
            if bid == b and link:
                link.target = v

    def send(self, b, v):                        # Show 스레드에서 불림
        if b in self.boards():
            self.out[b] = v
            self._set_board(b, v)

    def start_show(self, offset=0.0):
        self.show.level = {b: self.out.get(b, 0) for b in SCREEN_BOARD.values()}   # 지금 밝기에서 디밍 시작
        self.blend = None
        self.mode = 'show'
        self.t0 = time.perf_counter() - offset
        self.show.start(offset=offset)

    def _begin_ambient(self):
        self.show.stop(off=False)
        self.blend = (time.time(), {b: self.out.get(b, 0) for b in self.boards()})
        self.mode = 'ambient'

    def to_ambient(self):
        self._begin_ambient()

    def all_off(self):
        self.show.stop(off=False)
        self.mode = 'off'
        for b in self.boards():
            self.send(b, 0)

    def light_loop(self):
        if self.mode == 'ambient':
            now = time.time()
            k = 1.0
            if self.blend:
                k = min(1.0, (now - self.blend[0]) / AMBIENT_FADE)
            for b in self.boards():
                v = ambient_level(b, now)
                if self.blend and k < 1.0:
                    v = round(self.blend[1].get(b, 0) * (1 - k) + v * k)
                self.send(b, v)
            if self.blend and k >= 1.0:
                self.blend = None
        self.after(50, self.light_loop)

    # ---- 보드 -----------------------------------------------------------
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
                self.ids[port] = b = val.get('id', 0)
                link.target = self.out.get(b, 0) if b in self.boards() else 0
            elif kind in ('fail', 'lost'):
                self._drop(port, retry_in=3)
        self.after(50, self.pump)

    # ---- 서버 -----------------------------------------------------------
    def _server_event(self, row, message):        # 리스너 스레드
        self.server_q.put(('event', row, message))

    def _server_token(self, refresh):             # 리스너 스레드
        self.server_q.put(('token', refresh, None))

    def server_autologin(self):
        if not self.server:
            return
        saved = srv.saved_login()
        if saved:
            self.server_email, refresh = saved
            self.remember = True
            self.server_msg = '자동 로그인 중'
            self.server.start(email=self.server_email, refresh=refresh)
        else:
            self.server_login()

    def server_login(self):
        if not self.server:
            messagebox.showwarning('COB 브릿지', self.server_msg)
            return
        got = ask_login(self, self.server_email)
        if not got:
            return
        self.server_email, password, self.remember = got
        if not self.remember:
            srv.forget_login()
        self.server_row = None
        self.server_msg = '로그인 중'
        self.server.start(email=self.server_email, password=password)

    def server_logout(self):
        if self.server:
            self.server.stop()
            srv.forget_login()
        self.server_row, self.lane, self.live_ready = None, None, False
        self.server_msg = '로그아웃됨 (자동 로그인 지움)'

    def server_sync(self):
        while True:
            try:
                kind, a, b = self.server_q.get_nowait()
            except queue.Empty:
                break
            if kind == 'token':
                if self.remember:
                    try:
                        srv.save_login(self.server_email, a)
                    except OSError:
                        self.server_msg = '자동 로그인 저장 실패'
            elif b:                               # 연결 상태 알림: 마지막 확인 상태는 그대로 둠
                if b.startswith('REJECTED:'):
                    self.server_row, self.live_ready = None, False
                    self.server_msg = b[len('REJECTED:'):]
                    srv.forget_login()
                else:
                    self.server_msg = b
            else:                                 # 서버가 확인한 보고
                self.server_row = a
                self.server_msg = ''
        if not self.server:
            self.server_lab.config(text='서버 끔', foreground='#c33')
            self.server_sub.config(text=self.server_msg)
            return
        lane, label = srv.lighting_state(self.server_row, time.time())
        self.server_lab.config(text=('본편 재생 중' if lane == 'highlight' else label),
                               foreground='#27a' if lane == 'highlight' else '#333')
        upd = self.server_row[2] if self.server_row else None
        when = f' · 마지막 보고 {time.time() - upd:.0f}초 전' if upd else ''
        self.server_sub.config(text=(self.server_msg or '실시간 수신 중') + when +
                               (f' · {self.server_email}' if self.server_email else ''))
        if lane != self.lane:
            if lane == 'highlight':
                offset = 0.0
                if self.live_ready and upd:       # ready -> playing 을 실시간으로 받음: 보고 지연만큼 앞당김
                    lag = time.time() - upd
                    offset = lag if 0 <= lag <= CATCHUP_MAX else 0.0   # 너무 크면 PC 시계 어긋남으로 보고 무시
                    self.server_msg = f'보고 지연 {lag:.1f}초' + ('' if offset else ' (보정 안 함 - PC 시간 동기화 확인)')
                self.start_show(offset)
            elif self.mode == 'show':
                self._begin_ambient()
            self.lane = lane
        self.live_ready = bool(self.server_row and self.server_row[1] == 'ready' and lane == 'ambient')

    def quit_app(self):
        if self.server:
            self.server.stop()
        self.all_off()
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
    Bridge(sel).mainloop()
    lock.close()


if __name__ == '__main__':
    main(sys.argv[1:])
