// The game's window of taketurn-host, on Linux and macOS. The host starts it and holds both of its pipes. It takes no words on its command line,
// listens on no port, and ends with the host. The browser is the Chromium Embedded Framework. On Linux each part of it is this program once more.

#include <sys/resource.h>
#include <unistd.h>

#include <cstring>
#include <memory>

#include "channel.h"
#include "include/base/cef_callback.h"
#include "include/base/cef_compiler_specific.h"
#include "include/cef_app.h"
#include "include/cef_version_info.h"
#include "include/wrapper/cef_closure_task.h"
#include "profile.h"
#include "shell.h"
#include "system.h"

extern char** environ;

namespace {
#define TEXT_(x) #x
#define TEXT(x) TEXT_(x)
constexpr char kRuntime[] = TEXT(CHROME_VERSION_MAJOR) "." TEXT(CHROME_VERSION_MINOR) "." TEXT(CHROME_VERSION_BUILD) "." TEXT(CHROME_VERSION_PATCH);

class App : public CefApp, public CefBrowserProcessHandler, public CefRenderProcessHandler {
 public:
  std::function<void()> ready;
  CefRefPtr<CefRenderProcessHandler> GetRenderProcessHandler() override { return this; }
  // In a page's process. What it had in its memory when it crashed may be a sign-in, and that goes onto no disk
  void OnWebKitInitialized() override { sys::Secret(); }
  CefRefPtr<CefBrowserProcessHandler> GetBrowserProcessHandler() override { return this; }
  void OnBeforeCommandLineProcessing(const CefString& type, CefRefPtr<CefCommandLine> line) override {
    if (!type.empty()) return;
    // The game goes on while another window covers it, as in the host's Chrome. The colors are those of any screen
    for (const char* one : {"disable-backgrounding-occluded-windows", "disable-renderer-backgrounding"}) line->AppendSwitch(one);
    line->AppendSwitchWithValue("force-color-profile", "srgb");
    sys::Switches(line);
  }
  void OnContextInitialized() override { ready(); }

 private:
  IMPLEMENT_REFCOUNTING(App);
};

int Run() {
  rlimit none{0, 0};
  setrlimit(RLIMIT_CORE, &none);  // for all our parts
  static Channel host;
  if (!sys::Load()) {
    Log("a part of the browser is missing");
    return 3;
  }
  std::string root;
  while (auto ask = host.Next()) {
    std::string what = ask->Text("do");
    if (what == "hello") {
      root = ask->Text("root");
      Json::List can{"socket", "field", "signin", "frames", "workers", "focus", "surface", "area"};
#ifdef TRIAL
      constexpr bool trial = true;
#else
      constexpr bool trial = false;
#endif
      host.Answer(*ask, {{"version", Channel::kVersion}, {"helper", "1"}, {"runtime", kRuntime}, {"backend", Profile::kBackend}, {"can", can}, {"trial", trial}});
      if (ask->Number("version") != Channel::kVersion) break;
      continue;
    }
    if (what != "open" || root.empty()) {
      host.Answer(*ask, {{"error", "order"}});
      continue;
    }
    std::string why;
    try {
      if (!sys::Locks()) throw Refusal{"sandbox"};
      static Shell& shell = *new Shell(host, *ask);  // the browser may still speak to it while it ends
      auto profile = std::make_unique<Profile>(root, ask->Text("profile"), ask->Text("origin"), std::max(0, ask->Number("patience")), kRuntime);
      CefSettings settings;
      CefString(&settings.root_cache_path) = profile->folder();
      CefString(&settings.cache_path) = profile->folder();
      CefString(&settings.log_file) = "/dev/null";
      settings.log_severity = LOGSEVERITY_FATAL;  // the browser writes addresses into its log
      settings.command_line_args_disabled = true;
      settings.background_color = 0xff0c1623;
      CefRefPtr<App> app(new App);
      app->ready = [&] { shell.Open(*ask); };
      char* none[] = {const_cast<char*>("taketurn-window"), nullptr};
      if (!CefInitialize(CefMainArgs(1, none), settings, app, nullptr)) {
        Log("the browser did not start: " + std::to_string(CefGetExitCode()));
        host.Answer(*ask, {{"error", "start"}});
        break;
      }
      sys::Menu([] { shell.Finish(); });
      host.Listen([](Ask one) { CefPostTask(TID_UI, base::BindOnce([](Ask one) { shell.Do(one); }, one)); },
                  [] { CefPostTask(TID_UI, base::BindOnce([] { shell.Finish(); })); });
      CefRunMessageLoop();
      CefShutdown();  // it writes what the site keeps, and waits for the other parts
      break;
    } catch (const Refusal& no) {
      host.Answer(*ask, {{"error", no.why}});
      break;
    }
  }
  host.Close();
  return 0;
}
}  // namespace

// The browser starts its parts by a fork with a new stack guard, and they come back through here
NO_STACK_PROTECTOR int main(int argc, char** argv) {
  // Each of these would change the browser from outside: its flags, its helpers, or where it writes
  for (char** one = environ; *one;) {
    std::string name(*one, strcspn(*one, "="));
    if (name.starts_with("CHROME_") || name.starts_with("CEF_")) unsetenv(name.c_str());
    else one++;
  }
#if defined(OS_LINUX)
  int code = CefExecuteProcess(CefMainArgs(argc, argv), new App, nullptr);
  if (code >= 0) return code;
#endif
  if (argc > 1 || isatty(0) || isatty(1)) {
    fprintf(stderr, "This is a part of TakeTurn, and taketurn-host starts it. To open a game: taketurn-host open\n");
    return 2;
  }
  return Run();
}
