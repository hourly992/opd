#include "PereulkiGameMode.h"
#include "PereulkiCharacter.h"
#include "PereulkiController.h"
#include "PereulkiEnvironment.h"
#include "PereulkiWeather.h"
#include "Engine/World.h"

APereulkiGameMode::APereulkiGameMode()
{
    DefaultPawnClass = APereulkiCharacter::StaticClass();
    PlayerControllerClass = APereulkiController::StaticClass();
}

void APereulkiGameMode::InitGame(const FString& MapName, const FString& Options, FString& ErrorMessage)
{
    Super::InitGame(MapName, Options, ErrorMessage);
    GetWorld()->SpawnActor<APereulkiEnvironment>();
    GetWorld()->SpawnActor<APereulkiWeather>();
}
