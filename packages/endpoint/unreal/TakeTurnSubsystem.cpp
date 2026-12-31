// TakeTurn endpoint 1.0.0 for Unreal, the other half of TakeTurnSubsystem.h. MIT license.
#include "TakeTurnSubsystem.h"

#include "Blueprint/BlueprintExceptionInfo.h"
#include "Engine/Engine.h"
#include "Engine/GameInstance.h"
#include "Engine/GameViewportClient.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerInput.h"
#include "GeneralProjectSettings.h"
#include "HAL/IConsoleManager.h"
#include "Kismet/GameplayStatics.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Misc/CoreDelegates.h"
#include "Misc/EngineVersionComparison.h"
#include "UObject/Script.h"
#include "UObject/Stack.h"
#include "Widgets/SWindow.h"

#if PLATFORM_WINDOWS
#include "Windows/AllowWindowsPlatformTypes.h"
#endif
THIRD_PARTY_INCLUDES_START
#define TAKETURN_IMPLEMENTATION
#include "taketurn.hpp"
THIRD_PARTY_INCLUDES_END
#if PLATFORM_WINDOWS
#include "Windows/HideWindowsPlatformTypes.h"
#endif

using taketurn::Json;

// Play In Editor has no command line of its own.
static TAutoConsoleVariable<bool> CVarTakeTurn(TEXT("taketurn"), false, TEXT("1: TakeTurn can play the game the next time you press Play"));

bool UTakeTurnSubsystem::ShouldCreateSubsystem(UObject* Outer) const
{
#if UE_BUILD_SHIPPING
	return false;
#else
	return taketurn::Endpoint::wanted(TCHAR_TO_UTF8(FCommandLine::Get())) || (GIsEditor && CVarTakeTurn.GetValueOnGameThread());
#endif
}

void UTakeTurnSubsystem::Initialize(FSubsystemCollectionBase& Collection)
{
	Super::Initialize(Collection);
	Agent.name = TCHAR_TO_UTF8(FApp::GetProjectName());
	Agent.version = TCHAR_TO_UTF8(*GetDefault<UGeneralProjectSettings>()->ProjectVersion);
	Agent.log = [](const std::string& Words) { UE_LOG(LogTemp, Warning, TEXT("%s"), UTF8_TO_TCHAR(Words.c_str())); };
	Agent.set_title = [](const std::string& Title)
	{
		const TSharedPtr<SWindow> Window = GEngine && GEngine->GameViewport ? GEngine->GameViewport->GetWindow() : TSharedPtr<SWindow>();
		if (Window.IsValid()) Window->SetTitle(FText::FromString(UTF8_TO_TCHAR(Title.c_str())));
	};
	Agent.tool("reset", "Open the level again", {{"seed", 1}}, [this](const Json& Args) { return OpenAgain(Args); });
	FCoreDelegates::OnHandleSystemEnsure.AddUObject(this, &UTakeTurnSubsystem::OnEnsure);
	FCoreDelegates::OnHandleSystemError.AddUObject(this, &UTakeTurnSubsystem::OnFatal);
	FBlueprintCoreDelegates::OnScriptException.AddUObject(this, &UTakeTurnSubsystem::OnScript);
	bReady = true;
}

void UTakeTurnSubsystem::Deinitialize()
{
	bReady = false;
	FCoreDelegates::OnHandleSystemEnsure.RemoveAll(this);
	FCoreDelegates::OnHandleSystemError.RemoveAll(this);
	FBlueprintCoreDelegates::OnScriptException.RemoveAll(this);
	Agent.stop();
	Super::Deinitialize();
}

TStatId UTakeTurnSubsystem::GetStatId() const
{
	RETURN_QUICK_DECLARE_CYCLE_STAT(UTakeTurnSubsystem, STATGROUP_Tickables);
}

// Unreal calls this after the actors have moved.
void UTakeTurnSubsystem::Tick(float DeltaTime)
{
	if (Agent.title.empty())  // the first time: now there is a window
	{
		const TSharedPtr<SWindow> Window = GEngine && GEngine->GameViewport ? GEngine->GameViewport->GetWindow() : TSharedPtr<SWindow>();
		Agent.title = Window.IsValid() ? std::string(TCHAR_TO_UTF8(*Window->GetTitle().ToString())) : Agent.name;
		Agent.start("?taketurn=1");
	}
	Agent.frame();
	PressKeys();
}

// --- What the game shares ---

void UTakeTurnSubsystem::State(const UObject* Owner, TFunction<Json()> Look)
{
	Agent.state = [this, Alive = TWeakObjectPtr<const UObject>(Owner), Look = MoveTemp(Look)]
	{
		const UWorld* World = GetWorld();
		return Alive.IsValid() && World && World->HasBegunPlay() ? Look() : Json();
	};
}

UTakeTurnSubsystem::FRun UTakeTurnSubsystem::Guarded(const UObject* Owner, FRun Run) const
{
	return [Alive = TWeakObjectPtr<const UObject>(Owner), Run = MoveTemp(Run)](const Json& Args)
	{
		return Alive.IsValid() ? Run(Args) : Json{{"error", "This is not there in the level that plays now"}};
	};
}

void UTakeTurnSubsystem::Action(const UObject* Owner, const char* Name, const char* What, const Json& Args, FRun Run)
{
	Agent.action(Name, What, Args, Guarded(Owner, MoveTemp(Run)));
}

void UTakeTurnSubsystem::Tool(const UObject* Owner, const char* Name, const char* What, const Json& Args, FRun Run)
{
	Agent.tool(Name, What, Args, Guarded(Owner, MoveTemp(Run)));
}

// --- Keys ---

void UTakeTurnSubsystem::Stick(const char* Name, const char* What, FKey Left, FKey Right, FKey Up, FKey Down)
{
	Agent.stick(Name, What, Up.IsValid() ? std::vector<std::string>{"x", "z"} : std::vector<std::string>{"x"});
	Bind("x", -1, Left);
	Bind("x", 1, Right);
	Bind("z", -1, Up);
	Bind("z", 1, Down);
}

void UTakeTurnSubsystem::Button(const char* Name, const char* What, FKey Key, float Seconds)
{
	Agent.button(Name, What, Seconds);
	Bind(Name, 1, Key);
}

void UTakeTurnSubsystem::Bind(const std::string& Held, float Sign, const FKey& Key)
{
	Presses.RemoveAll([&](const FPress& One) { return One.Held == Held && One.Sign == Sign; });
	if (Key.IsValid()) Presses.Add({Held, Sign, Key});
}

// Through the player controller, so that the game's own mapping sees the key, Enhanced Input too.
static void SendKey(APlayerController& To, const FKey& Key, bool bDown)
{
	const EInputEvent Event = bDown ? IE_Pressed : IE_Released;
#if UE_VERSION_OLDER_THAN(5, 6, 0)
	To.InputKey(FInputKeyParams(Key, Event, bDown ? 1.0 : 0.0));
#else
	To.InputKey(FInputKeyEventArgs::CreateSimulated(Key, Event, bDown ? 1.0f : 0.0f));
#endif
}

void UTakeTurnSubsystem::PressKeys()
{
	const UWorld* World = GetWorld();
	APlayerController* Now = World ? World->GetFirstPlayerController() : nullptr;
	if (Now != Player.Get()) KeysDown.Empty();  // a new level has a new one, which holds nothing
	Player = Now;
	if (!Now) return;
	TSet<FKey> Wanted;
	for (const FPress& One : Presses)
		if (Agent.axis(One.Held) * One.Sign > 0.3f) Wanted.Add(One.Key);
	for (const FKey& Key : KeysDown)
		if (!Wanted.Contains(Key)) SendKey(*Now, Key, false);
	for (const FKey& Key : Wanted)
		if (!KeysDown.Contains(Key)) SendKey(*Now, Key, true);
	KeysDown = Wanted;
}

// --- Reset ---

// OpenLevel only asks for the level. The answer waits until its actors have begun to play.
Json UTakeTurnSubsystem::OpenAgain(const Json& Args)
{
	UWorld* World = GetWorld();
	if (World && !bOpening)
	{
		bOpening = true;
		OldWorld = World;
		GiveUpAt = FPlatformTime::Seconds() + 50;
		const int32 Seed = Args["seed"].number<int32>();
		// The engine draws from these two as well. For the very same run, read ?seed= in InitGame into an FRandomStream.
		FMath::RandInit(Seed);
		FMath::SRandInit(Seed);
		UGameplayStatics::OpenLevel(World, FName(*UGameplayStatics::GetCurrentLevelName(World)), true, FString::Printf(TEXT("seed=%d"), Seed));
	}
	const bool bPlays = World && World != OldWorld.Get() && World->HasBegunPlay();
	if (!bPlays && FPlatformTime::Seconds() < GiveUpAt) return taketurn::not_yet();
	bOpening = false;
	return bPlays ? Json() : Json{{"error", "The level did not open again in 50 seconds"}};
}

// --- Errors ---

// GErrorHist holds "Assertion failed: Hero [File:C:\Hop\Hero.cpp] [Line: 88] ", and then the message on a line of its own.
static void LastError(const FString& Hist, std::string& Message, std::string& Where)
{
	FString What = Hist, Place, File, Line, More, Rest;
	if (What.Split(TEXT("[File:"), &What, &Place) && Place.Split(TEXT("] [Line: "), &File, &Line) && Line.Split(TEXT("]"), &Line, &More))
	{
		Where = TCHAR_TO_UTF8(*FString::Printf(TEXT("%s:%d"), *File, FCString::Atoi(*Line)));
		More = More.TrimStartAndEnd();
		More.Split(TEXT("\n"), &More, &Rest);  // below it can be a long stack
	}
	Message = TCHAR_TO_UTF8(*(What + More).TrimStartAndEnd());
}

// A failed ensure. The game plays on. This can be on any thread.
void UTakeTurnSubsystem::OnEnsure()
{
	std::string Message, Where;
	LastError(GErrorHist, Message, Where);
	Agent.crashed(Message, Where);
}

// A failed check, a fatal log line or a segfault. The program ends when this returns.
void UTakeTurnSubsystem::OnFatal()
{
	std::string Message, Where;
	const FString Hist = GErrorHist;
	// A segfault writes nothing here before it calls us, so an ensure in it is an old one.
	if (!Hist.StartsWith(TEXT("Ensure condition failed"))) LastError(Hist, Message, Where);
	Agent.died(Message.empty() ? "The game crashed. Its log says why" : Message, Where);
}

// An error in a Blueprint, such as "Accessed None". A Blueprint has no lines, so "where" is its class and function.
void UTakeTurnSubsystem::OnScript(const UObject* Object, const FFrame& Stack, const FBlueprintExceptionInfo& Info)
{
	const EBlueprintExceptionType::Type Type = Info.GetType();
	if (Type == EBlueprintExceptionType::Breakpoint || Type == EBlueprintExceptionType::Tracepoint || Type == EBlueprintExceptionType::WireTracepoint) return;
	// Unreal stops logging the stack as soon as somebody listens here.
	UE_LOG(LogTemp, Warning, TEXT("%s\n%s"), *Info.GetDescription().ToString(), *Stack.GetStackTrace());
	const FString Where = Stack.Node ? GetNameSafe(Stack.Node->GetOuter()) + TEXT(".") + Stack.Node->GetName() : FString();
	Agent.crashed(TCHAR_TO_UTF8(*Info.GetDescription().ToString()), TCHAR_TO_UTF8(*Where));
}
