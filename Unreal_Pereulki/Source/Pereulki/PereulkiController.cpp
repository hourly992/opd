#include "PereulkiController.h"
#include "PereulkiCharacter.h"
#include "PereulkiEnvironment.h"
#include "PereulkiSessionSave.h"
#include "PereulkiSnowTrial.h"
#include "PereulkiWidget.h"
#include "Components/AudioComponent.h"
#include "Components/CapsuleComponent.h"
#include "Components/MeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "InputCoreTypes.h"
#include "Kismet/GameplayStatics.h"
#include "Kismet/KismetSystemLibrary.h"
#include "Misc/CommandLine.h"
#include "Misc/ConfigCacheIni.h"
#include "Misc/Parse.h"
#include "Sound/SoundBase.h"
#include "TimerManager.h"

DEFINE_LOG_CATEGORY_STATIC(LogPereulkiGameplay, Log, All);

namespace
{
    const FName LitterTag(TEXT("Pereulki.Litter"));
    const FString IdPrefix(TEXT("Pereulki.ItemId="));
    const TCHAR* PreferencesSection = TEXT("Pereulki.ControlsAndAudio");
    constexpr float PickupReach = 265.0f;
    constexpr float PickupDuration = 0.285f;
    constexpr float DropDuration = 0.53f;
    constexpr float HeldScale = 0.44f;
    constexpr float GroundScale = 0.86f;
    constexpr int32 ShiftPay = 120;
    constexpr int32 OutlineStencil = 252;

    template <typename ObjectType>
    ObjectType* LoadGameplayAsset(const TCHAR* Name)
    {
        const FString Path = FString::Printf(TEXT("/Game/Pereulki/Gameplay/%s.%s"), Name, Name);
        return LoadObject<ObjectType>(nullptr, *Path, nullptr, LOAD_NoWarn);
    }

    FString CurrentLevel(const UObject* Context)
    {
        return UGameplayStatics::GetCurrentLevelName(Context, true);
    }

    void SetVisualMobility(AActor& Actor)
    {
        if (USceneComponent* Root = Actor.GetRootComponent())
        {
            Root->SetMobility(EComponentMobility::Movable);
        }
        TInlineComponentArray<UMeshComponent*> Meshes(&Actor);
        for (UMeshComponent* Mesh : Meshes)
        {
            Mesh->SetMobility(EComponentMobility::Movable);
        }
    }
}

APereulkiController::APereulkiController()
{
    PrimaryActorTick.bCanEverTick = true;
}

void APereulkiController::BeginPlay()
{
    Super::BeginPlay();
    if (!IsLocalController())
    {
        return;
    }
    GConfig->GetFloat(PreferencesSection, TEXT("MusicVolume"), MusicVolume, GGameUserSettingsIni);
    GConfig->GetFloat(PreferencesSection, TEXT("EffectsVolume"), EffectsVolume, GGameUserSettingsIni);
    GConfig->GetFloat(PreferencesSection, TEXT("MouseSensitivity"), MouseSensitivity, GGameUserSettingsIni);
    SetMusicVolume(MusicVolume);
    SetEffectsVolume(EffectsVolume);
    SetMouseSensitivity(MouseSensitivity);
    GatherLitter();
    PickupSound = LoadGameplayAsset<USoundBase>(TEXT("Pickup"));
    BagSound = LoadGameplayAsset<USoundBase>(TEXT("BagRustle"));
    ClickSound = LoadGameplayAsset<USoundBase>(TEXT("Click"));
    HoverSound = LoadGameplayAsset<USoundBase>(TEXT("Hover"));
    EnterSound = LoadGameplayAsset<USoundBase>(TEXT("Enter"));
    EmptyBagMesh = LoadGameplayAsset<UStaticMesh>(TEXT("SM_TrashbagEmpty"));
    HalfBagMesh = LoadGameplayAsset<UStaticMesh>(TEXT("SM_TrashbagHalf"));
    FullBagMesh = LoadGameplayAsset<UStaticMesh>(TEXT("SM_TrashbagFull"));
    if (USoundBase* Music = LoadGameplayAsset<USoundBase>(TEXT("Music")))
    {
        MenuMusic = UGameplayStatics::CreateSound2D(this, Music, MusicVolume, 1.0f, 0.0f, nullptr, false, false);
    }
    Interface = CreateWidget<UPereulkiWidget>(this);
    if (Interface)
    {
        Interface->AddToViewport();
    }
    if (FParse::Param(FCommandLine::Get(), TEXT("PereulkiVerifyRuntime")))
    {
        GetWorldTimerManager().SetTimerForNextTick(this, &APereulkiController::RunGameplayVerification);
    }
    else if (FParse::Param(FCommandLine::Get(), TEXT("PereulkiVisualQA")))
    {
        GetWorldTimerManager().SetTimerForNextTick(this, &APereulkiController::BeginVisualVerification);
    }
    else if (FParse::Param(FCommandLine::Get(), TEXT("PereulkiSnowTrial")))
    {
        GetWorldTimerManager().SetTimerForNextTick(this, &APereulkiController::EnterSnowTrial);
    }
    else if (FParse::Param(FCommandLine::Get(), TEXT("PereulkiSkipMenu")))
    {
        GetWorldTimerManager().SetTimerForNextTick(FTimerDelegate::CreateWeakLambda(this,
            [this]() { StartSession(INDEX_NONE, nullptr); }));
    }
    else
    {
        SetPage(EPereulkiPage::Main);
    }
}

void APereulkiController::OnPossess(APawn* InPawn)
{
    Super::OnPossess(InPawn);
    if (!bHaveArrival && InPawn)
    {
        Arrival = InPawn->GetActorTransform();
        bHaveArrival = true;
    }
}

void APereulkiController::PlayerTick(const float DeltaSeconds)
{
    Super::PlayerTick(DeltaSeconds);
    if (!IsLocalController())
    {
        return;
    }
    if (VisualIndex != INDEX_NONE)
    {
        TickVisualVerification();
        return;
    }
    if (WasInputKeyJustPressed(EKeys::Escape) && (!Interface || !Interface->IsMenuAnimating()))
    {
        ExecuteCommand(Page == EPereulkiPage::Gameplay ? FName(TEXT("Pause")) : FName(TEXT("Back")));
    }
    if (Page == EPereulkiPage::Gameplay)
    {
        UpdateMovement();
        UpdateSnowTrial(DeltaSeconds);
        SetAimedItem(bComplete ? INDEX_NONE : TraceLitter(PickupReach));
        if (WasInputKeyJustPressed(EKeys::E))
        {
            QueueAimedLitter();
        }
    }
    if (bSessionActive && !bComplete)
    {
        TickShift(DeltaSeconds);
    }
    if (bSaveRequested && CanSave())
    {
        bSaveRequested = false;
        if (SaveSession() && bSaveThenMain)
        {
            SetPage(EPereulkiPage::Main);
        }
    }
}

bool APereulkiController::EnsureSnowTrial()
{
    if (!bSnowTrialAttempted && CurrentLevel(this) == TEXT("Street"))
    {
        bSnowTrialAttempted = true;
        FActorSpawnParameters SpawnInfo;
        SpawnInfo.Owner = this;
        SpawnInfo.ObjectFlags = RF_Transient;
        SnowTrial = GetWorld()->SpawnActor<APereulkiSnowTrial>(
            APereulkiSnowTrial::StaticClass(), APereulkiSnowTrial::Approach(), FRotator::ZeroRotator, SpawnInfo);
        if (SnowTrial && !SnowTrial->Initialize())
        {
            SnowTrial->Destroy();
            SnowTrial = nullptr;
        }
    }
    return IsValid(SnowTrial);
}

void APereulkiController::EnterSnowTrial()
{
    StartSession(INDEX_NONE, nullptr);
    if (APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn());
        StreetPawn && EnsureSnowTrial() && SnowTrial->SetStandingPose(*StreetPawn, FVector2D(APereulkiSnowTrial::Approach())))
    {
        const FRotator TowardEntrance(-35, -90, 0);
        StreetPawn->SetActorRotation(FRotator(0, TowardEntrance.Yaw, 0));
        StreetPawn->ResetViewMotion();
        SetControlRotation(TowardEntrance);
        UE_LOG(LogTemp, Display, TEXT("Проба расчистки: вход у крыльца дома №5, кусков %d."), SnowTrial->Remaining());
    }
}

void APereulkiController::UpdateSnowTrial(float DeltaSeconds)
{
    const APawn* StreetPawn = GetPawn();
    const bool bNear = StreetPawn && APereulkiSnowTrial::IsNear(StreetPawn->GetActorLocation());
    if ((bNear && EnsureSnowTrial()) || SnowTrial)
    {
        FVector Eye;
        FRotator View;
        GetPlayerViewPoint(Eye, View);
        SnowTrial->Advance(DeltaSeconds, Eye, View, bNear);
        if (bNear)
        {
            const bool bLeft = WasInputKeyJustPressed(EKeys::LeftMouseButton);
            const bool bRight = WasInputKeyJustPressed(EKeys::RightMouseButton);
            if (bLeft != bRight)
            {
                SnowTrial->Sweep(Eye, View, bLeft ? -1 : 1);
            }
        }
    }
}

bool APereulkiController::QueueAimedLitter()
{
    if (Page != EPereulkiPage::Gameplay || !Litter.IsValidIndex(AimedItem))
    {
        return false;
    }
    FLitter& Item = Litter[AimedItem];
    if (!Item.bAvailable || !Item.Actor.IsValid())
    {
        return false;
    }
    Item.bAvailable = false;
    Item.Actor->SetActorEnableCollision(false);
    PickupQueue.Add(AimedItem);
    SetAimedItem(INDEX_NONE);
    return true;
}

void APereulkiController::UpdateMovement()
{
    if (APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn()))
    {
        const auto HeldEither = [this](const FKey& First, const FKey& Second)
        {
            return IsInputKeyDown(First) || IsInputKeyDown(Second);
        };
        const FVector2D Direction(
            static_cast<int32>(HeldEither(EKeys::W, EKeys::Up)) - static_cast<int32>(HeldEither(EKeys::S, EKeys::Down)),
            static_cast<int32>(HeldEither(EKeys::D, EKeys::Right)) - static_cast<int32>(HeldEither(EKeys::A, EKeys::Left)));
        StreetPawn->Walk(Direction, HeldEither(EKeys::LeftShift, EKeys::RightShift));
        float MouseX = 0;
        float MouseY = 0;
        GetInputMouseDelta(MouseX, MouseY);
        FRotator Rotation = GetControlRotation();
        Rotation.Yaw = FRotator::NormalizeAxis(Rotation.Yaw + MouseX * MouseSensitivity * 0.10f);
        Rotation.Pitch = FMath::Clamp(FRotator::NormalizeAxis(Rotation.Pitch) +
            MouseY * MouseSensitivity * 0.10f, -85.0f, 85.0f);
        Rotation.Roll = 0;
        SetControlRotation(Rotation);
    }
}

void APereulkiController::GatherLitter()
{
    TSet<FString> SeenIds;
    for (TActorIterator<AActor> Actor(GetWorld()); Actor; ++Actor)
    {
        if (!Actor->ActorHasTag(LitterTag))
        {
            continue;
        }
        FString Id;
        for (const FName Tag : Actor->Tags)
        {
            FString TagText = Tag.ToString();
            if (TagText.RemoveFromStart(IdPrefix, ESearchCase::CaseSensitive))
            {
                Id = MoveTemp(TagText);
                break;
            }
        }
        if (Id.IsEmpty() || SeenIds.Contains(Id))
        {
            UE_LOG(LogPereulkiGameplay, Error, TEXT("Litter actor %s has a missing or duplicate item ID: %s"),
                *Actor->GetName(), *Id);
            continue;
        }
        SeenIds.Add(Id);
        FString Title = Id;
        FString Number;
        Id.Split(TEXT(" · "), &Title, &Number, ESearchCase::CaseSensitive);
        SetVisualMobility(**Actor);
        Litter.Add({ *Actor, Actor->GetActorTransform(), MoveTemp(Id), MoveTemp(Title), true });
    }
    UE_LOG(LogPereulkiGameplay, Display, TEXT("First Shift actors bound: %d of 12 expected"), Litter.Num());
}

int32 APereulkiController::TraceLitter(const float Reach) const
{
    FVector Eye;
    FRotator Rotation;
    GetPlayerViewPoint(Eye, Rotation);
    FHitResult Hit;
    const FCollisionQueryParams Query(SCENE_QUERY_STAT(PereulkiLitterTrace), true, GetPawn());
    if (!GetWorld()->LineTraceSingleByChannel(Hit, Eye, Eye + Rotation.Vector() * Reach, ECC_Visibility, Query))
    {
        return INDEX_NONE;
    }
    return Litter.IndexOfByPredicate([&Hit](const FLitter& Item)
    {
        return Item.bAvailable && Item.Actor.Get() == Hit.GetActor();
    });
}

void APereulkiController::SetAimedItem(const int32 Index)
{
    if (Index == AimedItem)
    {
        return;
    }
    const auto Outline = [this](const int32 Id, const bool bEnabled)
    {
        if (Litter.IsValidIndex(Id))
        {
            if (AActor* Actor = Litter[Id].Actor.Get())
            {
                TInlineComponentArray<UMeshComponent*> Meshes(Actor);
                for (UMeshComponent* Mesh : Meshes)
                {
                    Mesh->SetCustomDepthStencilValue(OutlineStencil);
                    Mesh->SetRenderCustomDepth(bEnabled);
                }
            }
        }
    };
    Outline(AimedItem, false);
    AimedItem = Index;
    Outline(AimedItem, true);
    if (APereulkiEnvironment* Environment = FindEnvironment())
    {
        Environment->SetPickupOutlineEnabled(AimedItem != INDEX_NONE);
    }
}

void APereulkiController::SetLitterVisible(FLitter& Item, const bool bVisible)
{
    Item.bAvailable = bVisible;
    if (AActor* Actor = Item.Actor.Get())
    {
        Actor->SetActorHiddenInGame(!bVisible);
        Actor->SetActorEnableCollision(bVisible);
    }
}

void APereulkiController::TickShift(const float DeltaSeconds)
{
    if (bDroppingBag)
    {
        DropAge += DeltaSeconds;
        const float Time = FMath::Clamp(DropAge / DropDuration, 0.0f, 1.0f);
        const float Ease = FMath::SmoothStep(0.0f, 1.0f, Time);
        FTransform Pose;
        Pose.Blend(DropStart, DropEnd, Ease);
        Pose.AddToTranslation(FVector(0, 0, FMath::Sin(Time * UE_PI) * 12.0f));
        if (HeldBag)
        {
            HeldBag->SetActorTransform(Pose);
        }
        if (Time >= 1.0f)
        {
            PlacedBagTransforms.Add(DropEnd);
            if (HeldBag)
            {
                HeldBag->GetStaticMeshComponent()->SetCastShadow(true);
                PlacedBagActors.Add(HeldBag);
            }
            HeldBag = nullptr;
            BagItems = 0;
            FullAge = 0;
            bDroppingBag = false;
            PlayCue(BagSound, 0.47f);
        }
        return;
    }
    UpdateBagPose();
    if (BagItems == BagCapacity)
    {
        FullAge += DeltaSeconds;
        if (FullAge >= 0.23f && TryGetDropTransform(DropEnd))
        {
            DropStart = HeldBag ? HeldBag->GetActorTransform() : DropEnd;
            DropAge = 0;
            bDroppingBag = true;
        }
        return;
    }
    if (Litter.IsValidIndex(FlyingItem))
    {
        FLitter& Item = Litter[FlyingItem];
        FlightAge += DeltaSeconds;
        const float Time = FMath::Clamp(FlightAge / PickupDuration, 0.0f, 1.0f);
        const float Ease = FMath::SmoothStep(0.0f, 1.0f, Time);
        if (AActor* Actor = Item.Actor.Get())
        {
            FVector Eye;
            FRotator View;
            GetPlayerViewPoint(Eye, View);
            const FVector Mouth = HeldBag ? HeldBag->GetActorTransform().TransformPosition(FVector(0, 0, 48)) :
                Eye + View.RotateVector(FVector(83, 34, -31));
            Actor->SetActorLocationAndRotation(
                FMath::Lerp(FlightStart.GetLocation(), Mouth, Ease) +
                FVector(0, 0, FMath::Sin(Time * UE_PI) * 34),
                FQuat::Slerp(FlightStart.GetRotation(), View.Quaternion() *
                    FRotator(35, 80, 10).Quaternion(), Ease));
            Actor->SetActorScale3D(FlightStart.GetScale3D() * FMath::Lerp(1.0f, 0.19f, Ease * Ease));
        }
        if (Time >= 1.0f)
        {
            SetLitterVisible(Item, false);
            CollectedIds.Add(Item.Id);
            FlyingItem = INDEX_NONE;
            ++BagItems;
            PlayCue(BagSound, 0.60f);
        }
        return;
    }
    if (!PickupQueue.IsEmpty())
    {
        FlyingItem = PickupQueue[0];
        PickupQueue.RemoveAt(0, 1, EAllowShrinking::No);
        FlightAge = 0;
        if (AActor* Actor = Litter[FlyingItem].Actor.Get())
        {
            FlightStart = Actor->GetActorTransform();
        }
        if (!HeldBag)
        {
            HeldBag = SpawnBag(FTransform::Identity, false);
            UpdateBagPose();
        }
        PlayCue(PickupSound, 0.70f);
        return;
    }
    if (!Litter.IsEmpty() && CollectedIds.Num() == Litter.Num())
    {
        bComplete = true;
        Reward = ShiftPay;
        if (HeldBag)
        {
            HeldBag->Destroy();
            HeldBag = nullptr;
        }
        SetPage(EPereulkiPage::Summary);
    }
}

void APereulkiController::UpdateBagPose()
{
    if (!HeldBag)
    {
        return;
    }
    FVector Eye;
    FRotator View;
    GetPlayerViewPoint(Eye, View);
    UStaticMesh* Mesh = GetBagMesh(BagItems);
    if (HeldBag->GetStaticMeshComponent()->GetStaticMesh() != Mesh)
    {
        HeldBag->GetStaticMeshComponent()->SetStaticMesh(Mesh);
    }
    HeldBag->SetActorTransform(FTransform(View.Quaternion() * FRotator(-8, -24, -9).Quaternion(),
        Eye + View.RotateVector(FVector(83, 49, -55)), FVector(HeldScale)));
}

UStaticMesh* APereulkiController::GetBagMesh(const int32 Contents) const
{
    if (Contents >= BagCapacity && FullBagMesh)
    {
        return FullBagMesh;
    }
    if (Contents >= 2 && HalfBagMesh)
    {
        return HalfBagMesh;
    }
    return EmptyBagMesh ? EmptyBagMesh.Get() : FullBagMesh.Get();
}

bool APereulkiController::TryGetDropTransform(FTransform& Site) const
{
    const APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn());
    if (!StreetPawn)
    {
        return false;
    }
    const FVector Forward = StreetPawn->GetActorForwardVector();
    const FVector Right = StreetPawn->GetActorRightVector();
    const FQuat Rotation = StreetPawn->GetActorQuat();
    const FVector Bottom = StreetPawn->GetActorLocation() -
        FVector(0, 0, StreetPawn->GetCapsuleComponent()->GetScaledCapsuleHalfHeight());
    const FVector Extent = FullBagMesh ? FullBagMesh->GetBounds().BoxExtent * GroundScale : FVector(22, 20, 28);
    const FCollisionQueryParams Query(SCENE_QUERY_STAT(PereulkiBagSupport), true, StreetPawn);
    const auto GroundAt = [this, &Query, &Bottom](FVector Position, FHitResult& Hit)
    {
        Position.Z = Bottom.Z + 45.0;
        return GetWorld()->LineTraceSingleByChannel(Hit, Position, Position - FVector(0, 0, 98),
            ECC_WorldStatic, Query) && Hit.ImpactNormal.Z > 0.93 &&
            FMath::Abs(Hit.ImpactPoint.Z - Bottom.Z) < 39.0;
    };

    const FVector Offsets[] = { Forward * Extent.X, -Forward * Extent.X, Right * Extent.Y, -Right * Extent.Y };
    for (const float Distance : { 96.0f, 128.0f, 161.0f })
    {
        FVector Position = Bottom + Forward * Distance;
        FHitResult Ground;
        if (!GroundAt(Position, Ground))
        {
            continue;
        }
        bool bSupported = true;
        double Height = Ground.ImpactPoint.Z;
        for (const FVector& Offset : Offsets)
        {
            FHitResult Edge;
            if (!GroundAt(Position + Offset, Edge) ||
                FMath::Abs(Edge.ImpactPoint.Z - Ground.ImpactPoint.Z) > 6.5)
            {
                bSupported = false;
                break;
            }
            Height = FMath::Max(Height, Edge.ImpactPoint.Z);
        }
        Position.Z = Height + 0.4;
        const double Radius = FMath::Max(Extent.X, Extent.Y);
        if (!bSupported || PlacedBagTransforms.ContainsByPredicate([&](const FTransform& Bag)
        {
            return FVector::DistSquared(Bag.GetLocation(), Position) < 4 * FMath::Square(Radius);
        }) || Litter.ContainsByPredicate([&](const FLitter& Item)
        {
            return Item.bAvailable && Item.Actor.IsValid() &&
                FVector::DistSquared(Item.Actor->GetActorLocation(), Position) < FMath::Square(Radius);
        }))
        {
            continue;
        }
        const FVector BoxCenter = Position + FVector(0, 0, Extent.Z + 4.5);
        const FVector BoxExtent = FVector(Extent.X + 2.6, Extent.Y + 2.6, FMath::Max(8.0, Extent.Z - 2.0));
        if (GetWorld()->OverlapBlockingTestByChannel(BoxCenter, Rotation, ECC_WorldStatic,
            FCollisionShape::MakeBox(BoxExtent), Query) ||
            GetWorld()->SweepTestByChannel(Bottom + FVector(0, 0, 66), Position + FVector(0, 0, 53),
                FQuat::Identity, ECC_WorldStatic, FCollisionShape::MakeSphere(14.5f), Query))
        {
            continue;
        }
        Site = FTransform(Rotation, Position, FVector(GroundScale));
        return true;
    }
    return false;
}

AStaticMeshActor* APereulkiController::SpawnBag(const FTransform& Transform, const bool bFull)
{
    UStaticMesh* Mesh = GetBagMesh(bFull ? BagCapacity : 0);
    if (!Mesh)
    {
        return nullptr;
    }
    FActorSpawnParameters Parameters;
    Parameters.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
    AStaticMeshActor* Bag = GetWorld()->SpawnActor<AStaticMeshActor>(
        Transform.GetLocation(), Transform.Rotator(), Parameters);
    if (Bag)
    {
        UStaticMeshComponent* Component = Bag->GetStaticMeshComponent();
        Component->SetMobility(EComponentMobility::Movable);
        Component->SetStaticMesh(Mesh);
        Component->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Component->SetCastShadow(bFull);
        Bag->SetActorScale3D(Transform.GetScale3D());
    }
    return Bag;
}

APereulkiEnvironment* APereulkiController::FindEnvironment() const
{
    TActorIterator<APereulkiEnvironment> Env(GetWorld());
    return Env ? *Env : nullptr;
}

float APereulkiController::GetHour() const
{
    const APereulkiEnvironment* Environment = FindEnvironment();
    return Environment ? Environment->GetHour() : static_cast<float>(BootHour);
}

FText APereulkiController::GetPickupPrompt() const
{
    if (Litter.IsValidIndex(AimedItem))
    {
        return FText::FromString(FString::Printf(TEXT("[E]  Подобрать: %s"), *Litter[AimedItem].Title));
    }
    if (SnowTrial && GetPawn() && APereulkiSnowTrial::IsNear(GetPawn()->GetActorLocation()) &&
        SnowTrial->Remaining() > 0)
    {
        return FText::FromString(TEXT("Встаньте вдоль дорожки и наведитесь на снег. ЛКМ ←   → ПКМ"));
    }
    if (BagItems == BagCapacity && !bDroppingBag && FullAge > 0.55f)
    {
        return FText::FromString(TEXT("Отойдите на свободное место"));
    }
    return FText::GetEmpty();
}

FText APereulkiController::GetSnowTrialToolText() const
{
    if (SnowTrial && GetPawn() && APereulkiSnowTrial::IsNear(GetPawn()->GetActorLocation()))
    {
        return SnowTrial->Remaining() > 0
            ? FText::Format(FText::FromString(TEXT("Лопата    •    Осталось {0}")), SnowTrial->Remaining())
            : FText::FromString(TEXT("Рыхлый снег убран"));
    }
    return FText::GetEmpty();
}

FString APereulkiController::SlotName(const int32 Slot)
{
    return FString::Printf(TEXT("PereulkiStreet_%d"), Slot + 1);
}

int32 APereulkiController::FindEmptySlot() const
{
    for (int32 Slot = 0; Slot < SlotCount; ++Slot)
    {
        if (!UGameplayStatics::DoesSaveGameExist(SlotName(Slot), 0))
        {
            return Slot;
        }
    }
    return INDEX_NONE;
}

UPereulkiSessionSave* APereulkiController::ReadSlot(const int32 Slot) const
{
    if (Slot < 0 || Slot >= SlotCount || !UGameplayStatics::DoesSaveGameExist(SlotName(Slot), 0))
    {
        return nullptr;
    }
    UPereulkiSessionSave* Record = Cast<UPereulkiSessionSave>(
        UGameplayStatics::LoadGameFromSlot(SlotName(Slot), 0));
    if (!Record || Record->Version != 1 || Record->Level != CurrentLevel(this) ||
        Record->Position.ContainsNaN() || Record->View.ContainsNaN() ||
        !FMath::IsFinite(Record->Hour) || Record->Hour < 0 || Record->Hour >= 24 ||
        Record->BagItems < 0 || Record->BagItems > BagCapacity)
    {
        return nullptr;
    }
    const TSet<FString> UniqueIds(Record->CollectedIds);
    if (UniqueIds.Num() != Record->CollectedIds.Num() ||
        Record->PlacedBags.Num() * BagCapacity + Record->BagItems != UniqueIds.Num() ||
        (Record->bComplete && UniqueIds.Num() != Litter.Num()))
    {
        return nullptr;
    }
    for (const FString& Name : UniqueIds)
    {
        if (!Litter.ContainsByPredicate([&Name](const FLitter& Item) { return Name == Item.Id; }))
        {
            return nullptr;
        }
    }
    return Record->PlacedBags.ContainsByPredicate([](const FTransform& Bag) { return Bag.ContainsNaN(); }) ?
        nullptr : Record;
}

FPereulkiSaveCard APereulkiController::GetSaveCard(const int32 Slot) const
{
    if (Slot < 0 || Slot >= SlotCount)
    {
        return {};
    }
    if (const UPereulkiSessionSave* Record = ReadSlot(Slot))
    {
        return {Record->SavedAt.ToString(TEXT("%d.%m.%Y  %H:%M")), true, true};
    }
    const bool bExists = UGameplayStatics::DoesSaveGameExist(SlotName(Slot), 0);
    return {bExists ? TEXT("Ошибка чтения") : TEXT("Нет сохранения"), bExists, false};
}

bool APereulkiController::CanSave() const
{
    return ActiveSlot != INDEX_NONE && GetPawn() && FlyingItem == INDEX_NONE &&
        PickupQueue.IsEmpty() && !bDroppingBag;
}

bool APereulkiController::SaveSession()
{
    if (!CanSave())
    {
        return false;
    }
    const bool bSaved = UGameplayStatics::SaveGameToSlot(MakeSaveRecord(), SlotName(ActiveSlot), 0);
    Notice = FText::FromString(bSaved ? TEXT("Смена сохранена") : TEXT("Не удалось записать сохранение"));
    return bSaved;
}

UPereulkiSessionSave* APereulkiController::MakeSaveRecord()
{
    UPereulkiSessionSave* Record = NewObject<UPereulkiSessionSave>(this);
    Record->Level = CurrentLevel(this);
    Record->SavedAt = FDateTime::Now();
    Record->Position = GetPawn()->GetActorLocation();
    Record->View = GetControlRotation();
    Record->CollectedIds = CollectedIds.Array();
    Record->PlacedBags = PlacedBagTransforms;
    Record->BagItems = BagItems;
    Record->Reward = Reward;
    Record->Hour = GetHour();
    Record->bComplete = bComplete;
    Record->bSummaryDismissed = bSummaryDismissed;
    return Record;
}

void APereulkiController::StartSession(const int32 Slot, const UPereulkiSessionSave* Save)
{
    ActiveSlot = Slot;
    bSessionActive = true;
    bSaveRequested = bSaveThenMain = false;
    Notice = FText::GetEmpty();
    SetAimedItem(INDEX_NONE);
    PickupQueue.Reset();
    CollectedIds.Reset();
    FlyingItem = INDEX_NONE;
    FlightAge = DropAge = FullAge = 0;
    bDroppingBag = false;
    if (HeldBag)
    {
        HeldBag->Destroy();
        HeldBag = nullptr;
    }
    for (AStaticMeshActor* Bag : PlacedBagActors)
    {
        if (IsValid(Bag))
        {
            Bag->Destroy();
        }
    }
    PlacedBagActors.Reset();
    PlacedBagTransforms.Reset();
    if (Save)
    {
        CollectedIds.Append(Save->CollectedIds);
        PlacedBagTransforms = Save->PlacedBags;
    }
    BagItems = Save ? Save->BagItems : 0;
    Reward = Save ? Save->Reward : 0;
    bComplete = Save && Save->bComplete;
    bSummaryDismissed = Save && Save->bSummaryDismissed;
    for (FLitter& Item : Litter)
    {
        if (AActor* Actor = Item.Actor.Get())
        {
            Actor->SetActorTransform(Item.Original, false, nullptr, ETeleportType::TeleportPhysics);
        }
        SetLitterVisible(Item, !CollectedIds.Contains(Item.Id));
    }
    if (APereulkiEnvironment* Environment = FindEnvironment())
    {
        float Hour = Save ? Save->Hour : static_cast<float>(BootHour);
        FParse::Value(FCommandLine::Get(), TEXT("PereulkiHour="), Hour);
        Environment->SetHour(Hour);
        Environment->bClockPaused = FParse::Param(FCommandLine::Get(), TEXT("PereulkiFreezeClock"));
    }
    if (APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn()))
    {
        const FVector Position = Save ? Save->Position : Arrival.GetLocation();
        const FRotator Rotation = Save ? Save->View : Arrival.Rotator();
        StreetPawn->GetCharacterMovement()->StopMovementImmediately();
        StreetPawn->SetActorLocationAndRotation(Position, FRotator(0, Rotation.Yaw, 0),
            false, nullptr, ETeleportType::TeleportPhysics);
        SetControlRotation(Rotation);
        StreetPawn->ResetViewMotion();
    }
    for (const FTransform& Transform : PlacedBagTransforms)
    {
        if (AStaticMeshActor* Bag = SpawnBag(Transform, true))
        {
            PlacedBagActors.Add(Bag);
        }
    }
    if (!bComplete && BagItems > 0)
    {
        HeldBag = SpawnBag(FTransform::Identity, BagItems == BagCapacity);
        UpdateBagPose();
    }
    PlayCue(EnterSound);
    SetPage(bComplete && !bSummaryDismissed ? EPereulkiPage::Summary : EPereulkiPage::Gameplay);
    if (!Save && ActiveSlot != INDEX_NONE)
    {
        SaveSession();
    }
}

void APereulkiController::SetPage(const EPereulkiPage NewPage)
{
    if (NewPage == EPereulkiPage::Main)
    {
        bSessionActive = false;
        ActiveSlot = INDEX_NONE;
    }
    Page = NewPage;
    const bool bPlaying = Page == EPereulkiPage::Gameplay;
    bShowMouseCursor = !bPlaying;
    bEnableClickEvents = !bPlaying;
    if (bPlaying)
    {
        FInputModeGameOnly Input;
        Input.SetConsumeCaptureMouseDown(false);
        SetInputMode(Input);
    }
    else
    {
        SetAimedItem(INDEX_NONE);
        if (SnowTrial)
        {
            SnowTrial->HideTool();
        }
        if (APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn()))
        {
            StreetPawn->GetCharacterMovement()->StopMovementImmediately();
            StreetPawn->ResetViewMotion();
        }
        FInputModeGameAndUI Input;
        Input.SetHideCursorDuringCapture(false);
        Input.SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock);
        SetInputMode(Input);
    }
    if (MenuMusic)
    {
        if (!bSessionActive)
        {
            if (!MenuMusic->IsPlaying())
            {
                MenuMusic->FadeIn(0.35f, 1.0f);
            }
        }
        else if (MenuMusic->IsPlaying())
        {
            MenuMusic->FadeOut(0.4f, 0.0f);
        }
    }
    if (Interface)
    {
        Interface->RefreshPage();
    }
}

void APereulkiController::OpenEmployment()
{
    EmploymentSlot = FindEmptySlot();
    OverwriteSlot = INDEX_NONE;
    SetPage(EPereulkiPage::Employment);
}

void APereulkiController::SelectSlot(const int32 Slot)
{
    if (Page == EPereulkiPage::ContinueSlots)
    {
        if (const UPereulkiSessionSave* Save = ReadSlot(Slot))
        {
            StartSession(Slot, Save);
        }
        else
        {
            Notice = FText::FromString(TEXT("Сохранение недоступно"));
        }
    }
    else if (Page == EPereulkiPage::Employment)
    {
        if (UGameplayStatics::DoesSaveGameExist(SlotName(Slot), 0) && Slot != EmploymentSlot)
        {
            OverwriteSlot = Slot;
            SetPage(EPereulkiPage::OverwriteConfirm);
        }
        else
        {
            EmploymentSlot = Slot;
            OverwriteSlot = INDEX_NONE;
            Interface->RefreshPage();
        }
    }
}

void APereulkiController::ExecuteCommand(const FName Action)
{
    Notice = FText::GetEmpty();
    PlayCue(ClickSound, 0.65f);
    if (Action == TEXT("Pause"))
    {
        SetPage(EPereulkiPage::Pause);
    }
    else if (Action == TEXT("Continue"))
    {
        SetPage(EPereulkiPage::ContinueSlots);
    }
    else if (Action == TEXT("New"))
    {
        OpenEmployment();
    }
    else if (Action == TEXT("Settings"))
    {
        SettingsReturn = Page;
        SetPage(EPereulkiPage::Settings);
    }
    else if (Action == TEXT("Quit"))
    {
        SavePreferences();
        UKismetSystemLibrary::QuitGame(this, this, EQuitPreference::Quit, false);
    }
    else if (Action == TEXT("Save") || Action == TEXT("SaveMain"))
    {
        bSaveThenMain = Action == TEXT("SaveMain");
        if (ActiveSlot == INDEX_NONE)
        {
            const int32 Free = FindEmptySlot();
            ActiveSlot = Free;
        }
        bSaveRequested = ActiveSlot != INDEX_NONE;
        if (!bSaveRequested)
        {
            Notice = FText::FromString(TEXT("Нет свободного слота"));
        }
        else if (!CanSave())
        {
            Notice = FText::FromString(TEXT("Завершается действие перед сохранением…"));
        }
    }
    else if (Action == TEXT("Slot1") || Action == TEXT("Slot2") || Action == TEXT("Slot3"))
    {
        SelectSlot(Action == TEXT("Slot1") ? 0 : Action == TEXT("Slot2") ? 1 : 2);
    }
    else if (Action == TEXT("Overwrite") && Page == EPereulkiPage::OverwriteConfirm && OverwriteSlot != INDEX_NONE)
    {
        EmploymentSlot = OverwriteSlot;
        OverwriteSlot = INDEX_NONE;
        SetPage(EPereulkiPage::Employment);
    }
    else if (Action == TEXT("Sign") && Page == EPereulkiPage::Employment &&
        EmploymentSlot != INDEX_NONE && OverwriteSlot == INDEX_NONE &&
        Interface && Interface->HasSignature())
    {
        StartSession(EmploymentSlot, nullptr);
    }
    else if (Action == TEXT("Sign"))
    {
        Notice = FText::FromString(TEXT("Выберите слот и оставьте подпись мышью"));
    }
    else if (Action == TEXT("Resume") || (Action == TEXT("Back") && Page == EPereulkiPage::Summary))
    {
        bSummaryDismissed |= Page == EPereulkiPage::Summary;
        SetPage(EPereulkiPage::Gameplay);
    }
    else if (Action == TEXT("Back"))
    {
        if (Page == EPereulkiPage::Settings)
        {
            SavePreferences();
            SetPage(SettingsReturn);
        }
        else if (Page == EPereulkiPage::Pause)
        {
            SetPage(EPereulkiPage::Gameplay);
        }
        else if (Page == EPereulkiPage::OverwriteConfirm)
        {
            OverwriteSlot = INDEX_NONE;
            SetPage(EPereulkiPage::Employment);
        }
        else if (Page != EPereulkiPage::Main)
        {
            SetPage(EPereulkiPage::Main);
        }
    }
}

void APereulkiController::SetMusicVolume(const float Value)
{
    MusicVolume = FMath::IsFinite(Value) ? FMath::Clamp(Value, 0.0f, 1.0f) : 0.75f;
    if (MenuMusic)
    {
        MenuMusic->SetVolumeMultiplier(MusicVolume);
    }
}

void APereulkiController::SetEffectsVolume(const float Value)
{
    EffectsVolume = FMath::IsFinite(Value) ? FMath::Clamp(Value, 0.0f, 1.0f) : 1.0f;
}

void APereulkiController::SetMouseSensitivity(const float Value)
{
    MouseSensitivity = FMath::IsFinite(Value) ? FMath::Clamp(Value, 0.25f, 3.0f) : 1.0f;
}

void APereulkiController::PlayCue(USoundBase* Cue, const float Volume) const
{
    if (Cue)
    {
        UGameplayStatics::PlaySound2D(this, Cue, Volume * EffectsVolume);
    }
}

void APereulkiController::PlayHover() const
{
    PlayCue(HoverSound, 0.4f);
}

void APereulkiController::SavePreferences() const
{
    GConfig->SetFloat(PreferencesSection, TEXT("MusicVolume"), MusicVolume, GGameUserSettingsIni);
    GConfig->SetFloat(PreferencesSection, TEXT("EffectsVolume"), EffectsVolume, GGameUserSettingsIni);
    GConfig->SetFloat(PreferencesSection, TEXT("MouseSensitivity"), MouseSensitivity, GGameUserSettingsIni);
    GConfig->Flush(false, GGameUserSettingsIni);
}
