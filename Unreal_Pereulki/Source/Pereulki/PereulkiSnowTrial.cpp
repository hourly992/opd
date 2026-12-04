#include "PereulkiSnowTrial.h"

#include "Algo/Count.h"
#include "Components/CapsuleComponent.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GameFramework/Character.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "GameFramework/Controller.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Math/RotationMatrix.h"
#include "ProceduralMeshComponent.h"

namespace
{
    constexpr double Reach = 310.0;
    constexpr float BurstDuration = .17f;
    constexpr int32 FlakeCount = 18;

    // Координаты в сантиметрах. Отрезок лежит между ступенями и поперечной кромкой газона.
    const FVector2D StripCenter(1300, 950);
    const FVector2D BankSites[] = {{1147, 943}, {1453, 957}};
    const FVector BankFirstLoad(70, 81, 19);

    struct FSnowSite
    {
        FVector2D Position;
        FVector Size;
        double Yaw;
    };

    const FSnowSite Sites[] = {
        {{1264, 831}, {77, 85, 15}, -13},
        {{1337, 847}, {74, 94, 14}, 25},
        {{1259, 916}, {87, 97, 13}, 16},
        {{1344, 924}, {78, 92, 15}, -10},
        {{1267, 1001}, {73, 99, 14}, 18},
        {{1335, 1018}, {75, 87, 13}, -27},
    };

    double Volume(const FVector& Size)
    {
        return Size.X * Size.Y * Size.Z;
    }

    void ConfigureVisual(UPrimitiveComponent& Component)
    {
        Component.SetMobility(EComponentMobility::Movable);
        Component.SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Component.SetGenerateOverlapEvents(false);
        Component.SetCanEverAffectNavigation(false);
        Component.bAffectDistanceFieldLighting = false;
        Component.bAffectDynamicIndirectLighting = false;
    }

    UMaterialInstanceDynamic* ToolMaterial(UObject& Owner, const FLinearColor& Color)
    {
        UMaterialInterface* Base = LoadObject<UMaterialInterface>(nullptr,
            TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));
        if (!Base)
        {
            return nullptr;
        }
        UMaterialInstanceDynamic* Material = UMaterialInstanceDynamic::Create(Base, &Owner);
        Material->SetVectorParameterValue(TEXT("Color"), Color);
        return Material;
    }

    struct FToolSection
    {
        TArray<FVector> Vertices;
        TArray<FVector> Normals;
        TArray<int32> Indices;

        void Face(const FVector& A, const FVector& B, const FVector& C, const FVector& D)
        {
            const FVector Normal = FVector::CrossProduct(C - A, B - A).GetSafeNormal();
            const int32 Base = Vertices.Num();
            Vertices.Append({A, B, C, D});
            Normals.Append({Normal, Normal, Normal, Normal});
            Indices.Append({Base, Base + 1, Base + 2});
            if (C != D)
            {
                Indices.Append({Base, Base + 2, Base + 3});
            }
        }

        void Tube(const FVector& A, const FVector& B, double Radius)
        {
            const FVector Axis = (B - A).GetSafeNormal();
            const FVector Across = FVector::CrossProduct(Axis, FVector::UpVector).GetSafeNormal();
            const FVector Up = FVector::CrossProduct(Axis, Across);
            for (int32 I = 0; I < 10; ++I)
            {
                const auto Ring = [&](int32 N)
                {
                    const double Angle = N * UE_TWO_PI / 10;
                    return Radius * (FMath::Cos(Angle) * Across + FMath::Sin(Angle) * Up);
                };
                const FVector P = Ring(I), Q = Ring(I + 1);
                Face(A + P, B + P, B + Q, A + Q);
            }
        }

        void Apply(UProceduralMeshComponent& Mesh, int32 Section, UMaterialInterface* Material) const
        {
            Mesh.CreateMeshSection_LinearColor(Section, Vertices, Indices, Normals, {}, {}, {}, false, false);
            Mesh.SetMaterial(Section, Material);
        }
    };
}

APereulkiSnowTrial::APereulkiSnowTrial()
{
    SetRootComponent(CreateDefaultSubobject<USceneComponent>(TEXT("SnowTrialRoot")));
}

FVector APereulkiSnowTrial::Approach()
{
    return FVector(1300, 1128, 0);
}

bool APereulkiSnowTrial::IsNear(const FVector& Position)
{
    return FMath::Abs(Position.X - StripCenter.X) <= 235.0 &&
        FMath::IsWithinInclusive(Position.Y, 756.0, 1220.0) && FMath::IsWithinInclusive(Position.Z, 40.0, 190.0);
}

bool APereulkiSnowTrial::FindFloor(const FVector2D& Site, FVector& Foot, FVector* Normal) const
{
    FHitResult Hit;
    const FCollisionQueryParams Query(SCENE_QUERY_STAT(PereulkiSnowTrialFloor), true, this);
    if (!GetWorld()->LineTraceSingleByChannel(Hit, FVector(Site, 44), FVector(Site, -25), ECC_WorldStatic, Query) ||
        Hit.ImpactNormal.Z < .9 || !FMath::IsWithinInclusive(Hit.ImpactPoint.Z, 1.0, 22.0))
    {
        return false;
    }
    Foot = Hit.ImpactPoint;
    if (Normal)
    {
        *Normal = Hit.ImpactNormal;
    }
    return true;
}

bool APereulkiSnowTrial::SetStandingPose(APawn& Pawn, const FVector2D& Position) const
{
    ACharacter* Character = Cast<ACharacter>(&Pawn);
    FVector Foot;
    if (!Character || !FindFloor(Position, Foot))
    {
        return false;
    }
    Character->GetCharacterMovement()->StopMovementImmediately();
    Character->SetActorLocation(Foot + FVector(0, 0, Character->GetCapsuleComponent()->GetScaledCapsuleHalfHeight() + 2),
        false, nullptr, ETeleportType::TeleportPhysics);
    return true;
}

bool APereulkiSnowTrial::Initialize()
{
    SnowMesh = LoadObject<UStaticMesh>(nullptr,
        TEXT("/Game/Pereulki/Courtyard5/SnowJoin/SM_House5LawnPile.SM_House5LawnPile"));
    SnowMaterial = LoadObject<UMaterialInterface>(nullptr,
        TEXT("/Game/Pereulki/Courtyard5/SnowJoin/M_House5Snow.M_House5Snow"));
    if (!SnowMesh || !SnowMaterial)
    {
        UE_LOG(LogTemp, Error, TEXT("Проба расчистки: отсутствует исходный меш или материал снега."));
        return false;
    }
    const FBox Bounds = SnowMesh->GetBoundingBox();
    MeshSize = Bounds.GetSize();
    MeshBase = FVector(Bounds.GetCenter().X, Bounds.GetCenter().Y, Bounds.Min.Z);
    for (int32 Side = 0; Side < UE_ARRAY_COUNT(BankSites); ++Side)
    {
        FVector Normal;
        if (!FindFloor(BankSites[Side], Banks[Side].Foot, &Normal))
        {
            UE_LOG(LogTemp, Error, TEXT("Проба расчистки: не найден снег у края %d."), Side);
            return false;
        }
        Banks[Side].Rotation = FRotationMatrix::MakeFromZX(Normal, FRotator(0, Side ? 22 : -16, 0).Vector()).Rotator();
    }
    for (const FSnowSite& Site : Sites)
    {
        FVector Foot, Normal;
        if (!FindFloor(Site.Position, Foot, &Normal))
        {
            UE_LOG(LogTemp, Error, TEXT("Проба расчистки: нет опоры под куском у %s."), *Site.Position.ToString());
            return false;
        }
        const FRotator Rotation = FRotationMatrix::MakeFromZX(Normal, FRotator(0, Site.Yaw, 0).Vector()).Rotator();
        UStaticMeshComponent* Component = AddSnowMesh();
        PlaceSnow(*Component, Foot, Site.Size, Rotation);
        Chunks.Add({Component, Foot, Site.Size, Rotation});
    }
    return true;
}

UStaticMeshComponent* APereulkiSnowTrial::AddSnowMesh()
{
    UStaticMeshComponent* Component = NewObject<UStaticMeshComponent>(this);
    AddInstanceComponent(Component);
    Component->SetupAttachment(GetRootComponent());
    ConfigureVisual(*Component);
    Component->SetStaticMesh(SnowMesh);
    Component->SetMaterial(0, SnowMaterial);
    Component->SetCullDistance(2600);
    Component->RegisterComponent();
    return Component;
}

void APereulkiSnowTrial::PlaceSnow(UStaticMeshComponent& Component, const FVector& Foot,
    const FVector& Size, const FRotator& Rotation) const
{
    const FVector Scale = Size / MeshSize;
    // Подножие исходного скана немного утоплено в уже лежащий снег.
    const FVector Location = Foot - Rotation.RotateVector(MeshBase * Scale + FVector(0, 0, 4));
    Component.SetWorldTransform(FTransform(Rotation, Location, Scale));
}

int32 APereulkiSnowTrial::Remaining() const
{
    return Algo::CountIf(Chunks, [](const FChunk& Chunk) { return Chunk.Mesh != nullptr; });
}

bool APereulkiSnowTrial::Sweep(const FVector& Eye, const FRotator& View, int32 MouseSide)
{
    if (IsBusy() || !IsNear(Eye - FVector(0, 0, 72)) || FMath::Abs(MouseSide) != 1)
    {
        return false;
    }
    const FRotationMatrix Yaw(FRotator(0, View.Yaw, 0));
    const double AlongWidth = Yaw.GetUnitAxis(EAxis::Y).X;
    if (FMath::Abs(AlongWidth) < .35)
    {
        return false;
    }
    const FVector End = Eye + View.Vector() * Reach;
    float ClosestTime = 1.f;
    FHitResult Wall;
    FCollisionQueryParams Query(SCENE_QUERY_STAT(PereulkiSnowTrialAim), true, this);
    if (const AController* Player = Cast<AController>(GetOwner()))
    {
        Query.AddIgnoredActor(Player->GetPawn());
    }
    if (GetWorld()->LineTraceSingleByChannel(Wall, Eye, End, ECC_Visibility, Query))
    {
        ClosestTime = Wall.Time + .025f;
    }

    for (int32 Index = 0; Index < Chunks.Num(); ++Index)
    {
        const FChunk& Chunk = Chunks[Index];
        if (!Chunk.Mesh)
        {
            continue;
        }
        const FVector Center = Chunk.Foot + FVector(0, 0, Chunk.Size.Z * .48);
        const FVector Half = Chunk.Size * FVector(.44, .44, .50) + FVector(5, 5, 4);
        FVector Contact, Normal;
        float Time;
        if (FMath::LineExtentBoxIntersection(FBox(Center - Half, Center + Half), Eye, End, FVector::ZeroVector,
            Contact, Normal, Time) && Time < ClosestTime)
        {
            PendingChunk = Index;
            ClosestTime = Time;
        }
    }
    if (PendingChunk == INDEX_NONE)
    {
        return false;
    }
    PendingBank = MouseSide * AlongWidth > 0 ? 1 : 0;
    StrokeFoot = Chunks[PendingChunk].Foot;
    TransferDirection = FVector(PendingBank == 1 ? 1 : -1, 0, 0);
    StrokeAge = 0.f;
    return true;
}

void APereulkiSnowTrial::Deposit()
{
    FChunk& Chunk = Chunks[PendingChunk];
    FBank& Bank = Banks[PendingBank];
    Bank.Volume += Volume(Chunk.Size);

    // Объём пропорционален произведению трёх масштабов одного и того же скана.
    // Первый взмах создаёт видимый сугроб, следующие увеличивают этот же меш.
    if (!Bank.Mesh)
    {
        Bank.Mesh = AddSnowMesh();
    }
    const double Growth = FMath::Pow(Bank.Volume / Volume(BankFirstLoad), 1.0 / 3.0);
    PlaceSnow(*Bank.Mesh, Bank.Foot, BankFirstLoad * Growth, Bank.Rotation);
    Chunk.Mesh->DestroyComponent();
    Chunk.Mesh = nullptr;
    PendingChunk = INDEX_NONE;
    PendingBank = INDEX_NONE;
}

void APereulkiSnowTrial::HideTool()
{
    if (Shovel)
    {
        Shovel->SetVisibility(false);
    }
    if (Burst)
    {
        Burst->SetVisibility(false);
    }
}

void APereulkiSnowTrial::Advance(float DeltaSeconds, const FVector& Eye, const FRotator& View, bool bShowTool)
{
    if (IsBusy())
    {
        StrokeAge += DeltaSeconds;
        if (Chunks.IsValidIndex(PendingChunk))
        {
            FChunk& Chunk = Chunks[PendingChunk];
            if (StrokeAge >= TransferTime)
            {
                Deposit();
            }
            else
            {
                const double Push = FMath::SmoothStep(.055f, TransferTime, StrokeAge);
                PlaceSnow(*Chunk.Mesh, Chunk.Foot + TransferDirection * (24 * Push) + FVector(0, 0, 1.7 * Push),
                    Chunk.Size, Chunk.Rotation);
            }
        }
    }
    if (!bShowTool || (!IsBusy() && !Remaining()))
    {
        HideTool();
        return;
    }
    if (!Shovel)
    {
        MakeShovel();
        MakeBurst();
    }

    const float Out = FMath::SmoothStep(0.0f, .092f, StrokeAge);
    const float Return = FMath::SmoothStep(.157f, StrokeDuration, StrokeAge);
    const FVector Idle = Eye + View.RotateVector(FVector(98, 42, -66));
    const FVector Tip = FMath::Lerp(Idle,
        StrokeFoot + TransferDirection * (7.0 + 34.0 * FMath::SmoothStep(.074f, .20f, StrokeAge)) + FVector(0, 0, 5),
        Out * (1.f - Return));
    const FVector Lead = Tip - (Eye + View.RotateVector(FVector(8, 17, -24)));
    Shovel->SetWorldLocationAndRotation(Tip, FRotationMatrix::MakeFromXZ(Lead, FVector::UpVector).Rotator());
    Shovel->SetVisibility(true);
    DrawBurst(View, StrokeAge - .094f);
}

void APereulkiSnowTrial::MakeShovel()
{
    Shovel = NewObject<UProceduralMeshComponent>(this, TEXT("SnowTrialShovel"));
    AddInstanceComponent(Shovel);
    Shovel->SetupAttachment(GetRootComponent());
    ConfigureVisual(*Shovel);
    Shovel->SetCastShadow(false);
    Shovel->SetVisibility(false);
    Shovel->RegisterComponent();

    // Неглубокий совок с закруглёнными углами и черенком. Он виден только рядом с пробой.
    FToolSection Blade;
    const FVector Rim[] = {{-3,-13,1}, {0,-10,0}, {0,10,0}, {-3,13,1},
        {-24,13.2,6}, {-29,9,7}, {-29,-9,7}, {-24,-13.2,6}};
    const FVector Bottom(-16, 0, 0);
    for (int32 Index = 0; Index < UE_ARRAY_COUNT(Rim); ++Index)
    {
        const FVector& A = Rim[Index];
        const FVector& B = Rim[(Index + 1) % UE_ARRAY_COUNT(Rim)];
        Blade.Face(B, A, Bottom, Bottom);
        Blade.Face(A - FVector(0, 0, .6), B - FVector(0, 0, .6), Bottom - FVector(0, 0, .6), Bottom - FVector(0, 0, .6));
        Blade.Face(A, B, B - FVector(0, 0, .6), A - FVector(0, 0, .6));
    }
    Blade.Apply(*Shovel, 0, ToolMaterial(*this, FLinearColor(.075, .125, .17)));

    FToolSection Shaft;
    Shaft.Tube(FVector(-23, 0, 4), FVector(-98, 0, 13), 1.55);
    Shaft.Apply(*Shovel, 1, ToolMaterial(*this, FLinearColor(.26, .12, .053)));

    FToolSection Grip;
    for (double Sign : {-1., 1.})
    {
        Grip.Tube(FVector(-95, 0, 13), FVector(-105, Sign * 5, 15), 1.25);
        Grip.Tube(FVector(-105, Sign * 5, 15), FVector(-111, Sign * 5, 16), 1.25);
    }
    Grip.Tube(FVector(-111, -5, 16), FVector(-111, 5, 16), 1.46);
    Grip.Apply(*Shovel, 2, ToolMaterial(*this, FLinearColor(.035, .043, .048)));
}

void APereulkiSnowTrial::MakeBurst()
{
    Burst = NewObject<UProceduralMeshComponent>(this, TEXT("SnowTrialFlakes"));
    AddInstanceComponent(Burst);
    Burst->SetupAttachment(GetRootComponent());
    ConfigureVisual(*Burst);
    Burst->SetCastShadow(false);
    Burst->SetVisibility(false);
    Burst->RegisterComponent();

    FlakePositions.SetNumZeroed(FlakeCount * 4);
    FRandomStream Random(571);
    TArray<int32> Indices;
    for (int32 Index = 0; Index < FlakeCount; ++Index)
    {
        int32 Base = Index * 4;
        Indices.Append({Base, Base + 2, Base + 1, Base, Base + 3, Base + 2});
        FlakeVelocities.Add(FVector(Random.FRandRange(60, 170), Random.FRandRange(-48, 48), Random.FRandRange(28, 121)));
    }
    Burst->CreateMeshSection_LinearColor(0, FlakePositions, Indices, {}, {}, {}, {}, false, false);
    Burst->SetMaterial(0, ToolMaterial(*this, FLinearColor(.92, .95, .98)));
}

void APereulkiSnowTrial::DrawBurst(const FRotator& View, float Age)
{
    const bool bActive = Age >= 0.f && Age < BurstDuration;
    Burst->SetVisibility(bActive);
    if (!bActive)
    {
        return;
    }
    // Один слой плоских частиц. У них нет отдельного актора, физики или коллизии.
    Burst->SetWorldLocation(StrokeFoot + TransferDirection * 9 + FVector(0, 0, 7));
    const FRotationMatrix Camera(View);
    const FVector Right = Camera.GetUnitAxis(EAxis::Y);
    const FVector Up = Camera.GetUnitAxis(EAxis::Z);
    for (int32 Index = 0; Index < FlakeCount; ++Index)
    {
        const FVector& Velocity = FlakeVelocities[Index];
        const FVector At = FVector(TransferDirection.X * Velocity.X, Velocity.Y, Velocity.Z) * (Age + .018f)
            - FVector(0, 0, 140 * Age * Age);
        const float Size = (1.f - Age / BurstDuration) * (0.50f + 0.21f * (Index % 4));
        const int32 Base = Index * 4;
        FlakePositions[Base] = At + Size * (-Right - Up);
        FlakePositions[Base + 1] = At + Size * (-Right + Up);
        FlakePositions[Base + 2] = At + Size * (Right + Up);
        FlakePositions[Base + 3] = At + Size * (Right - Up);
    }
    Burst->UpdateMeshSection_LinearColor(0, FlakePositions, {}, {}, {}, {});
}

#if !UE_BUILD_SHIPPING
bool APereulkiSnowTrial::VerifySweeps()
{
    const int32 Count = Remaining();
    if (Count != UE_ARRAY_COUNT(Sites) || Banks[0].Mesh || Banks[1].Mesh)
    {
        UE_LOG(LogTemp, Error, TEXT("Проба расчистки: неверное начальное состояние."));
        return false;
    }

    double ExpectedVolume[2] = {};
    for (int32 Index = 0; Index < Count; ++Index)
    {
        const FChunk& Chunk = Chunks[Index];
        const int32 Side = Index % 2;
        const bool bOppositeView = Index >= Count - 2;
        const FVector Eye = Chunk.Foot + FVector(0, bOppositeView ? -141 : 141, 164);
        const FRotator Aim = (Chunk.Foot + FVector(0, 0, .55 * Chunk.Size.Z) - Eye).Rotation();
        const int32 MouseSide = (Side == 0 ? -1 : 1) * (bOppositeView ? -1 : 1);
        if (Sweep(Eye + FVector(900, 0, 0), Aim, MouseSide) ||
            Sweep(Eye, FRotator(42, Aim.Yaw, 0), MouseSide) ||
            !Sweep(Eye, Aim, MouseSide) || PendingChunk != Index || PendingBank != Side ||
            Sweep(Eye, Aim, MouseSide))
        {
            UE_LOG(LogTemp, Error, TEXT("Проба расчистки: наведение или направление неверно, кусок %d."), Index + 1);
            return false;
        }

        const double InitialX = Chunk.Mesh->GetComponentLocation().X;
        Advance(.114f, Eye, Aim, true);
        if (!Burst || !Burst->IsVisible() || !Chunk.Mesh ||
            (Chunk.Mesh->GetComponentLocation().X - InitialX) * TransferDirection.X <= 1.0 ||
            BankSites[Side].X * TransferDirection.X <= StripCenter.X * TransferDirection.X)
        {
            UE_LOG(LogTemp, Error, TEXT("Проба расчистки: нет сдвига или короткой снежной сыпи."));
            return false;
        }
        ExpectedVolume[Side] += Volume(Chunk.Size);
        const UStaticMeshComponent* Existing = Banks[Side].Mesh;
        const FVector PreviousScale = Existing ? Existing->GetComponentScale() : FVector::ZeroVector;
        Advance(.038f, Eye, Aim, true);
        const UStaticMeshComponent* Grown = Banks[Side].Mesh;
        if (Remaining() != Count - Index - 1 || !Grown || (Existing && Existing != Grown) ||
            Grown->GetComponentScale().Z <= PreviousScale.Z ||
            !FMath::IsNearlyEqual(Banks[Side].Volume, ExpectedVolume[Side], .001) ||
            !FMath::IsNearlyEqual(Banks[1 - Side].Volume, ExpectedVolume[1 - Side], .001))
        {
            UE_LOG(LogTemp, Error, TEXT("Проба расчистки: объём куска не перешёл на выбранную сторону."));
            return false;
        }
        Advance(.20f, Eye, Aim, true);
        if (IsBusy() || Burst->IsVisible())
        {
            UE_LOG(LogTemp, Error, TEXT("Проба расчистки: взмах или снежная сыпь не завершились."));
            return false;
        }
        UE_LOG(LogTemp, Display, TEXT("Проба расчистки: кусок %d убран %s, осталось %d."),
            Index + 1, Side == 0 ? TEXT("к левому краю") : TEXT("к правому краю"), Remaining());
    }
    return Remaining() == 0 && Banks[0].Mesh && Banks[1].Mesh &&
        Burst->GetCollisionEnabled() == ECollisionEnabled::NoCollision;
}
#endif
