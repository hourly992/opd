#include "PereulkiSnowTrial.h"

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
    constexpr double Reach = 403.0;
    constexpr float BurstDuration = .15f;
    constexpr int32 FlakeCount = 14;
    constexpr double BrushCore = 20.0;
    constexpr double Spacing = 3.0;
    constexpr double BrushRadius = BrushCore + Spacing;
    constexpr float Burial = 4.8f;
    constexpr int32 Columns = 65;
    constexpr int32 Rows = 85;
    constexpr int32 FloorColumns = 7;
    constexpr int32 FloorRows = 10;
    constexpr double RimBlend = 7.0;
    constexpr double OuterInset = 2.4;

    // Все координаты относятся только к короткому подходу к центральному крыльцу.
    const FVector2D SurfaceMin(1204, 800);
    const FVector2D SurfaceSize((Columns - 1) * Spacing, (Rows - 1) * Spacing);
    const FVector2D StripCenter = SurfaceMin + SurfaceSize * .5;
    const FVector2D BankSites[] = {{1131, 934}, {1470, 960}};
    const FVector BankSize[] = {{112, 143, 23}, {121, 155, 22}};

    double DriftOutline(const FVector2D& Point)
    {
        const auto Lobe = [&Point](const FVector2D& Center, const FVector2D& Radius)
        {
            return (1.0 - ((Point - Center) / Radius).Size()) * FMath::Min(Radius.X, Radius.Y);
        };
        const auto Join = [](double A, double B)
        {
            constexpr double BlendWidth = 19.0;
            const double T = FMath::Max(1.0 - FMath::Abs(A - B) / BlendWidth, 0.0);
            return FMath::Max(A, B) + BlendWidth * .25 * T * T;
        };
        const double Body = Join(Lobe({83., 61.}, {65., 59.}), Lobe({100., 123.}, {75., 71.}));
        const double Edge = Join(Body, Lobe({91., 180.}, {67., 65.}));
        return Edge + 5.2 * FMath::PerlinNoise2D(Point / 26.0 + FVector2D(6.7, -4.1))
            + 2.6 * FMath::PerlinNoise2D(Point / 12.0 + FVector2D(-5.3, 10.1));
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
        TEXT("/Game/Pereulki/Gameplay/SnowTrial/M_Snow004_Loose.M_Snow004_Loose"));
    if (!SnowMesh || !SnowMaterial)
    {
        UE_LOG(LogTemp, Error, TEXT("Проба расчистки: нужен исходный меш кучи и материал ambientCG Snow 004."));
        return false;
    }
    const FBox Bounds = SnowMesh->GetBoundingBox();
    MeshSize = Bounds.GetSize();
    MeshBase = FVector(Bounds.GetCenter().X, Bounds.GetCenter().Y, Bounds.Min.Z);
    for (int32 Side = 0; Side < UE_ARRAY_COUNT(BankSites); ++Side)
    {
        if (!FindFloor(BankSites[Side], Banks[Side].Foot))
        {
            UE_LOG(LogTemp, Error, TEXT("Проба расчистки: не найден снег у края %d."), Side);
            return false;
        }
        Banks[Side].Rotation = FRotator(0, Side ? 6 : -4, 0);
    }

    return BuildLayer();
}

bool APereulkiSnowTrial::BuildLayer()
{
    // Редкая сетка замеров опирается на уже существующую дорожку.
    FloorSamples.SetNumUninitialized(FloorColumns * FloorRows);
    for (int32 Y = 0; Y < FloorRows; ++Y)
    {
        for (int32 X = 0; X < FloorColumns; ++X)
        {
            const FVector2D Site = SurfaceMin + FVector2D(
                SurfaceSize.X * X / (FloorColumns - 1), SurfaceSize.Y * Y / (FloorRows - 1));
            FVector Foot;
            if (!FindFloor(Site, Foot))
            {
                UE_LOG(LogTemp, Error, TEXT("Проба расчистки: не найдена исходная дорожка у %s."), *Site.ToString());
                return false;
            }
            FloorSamples[Y * FloorColumns + X] = Foot.Z;
        }
    }

    const int32 Count = Columns * Rows;
    Vertices.SetNumUninitialized(Count);
    Normals.Init(FVector::UpVector, Count);
    GroundHeights.SetNumUninitialized(Count);
    Thickness.SetNumUninitialized(Count);
    Uncut.SetNumUninitialized(Count);
    for (int32 Y = 0; Y < Rows; ++Y)
    {
        const double Along = Y * Spacing;
        for (int32 X = 0; X < Columns; ++X)
        {
            const double Across = X * Spacing;
            const int32 I = Y * Columns + X;
            const FVector2D Local(Across, Along);
            const double Outline = DriftOutline(Local);
            const double SlopeWidth = 36.0 + 9.0 * FMath::PerlinNoise2D(Local / 59.0);
            const double Relief = 6.0 * FMath::PerlinNoise2D(Local / 43.0 + FVector2D(12.4, -5.8))
                + 2.1 * FMath::PerlinNoise2D(Local / 19.0 + FVector2D(1.7, 8.3));
            const double Rise = (27.5 + Relief) * FMath::SmoothStep(0.0, SlopeWidth, Outline)
                - OuterInset * (1.0 - FMath::SmoothStep(0.0, 13.0, Outline));
            GroundHeights[I] = GroundAt(SurfaceMin + Local);
            Thickness[I] = static_cast<float>(FMath::Max(Rise, 0.0));
            Uncut[I] = static_cast<float>(Outline);
            Vertices[I] = FVector(Local, GroundHeights[I] + Rise);
            InitialVolume += Thickness[I] * FMath::Clamp(.5 + Outline / Spacing, 0.0, 1.0) * Spacing * Spacing;
        }
    }

    RemainingVolume = InitialVolume;
    UpdateNormals();
    Layer = NewObject<UProceduralMeshComponent>(this, TEXT("LooseSnowLayer"));
    AddInstanceComponent(Layer);
    Layer->SetupAttachment(GetRootComponent());
    ConfigureVisual(*Layer);
    RebuildLayer();
    Layer->SetMaterial(0, SnowMaterial);
    Layer->SetCullDistance(2600);
    Layer->RegisterComponent();
    Layer->SetWorldLocation(FVector(SurfaceMin, 0));
    return true;
}

float APereulkiSnowTrial::GroundAt(const FVector2D& Site) const
{
    const FVector2D UV = (Site - SurfaceMin) / SurfaceSize;
    const double X = FMath::Clamp(UV.X, 0.0, 1.0) * (FloorColumns - 1);
    const double Y = FMath::Clamp(UV.Y, 0.0, 1.0) * (FloorRows - 1);
    const int32 Col = FMath::Min(FMath::FloorToInt(X), FloorColumns - 2);
    const int32 Row = FMath::Min(FMath::FloorToInt(Y), FloorRows - 2);
    const int32 I = Row * FloorColumns + Col;
    const float A = FMath::Lerp(FloorSamples[I], FloorSamples[I + 1], static_cast<float>(X - Col));
    const float B = FMath::Lerp(FloorSamples[I + FloorColumns], FloorSamples[I + FloorColumns + 1],
        static_cast<float>(X - Col));
    return FMath::Lerp(A, B, static_cast<float>(Y - Row));
}

float APereulkiSnowTrial::UncutAt(const FVector2D& Local) const
{
    const double X = FMath::Clamp(Local.X / Spacing, 0.0, Columns - 1.0);
    const double Y = FMath::Clamp(Local.Y / Spacing, 0.0, Rows - 1.0);
    const int32 Col = FMath::Min(FMath::FloorToInt(X), Columns - 2);
    const int32 Row = FMath::Min(FMath::FloorToInt(Y), Rows - 2);
    const int32 I = Row * Columns + Col;
    const float A = FMath::Lerp(Uncut[I], Uncut[I + 1], static_cast<float>(X - Col));
    const float B = FMath::Lerp(Uncut[I + Columns], Uncut[I + Columns + 1], static_cast<float>(X - Col));
    return FMath::Lerp(A, B, static_cast<float>(Y - Row));
}

bool APereulkiSnowTrial::AimAtLayer(const FVector& Eye, const FRotator& View, FVector& Tip) const
{
    const FVector Direction = View.Vector();
    if (Direction.Z > -.14)
    {
        return false;
    }
    const double Middle = (GroundAt(StripCenter) + 2.0 - Eye.Z) / Direction.Z;
    const FVector2D Site(Eye + Direction * Middle);
    const double Distance = (GroundAt(Site) + 2.0 - Eye.Z) / Direction.Z;
    if (Distance <= 0.0 || Distance > Reach)
    {
        return false;
    }
    Tip = Eye + Direction * Distance;
    const FVector2D Contact = FVector2D(Tip) - SurfaceMin;
    if (Contact.X < -BrushRadius || Contact.Y < -BrushRadius ||
        Contact.X > SurfaceSize.X + BrushRadius || Contact.Y > SurfaceSize.Y + BrushRadius)
    {
        return false;
    }

    FHitResult Hit;
    FCollisionQueryParams Query(SCENE_QUERY_STAT(PereulkiSnowTrialAim), true, this);
    if (const AController* Player = Cast<AController>(GetOwner()))
    {
        Query.AddIgnoredActor(Player->GetPawn());
    }
    return !GetWorld()->LineTraceSingleByChannel(Hit, Eye, Tip, ECC_Visibility, Query) || Hit.Distance > Distance - 8.0;
}

double APereulkiSnowTrial::ClearSweep(const FVector2D& From, const FVector2D& To)
{
    const FVector2D A = From - SurfaceMin;
    const FVector2D B = To - SurfaceMin;
    const FVector2D Segment = B - A;
    const double LengthSquared = Segment.SizeSquared();
    const int32 X0 = FMath::Max(0, FMath::FloorToInt((FMath::Min(A.X, B.X) - BrushRadius) / Spacing));
    const int32 X1 = FMath::Min(Columns - 1, FMath::CeilToInt((FMath::Max(A.X, B.X) + BrushRadius) / Spacing));
    const int32 Y0 = FMath::Max(0, FMath::FloorToInt((FMath::Min(A.Y, B.Y) - BrushRadius) / Spacing));
    const int32 Y1 = FMath::Min(Rows - 1, FMath::CeilToInt((FMath::Max(A.Y, B.Y) + BrushRadius) / Spacing));
    double Volume = 0;
    for (int32 Y = Y0; Y <= Y1; ++Y)
    {
        for (int32 X = X0; X <= X1; ++X)
        {
            const int32 I = Y * Columns + X;
            const FVector2D Location(X * Spacing, Y * Spacing);
            const double T = LengthSquared > UE_SMALL_NUMBER ?
                FMath::Clamp(FVector2D::DotProduct(Location - A, Segment) / LengthSquared, 0.0, 1.0) : 0.0;
            const double DistSquared = (Location - (A + T * Segment)).SizeSquared();
            const double EdgeGrain = 1.45 * FMath::PerlinNoise2D(Location / 11.0 + FVector2D(3.2, 4.6));
            const float Kept = static_cast<float>(FMath::Sqrt(DistSquared) - BrushCore + EdgeGrain);
            if (Kept >= Uncut[I] || Kept >= Spacing * .5 || Uncut[I] <= -Spacing * .5)
            {
                continue;
            }

            // Двигаем границу объёма по траектории лезвия, включая промежутки между кадрами.
            const double Before = FMath::Clamp(.5 + Uncut[I] / Spacing, 0.0, 1.0);
            const double After = FMath::Clamp(.5 + Kept / Spacing, 0.0, 1.0);
            Uncut[I] = Kept;
            Volume += Thickness[I] * (Before - After) * Spacing * Spacing;
        }
    }

    if (Volume > 0.0)
    {
        RemainingVolume = FMath::Max(0.0, RemainingVolume - Volume);
        if (HasLooseSnow())
        {
            RebuildLayer();
        }
        else
        {
            Layer->SetVisibility(false);
        }
    }
    return Volume;
}

void APereulkiSnowTrial::UpdateNormals()
{
    for (int32 Y = 0; Y < Rows; ++Y)
    {
        const int32 Above = FMath::Max(0, Y - 1) * Columns;
        const int32 Below = FMath::Min(Rows - 1, Y + 1) * Columns;
        for (int32 X = 0; X < Columns; ++X)
        {
            const int32 Row = Y * Columns;
            const FVector Across = Vertices[Row + FMath::Min(X + 1, Columns - 1)] - Vertices[Row + FMath::Max(0, X - 1)];
            const FVector Along = Vertices[Below + X] - Vertices[Above + X];
            Normals[Row + X] = FVector::CrossProduct(Across, Along).GetSafeNormal();
        }
    }
}

void APereulkiSnowTrial::RebuildLayer()
{
    TArray<FVector> Points = Vertices;
    TArray<FVector> ShadingNormals = Normals;
    TArray<FLinearColor> Colors;
    Colors.Reserve(Points.Num());
    TArray<int32> Indices;
    Indices.Reserve(6 * (Columns - 1) * (Rows - 1));

    // Зерно верхнего снега остаётся и у земли, меняется только его тон.
    const auto ColorAt = [](double Rise)
    {
        return FLinearColor(static_cast<float>(FMath::SmoothStep(0.0, 15.0, Rise)), 0.f, 0.f, 1.f);
    };
    const auto RoundLip = [](FVector Point, double Ground, double Distance)
    {
        const double Rise = Point.Z - Ground;
        const double Shoulder = FMath::SmoothStep(5.0, 19.0, Rise);
        Point.Z -= 2.5 * Shoulder * (1.0 - FMath::SmoothStep(0.0, RimBlend, Distance));
        return Point;
    };
    const auto CutNormal = [this](const FVector& Point)
    {
        const FVector2D Local(Point);
        const FVector2D DX(Spacing * 1.65, 0);
        const FVector2D DY(0, Spacing * 1.65);
        return FVector(UncutAt(Local - DX) - UncutAt(Local + DX),
            UncutAt(Local - DY) - UncutAt(Local + DY), 0).GetSafeNormal();
    };
    for (int32 I = 0; I < Vertices.Num(); ++I)
    {
        Points[I] = RoundLip(Points[I], GroundHeights[I], Uncut[I]);
        Colors.Add(ColorAt(Points[I].Z - GroundHeights[I]));
    }

    // Нормали среза вычисляются из общего контура, поэтому соседние грани не полосатят.
    const auto Emit = [&](int32 A, int32 B, int32 C)
    {
        const int32 Count = (Uncut[A] > 0) + (Uncut[B] > 0) + (Uncut[C] > 0);
        if (Count == 0)
        {
            return;
        }
        if (Count == 3)
        {
            Indices.Append({A, B, C});
            return;
        }
        const int32 Corners[] = {A, B, C};
        TArray<int32, TInlineAllocator<4>> Polygon;
        int32 WallStart = INDEX_NONE;
        int32 WallEnd = INDEX_NONE;
        for (int32 N = 0; N < 3; ++N)
        {
            const int32 From = Corners[N];
            const int32 To = Corners[(N + 1) % 3];
            const bool bInside = Uncut[From] > 0;
            if (bInside)
            {
                Polygon.Add(From);
            }
            if (bInside != (Uncut[To] > 0))
            {
                const double T = Uncut[From] / (Uncut[From] - Uncut[To]);
                const double Ground = FMath::Lerp(static_cast<double>(GroundHeights[From]),
                    static_cast<double>(GroundHeights[To]), T);
                const FVector Lip = RoundLip(FMath::Lerp(Vertices[From], Vertices[To], T), Ground, 0.0);
                const double Rise = Lip.Z - Ground;
                const int32 Edge = Points.Add(Lip);
                ShadingNormals.Add((FMath::Lerp(Normals[From], Normals[To], T) +
                    .41 * FMath::SmoothStep(5.0, 18.0, Rise) * CutNormal(Lip)).GetSafeNormal());
                Colors.Add(ColorAt(Rise));
                Polygon.Add(Edge);
                (bInside ? WallStart : WallEnd) = Edge;
            }
        }
        for (int32 N = 2; N < Polygon.Num(); ++N)
        {
            Indices.Append({Polygon[0], Polygon[N - 1], Polygon[N]});
        }
        if (WallStart != INDEX_NONE && WallEnd != INDEX_NONE)
        {
            const FVector Start = Points[WallStart];
            const FVector End = Points[WallEnd];
            const double StartGround = GroundAt(SurfaceMin + FVector2D(Start));
            const double EndGround = GroundAt(SurfaceMin + FVector2D(End));
            const double StartRise = Start.Z - StartGround;
            const double EndRise = End.Z - EndGround;
            if (FMath::Max(StartRise, EndRise) < -1.6)
            {
                return;
            }
            const FVector StartNormal = CutNormal(Start);
            const FVector EndNormal = CutNormal(End);
            const FVector StartBase = FVector(Start.X, Start.Y, StartGround - Burial);
            const FVector EndBase = FVector(End.X, End.Y, EndGround - Burial);
            const int32 I = Points.Num();
            Points.Append({Start, StartBase, EndBase, End});
            ShadingNormals.Append({StartNormal, StartNormal, EndNormal, EndNormal});
            Colors.Append({ColorAt(StartRise), ColorAt(0.0), ColorAt(0.0), ColorAt(EndRise)});
            Indices.Append({I, I + 1, I + 2, I, I + 2, I + 3});
        }
    };
    for (int32 Y = 0; Y + 1 < Rows; ++Y)
    {
        for (int32 X = 0; X + 1 < Columns; ++X)
        {
            const int32 I = Y * Columns + X;
            Emit(I, I + Columns, I + 1);
            Emit(I + 1, I + Columns, I + Columns + 1);
        }
    }

    Layer->CreateMeshSection_LinearColor(0, Points, Indices, ShadingNormals, {}, Colors, {}, false, false);
}

void APereulkiSnowTrial::Deposit(int32 Side, double Volume)
{
    FBank& Bank = Banks[Side];
    Bank.Volume += Volume;
    if (!Bank.Mesh)
    {
        Bank.Mesh = NewObject<UStaticMeshComponent>(this);
        AddInstanceComponent(Bank.Mesh);
        Bank.Mesh->SetupAttachment(GetRootComponent());
        ConfigureVisual(*Bank.Mesh);
        Bank.Mesh->SetBoundsScale(1.22f);
        Bank.Mesh->SetStaticMesh(SnowMesh);
        UMaterialInstanceDynamic* Material = UMaterialInstanceDynamic::Create(SnowMaterial, Bank.Mesh);
        Material->SetScalarParameterValue(TEXT("BankMode"), 1.f);
        Material->SetScalarParameterValue(TEXT("PackedSnowZ"), static_cast<float>(Bank.Foot.Z));
        Material->SetVectorParameterValue(TEXT("BankCenter"),
            FLinearColor(static_cast<float>(Bank.Foot.X), static_cast<float>(Bank.Foot.Y), 0.f));
        Bank.Mesh->SetMaterial(0, Material);
        Bank.Mesh->SetCullDistance(2600);
    }

    // Доля объёма под поверхностью исходного меша, измеренная из его треугольников.
    const FVector Profile = BankSize[Side];
    const double ReferenceVolume = Profile.X * Profile.Y * Profile.Z * .1415682;
    const double Growth = FMath::Pow(Bank.Volume / ReferenceVolume, 1.0 / 3.0);
    FVector Size = Profile * Growth;
    if (Size.X > 126.0)
    {
        Size.Y *= Size.X / 126.0;
        Size.X = 126.0;
    }
    const double AvailableLength = Side ? 266.0 : 248.0;
    if (Size.Y > AvailableLength)
    {
        Size.Z *= Size.Y / AvailableLength;
        Size.Y = AvailableLength;
    }
    const FVector Scale = Size / MeshSize;
    // Плоская кромка исходного меша уходит под наст, выступает только тело сугроба.
    const double Inset = FMath::Clamp(Size.Z * .21, 2.6, 8.0);
    const FVector Location = Bank.Foot - Bank.Rotation.RotateVector(MeshBase * Scale + FVector(0, 0, Inset));
    Bank.Mesh->SetWorldTransform(FTransform(Bank.Rotation, Location, Scale));
    if (!Bank.Mesh->IsRegistered())
    {
        Bank.Mesh->RegisterComponent();
    }
}

void APereulkiSnowTrial::HideTool()
{
    HeldSide = 0;
    BurstAge = BurstDuration;
    if (Shovel)
    {
        Shovel->SetVisibility(false);
        ShovelShaft->SetVisibility(false);
        Burst->SetVisibility(false);
    }
}

void APereulkiSnowTrial::Advance(float DeltaSeconds, const FVector& Eye, const FRotator& View, int32 MouseSide)
{
    if (!IsNear(Eye - FVector(0, 0, 72)))
    {
        HideTool();
        return;
    }
    BurstAge += DeltaSeconds;
    FVector Contact;
    const bool bCutting = HasLooseSnow() && FMath::Abs(MouseSide) == 1 && AimAtLayer(Eye, View, Contact);
    if (bCutting)
    {
        const FVector2D Position(Contact);
        if (HeldSide != MouseSide)
        {
            const double AcrossView = FRotationMatrix(FRotator(0, View.Yaw, 0)).GetUnitAxis(EAxis::Y).X;
            HeldSide = MouseSide;
            HeldBank = MouseSide * (AcrossView < -.08 ? -1 : 1) > 0 ? 1 : 0;
            LastContact = Position;
        }
        const double Volume = ClearSweep(LastContact, Position);
        LastContact = Position;
        if (Volume > 0.0)
        {
            Deposit(HeldBank, Volume);
            if (BurstAge >= BurstDuration && Volume > 12.0)
            {
                BurstAge = 0.f;
                BurstDirection = HeldBank ? 1.f : -1.f;
                BurstOrigin = Contact + FVector(0, 0, 4);
            }
        }
    }
    else
    {
        HeldSide = 0;
    }

    if (!bCutting && !HasLooseSnow() && BurstAge >= BurstDuration)
    {
        HideTool();
        return;
    }
    if (!Shovel)
    {
        MakeShovel();
        MakeBurst();
    }

    const FVector Grip = Eye + View.RotateVector(FVector(22, 38, -30));
    const FVector Idle = Eye + View.RotateVector(FVector(88, 39, -56));
    const FVector Tip = bCutting ? Contact + FVector(0, 0, 3.2) : Idle;
    const FVector Across = (Tip - Grip).GetSafeNormal2D();
    const FVector Lead(Across.X, Across.Y, bCutting ? -.065 : -.25);
    Shovel->SetWorldLocationAndRotation(Tip, FRotationMatrix::MakeFromXZ(Lead, FVector::UpVector).Rotator());
    const FVector Socket = Shovel->GetComponentTransform().TransformPosition(FVector(-26, 0, 5));
    const FVector ShaftAxis = Socket - Grip;
    ShovelShaft->SetWorldTransform(FTransform(FRotationMatrix::MakeFromXZ(ShaftAxis, FVector::UpVector).Rotator(),
        Socket, FVector(ShaftAxis.Length() / 100.0, 1, 1)));
    Shovel->SetVisibility(true);
    ShovelShaft->SetVisibility(true);
    DrawBurst(View);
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
    const FVector Rim[] = {{-3,-17,1}, {0,-14,0}, {0,14,0}, {-3,17,1},
        {-24,17,6}, {-29,11,7}, {-29,-11,7}, {-24,-17,6}};
    const FVector Bottom(-16, 0, 0);
    for (int32 Index = 0; Index < UE_ARRAY_COUNT(Rim); ++Index)
    {
        const FVector& A = Rim[Index];
        const FVector& B = Rim[(Index + 1) % UE_ARRAY_COUNT(Rim)];
        Blade.Face(B, A, Bottom, Bottom);
        Blade.Face(A - FVector(0, 0, .6), B - FVector(0, 0, .6), Bottom - FVector(0, 0, .6), Bottom - FVector(0, 0, .6));
        Blade.Face(A, B, B - FVector(0, 0, .6), A - FVector(0, 0, .6));
    }
    Blade.Apply(*Shovel, 0, ToolMaterial(*this, FLinearColor(.06, .079, .091)));

    ShovelShaft = NewObject<UProceduralMeshComponent>(this, TEXT("SnowTrialShovelShaft"));
    AddInstanceComponent(ShovelShaft);
    ShovelShaft->SetupAttachment(GetRootComponent());
    ConfigureVisual(*ShovelShaft);
    ShovelShaft->SetCastShadow(false);
    ShovelShaft->SetVisibility(false);
    ShovelShaft->RegisterComponent();
    FToolSection Shaft;
    Shaft.Tube(FVector(-3, 0, 0), FVector(-95, 0, 0), 1.6);
    Shaft.Apply(*ShovelShaft, 0, ToolMaterial(*this, FLinearColor(.24, .12, .064)));

    FToolSection Fittings;
    Fittings.Tube(FVector(1, 0, 0), FVector(-7, 0, 0), 1.96);
    Fittings.Tube(FVector(-91, 0, 0), FVector(-100, 0, 0), 1.86);
    Fittings.Apply(*ShovelShaft, 1, ToolMaterial(*this, FLinearColor(.033, .04, .045)));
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

void APereulkiSnowTrial::DrawBurst(const FRotator& View)
{
    const float Age = BurstAge;
    const bool bActive = Age < BurstDuration;
    Burst->SetVisibility(bActive);
    if (!bActive)
    {
        return;
    }
    // Один слой плоских частиц. У них нет отдельного актора, физики или коллизии.
    Burst->SetWorldLocation(BurstOrigin);
    const FRotationMatrix Camera(View);
    const FVector Right = Camera.GetUnitAxis(EAxis::Y);
    const FVector Up = Camera.GetUnitAxis(EAxis::Z);
    for (int32 Index = 0; Index < FlakeCount; ++Index)
    {
        const FVector& Velocity = FlakeVelocities[Index];
        const FVector At = FVector(BurstDirection * Velocity.X, Velocity.Y, Velocity.Z) * (Age + .018f)
            - FVector(0, 0, 140 * Age * Age);
        const float Size = (1.f - Age / BurstDuration) * (0.38f + 0.15f * (Index % 4));
        const int32 Base = Index * 4;
        FlakePositions[Base] = At + Size * (-Right - Up);
        FlakePositions[Base + 1] = At + Size * (-Right + Up);
        FlakePositions[Base + 2] = At + Size * (Right + Up);
        FlakePositions[Base + 3] = At + Size * (Right - Up);
    }
    Burst->UpdateMeshSection_LinearColor(0, FlakePositions, {}, {}, {}, {});
}


#if !UE_BUILD_SHIPPING
bool APereulkiSnowTrial::VerifyStroke(const FVector& Eye)
{
    if (!Layer || Layer->GetMaterial(0) != SnowMaterial || Banks[0].Mesh || Banks[1].Mesh)
    {
        UE_LOG(LogTemp, Error, TEXT("Проба расчистки: материал слоя или исходное состояние неверны."));
        return false;
    }

    const auto Move = [&](double X, double Y, float Time)
    {
        const FVector2D Site(X, Y);
        const FRotator Aim = (FVector(Site, GroundAt(Site) + 2) - Eye).Rotation();
        Advance(Time, Eye, Aim, -1);
    };
    Move(1277, 1040, .03f);
    const double First = Banks[0].Volume;
    const UStaticMeshComponent* FirstPile = Banks[0].Mesh;
    const bool bFirstWasVisible = FirstPile && FirstPile->IsVisible() &&
        FirstPile->GetMaterial(0)->GetMaterial() == SnowMaterial->GetMaterial();
    Move(1277, 1040, .02f);
    const bool bNoExtraDeposit = FMath::IsNearlyEqual(Banks[0].Volume, First, .01);
    Move(1289, 1019, .06f);
    Move(1301, 983, .072f);
    Move(1320, 954, .026f);

    const FProcMeshSection* Surface = Layer->GetProcMeshSection(0);
    const bool bHasVerticalFace = Surface && Surface->ProcVertexBuffer.ContainsByPredicate([](const FProcMeshVertex& Vertex)
    {
        return FMath::Abs(Vertex.Normal.Z) < .02 && Vertex.Position.Z > 31.0;
    });
    const int32 Trail = 72 * Columns + 28;
    const int32 Far = 19 * Columns + 28;
    if (!bHasVerticalFace || !bFirstWasVisible || !bNoExtraDeposit || Banks[0].Mesh != FirstPile || Banks[0].Volume <= First ||
        Banks[1].Mesh || !HasLooseSnow() || Uncut[Trail] >= 0.f || Uncut[Far] <= 0.f ||
        !FMath::IsNearlyEqual(InitialVolume - RemainingVolume, Banks[0].Volume, .1))
    {
        UE_LOG(LogTemp, Error, TEXT("Проба расчистки: полоса или объём в середине прохода неверны. След %.3f, целина %.3f, осталось %.1f."),
            Uncut[Trail], Uncut[Far], RemainingVolume);
        return false;
    }
    UE_LOG(LogTemp, Display, TEXT("PEREULKI_SNOW_TRIAL_QA PASS continuous trail, first mound visible, volume left=%.1f"), Banks[0].Volume);
    return true;
}

bool APereulkiSnowTrial::VerifyCompletion()
{
    const FVector WalkingEye(1300, 1134, 171);
    Advance(.25f, WalkingEye, FRotator(30, -90, 0), 0);
    const double LeftBefore = Banks[0].Volume;
    bool bRightGrew = false;
    const UStaticMeshComponent* RightPile = nullptr;
    for (int32 Row = 0; Row <= 14; ++Row)
    {
        Advance(.05f, WalkingEye, FRotator(30, -90, 0), 0);
        const double Y = 806 + Row * 17;
        const int32 MouseSide = Row % 2 == 0 ? 1 : -1;
        const double RightBefore = Banks[1].Volume;
        for (const double X : {1210., 1268., 1327., 1390.})
        {
            const FVector2D Site(X, Y);
            const FRotator Aim = (FVector(Site, GroundAt(Site) + 2) - WalkingEye).Rotation();
            Advance(.035f, WalkingEye, Aim, MouseSide);
        }
        if (RightPile && Banks[1].Mesh == RightPile && Banks[1].Volume > RightBefore)
        {
            bRightGrew = true;
        }
        RightPile = Banks[1].Mesh;
    }
    Advance(.25f, WalkingEye, FRotator(30, -90, 0), 0);
    const bool bValid = !HasLooseSnow() && !Layer->IsVisible() && Banks[0].Volume > LeftBefore && bRightGrew &&
        RightPile && RightPile->IsVisible() && RightPile->GetMaterial(0)->GetMaterial() == SnowMaterial->GetMaterial() &&
        FMath::IsNearlyEqual(RemainingVolume + Banks[0].Volume + Banks[1].Volume, InitialVolume, .1) &&
        Burst && !Burst->IsVisible() && Burst->GetCollisionEnabled() == ECollisionEnabled::NoCollision;
    UE_LOG(LogTemp, Display, TEXT("PEREULKI_SNOW_TRIAL_QA %s full sweep left=%.1f right=%.1f rest=%.1f total=%.1f"),
        bValid ? TEXT("PASS") : TEXT("FAIL"), Banks[0].Volume, Banks[1].Volume, RemainingVolume, InitialVolume);
    return bValid;
}
#endif
