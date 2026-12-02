#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "PereulkiEnvironment.generated.h"

class ADirectionalLight;
class ASkyLight;
class AExponentialHeightFog;
class APostProcessVolume;
class ASpotLight;
class ULightComponent;
class UMaterialInstanceDynamic;

UCLASS()
class PEREULKI_API APereulkiEnvironment : public AActor
{
    GENERATED_BODY()

public:
    APereulkiEnvironment();
    virtual void BeginPlay() override;
    virtual void Tick(float DeltaSeconds) override;

    UFUNCTION(BlueprintCallable, Category = "Day and Night")
    void SetHour(float Value);

    UFUNCTION(BlueprintPure, Category = "Day and Night")
    float GetHour() const { return Hour; }

    void SetPickupOutlineEnabled(bool bEnabled);

    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Day and Night", meta = (ClampMin = "1.0"))
    float DayLengthMinutes = 24.0f;

    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Day and Night")
    bool bClockPaused = false;

private:
    UPROPERTY()
    TObjectPtr<ADirectionalLight> Sun;

    UPROPERTY()
    TObjectPtr<ADirectionalLight> Moon;

    UPROPERTY()
    TObjectPtr<ASkyLight> Sky;

    UPROPERTY()
    TObjectPtr<AExponentialHeightFog> Fog;

    UPROPERTY()
    TObjectPtr<APostProcessVolume> PostProcess;

    UPROPERTY()
    TArray<TObjectPtr<UMaterialInstanceDynamic>> NightMaterials;

    UPROPERTY()
    TArray<TObjectPtr<UMaterialInstanceDynamic>> StarMaterials;

    UPROPERTY()
    TObjectPtr<UMaterialInstanceDynamic> SnowfallMaterial;

    TWeakObjectPtr<AActor> SnowfallField;
    double SnowCellSize = 0;

    UPROPERTY()
    TArray<TObjectPtr<ASpotLight>> WindowSpillPool;

    struct FManagedLight
    {
        TWeakObjectPtr<ULightComponent> Light;
        float Intensity = 0;
    };

    struct FWindowEmitter
    {
        FVector Center;
        FVector Normal;
        double Width = 0;
        double Height = 0;
    };

    TArray<FManagedLight> NightLamps;
    TArray<FManagedLight> WindowLights;
    TArray<FManagedLight> DayFill;
    TArray<FWindowEmitter> WindowEmitters;
    float Hour = 16.8f;
    float TimeUntilSkyUpdate = 0;
    int32 OutlineBlendableIndex = INDEX_NONE;
    bool bWinterAtmosphere = false;

    void GatherNightActors();
    void UpdateSnowfallField();
    void LoadWindowEmitters();
    void UpdateWindowSpill(float Night, float DeepNight);
    void ApplyTime(bool bUpdateNightMaterials);
};
