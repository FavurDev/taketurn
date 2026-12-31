// One window for one site: the page, and our bar under it. It knows no game. The host says what to open, and hears of each page, by its
// site only. The window itself holds back while the page is not the game's: at another site, while signing in, and with a second window open.
#pragma once

#include <memory>
#include <string>
#include <vector>

#include "bar.h"
#include "channel.h"
#include "include/cef_client.h"
#include "include/views/cef_browser_view.h"
#include "include/views/cef_window.h"
#include "look.h"

class Second;

class Shell {
 public:
  Shell(Channel& host, const Ask& ask);  // throws a Refusal
  void Open(const Ask& ask);             // the browser runs now
  void Do(const Ask& ask);
  void Finish();  // close it all. The browser writes what it knows first

 private:
  friend class Web;
  friend class Page;
  friend class Second;
  friend class Frame;
  friend class Side;

  // What the page does
  bool Starting(const std::string& to);  // true to go there
  void Moved(const std::string& to);
  void Loading(const std::string& at);
  void Settled();  // nothing loads now
  void Failed(const std::string& to, const std::string& error);
  void Titled(const std::string& title);
  void Crashed();
  void Whole(bool on);
  bool Wants(const std::string& to, bool clicked) const;  // may the page open a second window?
  void Popups();
  void Born();
  bool Closes();  // a browser in this window is ready to go. True: we take it away ourselves
  void Gone();

  void Tell(const char* how, const std::string& error = "");
  void Name();
  void Lay();
  void Watch();
  void Focus(bool on_bar);
  void Front(bool on);
  void Clear();
  void Hush();  // as the bar says, in each window
  const char* Held(const Ask& ask) const;  // why nothing goes into the game now. Null when it may
  bool Shows() const;
  Json Area() const;

  Channel& host_;
  std::string mode_, url_, home_;  // mode: socket, field or signin
  bool front_;
  std::optional<Ask> opening_;
  std::string at_, title_, error_;  // the page's address stays in here
  CefRefPtr<CefBrowser> web_;
  CefRefPtr<CefBrowserView> view_;
  CefRefPtr<CefWindow> window_;
  CefRefPtr<Bar> bar_;
  std::unique_ptr<Look> look_;
  std::vector<CefRefPtr<Second>> seconds_;
  int page_ = 0;      // one more for each load. The host names it in each request, and an old one does nothing
  int browsers_ = 0;  // that are open: the page, the bar, and second windows
  int ready_ = 0;     // of the two in this window, how many let us close it
  bool leaving_ = false, elsewhere_ = true, clearing_ = false, closing_ = false, on_bar_ = false, bar_has_ = false, whole_ = false, active_ = false;
  std::string area_;
};
