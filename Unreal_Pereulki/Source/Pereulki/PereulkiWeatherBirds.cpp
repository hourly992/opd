#include "PereulkiWeather.h"

#include "Materials/MaterialInterface.h"
#include "Math/RotationMatrix.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "ProceduralMeshComponent.h"

namespace
{
    constexpr int32 BirdLimit = 3;
    constexpr int32 TrianglesPerBird = 18;
    constexpr int32 VerticesPerBird = TrianglesPerBird * 3;

    FVector BirdPoint(const double Right, const double Up, const double Forward)
    {
        return FVector(Forward, Right, Up) * 100;
    }

    void WriteBird(TArray<FVector>& Vertices, int32 Offset, const FVector& Center,
        const FQuat& Rotation, const float Scale, const float Flap)
    {
        const auto Triangle = [&](const FVector& A, const FVector& B, const FVector& C)
        {
            Vertices[Offset++] = Center + Rotation.RotateVector(A * Scale);
            Vertices[Offset++] = Center + Rotation.RotateVector(B * Scale);
            Vertices[Offset++] = Center + Rotation.RotateVector(C * Scale);
        };

        const FVector Nose = BirdPoint(0, .025, .26);
        const FVector Back = BirdPoint(0, .065, -.18);
        const FVector Right = BirdPoint(.082, 0, .035);
        const FVector Left = BirdPoint(-.082, 0, .035);
        const FVector Top = BirdPoint(0, .094, .07);
        const FVector Belly = BirdPoint(0, -.065, .035);
        const FVector LeftTail = BirdPoint(-.078, .022, -.355);
        const FVector RightTail = BirdPoint(.078, .022, -.355);
        Triangle(Nose, Right, Top);
        Triangle(Nose, Top, Left);
        Triangle(Nose, Belly, Right);
        Triangle(Nose, Left, Belly);
        Triangle(Back, Top, Right);
        Triangle(Back, Left, Top);
        Triangle(Back, Right, Belly);
        Triangle(Back, Belly, Left);
        Triangle(Back, LeftTail, RightTail);
        Triangle(Back, RightTail, BirdPoint(0, .035, -.318));

        for (const double Side : { -1.0, 1.0 })
        {
            const FVector Front = BirdPoint(.058 * Side, .025, .11);
            const FVector Rear = BirdPoint(.055 * Side, .011, -.133);
            const FVector Elbow = BirdPoint(.28 * Side, Flap * .26, .073);
            const FVector Middle = BirdPoint(.34 * Side, Flap * .29, -.115);
            const FVector Tip = BirdPoint(.57 * Side * (1 - FMath::Abs(Flap) * .22), Flap * .43, -.11);
            const FVector Cut = BirdPoint(.45 * Side, Flap * .35, -.17);
            Triangle(Front, Elbow, Rear);
            Triangle(Elbow, Middle, Rear);
            Triangle(Elbow, Tip, Middle);
            Triangle(Middle, Tip, Cut);
        }
    }
}

void APereulkiWeather::ConfigureBirdMesh()
{
    bForceBirds = FParse::Param(FCommandLine::Get(), TEXT("PereulkiForceBirds"));
    UMaterialInterface* Material = LoadObject<UMaterialInterface>(nullptr,
        TEXT("/Game/Pereulki/Gameplay/M_DistrictBird.M_DistrictBird"), nullptr, LOAD_NoWarn);
    if (!Material)
    {
        UE_LOG(LogTemp, Warning, TEXT("Pereulki: the original distant-bird material M_DistrictBird is missing"));
        return;
    }
    BirdMesh->SetMaterial(0, Material);
    BirdVertices.SetNumZeroed(BirdLimit * VerticesPerBird);
    TArray<int32> Indices;
    Indices.SetNumUninitialized(BirdVertices.Num());
    for (int32 Index = 0; Index < Indices.Num(); ++Index)
    {
        Indices[Index] = Index;
    }
    BirdMesh->CreateMeshSection_LinearColor(0, BirdVertices, Indices, {}, {}, {}, {}, false);
    bBirdMeshReady = true;
}

bool APereulkiWeather::IsBirdDaylight(const float Hour) const
{
    // StreetDayNight calculates zero solar declination for the saved 07:00–19:00
    // autumn day. Its night weight passes .42 below this solar elevation range.
    const float HourAngle = (Hour - 13.0f) * static_cast<float>(UE_PI) / 12.0f;
    const float SunUp = FMath::Cos(FMath::DegreesToRadians(61.0f)) * FMath::Cos(HourAngle);
    const float Elevation = FMath::RadiansToDegrees(FMath::Asin(FMath::Clamp(SunUp, -1.0f, 1.0f)));
    return 1.0f - FMath::SmoothStep(-9.0f, 3.0f, Elevation) < .42f;
}

void APereulkiWeather::UpdateBirdFlight(const float DeltaSeconds, const FVector& Listener,
    const FVector& ViewForward, const bool bDaylight, const bool bAvailable)
{
    if (!bAvailable || !bBirdMeshReady)
    {
        if (BirdCount > 0)
        {
            BirdCount = 0;
            BirdMesh->SetVisibility(false);
        }
        return;
    }
    if (bDaylight && Elapsed >= NextFlight && BirdCount == 0)
    {
        BeginBirdFlight(Listener, ViewForward);
    }
    if (BirdCount > 0)
    {
        DrawBirdFlight(DeltaSeconds);
    }
}

void APereulkiWeather::BeginBirdFlight(const FVector& Listener, const FVector& ViewForward)
{
    FVector Forward = ViewForward.GetSafeNormal2D();
    if (Forward.IsNearlyZero())
    {
        Forward = FVector::ForwardVector;
    }
    const FVector Side = FVector::CrossProduct(FVector::UpVector, Forward);
    const double SideSign = Random.FRand() < .5f ? 1.0 : -1.0;
    FlightDirection = (Side * SideSign + Forward * Random.FRandRange(-.27f, .27f)).GetSafeNormal();
    const float ForwardDistance = Random.FRandRange(4700, 7200);
    const float VerticalDistance = Random.FRandRange(2800, 3900);
    FlightMiddle = Listener + Forward * ForwardDistance + FVector::UpVector * VerticalDistance;
    FlightLength = Random.FRandRange(11200, 15000);
    FlightDuration = FlightLength / Random.FRandRange(810, 1230);
    BirdCount = Random.RandRange(1, BirdLimit);
    if (bForceBirds)
    {
        BirdCount = 2;
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_BIRDS_QA flight=%d count=%d duration=%.2f vertices_per_bird=%d"),
            FMath::RoundToInt(Elapsed), BirdCount, FlightDuration, VerticesPerBird);
    }
    FlightAge = 0;
    NextFlight = Elapsed + FlightDuration + (bForceBirds ? 3.0f : Random.FRandRange(52, 106));
    BirdMesh->SetWorldLocation(FlightMiddle);
}

void APereulkiWeather::DrawBirdFlight(const float DeltaSeconds)
{
    FlightAge += DeltaSeconds;
    if (FlightAge >= FlightDuration)
    {
        BirdCount = 0;
        BirdMesh->SetVisibility(false);
        return;
    }
    const float Time = FlightAge / FlightDuration;
    const float Fade = FMath::SmoothStep(0.0f, 1.0f, FMath::Min(Time, 1.0f - Time) * 10.0f);
    const FVector Across = FVector::CrossProduct(FVector::UpVector, FlightDirection);
    const FVector Center = FlightDirection * ((Time - .5f) * FlightLength) +
        Across * (FMath::Sin(Time * 2.8f) * 700) + FVector::UpVector * (FMath::Sin(Time * 3.5f) * 280);
    const FQuat Heading = FRotationMatrix::MakeFromXZ(FlightDirection +
        Across * (FMath::Cos(Time * 2.8f) * .14f), FVector::UpVector).ToQuat();
    for (int32 Index = 0; Index < BirdLimit; ++Index)
    {
        const int32 Offset = Index * VerticesPerBird;
        if (Index >= BirdCount)
        {
            for (int32 Vertex = Offset; Vertex < Offset + VerticesPerBird; ++Vertex)
            {
                BirdVertices[Vertex] = Center;
            }
            continue;
        }
        const float Phase = FlightAge * (14.0f + 2.4f * Index) + 1.8f * Index;
        const float Wave = FMath::Sin(Phase);
        const float Gliding = FMath::SmoothStep(-.55f, .42f, FMath::Sin(FlightAge * 1.4f + Index * 1.1f));
        const float Flap = Wave * .72f * Gliding - .10f * (1.0f - Gliding);
        const FQuat Pitch(FVector::YAxisVector, FMath::DegreesToRadians(Wave * 2.0f * Gliding));
        const FQuat Roll(FVector::XAxisVector, FMath::DegreesToRadians(FMath::Sin(Time * 3.1f + Index) * 7.0f));
        const double LateralOffset = Index == 1 ? 180 : Index == 2 ? -230 : 0;
        const FVector Position = Center - FlightDirection * (Index * 250) + Across * LateralOffset +
            FVector::UpVector * (Index * 23 + Wave * 9 * Gliding);
        WriteBird(BirdVertices, Offset, Position, Heading * Pitch * Roll, Fade * (1.06f - Index * .09f), Flap);
    }
    BirdMesh->UpdateMeshSection_LinearColor(0, BirdVertices, {}, {}, {}, {});
    BirdMesh->SetVisibility(true);
}
