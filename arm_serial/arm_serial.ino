// miniArm serial driver. One line, 115200:
//   a,b,c,d,e   logical degrees, claw wrist elbow shoulder base
//   -1          leave that servo where it is
//   B           beep (unknown classification)
//
// The claw horn is mirrored, so channel 0 is written as 180 - angle.
// Nothing moves until the first angle line. Servos attach one at a time.

#include <Servo.h>

const uint8_t PINS[5] = {7, 6, 5, 4, 3};
const uint8_t BUZZER = 11;
const int LO[5] = {0, 5, 5, 5, 5};
const int HI[5] = {120, 175, 175, 175, 175};

Servo servos[5];
int currentAngle[5] = {40, 30, 140, 110, 90};
int targetAngle[5] = {40, 30, 140, 110, 90};
bool armed = false;

int clampJoint(int i, int angle) {
  if (angle < LO[i]) return LO[i];
  if (angle > HI[i]) return HI[i];
  return angle;
}

void writeJoint(int i, int logical) {
  int pulse = (i == 0) ? (180 - logical) : logical;
  if (pulse < 0) pulse = 0;
  if (pulse > 180) pulse = 180;
  servos[i].write(pulse);
}

void handleLine(char *line) {
  if (line[0] == 'B' || line[0] == 'b') {
    tone(BUZZER, 880, 180);
    return;
  }
  int vals[5];
  if (sscanf(line, "%d,%d,%d,%d,%d", &vals[0], &vals[1], &vals[2], &vals[3], &vals[4]) != 5) {
    return;
  }
  for (int i = 0; i < 5; i++) {
    if (vals[i] < 0) continue;
    targetAngle[i] = clampJoint(i, vals[i]);
    // A repeated home command matches the stored angle and would otherwise
    // never pulse the servo. Write it once when there is nothing to ease.
    if (currentAngle[i] == targetAngle[i]) writeJoint(i, currentAngle[i]);
  }
  armed = true;
}

void pollSerial() {
  static char buf[48];
  static uint8_t n = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c != '\n') {
      if (n < sizeof(buf) - 1) buf[n++] = c;
      continue;
    }
    buf[n] = 0;
    n = 0;
    if (buf[0]) handleLine(buf);
  }
}

void ease() {
  static unsigned long last = 0;
  unsigned long now = millis();
  if (now - last < 20) return;
  last = now;
  for (int i = 0; i < 5; i++) {
    int err = targetAngle[i] - currentAngle[i];
    if (err == 0) continue;
    int step = err / 10;
    if (step == 0) step = err > 0 ? 1 : -1;
    currentAngle[i] += step;
    writeJoint(i, currentAngle[i]);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(BUZZER, OUTPUT);
  for (int i = 0; i < 5; i++) {
    servos[i].attach(PINS[i]);
    delay(200);
  }
}

void loop() {
  pollSerial();
  if (armed) ease();
}
