#include "PereulkiEmploymentPaper.h"

#include "Algo/Sort.h"
#include "Engine/StaticMesh.h"
#include "Engine/Texture2D.h"
#include "Framework/Application/SlateApplication.h"
#include "Rendering/DrawElements.h"
#include "Rendering/SlateRenderer.h"
#include "StaticMeshResources.h"
#include "Widgets/SLeafWidget.h"
#include "Widgets/SNullWidget.h"

namespace
{
    struct FPaperPoint
    {
        FVector3f Position;
        FVector2f UV;
        FLinearColor Light;
    };

    constexpr float ShadowFade[] = {0.0f, .20f, .47f, .75f, 1.0f};
    constexpr float ShadowOpacity[] = {.74f, .48f, .22f, .07f, 0.0f};
    static_assert(UE_ARRAY_COUNT(ShadowFade) == UE_ARRAY_COUNT(ShadowOpacity));

    float PerimeterOrder(const FVector2f UV)
    {
        if (FMath::IsNearlyZero(UV.Y)) { return UV.X; }
        if (FMath::IsNearlyEqual(UV.X, 1.0f)) { return 1.0f + UV.Y; }
        if (FMath::IsNearlyEqual(UV.Y, 1.0f)) { return 3.0f - UV.X; }
        if (FMath::IsNearlyZero(UV.X)) { return 4.0f - UV.Y; }
        return -1.0f;
    }

    class SEmploymentPaper final : public SLeafWidget
    {
    public:
        SLATE_BEGIN_ARGS(SEmploymentPaper) {}
        SLATE_END_ARGS()

        void Construct(const FArguments&, const UStaticMesh& Mesh, UTexture2D& Texture)
        {
            Brush.DrawAs = ESlateBrushDrawType::Image;
            Brush.SetResourceObject(&Texture);
            const FStaticMeshLODResources& LOD = Mesh.GetRenderData()->LODResources[0];
            const FIndexArrayView SourceIndices = LOD.IndexBuffer.GetArrayView();
            for (int32 Index = 0; Index < SourceIndices.Num(); ++Index)
            {
                SheetIndices.Add(static_cast<SlateIndex>(SourceIndices[Index]));
            }

            const auto& Positions = LOD.VertexBuffers.PositionVertexBuffer;
            const auto& Corners = LOD.VertexBuffers.StaticMeshVertexBuffer;
            const FVector3f Lamp(-.63f, -.44f, .64f);
            for (uint32 Index = 0; Index < Positions.GetNumVertices(); ++Index)
            {
                const FVector2f UV = Corners.GetVertexUV(Index, 0);
                const FVector3f Normal(Corners.VertexTangentZ(Index));
                const float Diffuse = FVector3f::DotProduct(Normal, Lamp);
                const float Light = 1.08f + .22f * (Diffuse - .64f) - .085f * (.64f * UV.X + .36f * UV.Y);
                FLinearColor Tint = FLinearColor(FColor(255, 252, 240)) * Light;
                Tint.A = 1.0f;
                Points.Add({Positions.VertexPosition(Index), UV, Tint});
                if (PerimeterOrder(UV) >= 0.0f)
                {
                    Rim.Add(Index);
                }
            }

            Algo::SortBy(Rim, [this](const int32 Index) { return PerimeterOrder(Points[Index].UV); });
            const int32 Count = Rim.Num();
            // The interior is covered by the sheet. Fill it to keep a continuous contact
            // shadow where a raised edge exposes part of the projected silhouette.
            for (int32 Index = 1; Index < Count - 1; ++Index)
            {
                AddTriangle(0, Index, Index + 1);
            }
            for (int32 Ring = 0; Ring < UE_ARRAY_COUNT(ShadowFade) - 1; ++Ring)
            {
                for (int32 Index = 0; Index < Count; ++Index)
                {
                    const int32 Near = Ring * Count + Index;
                    const int32 Next = Ring * Count + (Index + 1) % Count;
                    AddTriangle(Near, Next, Near + Count);
                    AddTriangle(Next, Next + Count, Near + Count);
                }
            }
        }

        virtual FVector2D ComputeDesiredSize(float) const override { return {564, 798}; }

        virtual int32 OnPaint(const FPaintArgs&, const FGeometry& Geometry, const FSlateRect&,
            FSlateWindowElementList& Draw, const int32 Layer, const FWidgetStyle& Style, bool) const override
        {
            const FSlateRenderTransform& Transform = Geometry.GetAccumulatedRenderTransform();
            const FVector2f Size(Geometry.GetLocalSize());
            const float CmToPixels = Size.X / 21.0f;
            const auto Project = [Size](const FVector3f Position)
            {
                return (FVector2f(Position.X / 21.0f, Position.Y / 29.7f) + FVector2f(.5f)) * Size;
            };
            const auto Vertex = [&Transform](const FVector2f Point, const FVector2f UV, const FLinearColor Color)
            {
                return FSlateVertex::Make<ESlateVertexRounding::Disabled>(Transform, Point,
                    FVector4f(UV.X, UV.Y, 1, 1), UV, Color.ToFColorSRGB());
            };

            TArray<FSlateVertex> Vertices;
            Vertices.Reserve(Rim.Num() * UE_ARRAY_COUNT(ShadowFade));
            const FLinearColor WidgetTint = Style.GetColorAndOpacityTint();
            const FLinearColor Shadow(FColor(24, 13, 8));
            for (int32 Ring = 0; Ring < UE_ARRAY_COUNT(ShadowFade); ++Ring)
            {
                for (const int32 Index : Rim)
                {
                    const FPaperPoint& Point = Points[Index];
                    const float Height = Point.Position.Z * CmToPixels;
                    const FVector2f Offset = FVector2f(2.2f, 3.2f) + FVector2f(.65f, .52f) * Height;
                    const FVector2f Outer = (2.0f * Point.UV - FVector2f(1.0f)) * (16.0f + .72f * Height);
                    Vertices.Add(Vertex(Project(Point.Position) + Offset + Outer * ShadowFade[Ring],
                        FVector2f::ZeroVector, Shadow.CopyWithNewOpacity(WidgetTint.A * ShadowOpacity[Ring])));
                }
            }
            FSlateDrawElement::MakeCustomVerts(Draw, Layer, FSlateResourceHandle(), Vertices, ShadowIndices,
                nullptr, 0, 0);

            Vertices.Reset(Points.Num());
            for (const FPaperPoint& Point : Points)
            {
                const FVector2f Relief = FVector2f(.18f, .31f) * (Point.Position.Z * CmToPixels);
                Vertices.Add(Vertex(Project(Point.Position) - Relief, Point.UV, Point.Light * WidgetTint));
            }
            const FSlateResourceHandle Resource = FSlateApplication::Get().GetRenderer()->GetResourceHandle(Brush);
            FSlateDrawElement::MakeCustomVerts(Draw, Layer + 1, Resource, Vertices, SheetIndices, nullptr, 0, 0);
            return Layer + 1;
        }

    private:
        void AddTriangle(const int32 A, const int32 B, const int32 C)
        {
            ShadowIndices.Add(static_cast<SlateIndex>(A));
            ShadowIndices.Add(static_cast<SlateIndex>(B));
            ShadowIndices.Add(static_cast<SlateIndex>(C));
        }

        FSlateBrush Brush;
        TArray<FPaperPoint> Points;
        TArray<int32> Rim;
        TArray<SlateIndex> SheetIndices;
        TArray<SlateIndex> ShadowIndices;
    };
}

TSharedRef<SWidget> UPereulkiEmploymentPaper::RebuildWidget()
{
    const UStaticMesh* Mesh = LoadObject<UStaticMesh>(nullptr,
        TEXT("/Game/Pereulki/Gameplay/SM_EmploymentPaper.SM_EmploymentPaper"));
    PaperTexture = LoadObject<UTexture2D>(nullptr, TEXT("/Game/Pereulki/Gameplay/T_EmploymentPaper.T_EmploymentPaper"));
    if (!Mesh || !PaperTexture || !Mesh->bAllowCPUAccess || !Mesh->GetRenderData() ||
        Mesh->GetRenderData()->LODResources.IsEmpty() ||
        Mesh->GetRenderData()->LODResources[0].IndexBuffer.GetArrayView().Num() != 600)
    {
        UE_LOG(LogTemp, Error, TEXT("Employment menu could not load the 3D paper mesh or surface"));
        return SNullWidget::NullWidget;
    }
    UE_LOG(LogTemp, Display, TEXT("PEREULKI_PAPER_MENU loaded 200 triangles and matte paper surface"));
    return SNew(SEmploymentPaper, *Mesh, *PaperTexture);
}
