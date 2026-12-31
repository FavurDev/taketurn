// Which addresses this window opens, and how it names them.
#pragma once

#include <string>

namespace address {
std::string Origin(const std::string& address);                          // scheme, name and port, in one form. Empty for one that we do not open
bool May(const std::string& address, const std::string& home);           // may this window go there? home: the origin that the host opened
bool SignsIn(const std::string& address, const std::string& opened);     // it looks like a page for signing in, and it is not the page that was opened
std::string Title(const std::string& title, const std::string& address);  // a page's title, safe to stand in ours. Empty when it holds a part of the address
}  // namespace address
