#include "channel.h"

#include <fcntl.h>
#include <unistd.h>

#include <cstdio>
#include <ctime>

namespace {
constexpr size_t kMost = 8 * 1024 * 1024;      // bytes, one message. A line of 1 MB may double when it is quoted
constexpr size_t kPicture = 128 * 1024 * 1024;  // bytes that we may say. The page on a screen of 5120 by 2880 takes 79 MB
constexpr size_t kWaiting = 1000;          // messages that the host has not read. More than that, and it hangs

bool Fill(int from, char* data, size_t length) {
  while (length) {
    ssize_t got = read(from, data, length);
    if (got < 0 && errno == EINTR) continue;
    if (got <= 0) return false;
    data += got;
    length -= got;
  }
  return true;
}
}  // namespace

bool Ask::Late() const {
  int within = Number("within");
  return within >= 0 && std::chrono::steady_clock::now() - since >= std::chrono::milliseconds(within);
}

Channel::Channel() {
  // The pipes move out of the way: a library that prints something must not talk to the host, and no program of the browser's gets them
  from_ = fcntl(0, F_DUPFD_CLOEXEC, 10);
  to_ = fcntl(1, F_DUPFD_CLOEXEC, 10);
  int nothing = open("/dev/null", O_RDONLY);
  dup2(nothing, 0);
  close(nothing);
  dup2(2, 1);
  std::thread([this] { Write_(); }).detach();
}

std::optional<Ask> Channel::Take() {
  unsigned char head[4];
  if (!Fill(from_, reinterpret_cast<char*>(head), 4)) return {};
  size_t length = head[0] | head[1] << 8 | head[2] << 16 | static_cast<size_t>(head[3]) << 24;
  if (length == 0 || length > kMost) return {};
  std::string data(length, 0);
  if (!Fill(from_, data.data(), length)) return {};
  auto said = Json::Read(data);
  if (!said || !said->As<Json::Map>()) {
    Log("the host's channel: no message");
    return {};
  }
  return Ask{*said};
}

std::optional<Ask> Channel::Next() {
  while (auto ask = Take())
    if (ask->Number("id") >= 0) return ask;
  return {};
}

void Channel::Listen(std::function<void(Ask)> heard, std::function<void()> gone) {
  std::thread([this, heard, gone] {
    while (auto ask = Next()) heard(*ask);
    gone();
  }).detach();
}

void Channel::Say(const Json& what) {
  std::string data = what.Write();
  if (data.size() > kPicture) return Log("a message too long for the host");
  std::lock_guard hold(lock_);
  if (closing_) return;
  if (out_.size() >= kWaiting) return Log("the host reads nothing, so I dropped a message");
  out_.push_back(std::move(data));
  more_.notify_one();
}

void Channel::Answer(const Ask& ask, Fields fields) {
  Json said = Make(fields);
  said.Set("id", ask.Number("id"));
  Say(said);
}

void Channel::Tell(const char* happened, Fields fields) {
  Json said = Make(fields);
  said.Set("event", happened);
  Say(said);
}

void Channel::Write_() {
  std::unique_lock hold(lock_);
  while (true) {
    more_.wait(hold, [this] { return closing_ || !out_.empty(); });
    if (out_.empty()) break;
    std::string data = std::move(out_.front());
    out_.pop_front();
    hold.unlock();
    unsigned size = data.size();
    data.insert(0, {static_cast<char>(size), static_cast<char>(size >> 8), static_cast<char>(size >> 16), static_cast<char>(size >> 24)});
    size_t done = 0;
    while (done < data.size()) {
      ssize_t put = write(to_, data.data() + done, data.size() - done);
      if (put < 0 && errno == EINTR) continue;
      if (put <= 0) break;  // the host is gone, and the reader says so
      done += put;
    }
    hold.lock();
  }
  written_ = true;
  done_.notify_all();
}

void Channel::Close() {
  std::unique_lock hold(lock_);
  closing_ = true;
  more_.notify_all();
  done_.wait_for(hold, std::chrono::milliseconds(500), [this] { return written_; });
}

void Log(const std::string& words) {
  char when[32];
  time_t now = time(nullptr);
  tm local;
  strftime(when, sizeof when, "%Y-%m-%d %H:%M:%S", localtime_r(&now, &local));
  fprintf(stderr, "%s %s\n", when, words.c_str());
}
