#include "PereulkiCharacter.h"
#include "Camera/CameraComponent.h"
#include "Components/CapsuleComponent.h"
#include "GameFramework/CharacterMovementComponent.h"

namespace
{
    constexpr float WalkSpeed = 400.0f;
    constexpr float RunSpeed = 620.0f;
    constexpr double EyeHeight = 72.0;
}

APereulkiCharacter::APereulkiCharacter()
{
    PrimaryActorTick.bCanEverTick = true;
    bUseControllerRotationYaw = true;
    GetCapsuleComponent()->InitCapsuleSize(30, 90);

    UCharacterMovementComponent* Movement = GetCharacterMovement();
    Movement->MaxWalkSpeed = WalkSpeed;
    Movement->MaxStepHeight = 30;
    Movement->SetWalkableFloorAngle(45);
    Movement->GravityScale = 2000.0f / 980.0f;
    Movement->bOrientRotationToMovement = false;

    View = CreateDefaultSubobject<UCameraComponent>(TEXT("StreetView"));
    View->SetupAttachment(GetCapsuleComponent());
    View->SetRelativeLocation(FVector(0, 0, EyeHeight));
    // Unity used a 64-degree vertical field of view.
    View->SetFieldOfView(2.0f * FMath::RadiansToDegrees(FMath::Atan(
        FMath::Tan(FMath::DegreesToRadians(32.0f)) * (16.0f / 9.0f))));
    View->bUsePawnControlRotation = true;
}

void APereulkiCharacter::Walk(const FVector2D& Direction, const bool bRun)
{
    const FVector2D Input = Direction.GetClampedToMaxSize(1);
    bMotionRequested = !Input.IsNearlyZero();
    bRunRequested = bRun;
    GetCharacterMovement()->MaxWalkSpeed = bRun ? RunSpeed : WalkSpeed;
    AddMovementInput(GetActorForwardVector(), Input.X);
    AddMovementInput(GetActorRightVector(), Input.Y);
}

void APereulkiCharacter::ResetViewMotion()
{
    PreviousPosition = GetActorLocation();
    BobPhase = BobEnvelope = RunEnvelope = 0;
    bMotionRequested = bRunRequested = false;
    View->SetRelativeLocation(FVector(0, 0, EyeHeight));
    View->SetRelativeRotation(FRotator::ZeroRotator);
}

void APereulkiCharacter::Tick(const float DeltaSeconds)
{
    Super::Tick(DeltaSeconds);
    const FVector Position = GetActorLocation();
    const float Distance = FVector::Dist2D(Position, PreviousPosition);
    PreviousPosition = Position;
    const bool bMoving = bMotionRequested && GetCharacterMovement()->IsMovingOnGround() && Distance > 0.01f;
    BobEnvelope = FMath::FInterpConstantTo(BobEnvelope, bMoving ? 1.0f : 0.0f, DeltaSeconds, 6);
    RunEnvelope = FMath::FInterpConstantTo(RunEnvelope, bMoving && bRunRequested ? 1.0f : 0.0f, DeltaSeconds, 5);
    if (bMoving)
    {
        const float CyclesPerCm = FMath::Lerp(1.65f / WalkSpeed, 2.1f / RunSpeed, RunEnvelope);
        BobPhase = FMath::Fmod(BobPhase + Distance * CyclesPerCm * 2 * UE_PI, 4 * UE_PI);
    }
    const float Amount = BobEnvelope * FMath::Lerp(1.0f, 1.3f, RunEnvelope);
    View->SetRelativeLocation(FVector(0, FMath::Sin(BobPhase * 0.5f) * 0.24f * Amount,
        EyeHeight + FMath::Sin(BobPhase) * 0.9f * Amount));
}
