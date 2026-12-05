#pragma once

#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"

namespace PereulkiMenu
{
    struct FMenuRect
    {
        FVector2D Position;
        FVector2D Size;
    };

    inline UCanvasPanelSlot* Put(UCanvasPanel& Canvas, UWidget* Widget, const FVector2D Position,
        const FVector2D Size, const int32 Layer = 0)
    {
        UCanvasPanelSlot* Slot = Canvas.AddChildToCanvas(Widget);
        Slot->SetPosition(Position);
        Slot->SetSize(Size);
        Slot->SetZOrder(Layer);
        return Slot;
    }

    inline void FillScreen(UCanvasPanel& Canvas, UWidget* Widget, const int32 Layer)
    {
        UCanvasPanelSlot* Slot = Canvas.AddChildToCanvas(Widget);
        Slot->SetAnchors(FAnchors(0, 0, 1, 1));
        Slot->SetOffsets(FMargin(0));
        Slot->SetZOrder(Layer);
    }

    inline void PositionWidget(UWidget& Widget, const FMenuRect Rect, const double Scale)
    {
        UCanvasPanelSlot* Slot = CastChecked<UCanvasPanelSlot>(Widget.Slot);
        Slot->SetPosition(Rect.Position);
        Slot->SetSize(Rect.Size / Scale);
        Widget.SetRenderScale(FVector2D(Scale));
    }
}
