// Host harness for hardware/esp32/terra_lora_node/node_core.h: reads commands on stdin so Python can drive the real node code.
//   INIT <nodeId> <keyhex> <hasFlow 0|1> <lastSeq> <bootCount>   TIME <ms>   RX <frame>   TICK   FLOW <pulses>   ESTOP <0|1>   HMAC <keyhex> <text>
// Output lines:  RELAY <0|1>   TX <frame>   SAVE <seq>   ACCEPT <0|1>   OPEN <0|1>   FLAGS <n>   HMACOUT <hex>
#include <iostream>
#include <sstream>
#include <string>
#include "../../hardware/esp32/terra_lora_node/node_core.h"

struct FakeHal : tc::Hal {
  uint32_t pulses = 0; bool estop = false;
  void setRelay(bool on) override { std::cout << "RELAY " << (on ? 1 : 0) << "\n"; }
  uint32_t flowPulses() override { return pulses; }
  bool estopPressed() override { return estop; }
  void send(const char* f) override { std::cout << "TX " << f << "\n"; }
  void saveSeq(uint64_t s) override { std::cout << "SAVE " << s << "\n"; }
};
static size_t unhex(const std::string& h, uint8_t* out) { size_t n = h.size() / 2; for (size_t i = 0; i < n; i++) out[i] = (uint8_t)strtoul(h.substr(2 * i, 2).c_str(), nullptr, 16); return n; }

int main() {
  FakeHal hal; tc::Node* node = nullptr; tc::Config cfg; uint32_t now = 0; std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line); std::string cmd; in >> cmd;
    if (cmd == "INIT") { int id, flow; std::string key; unsigned long long last; unsigned boot; in >> id >> key >> flow >> last >> boot;
      cfg = tc::Config(); cfg.nodeId = id; cfg.keyLen = (key == "-") ? 0 : unhex(key, cfg.key); cfg.hasFlow = flow; delete node; node = new tc::Node(hal, cfg, last, boot); }
    else if (cmd == "TIME") in >> now;
    else if (cmd == "FLOW") in >> hal.pulses;
    else if (cmd == "ESTOP") { int e; in >> e; hal.estop = e; }
    else if (cmd == "RX") { std::string f; in >> f; bool ok = node->onFrame(f.c_str(), now); std::cout << "ACCEPT " << (ok ? 1 : 0) << "\n"; }
    else if (cmd == "TICK") node->tick(now);
    else if (cmd == "STATE") std::cout << "OPEN " << (node->isOpen() ? 1 : 0) << "\nFLAGS " << (int)node->flags() << "\nLASTSEQ " << node->lastSeq() << "\n";
    else if (cmd == "HMAC") { std::string key, text; in >> key; std::getline(in, text); if (!text.empty() && text[0] == ' ') text.erase(0, 1);
      uint8_t k[128], out[32]; size_t kl = unhex(key, k); tc::hmac_sha256(k, kl, (const uint8_t*)text.data(), text.size(), out);
      char hex[65]; for (int i = 0; i < 32; i++) snprintf(hex + 2 * i, 3, "%02x", out[i]); std::cout << "HMACOUT " << hex << "\n"; }
    std::cout.flush();
  }
  return 0;
}
