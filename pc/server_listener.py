"""위시가든 메인 재생기 보고(player 문서) 리스너 - TreeLightShow 의 player_listener.py 를 Qt 없이 옮김

서버-리스너-연동.md 기준
  - Firebase 이메일·비밀번호 로그인(REST) -> ID 토큰
  - Firestore Listen(gRPC) 으로 문서 main-interaction/status/main-system/player 한 건만 구독, 읽기만 함
  - 판정: 정상 + playing + 90초 미만 보고 = highlight, 그 밖은 모두 ambient (lighting_state)

자동실행에서 다시 로그인할 수 있게, 원하면 '갱신 토큰'만 Windows 자격 증명 관리자에 기억함.
비밀번호는 어디에도 저장하지 않음. 파일에도 저장하지 않음.
"""
import ctypes
import threading
import time
from ctypes import wintypes

import grpc
import requests
from google.cloud.firestore_v1.types import ListenRequest, ListenResponse, TargetChange

PROJECT = "puvilla-wish-garden"
CONFIG = "https://puvilla-wish-garden.web.app/__/firebase/init.json"
DOCUMENT = "main-interaction/status/main-system/player"
STALE = 90
CRED_TARGET = "COB_Bridge/puvilla-wish-garden"


def lighting_state(row, now):
    """row = (status, play, updatedAt 초) 또는 None -> ('highlight'|'ambient', 설명)"""
    if not row:
        return "ambient", "보고 대기"
    status, play, updated = row
    if updated is None or not 0 <= now - updated < STALE:
        return "ambient", "보고 시각 확인 필요"
    if status == "stable" and play == "playing":
        return "highlight", "본편 재생 중"
    if status == "stable" and play == "ready":
        return "ambient", "재생 대기"
    return "ambient", "재생기 상태 확인 필요"


class Rejected(Exception):
    pass


def auth_post(url, key, **body):
    response = requests.post(url, params={"key": key}, timeout=12, **body)
    if response.status_code in (400, 401, 403):
        raise Rejected("로그인 정보 또는 계정 권한을 확인하세요")
    response.raise_for_status()
    return response.json()


def listen(channel, database, token, stopped, report, lifetime):
    """문서 하나 구독. INITIAL/CURRENT 에서 문서가 없으면 빈 상태(None)를 보냄"""
    name = database + "/documents/" + DOCUMENT
    done = threading.Event()

    def requests_iter():
        yield ListenRequest(database=database, add_target={
            "target_id": 1, "documents": {"documents": [name]}})
        done.wait()

    stream = channel.stream_stream("/google.firestore.v1.Firestore/Listen",
                                   request_serializer=ListenRequest.serialize,
                                   response_deserializer=ListenResponse.deserialize)
    call = stream(requests_iter(), metadata=(("authorization", "Bearer " + token),
                                             ("google-cloud-resource-prefix", database)),
                  timeout=lifetime)
    current, row = False, None
    try:
        for event in call:
            if stopped.is_set():
                return
            kind = ListenResponse.pb(event).WhichOneof("response_type")
            if kind == "document_change":
                fields = event.document_change.document.fields
                timestamp = fields.get("updatedAt")
                updated = timestamp.timestamp_value if timestamp else None
                row = (fields["status"].string_value if "status" in fields else None,
                       fields["play"].string_value if "play" in fields else None,
                       updated.timestamp() if updated else None)
            elif kind in ("document_delete", "document_remove"):
                row = None
            elif kind == "target_change":
                tc = event.target_change
                change = tc.target_change_type
                if change == TargetChange.TargetChangeType.REMOVE:
                    if tc.cause.code in (7, 16):
                        raise Rejected("Firestore 읽기 권한 또는 로그인 상태를 확인하세요")
                    raise ConnectionError("listen target removed")
                if change == TargetChange.TargetChangeType.RESET:
                    current, row = False, None
                    report(None)
                    continue
                if change != TargetChange.TargetChangeType.CURRENT:
                    continue
                current = True
            else:
                continue
            if current:                   # 서버가 확인한 상태만 씀
                report(row)
    finally:
        done.set()
        call.cancel()


class PlayerListener:
    """on_change(row, message) 는 리스너 스레드에서 불림. on_token(refresh) 는 갱신 토큰이 바뀔 때"""

    def __init__(self, on_change, on_token=None):
        self.on_change = on_change
        self.on_token = on_token
        self.generation = 0
        self.stopped = threading.Event()
        self.channel = None
        self.guard = threading.Lock()

    def stop(self):
        with self.guard:
            self.generation += 1
            self.stopped.set()
            if self.channel is not None:
                self.channel.close()
                self.channel = None

    def start(self, email=None, password=None, refresh=None):
        """이메일·비밀번호로, 또는 기억해 둔 갱신 토큰으로 시작"""
        self.stop()
        self.stopped = threading.Event()
        args = (self.generation, self.stopped, email, password, refresh)
        threading.Thread(target=self._run, args=args, daemon=True).start()

    def _run(self, version, stopped, email, password, refresh):
        key = token = None
        renew_at = 0
        delay = 1
        database = f"projects/{PROJECT}/databases/(default)"

        def notify(row, message=""):
            if not stopped.is_set() and version == self.generation:
                self.on_change(row, message)

        def received(row):
            nonlocal delay
            delay = 1
            notify(row)

        while not stopped.is_set():
            channel = None
            try:
                if not key:
                    response = requests.get(CONFIG, timeout=12)
                    response.raise_for_status()
                    config = response.json()
                    if config["projectId"] != PROJECT:
                        raise Rejected("Firebase 프로젝트를 확인하세요")
                    key = config["apiKey"]
                if not refresh:
                    if not password:
                        raise Rejected("로그인이 필요합니다")
                    data = auth_post("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
                                     key, json={"email": email, "password": password, "returnSecureToken": True})
                    token, refresh = data["idToken"], data["refreshToken"]
                    password = ""
                    renew_at = time.monotonic() + int(data["expiresIn"]) - 120
                    if self.on_token:
                        self.on_token(refresh)
                elif not token or time.monotonic() >= renew_at:
                    data = auth_post("https://securetoken.googleapis.com/v1/token", key,
                                     data={"grant_type": "refresh_token", "refresh_token": refresh})
                    old = refresh
                    token, refresh = data["id_token"], data["refresh_token"]
                    renew_at = time.monotonic() + int(data["expires_in"]) - 120
                    if self.on_token and refresh != old:
                        self.on_token(refresh)
                with self.guard:
                    if stopped.is_set():
                        return
                    channel = grpc.secure_channel("firestore.googleapis.com:443", grpc.ssl_channel_credentials())
                    self.channel = channel
                notify(None, "서버 연결됨 · 상태 받는 중")
                listen(channel, database, token, stopped, received, max(1, renew_at - time.monotonic()))
            except Rejected as exc:
                notify(None, "REJECTED:" + str(exc))
                return
            except grpc.RpcError as exc:
                if stopped.is_set():
                    return
                if exc.code() == grpc.StatusCode.PERMISSION_DENIED:
                    notify(None, "REJECTED:권한 없음 · 등록된 현장 계정을 확인하세요")
                    return
                if time.monotonic() >= renew_at:
                    continue
                if exc.code() == grpc.StatusCode.UNAUTHENTICATED:
                    renew_at = 0
            except (requests.RequestException, ValueError, KeyError, ConnectionError):
                pass
            finally:
                with self.guard:
                    if self.channel is channel:
                        self.channel = None
                if channel:
                    channel.close()
            notify(None, "서버 재연결 중")
            stopped.wait(delay)
            delay = min(30, delay * 2)


# ---- Windows 자격 증명 관리자 (갱신 토큰만) --------------------------------
class _CREDENTIAL(ctypes.Structure):
    _fields_ = [('Flags', wintypes.DWORD), ('Type', wintypes.DWORD), ('TargetName', wintypes.LPWSTR),
                ('Comment', wintypes.LPWSTR), ('LastWritten', wintypes.FILETIME),
                ('CredentialBlobSize', wintypes.DWORD), ('CredentialBlob', ctypes.POINTER(ctypes.c_ubyte)),
                ('Persist', wintypes.DWORD), ('AttributeCount', wintypes.DWORD), ('Attributes', ctypes.c_void_p),
                ('TargetAlias', wintypes.LPWSTR), ('UserName', wintypes.LPWSTR)]


def _advapi():
    return ctypes.WinDLL('advapi32', use_last_error=True)


def saved_login():
    """(이메일, 갱신 토큰) 또는 None"""
    try:
        api = _advapi()
        p = ctypes.POINTER(_CREDENTIAL)()
        if not api.CredReadW(CRED_TARGET, 1, 0, ctypes.byref(p)):
            return None
        try:
            c = p.contents
            secret = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode('utf-8')
            return c.UserName, secret
        finally:
            api.CredFree(p)
    except OSError:
        return None


def save_login(email, refresh):
    api = _advapi()
    blob = refresh.encode('utf-8')
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    c = _CREDENTIAL()
    c.Type = 1                            # CRED_TYPE_GENERIC
    c.TargetName = CRED_TARGET
    c.CredentialBlobSize = len(blob)
    c.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    c.Persist = 2                         # CRED_PERSIST_LOCAL_MACHINE (이 사용자, 이 PC)
    c.UserName = email
    if not api.CredWriteW(ctypes.byref(c), 0):
        raise OSError(ctypes.get_last_error(), '자격 증명 저장 실패')


def forget_login():
    try:
        _advapi().CredDeleteW(CRED_TARGET, 1, 0)
    except OSError:
        pass
