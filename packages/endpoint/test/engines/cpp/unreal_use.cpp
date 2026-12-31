// What the comment in TakeTurnSubsystem.h tells a maker to write, for the compiler to read.
#include "TakeTurnSubsystem.h"

void Use(UTakeTurnSubsystem* Agent, const UObject* Mode)
{
	const FVector Place(1, 2, 3);
	const FVector2D Aim(1, 2);
	TArray<FVector> Enemies;
	const int32 Score = 3;
	const bool bOver = false;
	Agent->State(Mode, [=] { return taketurn::Json{{"player", Place}, {"aim", Aim}, {"enemies", Enemies}, {"score", Score}, {"over", bOver}, {"name", UTakeTurnSubsystem::Text(TEXT("x"))}}; });
	Agent->About({{"player", "In cm. x is north, y is east, z is up"}});
	Agent->Stick("move", "Walk. Holds until changed. 0 stops", EKeys::A, EKeys::D, EKeys::W, EKeys::S);
	Agent->Button("jump", "Jump, from the ground", EKeys::SpaceBar);
	Agent->Action(Mode, "heal", "Drink", {{"slot", 1}}, [](const taketurn::Json& Args) { return Args["slot"].number<int32>() > 2 ? taketurn::Json{{"error", "No such slot"}} : taketurn::Json(); });
}
