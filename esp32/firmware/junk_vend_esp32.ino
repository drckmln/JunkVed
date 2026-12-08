// JunkVend ESP32 - newline-delimited JSON/USB serial, 115200 baud.
// Libraries: ArduinoJson, HX711 (Bogdan Necula), ESP32Servo.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <HX711.h>
#include <ESP32Servo.h>
#include <math.h>

constexpr int HX_DOUT = 4, HX_CLK = 5, IR_PIN = 14;
constexpr int TRIG_PIN = 25, ECHO_PIN = 26, SERVO_PIN = 18;
constexpr int SERVO_NEUTRAL = 90, SERVO_ACCEPT = 135, SERVO_REJECT = 45;

// Fill in the measured signed counts/gram before live use (see README).
constexpr float COUNTS_PER_GRAM = 0.0f;
// Verify this optional L298N wiring and mechanical travel before enabling.
constexpr bool FEEDER_ENABLED = false;
constexpr int FEED_ENABLE = 27, FEED_IN1 = 32, FEED_IN2 = 33;

HX711 scale;
Servo gate;
bool tared = false;

bool cradleOccupied() {
  return digitalRead(IR_PIN) == LOW;
}

bool averageRaw(long &raw) {
  int64_t total = 0;
  for (int i = 0; i < 5; ++i) {
    if (!scale.wait_ready_timeout(250)) return false;
    total += scale.read();
  }
  raw = total / 5;
  return true;
}

bool readEcho(float &cm) {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  unsigned long duration = pulseIn(ECHO_PIN, HIGH, 30000);
  if (!duration) return false;
  cm = duration * 0.01715f;
  return true;
}

bool distanceCm(float &cm) {
  float a, b, c;
  if (!readEcho(a)) return false;
  delay(65);
  if (!readEcho(b)) return false;
  delay(65);
  if (!readEcho(c)) return false;
  cm = a + b + c - min(a, min(b, c)) - max(a, max(b, c));
  return true;
}

void handleCommand(const char *line) {
  JsonDocument request;
  if (deserializeJson(request, line)) return;
  const char *id = request["id"] | "";
  if (!*id) return;
  String command(request["cmd"] | "");
  JsonDocument reply;
  reply["id"] = id;
  const char *error = nullptr;

  if (command == "PING") {
    reply["event"] = "PONG";
    reply["protocol"] = 1;
    reply["calibrated"] = COUNTS_PER_GRAM != 0.0f;
    reply["feeder"] = FEEDER_ENABLED;
  } else if (command == "READ_IR") {
    reply["event"] = "IR_STATE";
    reply["present"] = cradleOccupied();
  } else if (command == "READ_RAW" || command == "TARE_LOADCELL" || command == "READ_WEIGHT") {
    long raw = 0;
    if (command == "TARE_LOADCELL" && cradleOccupied()) {
      error = "Clear the cradle before taring";
    } else if (command == "READ_WEIGHT" && (!tared || COUNTS_PER_GRAM == 0.0f)) {
      error = "Scale must be calibrated and tared first";
    } else if (command == "READ_WEIGHT" && !cradleOccupied()) {
      error = "Cradle is empty";
    } else if (!averageRaw(raw)) {
      error = "HX711 not ready";
    } else if (command == "READ_RAW") {
      reply["event"] = "RAW_READING";
      reply["counts"] = raw;
    } else if (command == "TARE_LOADCELL") {
      if (cradleOccupied()) {
        error = "Cradle became occupied during tare";
      } else {
        scale.set_offset(raw);
        tared = true;
        reply["event"] = "TARE_COMPLETE";
      }
    } else if (!cradleOccupied()) {
      error = "Bottle moved during weighing";
    } else {
      reply["event"] = "WEIGHT_READING";
      reply["weight_g"] = (raw - scale.get_offset()) / COUNTS_PER_GRAM;
    }
  } else if (command == "READ_ULTRASONIC") {
    float cm = 0;
    if (!distanceCm(cm)) {
      error = "Ultrasonic echo timed out";
    } else {
      reply["event"] = "BIN_LEVEL";
      reply["distance_cm"] = cm;
    }
  } else if (command == "SORT") {
    String action(request["action"] | "");
    if (action != "ACCEPT" && action != "REJECT") {
      error = "Invalid sort direction";
    } else if (!cradleOccupied()) {
      error = "No bottle in cradle";
    } else if (!gate.attached()) {
      error = "Servo is not attached";
    } else {
      gate.write(action == "ACCEPT" ? SERVO_ACCEPT : SERVO_REJECT);
      delay(1000);
      gate.write(SERVO_NEUTRAL);
      reply["event"] = "SORT_DONE";
    }
  } else if (command == "FEED") {
    int duration = request["duration_ms"] | 0;
    if (!FEEDER_ENABLED || !tared || duration < 100 || duration > 1500) {
      error = "Feeder disabled, scale not tared, or pulse out of range";
    } else if (cradleOccupied()) {
      error = "Feeder interlock: cradle occupied";
    } else {
      const unsigned long started = millis();
      digitalWrite(FEED_ENABLE, HIGH);
      while (millis() - started < (unsigned long)duration && !cradleOccupied()) delay(5);
      digitalWrite(FEED_ENABLE, LOW);
      reply["event"] = "FEED_DONE";
      reply["present"] = cradleOccupied();
    }
  } else {
    error = "Unknown command";
  }

  if (error) {
    reply["event"] = "ERROR";
    reply["msg"] = error;
  }
  serializeJson(reply, Serial);
  Serial.println();
}

void setup() {
  if (FEEDER_ENABLED) {
    digitalWrite(FEED_ENABLE, LOW);
    pinMode(FEED_ENABLE, OUTPUT);
    pinMode(FEED_IN1, OUTPUT);
    pinMode(FEED_IN2, OUTPUT);
    digitalWrite(FEED_IN1, HIGH);
    digitalWrite(FEED_IN2, LOW);
  }
  Serial.begin(115200);
  scale.begin(HX_DOUT, HX_CLK);
  pinMode(IR_PIN, INPUT);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  gate.attach(SERVO_PIN);
  gate.write(SERVO_NEUTRAL);
}

void loop() {
  static char line[256];
  static size_t used = 0;
  static bool discard = false;
  while (Serial.available()) {
    const char ch = Serial.read();
    if (ch == '\n') {
      if (!discard && used) {
        line[used] = '\0';
        handleCommand(line);
      }
      used = 0;
      discard = false;
    } else if (ch != '\r' && !discard) {
      if (used < sizeof(line) - 1) line[used++] = ch;
      else discard = true;
    }
  }
}
