// The way into a game that cannot open a socket, by protocol/field-link.md. It hears the lines that the game prints for us, and puts the
// host's requests into the game's text field. It does that and nothing else: the host cannot send a script or a command of DevTools.
// The rules (which frame is the game, what to send, when again) are the host's, in field.py.
#pragma once

#include <functional>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "channel.h"
#include "include/cef_browser.h"

class Look {
 public:
  using Said = std::function<void(std::string)>;
  using Result = std::function<void(const Json*)>;  // null when the browser refused, or we looked away

  Look(CefRefPtr<CefBrowser> web, Channel& host);
  void Begin(std::function<void()> then);
  void End();  // look away, at once: the window goes to a page that is none of our business
  void Child(const std::string& session, const std::string& parent, const std::string& kind);
  static bool IsRequest(const std::string& text);  // a request of the host's, and nothing that is not one
  void Mark(const std::string& session, const std::string& frame, const std::string& text, Said then);
  void Type(std::vector<std::pair<std::string, std::string>> its, const std::string& text, std::function<bool()> still, Said then);
  void Clean(std::function<void(bool)> then);  // remove all that this profile keeps
  void Key(const std::string& key, const std::string& code, int number, const std::string& text, bool up);  // one key, into this page alone
  void Picture(std::function<void(int wide, int high, std::string pixels)> then);  // of this page, in base64. 0 by 0 when there is none
  void Hear(const char* data, size_t size);
#ifdef TRIAL
  void Raw(const std::string& session, const std::string& method, const std::string& params, Result then);
  bool pretend = false;  // a test's click between the look and the insert
#endif

 private:
  void Attach();
  void Detach();
  void Into(const std::string& session, std::function<void()> then = nullptr);
  void Event(const std::string& name, const std::string& session, const Json& said);
  void Forget(const std::string& session);
  void Run(const std::string& session, const std::string& frame, const char* code, const std::vector<std::string>& given, std::function<void(Json)> then);
  void Call(const std::string& session, const std::string& method, Json what, Result then);
  void Tell(const std::string& session, const std::string& method, Fields what = {});  // and wait for no answer

  CefRefPtr<CefBrowser> web_;
  Channel& host_;
  CefRefPtr<CefRegistration> ear_;
  bool on_ = false;
  int id_ = 0;
  std::map<int, Result> waiting_;
  std::map<std::string, int> worlds_;  // where our functions run: session and frame
  std::set<std::string> sessions_;     // the frames and workers that we look into
};
