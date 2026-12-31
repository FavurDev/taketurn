// The bar under the game. It is a small page of our own, in a view and a process of its own. It comes from this program, keeps nothing and
// opens nothing else. The game's page is in the other view: it can neither read the bar, nor cover it, nor press it.
#pragma once

#include <functional>
#include <map>
#include <string>

#include "channel.h"
#include "include/cef_client.h"
#include "include/views/cef_browser_view.h"

class Bar : public CefClient, public CefDisplayHandler, public CefFocusHandler, public CefLifeSpanHandler, public CefLoadHandler,
            public CefRequestHandler, public CefResourceRequestHandler, public CefContextMenuHandler, public CefBrowserViewDelegate {
 public:
  struct Heard {
    std::function<void()> changed, clear, game, focused, born, sound;
    std::function<bool()> closes;
    std::function<void()> gone;
  };
  Bar(const std::string& origin, bool loud, Heard heard);

  CefRefPtr<CefBrowserView> Open();
  CefRefPtr<CefBrowser> web() { return web_; }
  bool open() const { return open_; }
  bool loud() const { return loud_; }  // the game may be heard. Each window starts without it
  int High(int most) const;  // its height in a window this high. Nothing is cut off: in a small window its lower part scrolls
  void Cleared(bool worked);
#ifdef TRIAL
  void Trial(const std::string& code, std::function<void(Json)> then);  // code gives an object
#endif

 private:
  CefRefPtr<CefDisplayHandler> GetDisplayHandler() override { return this; }
  CefRefPtr<CefFocusHandler> GetFocusHandler() override { return this; }
  CefRefPtr<CefLifeSpanHandler> GetLifeSpanHandler() override { return this; }
  CefRefPtr<CefLoadHandler> GetLoadHandler() override { return this; }
  CefRefPtr<CefRequestHandler> GetRequestHandler() override { return this; }
  CefRefPtr<CefContextMenuHandler> GetContextMenuHandler() override { return this; }
  CefRefPtr<CefResourceRequestHandler> GetResourceRequestHandler(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefRequest>, bool, bool, const CefString&, bool&) override { return this; }

  bool OnConsoleMessage(CefRefPtr<CefBrowser>, cef_log_severity_t, const CefString& message, const CefString&, int) override;
  bool OnSetFocus(CefRefPtr<CefBrowser>, FocusSource source) override { return source == FOCUS_SOURCE_NAVIGATION; }  // it takes no focus by itself
  void OnGotFocus(CefRefPtr<CefBrowser>) override { heard_.focused(); }
  void OnAfterCreated(CefRefPtr<CefBrowser> browser) override;
  bool DoClose(CefRefPtr<CefBrowser>) override { return heard_.closes(); }
  void OnBeforeClose(CefRefPtr<CefBrowser>) override;
  bool OnBeforePopup(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, int, const CefString&, const CefString&, cef_window_open_disposition_t, bool, const CefPopupFeatures&,
                     CefWindowInfo&, CefRefPtr<CefClient>&, CefBrowserSettings&, CefRefPtr<CefDictionaryValue>&, bool*) override { return true; }
  void OnLoadEnd(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, int) override;
  bool OnBeforeBrowse(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefRequest> request, bool, bool) override;
  void OnRenderProcessTerminated(CefRefPtr<CefBrowser> browser, TerminationStatus, int, const CefString&) override { browser->Reload(); }
  CefRefPtr<CefResourceHandler> GetResourceHandler(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefRequest>) override;
  void OnBeforeContextMenu(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefContextMenuParams>, CefRefPtr<CefMenuModel> menu) override { menu->Clear(); }
  cef_runtime_style_t GetBrowserRuntimeStyle() override { return CEF_RUNTIME_STYLE_ALLOY; }
  CefSize GetPreferredSize(CefRefPtr<CefView>) override;
  void Run(const std::string& code);

  std::string origin_;
  Heard heard_;
  CefRefPtr<CefBrowser> web_;
  CefRefPtr<CefBrowserView> view_;
  int strip_ = 47, body_ = 0;
  bool open_ = false, loud_ = false;
#ifdef TRIAL
  int asked_ = 0;
  std::map<int, std::function<void(Json)>> waiting_;
#endif
  IMPLEMENT_REFCOUNTING(Bar);
};
