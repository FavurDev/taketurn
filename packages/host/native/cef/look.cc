#include "look.h"

#include <algorithm>

#include "address.h"
#include "include/cef_devtools_message_observer.h"
#include "include/cef_image.h"
#include "include/cef_parser.h"

namespace {
constexpr char kRoot[] = "root";
constexpr char kPrefix[] = "taketurn/field/1 ", kAny[] = "taketurn/field/";
constexpr size_t kMost = 1024 * 1024;  // bytes, one line, by the protocol

// The two functions that we run in a page, in a world of their own beside its code. To look and to insert is one step in the first
constexpr char kInsert[] = R"((text, name) => {
  const marks = ['name', 'id', 'data-taketurn-field', 'aria-label', 'placeholder'];
  const ours = (one) => (one.tagName === 'TEXTAREA' || one.tagName === 'INPUT' && one.type === 'text')
    && !one.readOnly && !one.disabled && marks.some((mark) => one.getAttribute(mark) === name);
  let one = document.activeElement;
  while (one?.shadowRoot?.activeElement) one = one.shadowRoot.activeElement;
  if (!one || !ours(one)) return [...document.querySelectorAll('input, textarea')].some(ours) ? 'elsewhere' : 'none';
  if (!document.hasFocus()) return 'elsewhere';
  one.select();
  document.execCommand('insertText', false, text);
  return one.value === '' || one.value === text ? 'in' : 'cut';
})";
constexpr char kFocused[] = "() => document.hasFocus()";

class Ear : public CefDevToolsMessageObserver {
 public:
  explicit Ear(Look* to) : to_(to) {}
  bool OnDevToolsMessage(CefRefPtr<CefBrowser>, const void* message, size_t size) override {
    to_->Hear(static_cast<const char*>(message), size);
    return true;
  }

 private:
  Look* to_;  // as long as the window
  IMPLEMENT_REFCOUNTING(Ear);
};

// Of an address, only the site
std::string Site(const std::string& address) {
  bool blob = address.starts_with("blob:");
  std::string origin = address::Origin(blob ? address.substr(5) : address);
  if (!origin.empty()) return (blob ? "blob:" : "") + origin + "/";
  return blob ? "blob:" : address.starts_with("about:") ? "about:" : "";
}

// A frame as the host needs it
Json Frame(const Json& frame) {
  Json made = Make({{"id", frame["id"]}, {"url", Site(frame["url"].Text())}});
  if (frame["parentId"].As<std::string>()) made.Set("parentId", frame["parentId"]);
  return made;
}

Json Tree(const Json& tree, int deep) {
  Json made = Make({{"frame", Frame(tree["frame"])}});
  if (deep < 32 && !tree["childFrames"].All().empty()) {
    Json::List kept;
    for (const Json& one : tree["childFrames"].All()) kept.push_back(Tree(one, deep + 1));
    made.Set("childFrames", kept);
  }
  return made;
}
}  // namespace

Look::Look(CefRefPtr<CefBrowser> web, Channel& host) : web_(web), host_(host) {}

void Look::Attach() {
  if (!ear_) ear_ = web_->GetHost()->AddDevToolsMessageObserver(new Ear(this));
}

void Look::Detach() {
#ifndef TRIAL  // the build for tests goes on listening
  ear_ = nullptr;
#endif
}

void Look::Begin(std::function<void()> then) {
  if (on_) return then();
  on_ = true;
  Attach();
  sessions_.insert(kRoot);
  Into(kRoot, then);
}

void Look::End() {
  if (!on_) return;
  on_ = false;
  for (const std::string& session : sessions_)
    if (session != kRoot) Tell(kRoot, "Target.detachFromTarget", {{"sessionId", session}});
  sessions_.clear();
  worlds_.clear();
  Tell(kRoot, "Target.setAutoAttach", {{"autoAttach", false}, {"waitForDebuggerOnStart", false}, {"flatten", true}});
  Tell(kRoot, "Runtime.disable");
  Tell(kRoot, "Emulation.setFocusEmulationEnabled", {{"enabled", false}});
  Tell(kRoot, "Page.disable");
#ifndef TRIAL
  ear_ = nullptr;  // whatever comes now, we do not hear it
  auto left = std::move(waiting_);
  waiting_.clear();
  for (auto& [_, then] : left)
    if (then) then(nullptr);
#endif
}

// A page, or a frame with a process of its own
void Look::Into(const std::string& session, std::function<void()> then) {
  Tell(session, "Page.enable");
  Call(session, "Page.getFrameTree", Make({}), [this, session, then](const Json* found) {
    if (found && on_ && sessions_.contains(session)) {
      host_.Tell("frames", {{"session", session}, {"tree", Tree((*found)["frameTree"], 0)}});  // first: what comes next names these frames
      Tell(session, "Emulation.setFocusEmulationEnabled", {{"enabled", true}});  // a game often stops when another window is in front
      Tell(session, "Runtime.enable");  // it also says again what was printed before we came
      Tell(session, "Target.setAutoAttach", {{"autoAttach", true}, {"waitForDebuggerOnStart", false}, {"flatten", true}});
    }
    if (then) then();
  });
}

void Look::Hear(const char* data, size_t size) {
  std::string text(data, size);
  if (text.find("\"method\":\"Runtime.consoleAPICalled\"") < 40 && (text.find(kAny) == std::string::npos || size > 7 * kMost)) return;  // what else a page prints is not for us
  auto said = Json::Read(text);
  if (!said) return;
  if (int id = (*said)["id"].Number(); id >= 0) {
    auto found = waiting_.extract(id);
    if (const Json& result = (*said)["result"]; found && found.mapped()) found.mapped()(result.As<Json::Map>() ? &result : nullptr);
    return;
  }
  std::string session = (*said)["sessionId"].Text();
  if (session.empty()) session = kRoot;
  if (on_ && sessions_.contains(session)) Event((*said)["method"].Text(), session, (*said)["params"]);
}

void Look::Event(const std::string& name, const std::string& session, const Json& said) {
  Json kept = Make({});
  if (name == "Runtime.consoleAPICalled") {
    if (said["args"].All().size() != 1) return;
    std::string words = said["args"].All()[0]["value"].Text();
    if (!words.starts_with(kAny)) return;
    if (words.size() > kMost) return Log("a line of more than 1 MB");
    kept = Make({{"args", Json::List{Make({{"type", "string"}, {"value", words}})}}, {"executionContextId", said["executionContextId"]}});
  } else if (name == "Page.frameNavigated") {
    kept = Make({{"frame", Frame(said["frame"])}});
    worlds_.erase(session + " " + said["frame"]["id"].Text());
  } else if (name == "Runtime.executionContextCreated") {
    const Json &context = said["context"], &more = context["auxData"];
    kept = Make({{"context", Make({{"id", context["id"]}, {"auxData", more.As<Json::Map>() ? more : Make({})}})}});
  } else if (name == "Runtime.executionContextsCleared") {
    Forget(session);
  } else if (name == "Target.attachedToTarget") {
    std::string its = said["sessionId"].Text(), kind = said["targetInfo"]["type"].Text();
    if (kind != "iframe" && kind != "worker") return Tell(session, "Target.detachFromTarget", {{"sessionId", its}});
    kept = Make({{"sessionId", its}, {"targetInfo", Make({{"type", kind}, {"targetId", said["targetInfo"]["targetId"]}})}});
  } else if (name == "Target.detachedFromTarget") {
    std::string its = said["sessionId"].Text();
    kept = Make({{"sessionId", its}});
    sessions_.erase(its);
    Forget(its);
  } else if (name == "Page.frameAttached" || name == "Page.frameDetached" || name == "Runtime.executionContextDestroyed") {
    // Numbers and names of frames, and no address
    for (const char* one : {"frameId", "parentFrameId", "reason", "executionContextId", "executionContextUniqueId"})
      if (said[one].As<std::string>() || said[one].As<double>()) kept.Set(one, said[one]);
  } else {
    return;
  }
  host_.Tell("page", {{"method", name}, {"session", session}, {"params", kept}});
}

void Look::Forget(const std::string& session) {
  std::erase_if(worlds_, [&](const auto& one) { return one.first.starts_with(session + " "); });
}

// The host's yes or no to a frame or a worker that came
void Look::Child(const std::string& session, const std::string& parent, const std::string& kind) {
  if (!on_ || session.empty() || session == kRoot) return;
  if (kind == "frame") {
    sessions_.insert(session);
    Into(session);
  } else if (kind == "worker") {
    sessions_.insert(session);
    Tell(session, "Runtime.enable");
    Tell(session, "Target.setAutoAttach", {{"autoAttach", true}, {"waitForDebuggerOnStart", false}, {"flatten", true}});
  } else {
    sessions_.erase(session);
    Tell(parent.empty() ? kRoot : parent, "Target.detachFromTarget", {{"sessionId", session}});
  }
}

bool Look::IsRequest(const std::string& text) {
  return text.starts_with(std::string(kPrefix) + "{") && text.size() <= kMost && std::none_of(text.begin(), text.end(), [](unsigned char one) { return one < ' '; });
}

// Into the marked field, when that one has the focus
void Look::Mark(const std::string& session, const std::string& frame, const std::string& text, Said then) {
  if (!on_ || !sessions_.contains(session)) return then("gone");
  Run(session, frame, kInsert, {text, "taketurn-field"}, [then](Json said) { then(said.As<std::string>() ? said.Text() : "gone"); });
}

// As if typed, into what has the focus in one of these frames. The browser gives the text to that frame's process alone
void Look::Type(std::vector<std::pair<std::string, std::string>> its, const std::string& text, std::function<bool()> still, Said then) {
  while (!its.empty() && (its.front().first == kRoot || !sessions_.contains(its.front().first))) its.erase(its.begin());
  if (its.empty() || !on_) return then("elsewhere");
  auto [session, frame] = its.front();
  its.erase(its.begin());
  Run(session, frame, kFocused, {}, [=, this](Json said) {
    bool has = said.Yes();
#ifdef TRIAL
    has |= said.As<bool>() && pretend;
#endif
    if (!has) return Type(its, text, still, then);
    if (!on_ || !still()) return then("held");
    Call(session, "Input.insertText", Make({{"text", text}}), [then](const Json* done) { then(done ? "in" : "gone"); });
  });
}

void Look::Run(const std::string& session, const std::string& frame, const char* code, const std::vector<std::string>& given, std::function<void(Json)> then) {
  std::string where = session + " " + frame;
  Json::List words;
  for (const std::string& one : given) words.push_back(Make({{"value", one}}));
  auto run = [=, this](int world) {
    Json what = Make({{"functionDeclaration", code}, {"executionContextId", world}, {"returnByValue", true}, {"arguments", words}});
    Call(session, "Runtime.callFunctionOn", what, [=, this](const Json* said) {
      if (said && !(*said)["exceptionDetails"].As<Json::Map>()) return then((*said)["result"]["value"]);
      worlds_.erase(where);  // that frame loads again
      then(nullptr);
    });
  };
  if (auto found = worlds_.find(where); found != worlds_.end()) return run(found->second);
  Call(session, "Page.createIsolatedWorld", Make({{"frameId", frame}, {"worldName", "taketurn"}}), [=, this](const Json* made) {
    if (!made || !on_) return then(nullptr);
    run(worlds_[where] = (*made)["executionContextId"].Number());
  });
}

void Look::Clean(std::function<void(bool)> then) {
  Attach();
  Call(kRoot, "Network.clearBrowserCookies", Make({}), [=, this](const Json* cookies) {
    bool so_far = cookies;
    Call(kRoot, "Network.clearBrowserCache", Make({}), [=, this](const Json* cache) {
      bool both = so_far && cache;
      Call(kRoot, "Storage.clearDataForOrigin", Make({{"origin", "*"}, {"storageTypes", "all"}}), [=, this](const Json* rest) {
        Detach();
        then(both && rest);
      });
    });
  });
}

void Look::Key(const std::string& key, const std::string& code, int number, const std::string& text, bool up) {
  Json what = Make({{"type", up ? "keyUp" : text.empty() ? "rawKeyDown" : "keyDown"}, {"key", key}, {"code", code}, {"windowsVirtualKeyCode", number}});
  if (!text.empty() && !up) what.Set("text", text);
  Call(kRoot, "Input.dispatchKeyEvent", what, nullptr);
}

void Look::Picture(std::function<void(int, int, std::string)> then) {
  Attach();
  Call(kRoot, "Page.captureScreenshot", Make({{"format", "png"}, {"optimizeForSpeed", true}}), [then, this](const Json* said) {
    int wide = 0, high = 0;
    std::string pixels;
    if (auto png = said ? CefBase64Decode((*said)["data"].Text()) : nullptr) {
      auto image = CefImage::CreateImage();
      image->AddPNG(1, png->GetRawData(), png->GetSize());
      if (auto all = image->GetAsBitmap(1, CEF_COLOR_TYPE_BGRA_8888, CEF_ALPHA_TYPE_OPAQUE, wide, high)) pixels = CefBase64Encode(all->GetRawData(), all->GetSize());
    }
    if (!on_ && waiting_.empty()) Detach();
    pixels.empty() ? then(0, 0, "") : then(wide, high, std::move(pixels));
  });
}

void Look::Call(const std::string& session, const std::string& method, Json what, Result then) {
  Json said = Make({{"id", ++id_}, {"method", method}, {"params", std::move(what)}});
  if (session != kRoot) said.Set("sessionId", session);
  int id = id_;
  if (then) waiting_[id] = then;
  std::string text = said.Write();
  if (web_->GetHost()->SendDevToolsMessage(text.data(), text.size())) return;
  waiting_.erase(id);
  Log("not sent: " + method);
  if (then) then(nullptr);
}

void Look::Tell(const std::string& session, const std::string& method, Fields what) { Call(session, method, Make(what), nullptr); }

#ifdef TRIAL
void Look::Raw(const std::string& session, const std::string& method, const std::string& params, Result then) {
  Attach();
  Call(session.empty() ? kRoot : session, method, Json::Read(params).value_or(Make({})), then);
}
#endif
