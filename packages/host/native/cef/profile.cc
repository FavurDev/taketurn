#include "profile.h"

#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include <chrono>
#include <filesystem>
#include <fstream>
#include <regex>
#include <sstream>
#include <thread>

#include "channel.h"
#include "system.h"

namespace fs = std::filesystem;

namespace {
int Major(const std::string& version) { return atoi(version.c_str()); }

std::string All(const fs::path& file) {
  std::ifstream in(file);
  std::stringstream all;
  if (!(all << in.rdbuf()) && !in.eof()) throw Refusal{"folder"};
  return all.str();
}

void Put(const fs::path& file, const std::string& text) {
  std::ofstream out(file, std::ios::trunc);
  if (!(out << text) || !out.flush()) throw Refusal{"folder"};
}
}  // namespace

Profile::Profile(const std::string& root, const std::string& name, const std::string& origin, int patience, const std::string& runtime) {
  // The name is the host's hash of the origin. What binds the folder to the site is the note in it, which we check
  static const std::regex good("c1-[0-9a-f]{20}");
  if (!std::regex_match(name, good) || !fs::path(root).is_absolute()) throw Refusal{"profile"};
  fs::path all = fs::path(root) / "browsers", home = all / name, folder = home / "d";
  home_ = home;
  folder_ = folder;
  try {
    fs::create_directories(home);
    for (const fs::path& one : {all, home, folder})
      if (fs::is_symlink(one)) throw Refusal{"profile"};  // it leads elsewhere
    chmod(home_.c_str(), 0700);  // a sign-in is in there
    lease_ = open((home / "lease").c_str(), O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (lease_ < 0) throw Refusal{"folder"};
    auto until = std::chrono::steady_clock::now() + std::chrono::milliseconds(patience);
    // A part of a browser that ended the hard way may still write there for a moment. Each of them names the folder that it works for
    while (flock(lease_, LOCK_EX | LOCK_NB) || sys::Used(folder_)) {
      if (std::chrono::steady_clock::now() > until) throw Refusal{"busy"};
      std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
    Bind(origin);
    Fits(runtime);
  } catch (const fs::filesystem_error& error) {
    Log("the saved browser: " + error.code().message());
    if (lease_ >= 0) close(lease_);
    throw Refusal{"folder"};
  } catch (const Refusal&) {
    if (lease_ >= 0) close(lease_);
    throw;
  }
}

Profile::~Profile() { close(lease_); }

// The folder says whose it is. One that says something else is never opened and never written over
void Profile::Bind(const std::string& origin) {
  fs::path note = fs::path(home_) / "profile.json";
  if (fs::exists(note)) {
    Json says = Json::Read(All(note)).value_or(nullptr);
    if (says["format"].Text() != kFormat || says["backend"].Text() != kBackend || says["origin"].Text() != origin) throw Refusal{"profile"};
    return;
  }
  if (fs::exists(folder_)) throw Refusal{"profile"};  // a browser's files, and nothing says whose
  Put(note, Make({{"format", kFormat}, {"backend", kBackend}, {"origin", origin}}).Write());
}

// A browser may refuse, or damage, files that a newer one wrote. So a much older one does not get them
void Profile::Fits(const std::string& runtime) {
  fs::path last = fs::path(home_) / "runtime";
  if (fs::exists(last) && Major(All(last)) > Major(runtime)) throw Refusal{"older"};
  Put(last, runtime);
}
