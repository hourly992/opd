#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "PereulkiSnowTrial.generated.h"

class UMaterialInterface;
class UProceduralMeshComponent;
class UStaticMesh;
class UStaticMeshComponent;

UCLASS()
class APereulkiSnowTrial : public AActor
{
    GENERATED_BODY()

public:
    APereulkiSnowTrial();

    static FVector Approach();
    static bool IsNear(const FVector& Position);

    bool Initialize();
    bool SetStandingPose(APawn& Pawn, const FVector2D& Position) const;
    bool HasLooseSnow() const { return RemainingVolume > 1.0; }
    void Advance(float DeltaSeconds, const FVector& Eye, const FRotator& View, int32 MouseSide);
    void HideTool();

#if !UE_BUILD_SHIPPING
    bool VerifyStroke(const FVector& Eye);
    bool VerifyCompletion();
#endif

private:
    struct FBank
    {
        UStaticMeshComponent* Mesh = nullptr;
        FVector Foot = FVector::ZeroVector;
        FRotator Rotation = FRotator::ZeroRotator;
        double Volume = 0;
    };

    UPROPERTY()
    TObjectPtr<UStaticMesh> SnowMesh;

    UPROPERTY()
    TObjectPtr<UMaterialInterface> SnowMaterial;

    UPROPERTY()
    TObjectPtr<UProceduralMeshComponent> Layer;

    UPROPERTY()
    TObjectPtr<UProceduralMeshComponent> Shovel;

    UPROPERTY()
    TObjectPtr<UProceduralMeshComponent> ShovelShaft;

    UPROPERTY()
    TObjectPtr<UProceduralMeshComponent> Burst;

    FBank Banks[2];
    FVector MeshSize = FVector::OneVector;
    FVector MeshBase = FVector::ZeroVector;
    TArray<float> FloorSamples;
    TArray<float> GroundHeights;
    TArray<float> Thickness;
    TArray<float> Uncut;
    TArray<FVector> Vertices;
    TArray<FVector> Normals;
    FVector2D LastContact = FVector2D::ZeroVector;
    FVector BurstOrigin = FVector::ZeroVector;
    TArray<FVector> FlakePositions;
    TArray<FVector> FlakeVelocities;
    double InitialVolume = 0;
    double RemainingVolume = 0;
    float BurstAge = 1.f;
    float BurstDirection = 1.f;
    int32 HeldSide = 0;
    int32 HeldBank = 0;

    bool FindFloor(const FVector2D& Site, FVector& Foot, FVector* Normal = nullptr) const;
    bool BuildLayer();
    float GroundAt(const FVector2D& Site) const;
    float UncutAt(const FVector2D& Local) const;
    bool AimAtLayer(const FVector& Eye, const FRotator& View, FVector& Tip) const;
    double ClearSweep(const FVector2D& From, const FVector2D& To);
    void UpdateNormals();
    void RebuildLayer();
    void Deposit(int32 Side, double Volume);
    void MakeShovel();
    void MakeBurst();
    void DrawBurst(const FRotator& View);
};
