#include "PereulkiController.h"
#include "PereulkiCharacter.h"
#include "PereulkiEnvironment.h"
#include "PereulkiSessionSave.h"
#include "Camera/PlayerCameraManager.h"
#include "Components/BoxComponent.h"
#include "Components/CapsuleComponent.h"
#include "Engine/DirectionalLight.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "HAL/PlatformMisc.h"
#include "Kismet/GameplayStatics.h"

void APereulkiController::RunGameplayVerification()
{
#if !UE_BUILD_SHIPPING
    int32 Failures = 0;
    const auto Check = [&Failures](const bool bPassed, const TCHAR* Condition)
    {
        if (!bPassed)
        {
            ++Failures;
        }
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_GAMEPLAY_QA %s %s"), bPassed ? TEXT("PASS") : TEXT("FAIL"), Condition);
    };
    APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn());
    Check(StreetPawn != nullptr && bHaveArrival, TEXT("first-person pawn and source arrival"));
    Check(Litter.Num() == 12, TEXT("12 mapped cleanup objects"));
    Check(EmptyBagMesh && HalfBagMesh && FullBagMesh && PickupSound && BagSound, TEXT("source bag shapes and audio"));
    APereulkiEnvironment* Environment = FindEnvironment();
    Check(Environment != nullptr, TEXT("native day/night runtime"));
    if (Environment)
    {
        ADirectionalLight* Sun = nullptr;
        for (TActorIterator<ADirectionalLight> Light(GetWorld()); Light; ++Light)
        {
            if (Light->ActorHasTag(TEXT("Pereulki.Sun")))
            {
                Sun = *Light;
                break;
            }
        }
        Environment->SetHour(13);
        const FVector Noon = Sun ? Sun->GetActorForwardVector() : FVector::ZeroVector;
        Environment->SetHour(23);
        Check(Sun && !Noon.Equals(Sun->GetActorForwardVector(), 0.01), TEXT("solar transform changes from 13:00 to 23:00"));
    }
    if (StreetPawn && Litter.Num() == 12)
    {
        StartSession(INDEX_NONE, nullptr);
        const FCollisionQueryParams GroundQuery(SCENE_QUERY_STAT(PereulkiQAGround), true, StreetPawn);
        const double Capsule = StreetPawn->GetCapsuleComponent()->GetScaledCapsuleHalfHeight();
        constexpr double CameraAbovePivot = 72.0;
        const FVector ArrivalPosition = Arrival.GetLocation();
        FHitResult SpawnGround;
        const bool bSpawnSupported = GetWorld()->LineTraceSingleByChannel(SpawnGround,
            ArrivalPosition, ArrivalPosition - FVector(0, 0, Capsule + 25), ECC_WorldStatic, GroundQuery);
        const double GroundOffset = bSpawnSupported ? ArrivalPosition.Z - Capsule - SpawnGround.ImpactPoint.Z : 0;
        Check(bSpawnSupported && FMath::Abs(GroundOffset) < 12 && SpawnGround.ImpactNormal.Z > 0.90,
            TEXT("source arrival feet have valid floor collision"));
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_GAMEPLAY_QA initial position=%s ground offset %.2f cm object=%s"),
            *ArrivalPosition.ToString(), GroundOffset, *GetNameSafe(SpawnGround.GetActor()));
        const FVector ForwardTestStart = ArrivalPosition + FVector(0, 0, 5);
        const FVector ForwardTestEnd = ForwardTestStart + FVector(0, 100, 0);
        const bool bObstructed = GetWorld()->SweepTestByChannel(ForwardTestStart, ForwardTestEnd,
            FQuat::Identity, ECC_Pawn, FCollisionShape::MakeCapsule(
                StreetPawn->GetCapsuleComponent()->GetScaledCapsuleRadius(), Capsule), GroundQuery);
        Check(!bObstructed, TEXT("clear first-person capsule route from the original bus stop"));
        for (int32 ItemIndex = 0; ItemIndex < Litter.Num(); ++ItemIndex)
        {
            FLitter& Item = Litter[ItemIndex];
            AActor* Actor = Item.Actor.Get();
            if (!Actor)
            {
                continue;
            }
            const UBoxComponent* Collider = Actor->FindComponentByClass<UBoxComponent>();
            const FVector Center = Collider ? Collider->GetComponentLocation() : Actor->GetActorLocation();
            int32 SupportedStandingPoints = 0;
            FString LastAimHit;
            for (const double Distance : { 98.0, 128.0, 160.0 })
            {
                for (int32 Direction = 0; Direction < 8; ++Direction)
                {
                    const double Angle = Direction * UE_PI / 4;
                    const FVector GroundProbe = Center + FVector(FMath::Cos(Angle) * Distance,
                        FMath::Sin(Angle) * Distance, 150);
                    FHitResult Ground;
                    if (!GetWorld()->LineTraceSingleByChannel(Ground, GroundProbe,
                        GroundProbe - FVector(0, 0, 230), ECC_WorldStatic, GroundQuery) ||
                        Ground.ImpactNormal.Z < 0.93)
                    {
                        continue;
                    }
                    ++SupportedStandingPoints;
                    const FVector Standing = Ground.ImpactPoint + FVector(0, 0, Capsule + 0.8);
                    const FRotator View = (Center - Standing - FVector(0, 0, CameraAbovePivot)).Rotation();
                    StreetPawn->SetActorLocationAndRotation(Standing, FRotator(0, View.Yaw, 0),
                        false, nullptr, ETeleportType::TeleportPhysics);
                    StreetPawn->ResetViewMotion();
                    SetControlRotation(View);
                    PlayerCameraManager->UpdateCamera(0);
                    SetAimedItem(TraceLitter(265));
                    if (AimedItem == ItemIndex && QueueAimedLitter())
                    {
                        break;
                    }
                    FVector EyeLocation;
                    FRotator EyeRotation;
                    GetPlayerViewPoint(EyeLocation, EyeRotation);
                    FHitResult Obstruction;
                    if (GetWorld()->LineTraceSingleByChannel(Obstruction, EyeLocation,
                        EyeLocation + EyeRotation.Vector() * 265, ECC_Visibility, GroundQuery))
                    {
                        LastAimHit = GetNameSafe(Obstruction.GetActor());
                    }
                }
                if (!Item.bAvailable)
                {
                    break;
                }
            }
            if (Item.bAvailable)
            {
                UE_LOG(LogTemp, Display,
                    TEXT("PEREULKI_GAMEPLAY_QA could not aim at %s (ground poses=%d, last visibility hit=%s, local box=%d)"),
                    *Item.Id, SupportedStandingPoints, *LastAimHit, Collider != nullptr);
            }
            for (int32 Step = 0; Step < 32 && !bComplete; ++Step)
            {
                TickShift(0.04f);
            }
        }
        Check(CollectedIds.Num() == 12, TEXT("all 12 pickups via traced camera targets"));
        Check(PlacedBagTransforms.Num() == 3 && BagItems == 0, TEXT("three full bags landed on verified surfaces"));
        Check(bComplete && Reward == 120 && Page == EPereulkiPage::Summary, TEXT("summary and 120-rouble reward"));
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_GAMEPLAY_QA collected=%d bags=%d reward=%d"),
            CollectedIds.Num(), PlacedBagTransforms.Num(), Reward);

        TArray<uint8> Bytes;
        UPereulkiSessionSave* Deserialized = nullptr;
        if (UGameplayStatics::SaveGameToMemory(MakeSaveRecord(), Bytes))
        {
            Deserialized = Cast<UPereulkiSessionSave>(UGameplayStatics::LoadGameFromMemory(Bytes));
        }
        Check(Deserialized && Deserialized->CollectedIds.Num() == CollectedIds.Num() &&
            Deserialized->PlacedBags.Num() == PlacedBagTransforms.Num(), TEXT("native save serialization round trip"));
        if (Deserialized && Deserialized->bComplete)
        {
            StartSession(INDEX_NONE, Deserialized);
            Check(CollectedIds.Num() == 12 && PlacedBagActors.Num() == 3 && bComplete &&
                Page == EPereulkiPage::Summary, TEXT("persisted shift and bag actors restored"));
        }
    }
    FPlatformMisc::RequestExitWithStatus(false, Failures == 0 ? 0 : 2, TEXT("PereulkiGameplayVerification"));
#endif
}
