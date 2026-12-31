#include "shell.h"

#include <unistd.h>

#include <algorithm>
#include <map>
#include <thread>

#include "address.h"
#include "include/base/cef_callback.h"
#include "include/cef_app.h"
#include "include/cef_parser.h"
#include "include/views/cef_box_layout.h"
#include "include/views/cef_display.h"
#include "include/views/cef_fill_layout.h"
#include "include/wrapper/cef_closure_task.h"
#include "include/wrapper/cef_helpers.h"
#include "profile.h"
#include "system.h"

namespace {
constexpr cef_color_t kGround = 0xff0c1623;
constexpr int kPatience = 9000;  // ms. The host waits a little longer, and then ends us
constexpr int kF6 = 0x75;

void Later(std::function<void()> what, int ms = 0) {
  CefPostDelayedTask(TID_UI, base::BindOnce([](std::function<void()> what) { what(); }, what), ms);
}

// Our mark, in the title of the window
CefRefPtr<CefImage> Mark() {
  constexpr int n = 64;
  std::vector<unsigned char> all(n * n * 4);
  auto fill = [&](int left, int top, int right, int bottom, unsigned color) {
    for (int y = top; y < bottom; y++)
      for (int x = left; x < right; x++)
        for (int part = 0; part < 4; part++) all[(y * n + x) * 4 + part] = color >> (24 - 8 * part);
  };
  fill(5, 7, 39, 18, 0x7df9a3ff);
  fill(16, 18, 28, 41, 0x7df9a3ff);
  fill(25, 46, 59, 57, 0xff7a45ff);
  fill(36, 23, 48, 46, 0xff7a45ff);
  auto image = CefImage::CreateImage();
  image->AddBitmap(1, n, n, CEF_COLOR_TYPE_RGBA_8888, CEF_ALPHA_TYPE_PREMULTIPLIED, all.data(), all.size());
  return image;
}

bool Linux(CefLinuxWindowProperties& to) {
  for (auto* one : {&to.wayland_app_id, &to.wm_class_class, &to.wm_class_name}) cef_string_set(u"taketurn-window", 15, one, true);
  return true;
}
}  // namespace

// What the browser says of a page, in the game's window and in one that it opens
class Web : public CefClient, public CefLifeSpanHandler, public CefRequestHandler, public CefDisplayHandler, public CefLoadHandler, public CefDownloadHandler,
            public CefFocusHandler, public CefKeyboardHandler, public CefContextMenuHandler {
 public:
  explicit Web(Shell* shell) : shell_(shell) {}
  CefRefPtr<CefLifeSpanHandler> GetLifeSpanHandler() override { return this; }
  CefRefPtr<CefRequestHandler> GetRequestHandler() override { return this; }
  CefRefPtr<CefDisplayHandler> GetDisplayHandler() override { return this; }
  CefRefPtr<CefLoadHandler> GetLoadHandler() override { return this; }
  CefRefPtr<CefDownloadHandler> GetDownloadHandler() override { return this; }
  CefRefPtr<CefFocusHandler> GetFocusHandler() override { return this; }
  CefRefPtr<CefKeyboardHandler> GetKeyboardHandler() override { return this; }
  CefRefPtr<CefContextMenuHandler> GetContextMenuHandler() override { return this; }

  bool OnBeforePopup(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, int popup_id, const CefString& target_url, const CefString&, cef_window_open_disposition_t, bool user_gesture,
                     const CefPopupFeatures& features, CefWindowInfo&, CefRefPtr<CefClient>& client, CefBrowserSettings&, CefRefPtr<CefDictionaryValue>&, bool*) override;
  void OnBeforePopupAborted(CefRefPtr<CefBrowser>, int popup_id) override;
  // What a page prints may be a secret, and nobody else gets it
  bool OnConsoleMessage(CefRefPtr<CefBrowser>, cef_log_severity_t, const CefString&, const CefString&, int) override { return true; }
  // The player says where it goes, each time
  bool OnBeforeDownload(CefRefPtr<CefBrowser>, CefRefPtr<CefDownloadItem>, const CefString&, CefRefPtr<CefBeforeDownloadCallback> callback) override {
    callback->Continue("", true);
    return true;
  }
  void OnBeforeContextMenu(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefContextMenuParams>, CefRefPtr<CefMenuModel> menu) override { menu->Remove(MENU_ID_VIEW_SOURCE); }

 protected:
  Shell* shell_;  // as long as the program
};

class Page : public Web {
 public:
  using Web::Web;
  void OnAfterCreated(CefRefPtr<CefBrowser> browser) override {
    shell_->web_ = browser;
    shell_->Hush();  // before the page is there
    shell_->Born();
  }
  void OnBeforeClose(CefRefPtr<CefBrowser>) override {
    shell_->look_ = nullptr;
    shell_->web_ = nullptr;
    shell_->view_ = nullptr;
    shell_->Gone();
  }
  bool DoClose(CefRefPtr<CefBrowser>) override {
    if (!shell_->closing_) Later([shell = shell_] { shell->Finish(); });  // the page closed itself
    return shell_->Closes();
  }
  bool OnBeforeBrowse(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, CefRefPtr<CefRequest> request, bool, bool) override {
    return frame->IsMain() && !shell_->Starting(request->GetURL());
  }
  void OnAddressChange(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, const CefString& url) override {
    if (frame->IsMain()) shell_->Moved(url);
  }
  void OnTitleChange(CefRefPtr<CefBrowser>, const CefString& title) override { shell_->Titled(title); }
  void OnFullscreenModeChange(CefRefPtr<CefBrowser>, bool on) override { shell_->Whole(on); }
  void OnLoadStart(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, TransitionType) override {
    if (frame->IsMain()) shell_->Loading(frame->GetURL());
  }
  void OnLoadEnd(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, int status) override {
    if (!frame->IsMain() || shell_->leaving_) return;
    if (shell_->error_.empty()) shell_->Tell("shown", status >= 400 ? "HTTP " + std::to_string(status) : "");  // a site may serve its game that way
    else shell_->Tell("failed", shell_->error_);
  }
  void OnLoadError(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, ErrorCode code, const CefString& text, const CefString& to) override {
    if (frame->IsMain() && code != ERR_ABORTED) shell_->Failed(to, text.empty() ? "error " + std::to_string(code) : text.ToString());
  }
  void OnLoadingStateChange(CefRefPtr<CefBrowser>, bool loads, bool, bool) override {
    if (!loads) shell_->Settled();
  }
  void OnRenderProcessTerminated(CefRefPtr<CefBrowser>, TerminationStatus, int code, const CefString&) override {
    Log("a page's process ended: " + std::to_string(code));
    shell_->Crashed();
  }
  bool OnSetFocus(CefRefPtr<CefBrowser>, FocusSource source) override { return source == FOCUS_SOURCE_NAVIGATION && !shell_->front_; }  // the player is somewhere else
  void OnGotFocus(CefRefPtr<CefBrowser>) override { shell_->Focus(false); }
  bool OnPreKeyEvent(CefRefPtr<CefBrowser>, const CefKeyEvent& event, CefEventHandle, bool*) override {
    if (event.type != KEYEVENT_RAWKEYDOWN || event.windows_key_code != kF6 || shell_->whole_ || !shell_->bar_->web()) return false;
    shell_->bar_->web()->GetHost()->SetFocus(true);
    return true;
  }

 private:
  IMPLEMENT_REFCOUNTING(Page);
};

// A second window that the page opened. The host cannot ask anything of it, and nothing looks into it
class Second : public Web {
 public:
  Second(Shell* shell, int id, const CefPopupFeatures& wants) : Web(shell), id(id), wide(wants.widthSet ? wants.width : 520), high(wants.heightSet ? wants.height : 720) {}
  std::string Title() const {
    std::string origin = address::Origin(at_);
    return "TakeTurn | " + (origin.empty() ? "" : origin + " | ") + "A window that the page opened";
  }
  void OnAfterCreated(CefRefPtr<CefBrowser> browser) override {
    web = browser;
    shell_->browsers_++;
    shell_->Hush();
    if (shell_->closing_) browser->GetHost()->CloseBrowser(true);
  }
  void OnBeforeClose(CefRefPtr<CefBrowser>) override {
    CefRefPtr<Second> keep(this);
    web = nullptr;
    std::erase_if(shell_->seconds_, [this](const auto& one) { return one.get() == this; });
    shell_->Popups();
    shell_->Gone();
  }
  bool OnBeforeBrowse(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, CefRefPtr<CefRequest> request, bool, bool) override {
    return frame->IsMain() && !address::May(request->GetURL(), shell_->home_);
  }
  void OnAddressChange(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, const CefString& url) override {
    if (!frame->IsMain()) return;
    at_ = url;
    if (window) window->SetTitle(Title());
  }

  const int id, wide, high;
  CefRefPtr<CefBrowser> web;
  CefRefPtr<CefWindow> window;

 private:
  std::string at_;
  IMPLEMENT_REFCOUNTING(Second);
};

bool Web::OnBeforePopup(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, int popup_id, const CefString& target_url, const CefString&, cef_window_open_disposition_t, bool user_gesture,
                        const CefPopupFeatures& features, CefWindowInfo&, CefRefPtr<CefClient>& client, CefBrowserSettings&, CefRefPtr<CefDictionaryValue>&, bool*) {
  if (!shell_->Wants(target_url, user_gesture)) return true;
  CefRefPtr<Second> made = new Second(shell_, popup_id, features);
  client = made;
  shell_->seconds_.push_back(made);
  shell_->Popups();
  return false;
}

void Web::OnBeforePopupAborted(CefRefPtr<CefBrowser>, int popup_id) {
  std::erase_if(shell_->seconds_, [popup_id](const auto& one) { return one->id == popup_id && !one->web; });
  shell_->Popups();
}

class Side : public CefWindowDelegate {
 public:
  Side(CefRefPtr<Second> its, CefRefPtr<CefBrowserView> view, CefSize size) : its_(its), view_(view), size_(size) {}
  void OnWindowCreated(CefRefPtr<CefWindow> window) override {
    its_->window = window;
    window->SetWindowIcon(Mark());
    window->SetTitle(its_->Title());
    window->SetToFillLayout();
    window->AddChildView(view_);
    window->CenterWindow(size_);
    window->Show();
  }
  void OnWindowDestroyed(CefRefPtr<CefWindow>) override {
    its_->window = nullptr;
    its_ = nullptr, view_ = nullptr;
  }
  bool CanClose(CefRefPtr<CefWindow>) override { return !its_->web || its_->web->GetHost()->TryCloseBrowser(); }
  CefSize GetPreferredSize(CefRefPtr<CefView>) override { return size_; }
  cef_runtime_style_t GetWindowRuntimeStyle() override { return CEF_RUNTIME_STYLE_ALLOY; }
  bool GetLinuxWindowProperties(CefRefPtr<CefWindow>, CefLinuxWindowProperties& to) override { return Linux(to); }

 private:
  CefRefPtr<Second> its_;
  CefRefPtr<CefBrowserView> view_;
  CefSize size_;
  IMPLEMENT_REFCOUNTING(Side);
};

class Game : public CefBrowserViewDelegate {
 public:
  bool OnPopupBrowserViewCreated(CefRefPtr<CefBrowserView>, CefRefPtr<CefBrowserView> made, bool is_devtools) override {
    if (is_devtools) return false;
    CefRefPtr<Second> its = static_cast<Second*>(made->GetBrowser()->GetHost()->GetClient().get());
    CefWindow::CreateTopLevelWindow(new Side(its, made, CefSize(std::max(360, its->wide), std::max(300, its->high))));
    return true;
  }
  cef_runtime_style_t GetBrowserRuntimeStyle() override { return CEF_RUNTIME_STYLE_ALLOY; }

 private:
  IMPLEMENT_REFCOUNTING(Game);
};

class Frame : public CefWindowDelegate {
 public:
  Frame(Shell* shell, CefRefPtr<CefBrowserView> below) : shell_(shell), below_(below) {}
  void OnWindowCreated(CefRefPtr<CefWindow> window) override {
    shell_->window_ = window;
    window->SetBackgroundColor(kGround);
    window->SetWindowIcon(Mark());
    CefBoxLayoutSettings down;
    down.horizontal = false;
    down.cross_axis_alignment = CEF_AXIS_ALIGNMENT_STRETCH;
    auto layout = window->SetToBoxLayout(down);
    window->AddChildView(shell_->view_);
    layout->SetFlexForView(shell_->view_, 1);
    window->AddChildView(below_);
    below_ = nullptr;
    shell_->Name();
    CefSize room;
    CefRect all = CefDisplay::GetPrimaryDisplay()->GetWorkArea();
    room = CefSize(all.width, all.height);
    window->CenterWindow(CefSize(std::min(1280, room.width), std::min(820, room.height)));
    window->Show();
    if (!shell_->front_) window->Deactivate();
  }
  void OnWindowBoundsChanged(CefRefPtr<CefWindow>, const CefRect&) override {
    Later([shell = shell_] { shell->Lay(); });
  }
  void OnWindowActivationChanged(CefRefPtr<CefWindow>, bool active) override { shell_->Front(active); }
  void OnWindowDestroyed(CefRefPtr<CefWindow>) override {
    shell_->window_ = nullptr;
    if (!shell_->browsers_) CefQuitMessageLoop();
  }
  bool CanClose(CefRefPtr<CefWindow>) override {
    shell_->Finish();
    return shell_->ready_ >= 2;
  }
  CefSize GetMinimumSize(CefRefPtr<CefView>) override { return CefSize(320, 260); }
  cef_runtime_style_t GetWindowRuntimeStyle() override { return CEF_RUNTIME_STYLE_ALLOY; }
  bool GetLinuxWindowProperties(CefRefPtr<CefWindow>, CefLinuxWindowProperties& to) override { return Linux(to); }

 private:
  Shell* shell_;
  CefRefPtr<CefBrowserView> below_;
  IMPLEMENT_REFCOUNTING(Frame);
};

// Opening

Shell::Shell(Channel& host, const Ask& ask) : host_(host), mode_(ask.Text("mode")), url_(ask.Text("url")), home_(address::Origin(url_)), front_(ask.Yes("front")) {
  if (mode_ != "socket" && mode_ != "field" && mode_ != "signin" || home_.empty() || ask.Text("origin") != home_ || !address::May(url_, home_)) throw Refusal{"address"};
}

void Shell::Open(const Ask& ask) {
  opening_ = ask;
  bar_ = new Bar(home_, ask.Yes("sound"), {.changed = [this] { Lay(); },
                         .clear = [this] { Clear(); },
                         .game = [this] { if (web_) web_->GetHost()->SetFocus(true); },
                         .focused = [this] { Focus(true); },
                         .born = [this] { Born(); },
                         .sound = [this] {
                           Hush();
                           if (!bar_->open() && web_) web_->GetHost()->SetFocus(true);  // whoever turned the sound on wants the game, and nobody plays while the bar has the focus
                         },
                         .closes = [this] { return Closes(); },
                         .gone = [this] { Gone(); }});
  CefBrowserSettings settings;
  settings.background_color = kGround;
  view_ = CefBrowserView::CreateBrowserView(new Page(this), url_, settings, nullptr, nullptr, new Game);
  auto below = bar_->Open();
  CefWindow::CreateTopLevelWindow(new Frame(this, below));
}

void Shell::Born() {
  browsers_++;
  if (closing_) {
    for (auto& one : {web_, bar_->web()})
      if (one) one->GetHost()->CloseBrowser(true);
    return;
  }
  if (!web_ || !bar_->web() || !opening_) return;
  look_ = std::make_unique<Look>(web_, host_);
  if (front_) web_->GetHost()->SetFocus(true);
  Lay();
  Json surface = Area();
  surface.Set("window", sys::Number(window_));
  surface.Set("pid", getpid());
  surface.Set("browser", getpid());
  host_.Answer(*opening_, {{"surface", surface}});
  opening_.reset();
}

void Shell::Hush() {
  if (web_) web_->GetHost()->SetAudioMuted(!bar_->loud());
  for (const auto& one : seconds_)
    if (one->web) one->web->GetHost()->SetAudioMuted(!bar_->loud());
}

// What the page does

bool Shell::Starting(const std::string& to) {
  if (!address::May(to, home_)) {
    host_.Tell("refused", {{"origin", address::Origin(to)}});
    return false;
  }
  leaving_ = true;
  if (look_ && (address::Origin(to) != home_ || address::SignsIn(to, url_))) look_->End();  // before anything of that page is there
  Tell("leaving");
  return true;
}

void Shell::Moved(const std::string& to) {
  at_ = to;
  Tell("moved");
}

void Shell::Loading(const std::string& at) {
  at_ = at;
  title_.clear();
  error_.clear();
  page_++;
  leaving_ = false;
  Tell("loading");
}

// The page before it is gone, and the browser's own words stand there. It tries again by itself, so this stays true until a page comes
void Shell::Failed(const std::string& to, const std::string& error) {
  if (error_.empty()) page_++;
  at_ = to;
  title_.clear();
  error_ = error;
}

void Shell::Settled() {
  if (!leaving_) return;
  leaving_ = false;
  if (error_.empty()) Tell("stayed");  // such as a download: the page before it is still there
  else Tell("failed", error_);
}

void Shell::Titled(const std::string& title) {
  title_ = title;
  Name();
}

void Shell::Crashed() {
  if (closing_) return;
  if (look_) look_->End();
  page_++;
  host_.Tell("ended", {{"what", "page"}});
}

bool Shell::Wants(const std::string& to, bool clicked) const {
  return clicked && !closing_ && !clearing_ && seconds_.size() < 4 && (to.empty() || address::May(to, home_));  // as a browser holds back what nobody clicked
}

void Shell::Popups() {
  if (!closing_) Tell("popup");
}

// The host hears which site the window shows, and never the whole address
void Shell::Tell(const char* how, const std::string& error) {
  if (closing_) return;
  std::string origin = address::Origin(at_);
  bool signs = address::SignsIn(at_, url_);
  elsewhere_ = origin != home_ || signs;
  if (elsewhere_ && look_ && !clearing_) look_->End();
  Name();
  host_.Tell("shows", {{"page", page_}, {"how", how}, {"leaving", leaving_}, {"origin", origin}, {"signs", signs}, {"popups", static_cast<int>(seconds_.size())},
                       {"bar", bar_has_}, {"clearing", clearing_}, {"error", error.empty() ? Json() : Json(error)}});
}

void Shell::Name() {
  if (!window_) return;
  std::string name = "TakeTurn", origin = address::Origin(at_), title = address::Title(title_, at_);
  for (const std::string& one : {origin.empty() ? std::string("Starting") : origin, std::string(mode_ == "signin" ? "Sign in" : ""), title})
    if (!one.empty()) name += " | " + one;
  window_->SetTitle(name);
}

// The look of it

// Where the game's part is, in real pixels of the window without its title bar. On Windows it is a window of its own, and here it is not
Json Shell::Area() const {
  if (!window_ || !view_) return Make({});
  float part = window_->GetDisplay() ? window_->GetDisplay()->GetDeviceScaleFactor() : 1;
  CefRect all = window_->GetClientAreaBoundsInScreen(), game = view_->GetBoundsInScreen();
  auto px = [part](int one) { return static_cast<int>(one * part + 0.5f); };
  int left = px(game.x - all.x), top = px(game.y - all.y), right = px(game.x - all.x + game.width), bottom = px(game.y - all.y + game.height);
  return Make({{"game", Json::List{left, top, right - left, bottom - top}}, {"inside", Json::List{px(all.width), px(all.height)}}});
}

void Shell::Lay() {
  if (!window_ || !view_ || !bar_) return;
  if (auto view = window_->GetChildViewCount() > 1 ? window_->GetChildViewAt(1) : nullptr) {
    view->SetVisible(!whole_);
    view->InvalidateLayout();
  }
  window_->Layout();
  Watch();
  Json now = Area();
  if (std::string says = now.Write(); says != area_) {
    area_ = says;
    now.Set("event", "area");
    host_.Say(now);
  }
}

void Shell::Whole(bool on) {
  if (on == whole_ || !window_) return;
  whole_ = on;
  window_->SetFullscreen(on);
  Lay();
}

void Shell::Focus(bool on_bar) {
  on_bar_ = on_bar;
  Watch();
}

// The window has the keyboard, or lost it
void Shell::Front(bool on) {
  if (on == active_ || closing_) return;
  active_ = on;
  host_.Tell("front", {{"on", on}});
}

// Whoever reads or uses our bar does not play
void Shell::Watch() {
  bool has = !whole_ && bar_ && (bar_->open() || on_bar_);
  if (has == bar_has_) return;
  bar_has_ = has;
  if (web_) Tell("bar");
}

// What the host asks for

const char* Shell::Held(const Ask& ask) const {
  if (mode_ != "field") return "mode";
  if (ask.Late()) return "late";
  if (closing_ || clearing_ || leaving_ || ask.Number("page") != page_) return "left";
  if (elsewhere_ || !seconds_.empty()) return "held";
  return bar_has_ ? "bar" : nullptr;
}

// The game's own page is there, and nothing beside it
bool Shell::Shows() const { return !closing_ && !clearing_ && !leaving_ && !elsewhere_ && seconds_.empty() && error_.empty(); }

void Shell::Do(const Ask& ask) {
  std::string what = ask.Text("do");
  auto said = [this, ask](const std::string& words) { host_.Answer(ask, {{"said", words}}); };
  if (what == "close") return Finish();
  if (!web_ || !look_ || closing_) return host_.Answer(ask, {{"error", "order"}});
  if (what == "look") {
    if (mode_ != "field" || clearing_ || leaving_ || elsewhere_ || ask.Number("page") != page_) return said("gone");
    look_->Begin([said] { said("ok"); });
  } else if (what == "child") {
    if (mode_ == "field") look_->Child(ask.Text("session"), ask.Text("parent"), ask.Text("kind"));
    said("ok");
  } else if (what == "insert" || what == "type") {
    std::string text = ask.Text("text");
    if (!Look::IsRequest(text)) return said("no request");
    if (const char* why = Held(ask)) return said(why);
    if (what == "insert") return look_->Mark(ask.Text("session"), ask.Text("frame"), text, said);
    std::vector<std::pair<std::string, std::string>> its;
    for (const Json& one : ask.said["frames"].All())
      if (one.All().size() == 2) its.emplace_back(one.All()[0].Text(), one.All()[1].Text());
    look_->Type(its, text, [this, ask] { return !Held(ask); }, said);
  } else if (what == "raise") {
    sys::Raise(window_);
    said("ok");
  } else if (what == "gamekey") {  // a key for the game, and for no other window of the computer. One that is down comes up in any case
    bool up = ask.Yes("up");
    if (mode_ == "signin" || !up && (!active_ || !Shows() || bar_has_)) return said("held");
    look_->Key(ask.Text("key"), ask.Text("code"), ask.Number("number"), ask.Text("text"), up);
    said("ok");
  } else if (what == "picture") {  // of the page alone. What the window shows otherwise is no business of the host's
    if (mode_ == "signin" || !Shows()) return host_.Answer(ask, {{"error", "held"}});
    look_->Picture([this, ask, page = page_](int wide, int high, std::string pixels) {
      if (!wide || page != page_ || !Shows()) return host_.Answer(ask, {{"error", "held"}});
      host_.Answer(ask, {{"wide", wide}, {"high", high}, {"pixels", std::move(pixels)}});
    });
  } else if (what == "surface") {
    std::vector<int> family = sys::Family();
    Json answer = Area();
    answer.Set("title", title_);
    answer.Set("window", window_ ? window_->GetTitle().ToString() : "");
    answer.Set("processes", Json::List(family.begin(), family.end()));
    answer.Set("small", window_ && window_->IsMinimized());
    answer.Set("id", ask.Number("id"));
    host_.Say(answer);
  }
#ifdef TRIAL  // the tests play the player and the page with it. No such word is in the build that we ship
  else if (what == "devtools" || what == "popup") {
    auto answer = [this, ask](const Json* done) { done ? host_.Answer(ask, {{"result", *done}}) : host_.Answer(ask, {{"error", "refused"}}); };
    if (what == "devtools") return look_->Raw(ask.Text("session"), ask.Text("method"), ask.Text("params"), answer);
    static std::map<CefBrowser*, std::unique_ptr<Look>> into;
    auto& one = into[seconds_.at(0)->web.get()];
    if (!one) one = std::make_unique<Look>(seconds_[0]->web, host_);
    one->Raw("", ask.Text("method"), ask.Text("params"), answer);
  } else if (what == "bar") {
    bar_->Trial(R"(
      const part = devicePixelRatio, hex = (color) => '#' + color.match(/[\d.]+/g).slice(0, 3).map((one) => Math.round(one).toString(16).padStart(2, '0')).join('');
      const ground = (one) => { while (getComputedStyle(one).backgroundColor === 'rgba(0, 0, 0, 0)') one = one.parentElement; return hex(getComputedStyle(one).backgroundColor); };
      window.keys ??= (addEventListener('keydown', (one) => window.keys.push(one.key), true), []);
      return { keys: window.keys, focused: document.hasFocus(), painted: performance.getEntriesByType('paint').length > 0, open: !$('info').hidden, asking, dpi: 96 * part, size: [innerWidth * part, innerHeight * part], scrolls: $('info').scrollHeight > $('info').clientHeight,
        parts: ['label', 'message', 'sound', 'details', 'heading', 'explains', 'reset', 'warning', 'cancel', 'confirm', 'result'].map((id) => {
          const one = $(id), box = one.getBoundingClientRect(), button = one.tagName === 'BUTTON', wide = one.getAttribute('aria-expanded');
          return { text: one.textContent.trim(), name: one.textContent.trim(), role: button ? 'PushButton' : 'StaticText', state: wide === null ? '' : wide === 'true' ? 'Expanded' : 'Collapsed',
            shown: one.checkVisibility(), focus: document.activeElement === one, box: [box.x, box.y, box.width, box.height].map((n) => n * part),
            needs: [one.scrollWidth > one.clientWidth ? one.scrollWidth * part : 0, one.scrollHeight > one.clientHeight ? one.scrollHeight * part : 0], ink: hex(getComputedStyle(one).color), ground: ground(one) };
        }) };)",
                [this, ask](Json seen) {
                  Json::List muted;
                  muted.emplace_back(web_->GetHost()->IsAudioMuted());
                  for (const auto& one : seconds_)
                    if (one->web) muted.emplace_back(one->web->GetHost()->IsAudioMuted());  // made in its place: GCC 13 warns of a moved one
                  host_.Answer(ask, {{"bar", seen}, {"muted", muted}, {"inside", Area()["inside"]}, {"shown", !whole_}, {"title", window_->GetTitle().ToString()}}); });
  } else if (what == "press") {
    bar_->Trial("[...document.querySelectorAll('button')].find((one) => one.textContent.trim() === " + Json(ask.Text("name")).Write() + ").click(); return {};",
                [said](Json) { said("ok"); });
  } else if (what == "key") {  // the tab key, escape or space
    int code = ask.Number("code");
    const char* name = code == 0x09 ? "Tab" : code == 0x1B ? "Escape" : " ";
    for (const char* type : {code == 0x20 ? "keyDown" : "rawKeyDown", "keyUp"}) {
      auto key = CefDictionaryValue::Create();
      key->SetString("type", type);
      key->SetString("key", name);
      key->SetString("code", code == 0x20 ? "Space" : name);
      key->SetInt("windowsVirtualKeyCode", code);
      if (code == 0x20 && std::string(type) == "keyDown") key->SetString("text", " ");
      bar_->web()->GetHost()->ExecuteDevToolsMethod(0, "Input.dispatchKeyEvent", key);
    }
    said("ok");
  } else if (what == "size") {
    float part = window_->GetDisplay()->GetDeviceScaleFactor();
    window_->SetSize(CefSize(ask.Number("wide") / part, ask.Number("high") / part));
    Later([this, ask] { Lay(), host_.Answer(ask, {{"inside", Area()["inside"]}}); }, 300);
  } else if (what == "pretend") {
    look_->pretend = ask.Yes("on");
    said("ok");
  } else if (what == "cross") {
    said("ok");
    Later([this] { if (window_) window_->Close(); });
  } else if (what == "small") {
    ask.Yes("on") ? window_->Minimize() : window_->Restore();
    said("ok");
  } else if (what == "whole") {
    Whole(ask.Yes("on"));
    said("ok");
  } else if (what == "gamefocus") {
    web_->GetHost()->SetFocus(true);
    Focus(false);
    said("ok");
  } else if (what == "popups") {
    Json::List titles;
    for (const auto& one : seconds_)
      if (one->window) titles.push_back(one->window->GetTitle().ToString());
    host_.Answer(ask, {{"titles", titles}});
  }
#endif
  else {
    host_.Answer(ask, {{"error", "unknown"}});
  }
}

// The player's own yes, from the bar. The browser itself removes what it keeps, so no file is taken away under it
void Shell::Clear() {
  if (clearing_ || closing_ || !look_) return;
  clearing_ = true;
  look_->End();
  Tell("clearing");
  for (auto& one : std::vector(seconds_))
    if (one->web) one->web->GetHost()->CloseBrowser(true);
  web_->GetMainFrame()->LoadURL("about:blank");  // else the page may write its files once more
  auto wait = std::make_shared<std::function<void(int)>>();
  *wait = [this, wait](int left) {
    if (closing_ || !look_) return;
    if (left && (leaving_ || at_ != "about:blank")) return Later([wait, left] { (*wait)(left - 1); }, 50);
    look_->Clean([this](bool worked) {
      if (closing_) return;
      clearing_ = false;
      bar_->Cleared(worked);
      host_.Tell("cleared", {{"worked", worked}});
      web_->GetMainFrame()->LoadURL(url_);
    });
  };
  (*wait)(100);
}

// The end

void Shell::Finish() {
  if (closing_) return;
  host_.Tell("closing");
  if (look_) look_->End();
  closing_ = true;
  if (window_) window_->Hide();
  CefCookieManager::GetGlobalManager(nullptr)->FlushStore(nullptr);
  std::thread([] {
    std::this_thread::sleep_for(std::chrono::milliseconds(kPatience));
    Log("the browser did not close");
    _exit(4);
  }).detach();
  std::vector<CefRefPtr<CefBrowser>> all{web_, bar_->web()};
  for (const auto& one : seconds_) all.push_back(one->web);
  for (const auto& one : all)
    if (one) one->GetHost()->CloseBrowser(true);
}

// The page and the bar share a window, so it goes when both are ready
bool Shell::Closes() {
  if (closing_ && ++ready_ == 2) Later([this] { if (window_) window_->Close(); });
  return true;
}

void Shell::Gone() {
  if (!--browsers_ && !window_) CefQuitMessageLoop();
}
