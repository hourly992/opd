#include "PereulkiEnvironment.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/ExponentialHeightFogComponent.h"
#include "Components/LightComponent.h"
#include "Components/MeshComponent.h"
#include "Components/SkyAtmosphereComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/SpotLightComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/DirectionalLight.h"
#include "Engine/ExponentialHeightFog.h"
#include "Engine/PostProcessVolume.h"
#include "Engine/SkyLight.h"
#include "Engine/SpotLight.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "Materials/MaterialInterface.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

namespace
{
    const FName NightBlend(TEXT("NightBlend"));
    const FName WinterDaylight(TEXT("Daylight"));
    const FName CourtyardSnowfallTag(TEXT("Pereulki.Courtyard5.Snowfall"));
    const FName StreetSnowfallTag(TEXT("Pereulki.Weather.StreetSnowfall"));
    const FName SnowfallSkyBrightness(TEXT("SkyBrightness"));
    const FName SnowfallCellSize(TEXT("SnowCellSizeCm"));
    constexpr int32 WindowLightBudget = 6;

    template <typename ActorType>
    ActorType* FindOrSpawn(UWorld* World, const FName Tag)
    {
        ActorType* FirstActor = nullptr;
        for (TActorIterator<ActorType> Actor(World); Actor; ++Actor)
        {
            if (Actor->ActorHasTag(Tag))
            {
                return *Actor;
            }
            if (!FirstActor)
            {
                FirstActor = *Actor;
            }
        }
        if (FirstActor && FirstActor->Tags.IsEmpty())
        {
            FirstActor->Tags.Add(Tag);
            return FirstActor;
        }
        ActorType* Spawned = World->SpawnActor<ActorType>();
        if (Spawned)
        {
            Spawned->Tags.Add(Tag);
        }
        return Spawned;
    }

    float Rise(const float From, const float To, const float Value)
    {
        return FMath::SmoothStep(From, To, Value);
    }

    void SetIntensity(ULightComponent& Component, const float Intensity)
    {
        Component.SetIntensity(Intensity);
        const bool bVisible = Intensity > UE_KINDA_SMALL_NUMBER;
        if (Component.IsVisible() != bVisible)
        {
            Component.SetVisibility(bVisible);
        }
    }

    FVector SolarDirection(const float Hour)
    {
        const float Latitude = FMath::DegreesToRadians(61.0f);
        const float Angle = (Hour - 13.0f) * UE_PI / 12.0f;
        // The source scene sets a 12-hour autumn day (07:00 to 19:00),
        // so the solar declination used by its sunrise formula is zero.
        const float East = -FMath::Sin(Angle);
        const float Up = FMath::Cos(Latitude) * FMath::Cos(Angle);
        const float North = -FMath::Sin(Latitude) * FMath::Cos(Angle);
        return FVector(North, East, Up).RotateAngleAxis(48.0, FVector::UpVector);
    }
}

APereulkiEnvironment::APereulkiEnvironment()
{
    PrimaryActorTick.bCanEverTick = true;
    PrimaryActorTick.TickInterval = 0.1f;
}

void APereulkiEnvironment::BeginPlay()
{
    Super::BeginPlay();
    UWorld* World = GetWorld();
    Sun = FindOrSpawn<ADirectionalLight>(World, TEXT("Pereulki.Sun"));
    Moon = FindOrSpawn<ADirectionalLight>(World, TEXT("Pereulki.Moon"));
    Sky = FindOrSpawn<ASkyLight>(World, TEXT("Pereulki.Sky"));
    Fog = FindOrSpawn<AExponentialHeightFog>(World, TEXT("Pereulki.Fog"));
    if (!TActorIterator<ASkyAtmosphere>(World))
    {
        FindOrSpawn<ASkyAtmosphere>(World, TEXT("Pereulki.Atmosphere"));
    }
    GatherNightActors();

    if (Sun)
    {
        UDirectionalLightComponent* Light = CastChecked<UDirectionalLightComponent>(Sun->GetLightComponent());
        Light->SetMobility(EComponentMobility::Movable);
        Light->SetAtmosphereSunLight(true);
        Light->SetAtmosphereSunLightIndex(0);
        Light->SetForwardShadingPriority(20);
        Light->SetUseTemperature(true);
        Light->SetLightSourceAngle(bWinterAtmosphere ? 24.0f : 3.2f);
        if (bWinterAtmosphere)
        {
            Light->SetAtmosphereSunLight(false);
            Light->SetAtmosphereSunDiskColorScale(FLinearColor::Black);
            Light->SetLightColor(FLinearColor(0.97f, 0.99f, 1.0f));
            Light->SetUseTemperature(false);
            Light->SetSpecularScale(0.12f);
            if (SnowfallMaterial)
            {
                Light->SetLightSourceAngle(42.0f);
                Light->SetLightColor(FLinearColor(0.985f, 0.993f, 1.0f));
                Light->SetSpecularScale(0.06f);
            }
        }
    }
    if (Moon)
    {
        UDirectionalLightComponent* Light = CastChecked<UDirectionalLightComponent>(Moon->GetLightComponent());
        Light->SetMobility(EComponentMobility::Movable);
        Light->SetAtmosphereSunLight(true);
        Light->SetAtmosphereSunLightIndex(1);
        Light->SetForwardShadingPriority(10);
        Light->SetLightColor(FLinearColor(0.72f, 0.83f, 1.0f));
        if (bWinterAtmosphere)
        {
            Light->SetAtmosphereSunDiskColorScale(FLinearColor::Black);
        }
    }
    if (Sky)
    {
        USkyLightComponent* Light = Sky->GetLightComponent();
        Light->SetMobility(EComponentMobility::Movable);
        Light->SetRealTimeCaptureEnabled(true);
        Light->SetLowerHemisphereColor(bWinterAtmosphere ? FLinearColor(0.19f, 0.19f, 0.185f) :
            FLinearColor(0.145f, 0.155f, 0.17f));
    }
    if (Fog)
    {
        UExponentialHeightFogComponent* FogComponent = Fog->GetComponent();
        FogComponent->SetFogHeightFalloff(0.18f);
        FogComponent->SetVolumetricFog(true);
        FogComponent->SetVolumetricFogScatteringDistribution(0.42f);
        FogComponent->SetVolumetricFogDistance(20000.0f);
        if (bWinterAtmosphere)
        {
            FogComponent->SetFogHeightFalloff(0.24f);
            FogComponent->SetStartDistance(450.0f);
            FogComponent->SetFogMaxOpacity(0.61f);
            FogComponent->SetVolumetricFogScatteringDistribution(0.22f);
        }
    }

    PostProcess = World->SpawnActor<APostProcessVolume>();
    if (PostProcess)
    {
        PostProcess->bUnbound = true;
        PostProcess->Priority = 20;
        FPostProcessSettings& Settings = PostProcess->Settings;
        Settings.bOverride_AutoExposureMethod = true;
        Settings.AutoExposureMethod = AEM_Histogram;
        Settings.bOverride_AutoExposureMinBrightness = true;
        Settings.bOverride_AutoExposureMaxBrightness = true;
        Settings.bOverride_AutoExposureBias = true;
        Settings.AutoExposureBias = -0.3f;
        Settings.bOverride_WhiteTemp = true;
        Settings.WhiteTemp = 6500.0f;
        if (bWinterAtmosphere)
        {
            Settings.bOverride_BloomIntensity = true;
            Settings.BloomIntensity = 0.20f;
            Settings.bOverride_LocalExposureShadowContrastScale = true;
            Settings.LocalExposureShadowContrastScale = 0.86f;
        }
        if (UMaterialInterface* Outline = LoadObject<UMaterialInterface>(nullptr,
            TEXT("/Game/Pereulki/Gameplay/M_PickupOutline.M_PickupOutline")))
        {
            OutlineBlendableIndex = Settings.WeightedBlendables.Array.Add(FWeightedBlendable(0.0f, Outline));
        }
    }
    LoadWindowEmitters();
    ApplyTime(true);
}

void APereulkiEnvironment::GatherNightActors()
{
    TMap<UMaterialInterface*, UMaterialInstanceDynamic*> SharedNightMaterials;
    TMap<UMaterialInterface*, UMaterialInstanceDynamic*> SharedStarMaterials;
    for (TActorIterator<AActor> Actor(GetWorld()); Actor; ++Actor)
    {
        const bool bStreetSnowfall = Actor->ActorHasTag(StreetSnowfallTag);
        if (bStreetSnowfall || Actor->ActorHasTag(CourtyardSnowfallTag))
        {
            if (UMeshComponent* Snow = Actor->FindComponentByClass<UMeshComponent>())
            {
                SnowfallMaterial = Snow->CreateDynamicMaterialInstance(0);
                float Size = 0.0f;
                if (bStreetSnowfall && SnowfallMaterial &&
                    SnowfallMaterial->GetScalarParameterValue(FMaterialParameterInfo(SnowfallCellSize), Size) &&
                    Size > 0.0f)
                {
                    SnowfallField = *Actor;
                    SnowCellSize = Size;
                }
            }
        }
        const bool bLamp = Actor->ActorHasTag(TEXT("Pereulki.NightLamp"));
        const bool bWindow = Actor->ActorHasTag(TEXT("Pereulki.WindowLight"));
        const bool bDayFill = Actor->ActorHasTag(TEXT("Pereulki.DayFill"));
        if (bLamp || bWindow || bDayFill)
        {
            TInlineComponentArray<ULightComponent*> Components(*Actor);
            for (ULightComponent* Component : Components)
            {
                Component->SetMobility(EComponentMobility::Movable);
                auto& Target = bLamp ? NightLamps : bWindow ? WindowLights : DayFill;
                if (bDayFill)
                {
                    if (UDirectionalLightComponent* Fill = Cast<UDirectionalLightComponent>(Component))
                    {
                        Fill->SetForwardShadingPriority(1 + DayFill.Num());
                        Fill->SetSpecularScale(0.0f);
                    }
                }
                Target.Add({ Component, Component->Intensity });
            }
        }

        const bool bStars = Actor->ActorHasTag(TEXT("Pereulki.Stars"));
        if (bStars || Actor->ActorHasTag(TEXT("Pereulki.NightWindow")) ||
            Actor->ActorHasTag(TEXT("Pereulki.NightLampMesh")))
        {
            auto& SharedMaterials = bStars ? SharedStarMaterials : SharedNightMaterials;
            auto& DynamicMaterials = bStars ? StarMaterials : NightMaterials;
            TInlineComponentArray<UMeshComponent*> Components(*Actor);
            for (UMeshComponent* Component : Components)
            {
                for (int32 Slot = 0; Slot < Component->GetNumMaterials(); ++Slot)
                {
                    UMaterialInterface* Material = Component->GetMaterial(Slot);
                    float InitialBlend = 0;
                    if (!Material || !Material->GetScalarParameterValue(FMaterialParameterInfo(NightBlend), InitialBlend))
                    {
                        continue;
                    }
                    float DaylightParameter = 0.0f;
                    if (bStars && Material->GetScalarParameterValue(FMaterialParameterInfo(WinterDaylight), DaylightParameter))
                    {
                        bWinterAtmosphere = true;
                    }
                    UMaterialInstanceDynamic*& Dynamic = SharedMaterials.FindOrAdd(Material);
                    if (!Dynamic)
                    {
                        Dynamic = UMaterialInstanceDynamic::Create(Material, this);
                        DynamicMaterials.Add(Dynamic);
                    }
                    Component->SetMaterial(Slot, Dynamic);
                }
            }
        }
    }
}

void APereulkiEnvironment::UpdateSnowfallField()
{
    AActor* Field = SnowfallField.Get();
    const APlayerController* Player = GetWorld()->GetFirstPlayerController();
    if (!Field || !Player || !Player->PlayerCameraManager)
    {
        return;
    }
    FVector Eye;
    FRotator View;
    Player->GetPlayerViewPoint(Eye, View);
    const FVector Position = Field->GetActorLocation();
    const FVector Center(FMath::GridSnap(Eye.X, SnowCellSize), FMath::GridSnap(Eye.Y, SnowCellSize), Position.Z);
    if (Center == Position)
    {
        return;
    }
    Field->SetActorLocation(Center, false, nullptr, ETeleportType::TeleportPhysics);
#if !UE_BUILD_SHIPPING
    if (FParse::Param(FCommandLine::Get(), TEXT("PereulkiStreetSnowQA")))
    {
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_STREET_SNOWFALL eye=%s field=%s"),
            *Eye.ToString(), *Field->GetActorLocation().ToString());
    }
#endif
}

void APereulkiEnvironment::SetPickupOutlineEnabled(const bool bEnabled)
{
    if (PostProcess && PostProcess->Settings.WeightedBlendables.Array.IsValidIndex(OutlineBlendableIndex))
    {
        PostProcess->Settings.WeightedBlendables.Array[OutlineBlendableIndex].Weight = bEnabled ? 1.0f : 0.0f;
    }
}

void APereulkiEnvironment::LoadWindowEmitters()
{
    FString Text;
    const FString Path = FPaths::ProjectContentDir() / TEXT("Pereulki/Data/WindowEmitters.json");
    if (!FFileHelper::LoadFileToString(Text, *Path))
    {
        return;
    }
    TSharedPtr<FJsonObject> Manifest;
    const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Text);
    const TArray<TSharedPtr<FJsonValue>>* Rows = nullptr;
    if (!FJsonSerializer::Deserialize(Reader, Manifest) || !Manifest ||
        !Manifest->TryGetArrayField(TEXT("emitters"), Rows))
    {
        UE_LOG(LogTemp, Warning, TEXT("Could not read window spill anchors from %s"), *Path);
        return;
    }
    TSet<FIntVector> Seen;
    for (const TSharedPtr<FJsonValue>& Row : *Rows)
    {
        const TArray<TSharedPtr<FJsonValue>>* Values = nullptr;
        if (!Row || !Row->TryGetArray(Values) || Values->Num() < 9)
        {
            continue;
        }
        double Number[9];
        bool bValid = true;
        for (int32 Index = 0; Index < UE_ARRAY_COUNT(Number); ++Index)
        {
            bValid &= (*Values)[Index]->TryGetNumber(Number[Index]) && FMath::IsFinite(Number[Index]);
        }
        if (!bValid)
        {
            continue;
        }
        const FVector Center(Number[0], Number[1], Number[2]);
        const FVector Normal = FVector(Number[3], Number[4], Number[5]).GetSafeNormal();
        const float RawSeed = static_cast<float>(Number[8]);
        const float Seed = FMath::FloorToFloat(FMath::Frac(RawSeed) * 65536.0f + 0.5f) / 65536.0f;
        const float Hash = FMath::Sin((Seed * 53.0f + 11.0f) * 127.13f + 7.17f) * 43758.5453f;
        if (Hash - FMath::FloorToFloat(Hash) <= 0.75f || Normal.IsNearlyZero())
        {
            continue;
        }
        const FIntVector Cell(FMath::RoundToInt(Center.X / 20), FMath::RoundToInt(Center.Y / 20),
            FMath::RoundToInt(Center.Z / 20));
        if (Seen.Contains(Cell))
        {
            continue;
        }
        Seen.Add(Cell);
        WindowEmitters.Add({ Center, Normal, Number[6], Number[7] });
    }
    UE_LOG(LogTemp, Display, TEXT("Pereulki window contacts: %d occupied pane anchors"), WindowEmitters.Num());
}

void APereulkiEnvironment::UpdateWindowSpill(const float Night, const float DeepNight)
{
    const APlayerController* Player = GetWorld()->GetFirstPlayerController();
    const float Weight = Rise(0.12f, 1.0f, Night);
    struct FCandidate
    {
        const FWindowEmitter* Window = nullptr;
        double Score = 0;
    };
    TArray<FCandidate, TInlineAllocator<WindowLightBudget>> Closest;
    if (Player && Weight > 0.001f && !WindowEmitters.IsEmpty())
    {
        FVector Eye;
        FRotator View;
        Player->GetPlayerViewPoint(Eye, View);
        const FVector Forward = View.Vector();
        const FCollisionQueryParams Query(SCENE_QUERY_STAT(PereulkiWindowGround), true, Player->GetPawn());
        for (const FWindowEmitter& Window : WindowEmitters)
        {
            const FVector Delta = Window.Center - Eye;
            const double DistanceSq = Delta.SizeSquared();
            if (DistanceSq > FMath::Square(3000.0))
            {
                continue;
            }
            const FVector Direction = Delta.GetSafeNormal();
            const double InView = FMath::Clamp(FVector::DotProduct(Forward, Direction), 0.0, 1.0);
            const double Facing = FMath::Clamp(FVector::DotProduct(Window.Normal, -Direction), 0.0, 1.0);
            if (Facing < 0.05)
            {
                continue;
            }
            const double Score = DistanceSq * FMath::Lerp(2.6, 0.65, InView * Facing);
            if (Closest.Num() == WindowLightBudget && Score >= Closest.Last().Score)
            {
                continue;
            }
            const FVector Outside = Window.Center + Window.Normal * 93;
            FHitResult Ground;
            if (!GetWorld()->LineTraceSingleByChannel(Ground, Outside, Outside - FVector(0, 0, 810),
                ECC_WorldStatic, Query) || Ground.Distance < 70 || Ground.ImpactNormal.Z < 0.65)
            {
                continue;
            }
            const int32 Next = Closest.IndexOfByPredicate([Score](const FCandidate& Other) { return Other.Score > Score; });
            if (Closest.Num() == WindowLightBudget)
            {
                Closest.RemoveAt(WindowLightBudget - 1, 1, EAllowShrinking::No);
            }
            Closest.Insert(FCandidate{ &Window, Score }, Next == INDEX_NONE ? Closest.Num() : Next);
        }
    }
    while (WindowSpillPool.Num() < Closest.Num())
    {
        ASpotLight* Source = GetWorld()->SpawnActor<ASpotLight>();
        if (!Source)
        {
            break;
        }
        USpotLightComponent* Light = CastChecked<USpotLightComponent>(Source->GetLightComponent());
        Light->SetMobility(EComponentMobility::Movable);
        Light->SetIntensityUnits(ELightUnits::Lumens);
        Light->SetLightColor(FLinearColor(1.0f, 0.70f, 0.43f));
        Light->SetCastShadows(false);
        Light->SetVolumetricScatteringIntensity(0);
        WindowSpillPool.Add(Source);
    }
    for (int32 Index = 0; Index < WindowSpillPool.Num(); ++Index)
    {
        ASpotLight* Source = WindowSpillPool[Index];
        USpotLightComponent* Light = CastChecked<USpotLightComponent>(Source->GetLightComponent());
        if (Closest.IsValidIndex(Index))
        {
            const FWindowEmitter& Window = *Closest[Index].Window;
            const bool bCourtyard5 = FMath::Abs(Window.Center.X) <= 2700.0 &&
                FMath::Abs(Window.Center.Y) <= 2075.0;
            const FVector Contact = Window.Center + Window.Normal * FMath::Clamp(Window.Width * 0.48, 42.0, 78.0) +
                FVector(0, 0, Window.Height * 0.10);
            const FVector Outward = (Window.Normal - FVector(0, 0, 0.47)).GetSafeNormal();
            const float SillDrop = bCourtyard5 ? 0.64f : 0.40f;
            const FVector TowardSill = (Window.Center - FVector(0, 0, Window.Height * SillDrop) - Contact).GetSafeNormal();
            Source->SetActorLocationAndRotation(FMath::Lerp(Window.Center + Window.Normal * 28, Contact, DeepNight),
                FMath::Lerp(Outward, TowardSill, DeepNight).Rotation());
            Light->SetAttenuationRadius(FMath::Lerp(360.0f, 180.0f, DeepNight));
            Light->SetInnerConeAngle(FMath::Lerp(28.5f, 36.0f, DeepNight));
            Light->SetOuterConeAngle(FMath::Lerp(52.5f, 57.0f, DeepNight));
            Light->SetSpecularScale(bCourtyard5 ? 0.18f : 1.0f);
            const float Brightness = FMath::Clamp(17.0 + Window.Width * Window.Height * 0.0006, 20.0, 34.0);
            SetIntensity(*Light, Weight * Brightness * FMath::Lerp(1.0f, bCourtyard5 ? 1.75f : 2.8f, DeepNight));
        }
        else
        {
            SetIntensity(*Light, 0);
        }
    }
}

void APereulkiEnvironment::SetHour(const float Value)
{
    if (FMath::IsFinite(Value))
    {
        Hour = FMath::Fmod(FMath::Fmod(Value, 24.0f) + 24.0f, 24.0f);
        ApplyTime(true);
    }
}

void APereulkiEnvironment::Tick(const float DeltaSeconds)
{
    Super::Tick(DeltaSeconds);
    UpdateSnowfallField();
    if (!bClockPaused)
    {
        Hour = FMath::Fmod(Hour + DeltaSeconds * 24.0f / (60.0f * FMath::Max(1.0f, DayLengthMinutes)), 24.0f);
    }
    TimeUntilSkyUpdate -= DeltaSeconds;
    const bool bUpdateNightMaterials = TimeUntilSkyUpdate <= 0;
    if (bClockPaused && bUpdateNightMaterials)
    {
        const float Elevation = FMath::RadiansToDegrees(FMath::Asin(FMath::Clamp(SolarDirection(Hour).Z, -1.0, 1.0)));
        UpdateWindowSpill(1 - Rise(-9, 3, Elevation), 1 - Rise(-14, -10, Elevation));
    }
    else if (!bClockPaused)
    {
        ApplyTime(bUpdateNightMaterials);
    }
    if (bUpdateNightMaterials)
    {
        TimeUntilSkyUpdate = 0.35f;
    }
}

void APereulkiEnvironment::ApplyTime(const bool bUpdateNightMaterials)
{
    const FVector Direction = SolarDirection(Hour);
    const float Elevation = FMath::RadiansToDegrees(FMath::Asin(FMath::Clamp(Direction.Z, -1.0, 1.0)));
    const float Day = Rise(-10, 15, Elevation);
    const float HighSun = Rise(0, 30, Elevation);
    const float Night = 1 - Rise(-9, 3, Elevation);
    const float DeepNight = 1 - Rise(-14, -10, Elevation);
    const float Stars = 1 - Rise(-15, -4, Elevation);
    const bool bSnowfallOvercast = bWinterAtmosphere && SnowfallMaterial != nullptr;
    const float ClearDayLux = bSnowfallOvercast ? 320.0f : (bWinterAtmosphere ? 1500.0f : 34500.0f);
    const float SkyExposureLux = bSnowfallOvercast ? 5300.0f : (bWinterAtmosphere ? 4800.0f : 8500.0f);
    const float LowSunLux = bSnowfallOvercast ? 95.0f : (bWinterAtmosphere ? 300.0f : 4400.0f);
    const float SunLux = FMath::Lerp(LowSunLux, ClearDayLux, HighSun) * Rise(-4, 8, Elevation);
    if (Sun)
    {
        ULightComponent* Light = Sun->GetLightComponent();
        Sun->SetActorRotation((-Direction).Rotation());
        // Keep visible warmth near the horizon while afternoon light stays neutral.
        if (!bWinterAtmosphere)
        {
            Light->SetTemperature(FMath::Lerp(3950.0f, 6400.0f, Rise(-1, 14, Elevation)));
        }
        SetIntensity(*Light, SunLux);
    }
    if (Moon)
    {
        Moon->SetActorRotation(Direction.RotateAngleAxis(28.0, FVector::UpVector).Rotation());
        SetIntensity(*Moon->GetLightComponent(), 1.60f * Night * Rise(0, 10, -Elevation));
    }
    if (PostProcess)
    {
        // A narrow EV100 interval reveals shaded detail without raising night exposure.
        const float CivilExposure = FMath::Lerp(1.7f, 7.7f, Rise(-13.0f, 2.0f, Elevation));
        const float DayEV = bSnowfallOvercast ? 10.28f : (bWinterAtmosphere ? 10.48f : 12.53f);
        const float DayExposure = DayEV + FMath::Log2((SunLux + SkyExposureLux) / (ClearDayLux + SkyExposureLux));
        const float ExposureEV = FMath::Lerp(CivilExposure, DayExposure, Rise(0.0f, 12.0f, Elevation));
        const float Adaptation = 0.16f * Rise(3.0f, 18.0f, Elevation);
        PostProcess->Settings.AutoExposureMinBrightness = ExposureEV - Adaptation;
        PostProcess->Settings.AutoExposureMaxBrightness = ExposureEV + Adaptation;
    }
    if (!bUpdateNightMaterials)
    {
        return;
    }
    if (Sky)
    {
        const float DaySky = bSnowfallOvercast ? 3.38f : (bWinterAtmosphere ? 3.0f : 2.35f);
        Sky->GetLightComponent()->SetIntensity(FMath::Lerp(0.8f, DaySky, Day));
    }
    if (Fog)
    {
        UExponentialHeightFogComponent* Component = Fog->GetComponent();
        if (bWinterAtmosphere)
        {
            if (bSnowfallOvercast)
            {
                Component->SetStartDistance(FMath::Lerp(450.0f, 1900.0f, Day));
                Component->SetVolumetricFogStartDistance(1650.0f * Day);
                Component->SetVolumetricFogNearFadeInDistance(2600.0f * Day);
                Component->SetVolumetricFogExtinctionScale(FMath::Lerp(1.0f, 1.60f, Day));
                Component->SetFogMaxOpacity(FMath::Lerp(0.61f, 0.83f, Day));
            }
            Component->SetFogDensity(FMath::Lerp(0.033f, bSnowfallOvercast ? 0.151f : 0.092f, Day));
            Component->SetFogInscatteringColor(FMath::Lerp(
                FLinearColor(0.025f, 0.029f, 0.033f), FLinearColor(0.58f, 0.60f, 0.61f), Day));
            Component->SetDirectionalInscatteringColor(FLinearColor::Black);
        }
        else
        {
            Component->SetFogDensity(FMath::Lerp(0.018f, 0.026f, Day));
            Component->SetDirectionalInscatteringColor(FMath::Lerp(
                FLinearColor(0.035f, 0.052f, 0.078f), FLinearColor(0.59f, 0.63f, 0.69f), Day));
        }
    }
    for (const FManagedLight& Entry : NightLamps)
    {
        if (ULightComponent* Light = Entry.Light.Get())
        {
            SetIntensity(*Light, Entry.Intensity * Night);
        }
    }
    for (const FManagedLight& Entry : WindowLights)
    {
        if (ULightComponent* Light = Entry.Light.Get())
        {
            SetIntensity(*Light, Entry.Intensity * FMath::Lerp(Night, DeepNight, 0.30f));
        }
    }
    for (const FManagedLight& Entry : DayFill)
    {
        if (ULightComponent* Light = Entry.Light.Get())
        {
            const float DayFillWeight = bSnowfallOvercast ? 0.033f : (bWinterAtmosphere ? 0.065f : 0.36f);
            const float SunFill = DayFillWeight * Rise(0, 11, Elevation);
            const float TwilightFill = (bWinterAtmosphere ? 0.018f : 0.032f) *
                Rise(-12, 0, Elevation) * (1 - Rise(1, 12, Elevation));
            const float NightFill = 0.00125f * (1 - Rise(-12, -3, Elevation));
            Light->SetLightColor(FMath::Lerp(FLinearColor(0.49f, 0.62f, 0.84f),
                                            FLinearColor(0.96f, 0.98f, 1.0f), Day));
            SetIntensity(*Light, Entry.Intensity * (SunFill + TwilightFill + NightFill));
        }
    }
    for (UMaterialInstanceDynamic* Material : NightMaterials)
    {
        Material->SetScalarParameterValue(NightBlend, Night);
    }
    for (UMaterialInstanceDynamic* Material : StarMaterials)
    {
        Material->SetScalarParameterValue(NightBlend, Stars);
        if (bWinterAtmosphere)
        {
            Material->SetScalarParameterValue(WinterDaylight, Rise(-3.0f, 13.0f, Elevation));
        }
    }
    if (SnowfallMaterial)
    {
        SnowfallMaterial->SetScalarParameterValue(SnowfallSkyBrightness, FMath::Lerp(0.002f, 1.0f, Day));
    }
    UpdateWindowSpill(Night, DeepNight);
}
