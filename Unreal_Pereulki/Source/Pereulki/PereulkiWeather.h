#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "PereulkiWeather.generated.h"

class AStaticMeshActor;
class UAudioComponent;
class UProceduralMeshComponent;
class USceneComponent;
class USoundBase;

UCLASS()
class PEREULKI_API APereulkiWeather : public AActor
{
    GENERATED_BODY()

public:
    APereulkiWeather();
    virtual void BeginPlay() override;
    virtual void Tick(float DeltaSeconds) override;

private:
    struct FLeaf
    {
        TWeakObjectPtr<AStaticMeshActor> Actor;
        FVector Origin = FVector::ZeroVector;
        FVector Destination = FVector::ZeroVector;
        FVector InitialScale = FVector::OneVector;
        float Period = 0;
        float Phase = 0;
        float FlightTime = 0;
        float Scale = 1;
        float ViewDistance = 3200;
        int32 MaximumVisible = 3;
        int32 Index = 0;
        bool bVisible = false;
    };

    UPROPERTY()
    TObjectPtr<USceneComponent> SceneRoot;

    UPROPERTY()
    TObjectPtr<UAudioComponent> Birds;

    UPROPERTY()
    TObjectPtr<UAudioComponent> Leaves;

    UPROPERTY()
    TObjectPtr<UProceduralMeshComponent> BirdMesh;

    UPROPERTY()
    TArray<TObjectPtr<USoundBase>> Songs;

    UPROPERTY()
    TObjectPtr<USoundBase> LeafRustle;

    TMap<int32, TArray<FLeaf>> LeafGroups;
    TArray<FVector> BirdSites;
    TArray<FVector> RustleSites;
    FRandomStream Random{401373};
    TArray<FVector> BirdVertices;
    FVector FlightMiddle = FVector::ZeroVector;
    FVector FlightDirection = FVector::ZeroVector;
    float Elapsed = 0;
    float WindStrength = .46f;
    FVector WindDirection = FVector(.57, .82, 0);
    float NextSong = 0;
    float NextRustle = 0;
    float NextFlight = 0;
    float FlightAge = 0;
    float FlightLength = 0;
    float FlightDuration = 0;
    int32 LastBirdSite = INDEX_NONE;
    int32 LastRustleSite = INDEX_NONE;
    int32 SongIndex = 0;
    int32 BirdCount = 0;
    bool bInWorld = false;
    bool bForceBirds = false;
    bool bBirdMeshReady = false;

    void GatherMapActors();
    void UpdateWind();
    void UpdateMovingLeaves(const FVector& Listener, bool bAvailable);
    void UpdateSound(const FVector& Listener, float Effects, bool bDaylight);
    void TrySound(bool bBird, const FVector& Listener, float Effects);
    void ConfigureBirdMesh();
    bool IsBirdDaylight(float Hour) const;
    void UpdateBirdFlight(float DeltaSeconds, const FVector& Listener, const FVector& ViewForward, bool bDaylight, bool bAvailable);
    void BeginBirdFlight(const FVector& Listener, const FVector& ViewForward);
    void DrawBirdFlight(float DeltaSeconds);
};
