#include "bar.h"

#include <algorithm>
#include <sstream>

#include "bar_page.h"
#include "include/cef_request_context_handler.h"
#include "include/cef_stream.h"
#include "include/views/cef_window.h"
#include "include/wrapper/cef_stream_resource_handler.h"

namespace {
constexpr char kHere[] = "https://bar.taketurn.invalid/";  // no such name exists, and we answer for it before anybody looks for one
}

Bar::Bar(const std::string& origin, bool loud, Heard heard) : origin_(origin), heard_(std::move(heard)), loud_(loud) {}

CefRefPtr<CefBrowserView> Bar::Open() {
  CefBrowserSettings settings;
  settings.background_color = 0xff111c29;
  view_ = CefBrowserView::CreateBrowserView(this, kHere, settings, nullptr, nullptr, this);
  return view_;
}

int Bar::High(int most) const { return open_ ? strip_ + std::min(body_, std::max(120, most * 3 / 4 - strip_)) : strip_; }

CefSize Bar::GetPreferredSize(CefRefPtr<CefView> view) {
  auto window = view->GetWindow();
  int most = window ? window->GetClientAreaBoundsInScreen().height : 0;
  return CefSize(100, std::min(High(most), most ? most : 4000));
}

bool Bar::OnConsoleMessage(CefRefPtr<CefBrowser>, cef_log_severity_t, const CefString& message, const CefString&, int) {
  std::istringstream words(message.ToString());
  std::string bar, what;
  words >> bar >> what;
  if (bar != "bar") return true;
  if (what == "size") {
    int strip = 0, body = 0, open = 0;
    words >> strip >> body >> open;
    strip_ = strip;
    body_ = body;
    open_ = open;
    heard_.changed();
  } else if (what == "clear") {
    heard_.clear();
  } else if (what == "sound") {
    int on = 0;
    words >> on;
    loud_ = on;
    heard_.sound();
  } else if (what == "game") {
    heard_.game();
  }
#ifdef TRIAL
  else if (what == "trial") {
    int id = 0;
    words >> id;
    std::string rest;
    std::getline(words, rest);
    if (auto then = waiting_.extract(id)) then.mapped()(Json::Read(rest).value_or(nullptr));
  }
#endif
  return true;
}

void Bar::OnAfterCreated(CefRefPtr<CefBrowser> browser) {
  web_ = browser;
  heard_.born();
}

void Bar::OnBeforeClose(CefRefPtr<CefBrowser>) {
  web_ = nullptr;
  view_ = nullptr;
  heard_.gone();
}

void Bar::OnLoadEnd(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, int) {
  if (frame->IsMain()) Run("begin(" + Json(origin_).Write() + (loud_ ? ", true)" : ", false)"));
}

bool Bar::OnBeforeBrowse(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefRequest> request, bool, bool) { return request->GetURL().ToString() != kHere; }

CefRefPtr<CefResourceHandler> Bar::GetResourceHandler(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefRequest> request) {
  bool ours = request->GetURL().ToString() == kHere;
  static std::string page(kBarPage), nothing(" ");
  std::string& body = ours ? page : nothing;
  CefResponse::HeaderMap more{{"Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"}};
  return new CefStreamResourceHandler(ours ? 200 : 404, "OK", "text/html", more, CefStreamReader::CreateForData(body.data(), body.size()));
}

void Bar::Run(const std::string& code) {
  if (web_) web_->GetMainFrame()->ExecuteJavaScript(code, kHere, 0);
}

void Bar::Cleared(bool worked) { Run(worked ? "cleared(true)" : "cleared(false)"); }

#ifdef TRIAL
void Bar::Trial(const std::string& code, std::function<void(Json)> then) {
  waiting_[++asked_] = then;
  Run("say('trial', " + std::to_string(asked_) + ", JSON.stringify((() => {" + code + "})()))");
}
#endif
