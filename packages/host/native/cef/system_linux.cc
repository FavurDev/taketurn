#include <libgen.h>
#include <sched.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>

#include "system.h"

namespace fs = std::filesystem;

namespace {
// Also on a Wayland desktop that has XWayland. Wayland itself gives nobody a number for a window, and the host needs one to find it
bool X11() {
  const char* display = getenv("DISPLAY");
  return display && *display;
}
}  // namespace

namespace sys {
bool Load() { return true; }

// The kernel lets any program make a room for a page, or else a helper beside us has the right to
bool Locks() {
  struct stat helper;
  std::string beside = std::string(dirname(realpath("/proc/self/exe", nullptr))) + "/chrome-sandbox";
  if (!stat(beside.c_str(), &helper) && helper.st_uid == 0 && (helper.st_mode & 04755) == 04755) return true;
  pid_t child = fork();
  if (child == 0) _exit(unshare(CLONE_NEWUSER) || unshare(CLONE_NEWPID | CLONE_NEWNET) ? 1 : 0);
  int how = 1;
  waitpid(child, &how, 0);
  return how == 0;
}

void Secret() { prctl(PR_SET_DUMPABLE, 0); }

void Switches(CefRefPtr<CefCommandLine> line) { line->AppendSwitchWithValue("ozone-platform", X11() ? "x11" : "wayland"); }

void Menu(std::function<void()>) {}

std::string Number(CefRefPtr<CefWindow> window) { return X11() ? std::to_string(window->GetWindowHandle()) : ""; }

void Raise(CefRefPtr<CefWindow> window) { window->Activate(); }

std::vector<int> Family() {
  std::multimap<int, int> children;
  std::error_code no;
  for (const auto& one : fs::directory_iterator("/proc", no)) {
    int pid = atoi(one.path().filename().c_str());
    std::ifstream in(one.path() / "stat");
    std::string all;
    if (pid <= 0 || !std::getline(in, all)) continue;
    size_t end = all.rfind(") ");  // the name before it may hold anything
    if (end != std::string::npos && end + 4 < all.size()) children.emplace(atoi(all.c_str() + end + 4), pid);
  }
  std::vector<int> found{getpid()};
  for (size_t at = 0; at < found.size(); at++)
    for (auto [one, last] = children.equal_range(found[at]); one != last; ++one) found.push_back(one->second);
  return found;
}

bool Used(const std::string& folder) {
  std::error_code no;
  for (const auto& one : fs::directory_iterator("/proc", no)) {
    std::string name = one.path().filename();
    if (name.find_first_not_of("0123456789") != std::string::npos || atoi(name.c_str()) == getpid()) continue;
    std::ifstream in(one.path() / "cmdline");
    std::stringstream all;
    all << in.rdbuf();
    std::string words = all.str() + ' ';
    size_t at = words.find("--user-data-dir=" + folder);
    if (at != std::string::npos && (words[at + 16 + folder.size()] == ' ' || words[at + 16 + folder.size()] == '\0')) return true;
  }
  return false;
}
}  // namespace sys
