#pragma once

#include "CoreMinimal.h"
#include "GameFramework/SaveGame.h"
#include "PereulkiSessionSave.generated.h"

UCLASS()
class PEREULKI_API UPereulkiSessionSave : public USaveGame
{
    GENERATED_BODY()

public:
    UPROPERTY(SaveGame)
    int32 Version = 1;

    UPROPERTY(SaveGame)
    FString Level;

    UPROPERTY(SaveGame)
    FDateTime SavedAt;

    UPROPERTY(SaveGame)
    FVector Position = FVector::ZeroVector;

    UPROPERTY(SaveGame)
    FRotator View = FRotator::ZeroRotator;

    UPROPERTY(SaveGame)
    TArray<FString> CollectedIds;

    UPROPERTY(SaveGame)
    TArray<FTransform> PlacedBags;

    UPROPERTY(SaveGame)
    int32 BagItems = 0;

    UPROPERTY(SaveGame)
    int32 Reward = 0;

    UPROPERTY(SaveGame)
    float Hour = 16.8f;

    UPROPERTY(SaveGame)
    bool bComplete = false;

    UPROPERTY(SaveGame)
    bool bSummaryDismissed = false;
};
