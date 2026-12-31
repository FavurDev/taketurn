// The saved browser of one site: browsers/c1-(hash of its origin), in the host's own folder. One window has it at a time, from before
// the browser starts until all of the browser is gone.
#pragma once

#include <string>

struct Refusal {
  std::string why;
};

class Profile {
 public:
  static constexpr char kFormat[] = "taketurn-profile/1", kBackend[] = "cef";

  // Take the profile, or throw a Refusal: "busy", "folder", "profile" or "older"
  Profile(const std::string& root, const std::string& name, const std::string& origin, int patience, const std::string& runtime);
  ~Profile();
  Profile(const Profile&) = delete;

  const std::string& folder() const { return folder_; }  // the browser's own files

 private:
  void Bind(const std::string& origin);
  void Fits(const std::string& runtime);

  std::string home_, folder_;
  int lease_ = -1;
};
