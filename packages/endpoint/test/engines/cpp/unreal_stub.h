// Stand-ins for the parts of Unreal that TakeTurnSubsystem uses, with Epic's signatures, so that the compiler can read
// it here. build.bat makes the engine's header names out of this one file. Nothing of it is ever shipped.
#pragma once
#include <cstdint>
#include <cwchar>
#include <functional>
#include <memory>
#include <set>
#include <string>
#include <vector>

#define PLATFORM_WINDOWS 1
#define UE_BUILD_SHIPPING 0
#define THIRD_PARTY_INCLUDES_START __pragma(warning(push)) __pragma(warning(disable : 4668))
#define THIRD_PARTY_INCLUDES_END __pragma(warning(pop))
#define UCLASS(...)
#define GENERATED_BODY() using Super = UGameInstanceSubsystem;
#define TEXT(x) L##x
#define check(x) ((void)(x))
#define verify(x) ((void)(x))
#define PI (3.1415926535897932f)
#define TCHAR_TO_UTF8(x) (const char*)(FNarrow(x).S.c_str())
#define UTF8_TO_TCHAR(x) (const TCHAR*)(FWide(x).S.c_str())
#define UE_LOG(Category, Level, Format, ...) FString::Printf(Format, ##__VA_ARGS__)
#define RETURN_QUICK_DECLARE_CYCLE_STAT(Id, Group) return TStatId()
#ifndef STUB_MINOR
#define STUB_MINOR 6
#endif
#define UE_VERSION_OLDER_THAN(Major, Minor, Patch) (STUB_MINOR < Minor)

using TCHAR = wchar_t;
using int32 = std::int32_t;
using uint8 = std::uint8_t;
struct FNarrow { std::string S; FNarrow(const TCHAR* X) { while (*X) S += static_cast<char>(*X++); } };
struct FWide { std::wstring S; FWide(const char* X) { while (*X) S += static_cast<unsigned char>(*X++); } };
template <class T> std::remove_reference_t<T>&& MoveTemp(T&& X) { return static_cast<std::remove_reference_t<T>&&>(X); }

struct FString {
	std::wstring S;
	FString() = default;
	FString(const TCHAR* X) : S(X) {}
	const TCHAR* operator*() const { return S.c_str(); }
	bool StartsWith(const FString& X) const { return S.compare(0, X.S.size(), X.S) == 0; }
	FString TrimStartAndEnd() const { return *this; }
	bool Split(const FString&, FString*, FString*) const { return true; }
	template <class... A> static FString Printf(const TCHAR* F, A...) { return F; }
	const TCHAR* begin() const { return S.c_str(); }
	const TCHAR* end() const { return S.c_str() + S.size(); }
};
inline FString operator+(const FString& A, const FString& B) { return (A.S + B.S).c_str(); }
struct FCString { static int32 Atoi(const TCHAR* X) { return static_cast<int32>(std::wcstol(X, nullptr, 10)); } };
struct FName { FName(const TCHAR*) {} };
struct FText { FString S; static FText FromString(FString X) { return {X}; } const FString& ToString() const { return S; } };

template <class F> struct TFunction;
template <class R, class... A> struct TFunction<R(A...)> {
	std::function<R(A...)> F;
	TFunction() = default;
	template <class G, class = std::enable_if_t<!std::is_same_v<std::decay_t<G>, TFunction>>> TFunction(G&& X) : F(std::forward<G>(X)) {}
	R operator()(A... X) const { return F(X...); }
};
template <class T> struct TArray {
	std::vector<T> V;
	void Add(T X) { V.push_back(X); }
	template <class P> int32 RemoveAll(const P& X) { for (auto I = V.begin(); I != V.end();) I = X(*I) ? V.erase(I) : I + 1; return 0; }
	auto begin() const { return V.begin(); }
	auto end() const { return V.end(); }
};
template <class T> struct TSet {
	std::set<T> V;
	void Add(T X) { V.insert(X); }
	void Empty() { V.clear(); }
	bool Contains(const T& X) const { return V.count(X) > 0; }
	auto begin() const { return V.begin(); }
	auto end() const { return V.end(); }
};
template <class T> struct TSharedPtr {
	std::shared_ptr<T> P;
	bool IsValid() const { return P != nullptr; }
	T* operator->() const { return P.get(); }
};
template <class T> struct TWeakObjectPtr {
	T* P = nullptr;
	TWeakObjectPtr() = default;
	TWeakObjectPtr(T* X) : P(X) {}
	T* Get() const { return P; }
	bool IsValid() const { return P != nullptr; }
};
struct FVector { union { struct { double X, Y, Z; }; double XYZ[3]; }; FVector(double A, double B, double C) : X(A), Y(B), Z(C) {} };
struct FVector2D { union { struct { double X, Y; }; double XY[2]; }; FVector2D(double A, double B) : X(A), Y(B) {} };

template <class F> struct TMulticastDelegate;
template <class... A> struct TMulticastDelegate<void(A...)> {
	template <class U> void AddUObject(U*, void (U::*)(A...)) {}
	void RemoveAll(const void*) {}
};
struct UWorld;
struct UObject {
	virtual ~UObject() = default;
	virtual UWorld* GetWorld() const { return nullptr; }
	bool IsTemplate() const { return false; }
	UObject* GetOuter() const { return nullptr; }
	FString GetName() const { return {}; }
};
struct UFunction : UObject {};
inline FString GetNameSafe(const UObject*) { return {}; }
template <class T> const T* GetDefault() { static T X; return &X; }

struct FKey { int32 Id = 0; bool IsValid() const { return Id != 0; } bool operator<(const FKey& O) const { return Id < O.Id; } };
struct EKeys { static inline const FKey A{1}, D{2}, W{3}, S{4}, SpaceBar{5}; };
enum EInputEvent { IE_Pressed, IE_Released };
struct FInputKeyParams { FInputKeyParams(FKey, EInputEvent, double, bool = false) {} };
struct FInputKeyEventArgs { static FInputKeyEventArgs CreateSimulated(const FKey&, const EInputEvent, const float, const int32 = -1) { return {}; } };
struct APlayerController : UObject {
#if STUB_MINOR < 6
	virtual bool InputKey(const FInputKeyParams&) { return true; }
#else
	virtual bool InputKey(const FInputKeyEventArgs&) { return true; }
#endif
};
struct UWorld : UObject { bool HasBegunPlay() const { return true; } APlayerController* GetFirstPlayerController() const { return nullptr; } };

struct FSubsystemCollectionBase {};
struct UGameInstance;
struct UGameInstanceSubsystem : UObject {
	virtual bool ShouldCreateSubsystem(UObject*) const { return true; }
	virtual void Initialize(FSubsystemCollectionBase&) {}
	virtual void Deinitialize() {}
};
struct TStatId {};
enum class ETickableTickType : uint8 { Conditional, Always, Never };
struct FTickableGameObject {
	virtual ~FTickableGameObject() = default;
	virtual void Tick(float) = 0;
	virtual TStatId GetStatId() const = 0;
	virtual bool IsTickable() const { return true; }
	virtual bool IsTickableWhenPaused() const { return false; }
	virtual ETickableTickType GetTickableTickType() const { return ETickableTickType::Conditional; }
	virtual UWorld* GetTickableGameObjectWorld() const { return nullptr; }
};
struct SWindow { FText GetTitle() const { return {}; } void SetTitle(const FText&) {} };
struct UGameViewportClient { TSharedPtr<SWindow> GetWindow() { return {}; } };
struct UEngine { UGameViewportClient* GameViewport = nullptr; };
inline UEngine* GEngine = nullptr;
inline bool GIsEditor = true;
inline TCHAR GErrorHist[16384];
struct UGeneralProjectSettings { FString ProjectVersion; };
template <class T> struct TAutoConsoleVariable { TAutoConsoleVariable(const TCHAR*, const T&, const TCHAR*) {} T GetValueOnGameThread() const { return T(); } };
struct UGameplayStatics {
	static void OpenLevel(const UObject*, FName, bool = true, FString = FString()) {}
	static FString GetCurrentLevelName(const UObject*, bool = true) { return {}; }
};
struct FApp { static const TCHAR* GetProjectName() { return L""; } };
struct FCommandLine { static const TCHAR* Get() { return L""; } };
struct FPlatformTime { static double Seconds() { return 0; } };
struct FMath { static void RandInit(int32) {} static void SRandInit(int32) {} };
struct FCoreDelegates { static inline TMulticastDelegate<void()> OnHandleSystemEnsure, OnHandleSystemError; };
struct FFrame { UFunction* Node = nullptr; FString GetStackTrace() const { return {}; } };
namespace EBlueprintExceptionType { enum Type { Breakpoint, Tracepoint, WireTracepoint, AccessViolation }; }
struct FBlueprintExceptionInfo { EBlueprintExceptionType::Type GetType() const { return EBlueprintExceptionType::AccessViolation; } const FText& GetDescription() const { static FText X; return X; } };
struct FBlueprintCoreDelegates { static inline TMulticastDelegate<void(const UObject*, const FFrame&, const FBlueprintExceptionInfo&)> OnScriptException; };
