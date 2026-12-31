#import <Cocoa/Cocoa.h>
#include <libproc.h>
#include <sys/sysctl.h>
#include <unistd.h>

#include <map>

#include "include/cef_application_mac.h"
#include "include/wrapper/cef_library_loader.h"
#include "system.h"

namespace {
std::function<void()> quits;

std::vector<int> Everyone() {
  std::vector<int> all(proc_listpids(PROC_ALL_PIDS, 0, nullptr, 0) / sizeof(int) + 64);
  int bytes = proc_listpids(PROC_ALL_PIDS, 0, all.data(), static_cast<int>(all.size() * sizeof(int)));
  all.resize(bytes > 0 ? bytes / sizeof(int) : 0);
  return all;
}

// The words that a program of this user was started with, each one between two zeros
std::string Words(int pid) {
  int most = 0, what[] = {CTL_KERN, KERN_ARGMAX}, its[] = {CTL_KERN, KERN_PROCARGS2, pid};
  size_t size = sizeof most;
  if (sysctl(what, 2, &most, &size, nullptr, 0)) return "";
  std::string all(most, 0);
  size = all.size();
  if (sysctl(its, 3, all.data(), &size, nullptr, 0)) return "";
  all.resize(size);
  return all;
}

NSMenuItem* Item(NSMenu* in, NSString* title, SEL does, NSString* key) { return [in addItemWithTitle:title action:does keyEquivalent:key]; }
}  // namespace

// Chromium needs to know when an event is under way
@interface TakeTurnApplication : NSApplication <CefAppProtocol>
@property(nonatomic, getter=isHandlingSendEvent) BOOL handlingSendEvent;
@end

@implementation TakeTurnApplication
- (void)sendEvent:(NSEvent*)event {
  CefScopedSendingEvent under_way;
  [super sendEvent:event];
}
// The real one ends the program at once, and what the player signed in to would be lost
- (void)terminate:(id)sender {
  if (quits) quits();
}
@end

@interface TakeTurnDelegate : NSObject <NSApplicationDelegate>
@end

@implementation TakeTurnDelegate
- (BOOL)applicationSupportsSecureRestorableState:(NSApplication*)app {
  return YES;
}
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication*)app {
  if (quits) quits();
  return NSTerminateCancel;
}
@end

namespace sys {
bool Load() {
  static CefScopedLibraryLoader loader;
  if (!loader.LoadInMain()) return false;
  // After a crash the system would ask if it shall open the old windows again
  [[NSUserDefaults standardUserDefaults] registerDefaults:@{@"ApplePersistenceIgnoreState" : @YES, @"NSQuitAlwaysKeepsWindows" : @NO}];
  [TakeTurnApplication sharedApplication];
  static TakeTurnDelegate* ours = [[TakeTurnDelegate alloc] init];
  NSApp.delegate = ours;
  return true;
}

bool Locks() { return true; }  // the system's own sandbox, and each helper of ours ends when it does not get it

void Secret() {}  // no core file is written, and the system's own report has no memory in it

// Else the browser asks for a key in the player's keychain, under the name that every program with this browser shares.
// So a sign-in is guarded by the rights of its folder, as on Linux
void Switches(CefRefPtr<CefCommandLine> line) { line->AppendSwitch("use-mock-keychain"); }

// Without it Cmd+C, Cmd+V and Cmd+Q do nothing
void Menu(std::function<void()> quit) {
  quits = quit;
  NSMenu *all = [[NSMenu alloc] init], *app = [[NSMenu alloc] initWithTitle:@"TakeTurn"], *edit = [[NSMenu alloc] initWithTitle:@"Edit"],
         *window = [[NSMenu alloc] initWithTitle:@"Window"];
  Item(app, @"Hide TakeTurn", @selector(hide:), @"h");
  Item(app, @"Quit TakeTurn", @selector(terminate:), @"q");
  Item(edit, @"Undo", @selector(undo:), @"z");
  Item(edit, @"Redo", @selector(redo:), @"Z");
  [edit addItem:[NSMenuItem separatorItem]];
  Item(edit, @"Cut", @selector(cut:), @"x");
  Item(edit, @"Copy", @selector(copy:), @"c");
  Item(edit, @"Paste", @selector(paste:), @"v");
  Item(edit, @"Select All", @selector(selectAll:), @"a");
  Item(window, @"Minimize", @selector(performMiniaturize:), @"m");
  Item(window, @"Close", @selector(performClose:), @"w");
  for (NSMenu* one in @[ app, edit, window ]) [all addItemWithTitle:one.title action:nil keyEquivalent:@""].submenu = one;
  NSApp.mainMenu = all;
}

std::string Number(CefRefPtr<CefWindow> window) {
  NSView* view = (__bridge NSView*)window->GetWindowHandle();
  return std::to_string(view.window.windowNumber);
}

void Raise(CefRefPtr<CefWindow> window) {
  [NSApp activateIgnoringOtherApps:YES];
  window->Activate();
}

std::vector<int> Family() {
  std::multimap<int, int> children;
  for (int pid : Everyone()) {
    proc_bsdshortinfo about;
    if (pid > 0 && proc_pidinfo(pid, PROC_PIDT_SHORTBSDINFO, 0, &about, sizeof about) == sizeof about) children.emplace(about.pbsi_ppid, pid);
  }
  std::vector<int> found{getpid()};
  for (size_t at = 0; at < found.size(); at++)
    for (auto [one, last] = children.equal_range(found[at]); one != last; ++one) found.push_back(one->second);
  return found;
}

bool Used(const std::string& folder) {
  std::string word = "--user-data-dir=" + folder;
  for (int pid : Everyone()) {
    char path[PROC_PIDPATHINFO_MAXSIZE] = "";
    // Only a program of ours can work for this folder, and to read the words of every program would take long
    if (pid <= 0 || pid == getpid() || proc_pidpath(pid, path, sizeof path) <= 0 || !strstr(path, "taketurn-window")) continue;
    if (Words(pid).find(word + '\0') != std::string::npos) return true;
  }
  return false;
}
}  // namespace sys
