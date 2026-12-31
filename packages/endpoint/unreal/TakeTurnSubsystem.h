// TakeTurn endpoint 1.0.0 for Unreal 5.4 and newer. MIT license. Does nothing unless the game is started with ?taketurn=1.
//
// Checked against Epic's documentation and compiled against stand-ins. It has NOT run in the real Unreal yet.
//
// Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it.
// 1. Copy this file, TakeTurnSubsystem.cpp and taketurn.hpp into Source/YourGame/.
// 2. In YourGame.Build.cs, add "InputCore", "SlateCore" and "EngineSettings" to PublicDependencyModuleNames.
// 3. In your game mode, with #include "TakeTurnSubsystem.h":
//
//     void AMyGameMode::BeginPlay()
//     {
//         Super::BeginPlay();
//         if (auto* Agent = GetGameInstance()->GetSubsystem<UTakeTurnSubsystem>())  // null when nobody asked for it
//         {
//             Agent->State(this, [this] { return taketurn::Json{{"player", Hero->GetActorLocation()}, {"score", Score}, {"over", bOver}}; });
//             Agent->About({{"player", "In cm. x is north, y is east, z is up"}});
//             Agent->Stick("move", "Walk. Holds until changed. 0 stops", EKeys::A, EKeys::D, EKeys::W, EKeys::S);
//             Agent->Button("jump", "Jump, from the ground", EKeys::SpaceBar);
//         }
//     }
//
// Start the game with ?taketurn=1. In the editor type "taketurn 1" into the console, and then press Play.
// A project with Blueprints only: Tools, New C++ Class, Game Mode Base makes the C++ side. There is no Blueprint node for this.
#pragma once

#include "CoreMinimal.h"
#include "InputCoreTypes.h"
#include "Subsystems/GameInstanceSubsystem.h"
#include "Tickable.h"
#include "taketurn.hpp"
#include "TakeTurnSubsystem.generated.h"

struct FBlueprintExceptionInfo;
struct FFrame;

UCLASS()
class UTakeTurnSubsystem : public UGameInstanceSubsystem, public FTickableGameObject
{
	GENERATED_BODY()

public:
	using FRun = TFunction<taketurn::Json(const taketurn::Json& Args)>;

	// The Owner is the object that your function uses, mostly `this`. When a new level has taken it away, the function is
	// not called any more. Calling these again, from the next level's BeginPlay, replaces what was there.

	// What a good player looks at. An FVector, an FVector2D and a TArray go in as they are, an FString through Text().
	void State(const UObject* Owner, TFunction<taketurn::Json()> Look);
	// What a value means, in a few words.
	void About(const taketurn::Json& Words) { Agent.about = Words; }
	// What the player can do beside Stick and Button. Args is {{"slot", 1}}. {{"error", "why"}} says that it cannot.
	void Action(const UObject* Owner, const char* Name, const char* What, const taketurn::Json& Args, FRun Run);
	// The same for a tester. Without a "reset" of your own, the level opens again, with ?seed= among its options.
	void Tool(const UObject* Owner, const char* Name, const char* What, const taketurn::Json& Args, FRun Run);
	// Walking, by the keys of your input mapping. Up and Down are for z.
	void Stick(const char* Name, const char* What, FKey Left, FKey Right, FKey Up = FKey(), FKey Down = FKey());
	// One press of a key. Seconds: how long it stays down, when a rule does not say.
	void Button(const char* Name, const char* What, FKey Key, float Seconds = 0.1f);
	static taketurn::Json Text(const FString& Words) { return std::string(TCHAR_TO_UTF8(*Words)); }

	virtual bool ShouldCreateSubsystem(UObject* Outer) const override;
	virtual void Initialize(FSubsystemCollectionBase& Collection) override;
	virtual void Deinitialize() override;

	virtual void Tick(float DeltaTime) override;
	virtual TStatId GetStatId() const override;
	virtual UWorld* GetTickableGameObjectWorld() const override { return GetWorld(); }
	virtual bool IsTickable() const override { return bReady; }
	virtual bool IsTickableWhenPaused() const override { return true; }
	virtual ETickableTickType GetTickableTickType() const override { return IsTemplate() ? ETickableTickType::Never : ETickableTickType::Conditional; }

private:
	// A key that is down while the agent holds this stick or button.
	struct FPress
	{
		std::string Held;
		float Sign;
		FKey Key;
	};

	void Bind(const std::string& Held, float Sign, const FKey& Key);
	void PressKeys();
	FRun Guarded(const UObject* Owner, FRun Run) const;
	taketurn::Json OpenAgain(const taketurn::Json& Args);
	void OnEnsure();
	void OnFatal();
	void OnScript(const UObject* Object, const FFrame& Stack, const FBlueprintExceptionInfo& Info);

	taketurn::Endpoint Agent;
	TArray<FPress> Presses;
	TSet<FKey> KeysDown;
	TWeakObjectPtr<APlayerController> Player;
	TWeakObjectPtr<UWorld> OldWorld;
	double GiveUpAt = 0;
	bool bReady = false;
	bool bOpening = false;
};
