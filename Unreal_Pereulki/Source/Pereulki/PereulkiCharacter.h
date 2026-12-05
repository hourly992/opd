#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "PereulkiCharacter.generated.h"

class UCameraComponent;

UCLASS()
class PEREULKI_API APereulkiCharacter : public ACharacter
{
    GENERATED_BODY()

public:
    APereulkiCharacter();
    virtual void Tick(float DeltaSeconds) override;
    void Walk(const FVector2D& Direction, bool bRun);
    void ResetViewMotion();
    UCameraComponent* GetView() const { return View; }

private:
    UPROPERTY(VisibleAnywhere)
    TObjectPtr<UCameraComponent> View;

    FVector PreviousPosition = FVector::ZeroVector;
    float BobPhase = 0;
    float BobEnvelope = 0;
    float RunEnvelope = 0;
    bool bMotionRequested = false;
    bool bRunRequested = false;
};
