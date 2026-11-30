// 12V COB 줄(LMCOB500D) 1줄 제어 - 아두이노 레오나르도 1대 = 모듈 1개 = COB 1줄
// 1순위: LR7843 모스펫 모듈 (밝기 조절)   -> USE_RELAY 0
// 2순위: 릴레이 모듈 (켜기/끄기만)        -> USE_RELAY 1
// 보드 핀 9 -> 모듈 PWM, 보드 GND -> 모듈 GND
//
// USB 시리얼 115200, 명령은 한 줄씩 (끝에 \n)
//   0~100     밝기(%) 바로 바꿈           -> 답: ok id=1 level=50
//   ?         지금 상태 묻기               -> 답: id=1 level=50
//   id 1~9    이 보드 번호 저장(전원 꺼도 남음) -> 답: ok id=2 level=0
// 켜질 때는 항상 0(꺼짐)
// 릴레이일 때는 0 = 끔, 1~100 = 켬

#include <EEPROM.h>

#define USE_RELAY 0          // 릴레이로 바꿀 때 1
#define RELAY_ACTIVE_LOW 1   // 릴레이 모듈이 IN 을 LOW 로 줄 때 붙는 종류면 1 (흔한 파란 릴레이 모듈)

const int PIN_OUT = 9;       // 약 490Hz PWM
const int EE_ID = 0;         // EEPROM 0번 칸에 보드 번호

int level = 0;  // 0~100 %
int boardId = 0;

void apply() {
#if USE_RELAY
  bool on = level > 0;
  digitalWrite(PIN_OUT, (on != RELAY_ACTIVE_LOW) ? HIGH : LOW);
#else
  analogWrite(PIN_OUT, map(level, 0, 100, 0, 255));
#endif
}

void report(bool ok) {
  if (ok) Serial.print("ok ");
  Serial.print("id=");
  Serial.print(boardId);
  Serial.print(" level=");
  Serial.println(level);
}

void setup() {
#if USE_RELAY && RELAY_ACTIVE_LOW
  digitalWrite(PIN_OUT, HIGH);  // 핀을 출력으로 바꾸는 순간 릴레이가 붙지 않게
#endif
  pinMode(PIN_OUT, OUTPUT);
  apply();  // 켜질 때 꺼진 상태
  int v = EEPROM.read(EE_ID);
  boardId = (v >= 1 && v <= 9) ? v : 0;  // 0 = 아직 번호 안 정함
  Serial.begin(115200);
}

void loop() {
  if (!Serial.available()) return;
  String s = Serial.readStringUntil('\n');
  s.trim();
  if (!s.length()) return;

  if (s == "?") {
    report(false);
  } else if (s.startsWith("id")) {
    int v = s.substring(2).toInt();
    if (v >= 1 && v <= 9) {
      boardId = v;
      EEPROM.update(EE_ID, v);
      report(true);
    } else {
      Serial.println("err id 1~9");
    }
  } else if (isDigit(s[0])) {
    level = constrain(s.toInt(), 0, 100);
    apply();
    report(true);
  } else {
    Serial.println("err 0~100 / ? / id N");
  }
}
