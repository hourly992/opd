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
    bool Sweep(const FVector& Eye, const FRotator& View, int32 MouseSide);
    void Advance(float DeltaSeconds, const FVector& Eye, const FRotator& View, bool bShowTool);
    bool SetStandingPose(APawn& Pawn, const FVector2D& Position) const;
    int32 Remaining() const;
    void HideTool();
    bool IsBusy() const { return PendingChunk != INDEX_NONE || StrokeAge < StrokeDuration; }

#if !UE_BUILD_SHIPPING
    bool VerifySweeps();
#endif

private:
    struct FChunk
    {
        UStaticMeshComponent* Mesh = nullptr;
        FVector Foot;
        FVector Size;
        FRotator Rotation;
    };

    struct FBank
    {
        UStaticMeshComponent* Mesh = nullptr;
        FVector Foot;
        FRotator Rotation;
        double Volume = 0;
    };

    static constexpr float StrokeDuration = .31f;
    static constexpr float TransferTime = .14f;

    UPROPERTY()
    TObjectPtr<UStaticMesh> SnowMesh;

    UPROPERTY()
    TObjectPtr<UMaterialInterface> SnowMaterial;

    UPROPERTY()
    TObjectPtr<UProceduralMeshComponent> Shovel;

    UPROPERTY()
    TObjectPtr<UProceduralMeshComponent> Burst;

    TArray<FChunk> Chunks;
    FBank Banks[2];
    FVector MeshSize;
    FVector MeshBase;
    FVector StrokeFoot = FVector::ZeroVector;
    FVector TransferDirection = FVector::ZeroVector;
    TArray<FVector> FlakePositions;
    TArray<FVector> FlakeVelocities;
    float StrokeAge = StrokeDuration;
    int32 PendingChunk = INDEX_NONE;
    int32 PendingBank = INDEX_NONE;

    bool FindFloor(const FVector2D& Site, FVector& Foot, FVector* Normal = nullptr) const;
    UStaticMeshComponent* AddSnowMesh();
    void PlaceSnow(UStaticMeshComponent& Component, const FVector& Foot,
        const FVector& Size, const FRotator& Rotation) const;
    void Deposit();
    void MakeShovel();
    void MakeBurst();
    void DrawBurst(const FRotator& View, float Age);
};
