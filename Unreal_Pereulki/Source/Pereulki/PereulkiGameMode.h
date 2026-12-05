#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "PereulkiGameMode.generated.h"

class APereulkiEnvironment;

UCLASS()
class PEREULKI_API APereulkiGameMode : public AGameModeBase
{
    GENERATED_BODY()

public:
    APereulkiGameMode();
    virtual void InitGame(const FString& MapName, const FString& Options, FString& ErrorMessage) override;
};
