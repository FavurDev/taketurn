// The two pipes that only the host holds: four bytes with the length, lowest first, and then one JSON object in UTF-8.
// When the host is gone the pipe ends, and so do we.
#pragma once

#include <chrono>
#include <condition_variable>
#include <deque>
#include <functional>
#include <mutex>
#include <optional>
#include <string>
#include <thread>

#include "json.h"

// One message from the host. Its deadline counts from the moment it arrived
struct Ask {
  Json said;
  std::chrono::steady_clock::time_point since = std::chrono::steady_clock::now();

  std::string Text(const char* name) const { return said[name].Text(); }
  bool Yes(const char* name) const { return said[name].Yes(); }
  int Number(const char* name) const { return said[name].Number(); }
  bool Late() const;
};

class Channel {
 public:
  static constexpr int kVersion = 1;

  Channel();
  std::optional<Ask> Next();  // wait for one. None when the host is gone, or said something that is no message
  void Listen(std::function<void(Ask)> heard, std::function<void()> gone);  // from now on, on a thread of its own
  void Say(const Json& what);
  void Answer(const Ask& ask, Fields fields);
  void Tell(const char* happened, Fields fields = {});
  void Close();  // say the rest, for a moment at most

 private:
  std::optional<Ask> Take();
  void Write_();

  int from_, to_;
  std::mutex lock_;
  std::condition_variable more_, done_;
  std::deque<std::string> out_;
  bool closing_ = false, written_ = false;
};

// What went wrong, for a person who looks into the host's folder. Never an address, a title or a line of a page
void Log(const std::string& words);
