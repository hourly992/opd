#include "PereulkiWeather.h"

#include "Camera/PlayerCameraManager.h"
#include "Components/AudioComponent.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMeshActor.h"
#include "EngineUtils.h"
#include "PereulkiController.h"
#include "ProceduralMeshComponent.h"
#include "Sound/SoundAttenuation.h"
#include "Sound/SoundBase.h"
#include "UObject/ConstructorHelpers.h"

namespace
{
    constexpr double BirdNear = 800;
    constexpr double BirdFar = 5700;
    constexpr double RustleNear = 500;
    constexpr double RustleFar = 3100;

    FString TagValue(const AActor& Actor, const TCHAR* Prefix)
    {
        const int32 Length = FCString::Strlen(Prefix);
        for (const FName& Tag : Actor.Tags)
        {
            const FString Value = Tag.ToString();
            if (Value.StartsWith(Prefix)) return Value.RightChop(Length);
        }
        return {};
    }

    bool ParseVector(const FString& Data, FVector& Out)
    {
        TArray<FString> Parts;
        Data.ParseIntoArray(Parts, TEXT(","), false);
        if (Parts.Num() != 3) return false;
        Out = FVector(FCString::Atod(*Parts[0]), FCString::Atod(*Parts[1]), FCString::Atod(*Parts[2]));
        return !Out.ContainsNaN();
    }

    void ConfigureVoice(UAudioComponent& Voice, double Near, double Far)
    {
        Voice.SetAutoActivate(false);
        Voice.bAllowSpatialization = true;
        Voice.bOverrideAttenuation = true;
        auto& Settings = Voice.AttenuationOverrides;
        Settings.bAttenuate = true;
        Settings.bSpatialize = true;
        Settings.DistanceAlgorithm = EAttenuationDistanceModel::Linear;
        Settings.AttenuationShape = EAttenuationShape::Sphere;
        Settings.AttenuationShapeExtents = FVector(Near, 0, 0);
        Settings.FalloffDistance = Far - Near;
    }

    double SmoothStep(double Min, double Max, double Value)
    {
        const double Blend = FMath::Clamp((Value - Min) / (Max - Min), 0.0, 1.0);
        return Blend * Blend * (3 - 2 * Blend);
    }

    FQuat FromUnityRotation(float Pitch, float Heading, float Roll)
    {
        const FQuat X(FVector::YAxisVector, FMath::DegreesToRadians(Pitch));
        const FQuat Y(FVector::ZAxisVector, FMath::DegreesToRadians(Heading));
        const FQuat Z(FVector::XAxisVector, FMath::DegreesToRadians(Roll));
        return Y * X * Z;
    }
}

APereulkiWeather::APereulkiWeather()
{
    PrimaryActorTick.bCanEverTick = true;
    PrimaryActorTick.TickGroup = TG_PostUpdateWork;
    SceneRoot = CreateDefaultSubobject<USceneComponent>(TEXT("WeatherRoot"));
    SetRootComponent(SceneRoot);
    Birds = CreateDefaultSubobject<UAudioComponent>(TEXT("Birdsong"));
    Leaves = CreateDefaultSubobject<UAudioComponent>(TEXT("FoliageRustle"));
    BirdMesh = CreateDefaultSubobject<UProceduralMeshComponent>(TEXT("DistantBirdSilhouettes"));
    Birds->SetupAttachment(SceneRoot);
    Leaves->SetupAttachment(SceneRoot);
    BirdMesh->SetupAttachment(SceneRoot);
    BirdMesh->SetMobility(EComponentMobility::Movable);
    BirdMesh->SetCollisionEnabled(ECollisionEnabled::NoCollision);
    BirdMesh->SetGenerateOverlapEvents(false);
    BirdMesh->SetCastShadow(false);
    BirdMesh->bAffectDistanceFieldLighting = false;
    BirdMesh->bAffectDynamicIndirectLighting = false;
    BirdMesh->SetVisibility(false);
    ConfigureVoice(*Birds, BirdNear, BirdFar);
    ConfigureVoice(*Leaves, RustleNear, RustleFar);

    static ConstructorHelpers::FObjectFinder<USoundBase> Sparrow(TEXT("/Game/Pereulki/Gameplay/HouseSparrow.HouseSparrow"));
    static ConstructorHelpers::FObjectFinder<USoundBase> Tit(TEXT("/Game/Pereulki/Gameplay/GreatTit.GreatTit"));
    static ConstructorHelpers::FObjectFinder<USoundBase> Wind(TEXT("/Game/Pereulki/Gameplay/TreeLeaves.TreeLeaves"));
    if (Sparrow.Succeeded()) Songs.Add(Sparrow.Object);
    if (Tit.Succeeded()) Songs.Add(Tit.Object);
    LeafRustle = Wind.Object;
}

void APereulkiWeather::BeginPlay()
{
    Super::BeginPlay();
    GatherMapActors();
    ConfigureBirdMesh();
}

void APereulkiWeather::GatherMapActors()
{
    for (TActorIterator<AActor> Iterator(GetWorld()); Iterator; ++Iterator)
    {
        AActor& Actor = **Iterator;
        if (Actor.ActorHasTag(TEXT("Pereulki.BirdSite"))) BirdSites.Add(Actor.GetActorLocation());
        if (Actor.ActorHasTag(TEXT("Pereulki.RustleSite"))) RustleSites.Add(Actor.GetActorLocation());
        if (!Actor.ActorHasTag(TEXT("Pereulki.Leaf"))) continue;

        AStaticMeshActor* LeafActor = Cast<AStaticMeshActor>(&Actor);
        if (!LeafActor || !LeafActor->GetStaticMeshComponent()) continue;
        TArray<FString> Params;
        TagValue(Actor, TEXT("Pereulki.LeafParams=")).ParseIntoArray(Params, TEXT(","), false);
        if (Params.Num() != 6) continue;

        FLeaf Path;
        if (!ParseVector(TagValue(Actor, TEXT("Pereulki.LeafFrom=")), Path.Origin) ||
            !ParseVector(TagValue(Actor, TEXT("Pereulki.LeafTo=")), Path.Destination)) continue;
        Path.Actor = LeafActor;
        Path.InitialScale = LeafActor->GetActorScale3D();
        Path.Period = FCString::Atof(*Params[0]);
        Path.Phase = FCString::Atof(*Params[1]);
        Path.FlightTime = FCString::Atof(*Params[2]);
        Path.Scale = FCString::Atof(*Params[3]);
        Path.ViewDistance = FMath::Max(800.f, FCString::Atof(*Params[4]));
        Path.MaximumVisible = FMath::Clamp(FCString::Atoi(*Params[5]), 0, 6);
        const FString Index = TagValue(Actor, TEXT("Pereulki.LeafIndex="));
        Path.Index = Index.IsEmpty() ? MAX_int32 : FCString::Atoi(*Index);

        LeafActor->GetStaticMeshComponent()->SetMobility(EComponentMobility::Movable);
        LeafActor->SetActorEnableCollision(false);
        LeafActor->SetActorHiddenInGame(true);
        const int32 Group = FCString::Atoi(*TagValue(Actor, TEXT("Pereulki.LeafGroup=")));
        LeafGroups.FindOrAdd(Group).Add(Path);
    }

    for (auto& Entry : LeafGroups)
    {
        TArray<FLeaf>& Paths = Entry.Value;
        Paths.StableSort([](const FLeaf& A, const FLeaf& B) { return A.Index < B.Index; });
        TArray<FVector> ActiveLandings;
        for (const FLeaf& Path : Paths)
            if (Path.FlightTime > 0.f && Path.Period > 0.f) ActiveLandings.Add(Path.Destination);
        for (FLeaf& Path : Paths)
        {
            if (Path.FlightTime <= 0.f || Path.Scale <= 0.f || Path.Period > 0.f) continue;
            if (ActiveLandings.ContainsByPredicate([&Path](const FVector& Site)
                { return FVector::DistSquared2D(Site, Path.Destination) <= FMath::Square(1600.0); })) continue;
            Path.Period = 39.f;
            ActiveLandings.Add(Path.Destination);
        }
    }
}

void APereulkiWeather::Tick(float DeltaSeconds)
{
    Super::Tick(DeltaSeconds);
    Elapsed += DeltaSeconds;
    UpdateWind();
    const APereulkiController* Controller = Cast<APereulkiController>(GetWorld()->GetFirstPlayerController());
    const bool bAvailable = Controller && Controller->PlayerCameraManager && Controller->GetPage() == EPereulkiPage::Gameplay;
    const FVector Listener = bAvailable ? Controller->PlayerCameraManager->GetCameraLocation() : FVector::ZeroVector;
    const FVector ViewForward = bAvailable ? Controller->PlayerCameraManager->GetCameraRotation().Vector() : FVector::ZeroVector;
    const bool bDaylight = bAvailable && IsBirdDaylight(Controller->GetHour());
    UpdateMovingLeaves(Listener, bAvailable);

    if (bAvailable && !bInWorld)
    {
        NextSong = Elapsed + Random.FRandRange(7, 15);
        NextRustle = Elapsed + Random.FRandRange(5, 12);
        NextFlight = Elapsed + (bForceBirds ? 4.0f : Random.FRandRange(21, 43));
    }
    else if (bInWorld && !bAvailable)
    {
        Birds->FadeOut(.25f, 0);
        Leaves->FadeOut(.25f, 0);
    }
    bInWorld = bAvailable;
    if (bAvailable) UpdateSound(Listener, Controller->GetEffectsVolume(), bDaylight);
    UpdateBirdFlight(DeltaSeconds, Listener, ViewForward, bDaylight, bAvailable);
}

void APereulkiWeather::UpdateWind()
{
    const float Swell = .5f + .5f * FMath::PerlinNoise2D(FVector2D(Elapsed * .041f + 3.5f, 18.7f));
    const float Gust = SmoothStep(.44, .75, .5 + .5 * FMath::PerlinNoise2D(FVector2D(14.1f, Elapsed * .108f + 1.9f)));
    WindStrength = FMath::Clamp(.19f + Swell * .33f + Gust * .38f, 0.f, 1.f);
    const float Heading = FMath::Lerp(.38f, .82f, .5f + .5f * FMath::PerlinNoise2D(FVector2D(Elapsed * .019f + .6f, 9.3f)));
    WindDirection = FVector(FMath::Sin(Heading), FMath::Cos(Heading), 0);
}

void APereulkiWeather::UpdateMovingLeaves(const FVector& Listener, bool bAvailable)
{
    for (auto& Entry : LeafGroups)
    {
        int32 Falling = 0;
        bool bSkittering = false;
        for (FLeaf& Path : Entry.Value)
        {
            AStaticMeshActor* Actor = Path.Actor.Get();
            if (!Actor) continue;
            const bool bFalling = Path.FlightTime > 0.f;
            const double DistanceSquared = FVector::DistSquared(Listener, Path.Destination);
            const double Intensity = bFalling ? 1.0 : SmoothStep(.34, .49, WindStrength);
            const float Travel = bFalling ? Path.FlightTime : 2.35f;
            const float Period = FMath::Max(Path.Period, bFalling ? 23.f : 17.f) + FMath::Frac(Path.Phase) * 13.f;
            const float TimeInPeriod = FMath::Fmod(Elapsed + Path.Phase, Period);
            const bool bVisible = bAvailable && Path.Period > 0.f && Intensity > .01 &&
                DistanceSquared < FMath::Square(Path.ViewDistance) && TimeInPeriod < Travel &&
                (bFalling ? Falling < Path.MaximumVisible : !bSkittering);
            if (bVisible != Path.bVisible)
            {
                Path.bVisible = bVisible;
                Actor->SetActorHiddenInGame(!bVisible);
            }
            if (!bVisible) continue;

            const double T = TimeInPeriod / Travel;
            const double Envelope = FMath::Clamp(FMath::Min(T, 1 - T) * 14, 0.0, 1.0);
            const double Fade = 1.0 - SmoothStep(Path.ViewDistance - 800, Path.ViewDistance, FMath::Sqrt(DistanceSquared));
            const double Taper = FMath::Sin(T * PI);
            FVector Position = FMath::Lerp(Path.Origin, Path.Destination, T);
            FQuat Rotation;
            FVector Scale;
            if (bFalling)
            {
                ++Falling;
                const double Flutter = T * 17 + Path.Phase;
                const FVector Sway(FMath::Sin(Flutter * .78) * 17, FMath::Sin(Flutter) * 24, FMath::Cos(Flutter * .7) * 11);
                Position += (Sway * FMath::Lerp(.72, 1.18, WindStrength) + WindDirection * (15 * WindStrength)) * Taper;
                Rotation = FromUnityRotation(Flutter * 42, Path.Phase * 52 + T * 130, FMath::Sin(Flutter) * 39);
                Scale = FVector(Path.Scale * Fade * Envelope);
            }
            else
            {
                bSkittering = true;
                const double Hop = FMath::Abs(FMath::Sin(T * PI * 3)) * FMath::Lerp(6.5, 14.5, WindStrength) * Taper;
                Position.Z += 4.5 + Hop;
                Rotation = FromUnityRotation(T * 465, 33 + T * 140, FMath::Sin(T * 12) * 22);
                Scale = Path.InitialScale * (Fade * Envelope * Intensity);
            }
            Actor->SetActorLocationAndRotation(Position, Rotation, false, nullptr, ETeleportType::TeleportPhysics);
            Actor->SetActorScale3D(Scale);
        }
    }
}

void APereulkiWeather::UpdateSound(const FVector& Listener, float Effects, bool bDaylight)
{
    if (Birds->IsPlaying()) Birds->SetVolumeMultiplier(Effects * .31f);
    if (Leaves->IsPlaying()) Leaves->SetVolumeMultiplier(Effects * FMath::Lerp(.11f, .31f, WindStrength));
    if (Effects <= .001f) return;
    if (bDaylight && Elapsed >= NextSong && !Birds->IsPlaying() && !Songs.IsEmpty()) TrySound(true, Listener, Effects);
    if (Elapsed >= NextRustle && !Leaves->IsPlaying() && LeafRustle) TrySound(false, Listener, Effects);
}

void APereulkiWeather::TrySound(bool bBird, const FVector& Listener, float Effects)
{
    const TArray<FVector>& Sites = bBird ? BirdSites : RustleSites;
    int32& Previous = bBird ? LastBirdSite : LastRustleSite;
    float& Next = bBird ? NextSong : NextRustle;
    const double MaxDistance = (bBird ? BirdFar : RustleFar) * .89;
    int32 Chosen = INDEX_NONE;
    double BestScore = 0;
    for (int32 Index = 0; Index < Sites.Num(); ++Index)
    {
        const double Distance = FVector::Dist(Listener, Sites[Index]);
        double Score = FMath::Max(0., 1. - Distance / MaxDistance) * Random.FRandRange(.54f, 1.f);
        if (Index == Previous) Score *= .6;
        if (Score <= BestScore) continue;
        Chosen = Index;
        BestScore = Score;
    }
    if (Chosen == INDEX_NONE || (!bBird && WindStrength < Random.FRandRange(.33f, .53f)))
    {
        Next = Elapsed + (bBird ? 3.f : Random.FRandRange(2.5f, 6.f));
        return;
    }

    UAudioComponent* Voice = bBird ? Birds.Get() : Leaves.Get();
    USoundBase* Clip = bBird ? Songs[SongIndex++ % Songs.Num()].Get() : LeafRustle.Get();
    Previous = Chosen;
    Voice->SetWorldLocation(Sites[Chosen]);
    Voice->SetSound(Clip);
    Voice->SetPitchMultiplier(Random.FRandRange(.95f, 1.05f));
    Voice->SetVolumeMultiplier(Effects * (bBird ? .31f : FMath::Lerp(.11f, .31f, WindStrength)));
    Voice->FadeIn(.24f);
    Next = Elapsed + Clip->GetDuration() + (bBird ? Random.FRandRange(13.f, 35.f) : Random.FRandRange(6.f, 20.f));
}
