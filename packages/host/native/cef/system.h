// What differs from one system to the next. system_linux.cc and system_mac.mm have it, and the rest of the program is the same on both.
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "include/cef_command_line.h"
#include "include/views/cef_window.h"

namespace sys {
bool Load();                                       // the browser's library, before any word to it
bool Locks();                                      // can a page be locked in here?
void Secret();                                     // in a page's process: what is in its memory goes onto no disk
void Switches(CefRefPtr<CefCommandLine> line);     // the browser's flags that this system needs
void Menu(std::function<void()> quit);             // the program's own menu, where a program has one
std::string Number(CefRefPtr<CefWindow> window);   // the window's number, or nothing where it has none
void Raise(CefRefPtr<CefWindow> window);           // to the front, with the keyboard
std::vector<int> Family();                         // every process of ours, and this one first
bool Used(const std::string& folder);              // another process still works for this saved browser
}  // namespace sys
