#include "PereulkiWidget.h"

#include "PereulkiController.h"
#include "PereulkiEmploymentPaper.h"
#include "PereulkiMenuLayout.h"
#include "Blueprint/WidgetTree.h"
#include "Brushes/SlateRoundedBoxBrush.h"
#include "Components/Image.h"
#include "Components/TextBlock.h"
#include "Engine/Texture2D.h"
#include "Framework/Application/SlateApplication.h"
#include "ImageUtils.h"
#include "InputCoreTypes.h"
#include "Misc/Paths.h"
#include "Rendering/DrawElements.h"
#include "Widgets/SLeafWidget.h"

using namespace PereulkiMenu;

namespace
{
    const FVector2D DeskSize(1672, 941);
    const FVector2D Design(1600, 900);
    const FVector2D PadOrigin(668, 658);
    const FVector2D PadSize(362, 104);
    const FVector2D RestTip(1141, 438);
    const FLinearColor Ink = FColor(23, 18, 12);
    const FLinearColor Rule = FColor(103, 85, 65, 110);
    const FLinearColor Cream = FColor(244, 208, 155);
    const FLinearColor SignatureInk = FColor(31, 45, 70);
    const FVector2D DeskSlotSize(86, 62);
    const FVector2D DeskPinSize(16, 16);

    FVector2D DeskSlotPosition(const int32 Index)
    {
        return FVector2D(1119 + 91 * Index, 643);
    }

    FVector2D DeskPinPosition(const int32 Index)
    {
        return DeskSlotPosition(Index) + FVector2D(35.5, 43.8);
    }

    UTexture2D* LoadDeskImage(const TCHAR* Filename)
    {
        const FString File = FPaths::ProjectContentDir() / TEXT("Pereulki/Data/Menu") / Filename;
        UTexture2D* Texture = FImageUtils::ImportFileAsTexture2D(File);
        if (!Texture)
        {
            UE_LOG(LogTemp, Error, TEXT("Employment menu could not load %s"), *File);
        }
        return Texture;
    }

    void StyleDeskControl(UPereulkiCommandButton& Button, UTexture2D& Surface)
    {
        FSlateBrush Brush;
        Brush.DrawAs = ESlateBrushDrawType::Image;
        Brush.SetResourceObject(&Surface);
        Brush.SetImageSize(FVector2f(Surface.GetSizeX(), Surface.GetSizeY()));

        FButtonStyle Style = Button.GetStyle();
        Style.SetNormal(Brush);
        Brush.TintColor = FLinearColor(1.13f, 1.10f, 1.055f);
        Style.SetHovered(Brush);
        Brush.TintColor = FLinearColor(.79f, .76f, .72f);
        Style.SetPressed(Brush);
        Brush.TintColor = FLinearColor(.64f, .61f, .57f);
        Style.SetDisabled(Brush);
        Button.SetStyle(Style);
        // Keep the control's accessible label. Its visible characters are built into the surface.
        CastChecked<UTextBlock>(Button.GetContent())->SetRenderOpacity(0.0f);
    }
}

struct FEmploymentSignatureDraft
{
    TArray<TArray<FVector2f>> Strokes;
    float StrokeLength = 0;
    bool bWriting = false;
    bool bValid = false;

    void Clear()
    {
        Strokes.Reset();
        bValid = bWriting = false;
    }
};

class SStreetSignature : public SLeafWidget
{
public:
    SLATE_BEGIN_ARGS(SStreetSignature) {}
        SLATE_ARGUMENT(TSharedPtr<FEmploymentSignatureDraft>, Draft)
    SLATE_END_ARGS()

    void Construct(const FArguments& Arguments) { Draft = Arguments._Draft; }

    void Clear()
    {
        Draft->Clear();
        Invalidate(EInvalidateWidgetReason::Paint);
    }

    void DrawVerificationStroke()
    {
        Clear();
        BeginStroke({.18f, .76f});
        for (const FVector2f& Point : TArray<FVector2f>{{.23f, .62f}, {.26f, .44f}, {.31f, .28f}, {.35f, .26f},
                 {.35f, .38f}, {.31f, .58f}, {.27f, .72f}, {.36f, .51f}, {.40f, .46f}, {.41f, .52f},
                 {.37f, .67f}, {.39f, .72f}, {.43f, .68f}, {.48f, .49f}, {.49f, .53f}, {.46f, .67f},
                 {.50f, .70f}, {.56f, .55f}, {.60f, .52f}, {.58f, .65f}, {.62f, .67f}, {.69f, .59f}})
        {
            ExtendStroke(Point);
        }
        BeginStroke({.43f, .82f});
        ExtendStroke({.55f, .81f});
        ExtendStroke({.72f, .76f});
        ExtendStroke({.87f, .69f});
        Draft->bWriting = false;
    }

    virtual FVector2D ComputeDesiredSize(float) const override { return PadSize; }

    virtual FReply OnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event) override
    {
        if (Event.GetEffectingButton() != EKeys::LeftMouseButton)
        {
            return FReply::Unhandled();
        }
        BeginStroke(GetPoint(Geometry, Event));
        return FReply::Handled().CaptureMouse(SharedThis(this));
    }

    virtual FReply OnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event) override
    {
        if (!Draft->bWriting || !HasMouseCapture())
        {
            return FReply::Unhandled();
        }
        ExtendStroke(GetPoint(Geometry, Event));
        return FReply::Handled();
    }

    virtual FReply OnMouseButtonUp(const FGeometry& Geometry, const FPointerEvent& Event) override
    {
        if (Event.GetEffectingButton() != EKeys::LeftMouseButton || !Draft->bWriting)
        {
            return FReply::Unhandled();
        }
        ExtendStroke(GetPoint(Geometry, Event));
        Draft->bWriting = false;
        return FReply::Handled().ReleaseMouseCapture();
    }

    virtual void OnMouseCaptureLost(const FCaptureLostEvent&) override { Draft->bWriting = false; }

    virtual int32 OnPaint(const FPaintArgs&, const FGeometry& Geometry, const FSlateRect&,
        FSlateWindowElementList& Draw, int32 Layer, const FWidgetStyle& Style, bool) const override
    {
        const FVector2f Extent(Geometry.GetLocalSize());
        for (const TArray<FVector2f>& Stroke : Draft->Strokes)
        {
            if (Stroke.Num() < 2)
            {
                continue;
            }
            TArray<FVector2f> Line;
            Line.Reserve(Stroke.Num() * 4);
            Line.Add(Stroke[0] * Extent);
            if (Stroke.Num() > 2)
            {
                Line.Add((Stroke[0] + Stroke[1]) * .5f * Extent);
            }
            for (int32 Index = 1; Index < Stroke.Num() - 1; ++Index)
            {
                const FVector2f Point = Stroke[Index];
                const FVector2f Start = (Stroke[Index - 1] + Point) * .5f;
                const FVector2f End = (Point + Stroke[Index + 1]) * .5f;
                for (int32 Step = 1; Step <= 4; ++Step)
                {
                    const float T = Step / 4.0f;
                    Line.Add(FMath::Lerp(FMath::Lerp(Start, Point, T), FMath::Lerp(Point, End, T), T) * Extent);
                }
            }
            Line.Add(Stroke.Last() * Extent);
            FSlateDrawElement::MakeLines(Draw, Layer, Geometry.ToPaintGeometry(), Line,
                ESlateDrawEffect::None, SignatureInk * Style.GetColorAndOpacityTint(), true, 1.75f);
        }
        return Layer;
    }

private:
    static FVector2f GetPoint(const FGeometry& Geometry, const FPointerEvent& Event)
    {
        const FVector2D Local = Geometry.AbsoluteToLocal(Event.GetScreenSpacePosition());
        const FVector2f Extent = FVector2f(Geometry.GetLocalSize()).ComponentMax(FVector2f(1));
        return FVector2f(FMath::Clamp(Local.X / Extent.X, 0.0, 1.0), FMath::Clamp(Local.Y / Extent.Y, 0.0, 1.0));
    }

    void BeginStroke(const FVector2f Point)
    {
        Draft->Strokes.Add({Point});
        Draft->StrokeLength = 0.0f;
        Draft->bWriting = true;
    }

    void ExtendStroke(const FVector2f Point)
    {
        TArray<FVector2f>& Stroke = Draft->Strokes.Last();
        const FVector2f Metric(PadSize);
        const float Segment = ((Point - Stroke.Last()) * Metric).Size();
        if (Segment >= .65f)
        {
            Draft->StrokeLength += Segment;
            Draft->bValid |= Draft->StrokeLength >= 38.0f && ((Point - Stroke[0]) * Metric).Size() >= 23.0f;
            Stroke.Add(Point);
            Invalidate(EInvalidateWidgetReason::Paint);
        }
    }

    TSharedPtr<FEmploymentSignatureDraft> Draft;
};

TSharedRef<SWidget> UPereulkiSignaturePad::RebuildWidget()
{
    if (!Draft.IsValid())
    {
        Draft = MakeShared<FEmploymentSignatureDraft>();
    }
    Signature = SNew(SStreetSignature).Draft(Draft);
    return Signature.ToSharedRef();
}

void UPereulkiSignaturePad::ReleaseSlateResources(const bool bReleaseChildren)
{
    Super::ReleaseSlateResources(bReleaseChildren);
    Signature.Reset();
    if (Draft)
    {
        Draft->bWriting = false;
    }
}

bool UPereulkiSignaturePad::HasSignature() const
{
    return Draft.IsValid() && Draft->bValid;
}

bool UPereulkiSignaturePad::HasInk() const
{
    return Draft.IsValid() && !Draft->Strokes.IsEmpty();
}

bool UPereulkiSignaturePad::IsWriting() const
{
    return Draft.IsValid() && Draft->bWriting;
}

void UPereulkiSignaturePad::Clear()
{
    if (Signature.IsValid())
    {
        Signature->Clear();
    }
    else if (Draft)
    {
        Draft->Clear();
    }
}

void UPereulkiSignaturePad::DrawVerificationStroke()
{
    if (Signature.IsValid())
    {
        Signature->DrawVerificationStroke();
    }
}

void UPereulkiWidget::BuildEmployment()
{
    EmploymentPage = CurrentPage;
    EmploymentPage->SetClipping(EWidgetClipping::ClipToBounds);
    EmploymentDesk = WidgetTree->ConstructWidget<UImage>();
    EmploymentDesk->SetVisibility(ESlateVisibility::HitTestInvisible);
    EmploymentDesk->SetBrushFromTexture(LoadDeskImage(TEXT("EmploymentDesk.png")));
    Put(*EmploymentPage, EmploymentDesk, FVector2D::ZeroVector, Design);

    EmploymentCanvas = WidgetTree->ConstructWidget<UCanvasPanel>();
    EmploymentCanvas->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    EmploymentCanvas->SetRenderTransformPivot(FVector2D::ZeroVector);
    Put(*EmploymentPage, EmploymentCanvas, FVector2D::ZeroVector, Design, 1);
    UCanvasPanel& Canvas = *EmploymentCanvas;
    const auto Image = [this, &Canvas](const FMenuRect Area, UTexture2D* Texture, const FLinearColor Color)
    {
        UImage* Element = WidgetTree->ConstructWidget<UImage>();
        if (Texture)
        {
            Element->SetBrushFromTexture(Texture);
        }
        Element->SetColorAndOpacity(Color);
        Element->SetVisibility(ESlateVisibility::HitTestInvisible);
        Put(Canvas, Element, Area.Position, Area.Size);
        return Element;
    };
    const auto Text = [this, &Canvas](const FString& Value, const FMenuRect Area, const float Size,
        const FLinearColor Color, const bool bBold = false, const bool bCentered = false)
    {
        UTextBlock* Label = MakeMenuText(*Value, Size, Color, false, bBold);
        Label->SetJustification(bCentered ? ETextJustify::Center : ETextJustify::Left);
        Put(Canvas, Label, Area.Position, Area.Size);
        return Label;
    };
    const auto Button = [this, &Canvas](const FString& Value, const FName Action, const FMenuRect Area,
        const float Size, const FLinearColor Color, const FLinearColor Background)
    {
        UPereulkiCommandButton* Control = MakeMenuButton(Value, Action, Size, Color, Background, 6);
        Put(Canvas, Control, Area.Position, Area.Size);
        return Control;
    };
    const FString FontPath = FPaths::ProjectContentDir() / TEXT("Pereulki/Data/Menu");
    const auto DocumentText = [&Text, &FontPath](const FString& Value, const FMenuRect Area, const float Size,
        const bool bBold = false, const bool bCentered = false)
    {
        UTextBlock* Label = Text(Value, Area, Size, Ink, bBold, bCentered);
        Label->SetFont(FSlateFontInfo(FontPath / (bBold ? TEXT("PTSerif-Bold.ttf") : TEXT("PTSerif-Regular.ttf")),
            Size * .75f));
        return Label;
    };

    UPereulkiEmploymentPaper* Paper = WidgetTree->ConstructWidget<UPereulkiEmploymentPaper>();
    Paper->SetVisibility(ESlateVisibility::HitTestInvisible);
    Put(Canvas, Paper, {518, 51}, {564, 798}, -1);
    Button(TEXT("‹   Назад     Esc"), TEXT("Back"), {{33, 33}, {163, 45}}, 18, Cream, FColor(39, 24, 13, 239));

    DocumentText(TEXT("УЧАСТОК БЛАГОУСТРОЙСТВА"), {{570, 97}, {460, 28}}, 16, true);
    DocumentText(TEXT("Ханты-Мансийск, ул. Дунина-Горкавича"), {{570, 127}, {460, 29}}, 18);
    Image({{570, 174}, {460, 1}}, nullptr, Rule);
    DocumentText(TEXT("ЗАЯВЛЕНИЕ"), {{570, 213}, {460, 52}}, 37, true, true);
    DocumentText(TEXT("о приёме на подработку"), {{570, 264}, {460, 37}}, 23, false, true);
    DocumentText(TEXT("Прошу принять меня на подработку по уборке\nрайона на улице Дунина-Горкавича."),
        {{570, 328}, {460, 70}}, 21);
    DocumentText(TEXT("Условия подработки"), {{570, 431}, {460, 30}}, 20, true);
    const TCHAR* Conditions[] = { TEXT("Убирать дворы и прилегающую территорию."),
        TEXT("Получать оплату за выполненные смены."), TEXT("Бережно обращаться с выданным инвентарём.") };
    for (int32 Index = 0; Index < UE_ARRAY_COUNT(Conditions); ++Index)
    {
        const double Y = 470 + 35 * Index;
        UImage* CheckBox = Image({{570, Y + 5}, {14, 14}}, nullptr, FLinearColor::White);
        CheckBox->SetBrush(FSlateRoundedBoxBrush(FLinearColor::Transparent, 0, Rule, 1));
        Text(TEXT("✓"), {{571, Y + 1}, {15, 22}}, 14, Ink, true, true);
        DocumentText(Conditions[Index], {{598, Y}, {438, 29}}, 18.5f);
    }
    Image({{570, 592}, {460, 1}}, nullptr, Rule);
    DocumentText(FString::Printf(TEXT("Дата   %s"), *FDateTime::Now().ToString(TEXT("%d.%m.%Y"))),
        {{570, 613}, {460, 30}}, 19);
    DocumentText(TEXT("Подпись"), {{570, 740}, {96, 27}}, 19, true);
    Image({{668, 761}, {362, 1}}, nullptr, Rule);
    Signature = WidgetTree->ConstructWidget<UPereulkiSignaturePad>();
    Signature->SetClipping(EWidgetClipping::ClipToBounds);
    Put(Canvas, Signature, PadOrigin, PadSize, 1);
    Text(TEXT("Удерживайте ЛКМ и распишитесь"), {{668, 780}, {270, 26}}, 15, Ink);
    EmploymentClear = Button(TEXT("Очистить"), TEXT("ClearSignature"), {{944, 776}, {86, 29}}, 16,
        Ink, FColor(116, 95, 67, 25));

    const auto DeskControl = [&Button](const FString& Label, const FName Action, const FMenuRect Area,
        const TCHAR* TextureName)
    {
        UPereulkiCommandButton* Control = Button(Label, Action, Area, 17, Cream, FColor(68, 43, 26));
        if (UTexture2D* Surface = LoadDeskImage(TextureName))
        {
            StyleDeskControl(*Control, *Surface);
        }
        Control->SetCursor(EMouseCursor::Hand);
        return Control;
    };

    EmploymentSlots.Reset();
    EmploymentOccupiedMarks.Reset();
    UTexture2D* Occupied = LoadDeskImage(TEXT("EmploymentDeskOccupied.png"));
    for (int32 Index = 0; Index < APereulkiController::SlotCount; ++Index)
    {
        const FString Number = FString::FromInt(Index + 1);
        const FVector2D Position = DeskSlotPosition(Index);
        EmploymentSlots.Add(DeskControl(TEXT("Слот ") + Number, FName(*(TEXT("Slot") + Number)),
            {Position, DeskSlotSize}, *FString::Printf(TEXT("EmploymentDeskSlot%d.png"), Index + 1)));
        UImage* Mark = Image({Position + FVector2D(57, 8), {18, 18}}, Occupied, FLinearColor::White);
        CastChecked<UCanvasPanelSlot>(Mark->Slot)->SetZOrder(2);
        EmploymentOccupiedMarks.Add(Mark);
    }
    EmploymentSelectionPin = Image({DeskPinPosition(0), DeskPinSize},
        LoadDeskImage(TEXT("EmploymentDeskPin.png")), FLinearColor::White);
    CastChecked<UCanvasPanelSlot>(EmploymentSelectionPin->Slot)->SetZOrder(2);
    EmploymentSign = DeskControl(TEXT("Подписать и начать смену"), TEXT("Sign"), {{1119, 731}, {270, 61}},
        TEXT("EmploymentDeskSwitch.png"));
    EmploymentNotice = Text(TEXT(""), {{1137, 818}, {253, 56}}, 15, Cream);
    EmploymentNotice->SetAutoWrapText(true);

    UTexture2D* PenTexture = LoadDeskImage(TEXT("EmploymentPen.png"));
    EmploymentPenShadow = Image({RestTip, {191, 25}}, PenTexture, FColor(18, 12, 7, 93));
    EmploymentPen = Image({RestTip, {191, 25}}, PenTexture, FLinearColor::White);
    CastChecked<UCanvasPanelSlot>(EmploymentPenShadow->Slot)->SetZOrder(3);
    CastChecked<UCanvasPanelSlot>(EmploymentPen->Slot)->SetZOrder(4);
    for (UImage* Pen : {EmploymentPenShadow.Get(), EmploymentPen.Get()})
    {
        Pen->SetRenderTransformPivot(FVector2D(0, 21.0 / 38.0));
    }
    PenLift = PenContact = 0;
    LastPadTip = PadOrigin + PadSize * .5;
    UpdateEmploymentSlots();
    UpdateEmploymentLayout(MenuExtent);
    UpdateEmploymentPen(0);
}

void UPereulkiWidget::UpdateEmploymentSlots()
{
    APereulkiController* Controller = StreetController();
    const int32 SelectedSlot = Controller->GetEmploymentSlot();
    for (int32 Index = 0; Index < EmploymentSlots.Num(); ++Index)
    {
        const FPereulkiSaveCard Card = Controller->GetSaveCard(Index);
        EmploymentOccupiedMarks[Index]->SetVisibility(Card.bOccupied ?
            ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
        FString Label = FString::Printf(TEXT("Слот %d, %s"), Index + 1,
            Card.bOccupied ? TEXT("занят") : TEXT("свободен"));
        if (Index == SelectedSlot)
        {
            Label.Append(TEXT(", выбран"));
        }
        CastChecked<UTextBlock>(EmploymentSlots[Index]->GetContent())->SetText(FText::FromString(Label));
    }
    const bool bSelected = EmploymentSlots.IsValidIndex(SelectedSlot);
    EmploymentSelectionPin->SetVisibility(bSelected ?
        ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
    if (bSelected)
    {
        CastChecked<UCanvasPanelSlot>(EmploymentSelectionPin->Slot)->SetPosition(DeskPinPosition(SelectedSlot));
    }
    Notice = EmploymentNotice;
}

void UPereulkiWidget::UpdateEmploymentLayout(const FVector2D Extent)
{
    if (!EmploymentCanvas)
    {
        return;
    }
    const double Scale = FMath::Min(Extent.X / Design.X, Extent.Y / Design.Y);
    PositionWidget(*EmploymentCanvas, {(Extent - Design * Scale) * .5, Design * Scale}, Scale);
    const FVector2D Photo = DeskSize * FMath::Max(Extent.X / DeskSize.X, Extent.Y / DeskSize.Y);
    PositionWidget(*EmploymentDesk, {(Extent - Photo) * .5, Photo}, 1.0);
}

void UPereulkiWidget::UpdateEmploymentPen(const float DeltaSeconds)
{
    const APereulkiController* Controller = StreetController();
    if (!Controller || Controller->GetPage() != EPereulkiPage::Employment || !EmploymentCanvas || !Signature)
    {
        return;
    }
    const bool bCanSign = Controller->GetEmploymentSlot() != INDEX_NONE && Signature->HasSignature();
    EmploymentSign->SetIsEnabled(bCanSign);
    EmploymentClear->SetIsEnabled(Signature->HasInk());

    FVector2D PadPointer(-1, -1);
    if (PreviewPointer.IsSet())
    {
        PadPointer = PreviewPointer.GetValue();
    }
    else if (FSlateApplication::IsInitialized() && EmploymentCanvas->GetCachedGeometry().GetLocalSize().X > 0)
    {
        const FVector2D Local = EmploymentCanvas->GetCachedGeometry().AbsoluteToLocal(FSlateApplication::Get().GetCursorPos());
        PadPointer = (Local - PadOrigin) / PadSize;
    }
    const bool bAboveSheet = PadPointer.X >= 0 && PadPointer.X <= 1 && PadPointer.Y >= 0 && PadPointer.Y <= 1;
    const bool bApproach = (!IsMenuAnimating() || PreviewPointer.IsSet()) && (bAboveSheet || Signature->IsWriting());
    if (bApproach)
    {
        LastPadTip = PadOrigin + FVector2D(FMath::Clamp(PadPointer.X, 0.0, 1.0),
            FMath::Clamp(PadPointer.Y, 0.0, 1.0)) * PadSize;
    }
    PenLift = FMath::FInterpConstantTo(PenLift, bApproach ? 1.0f : 0.0f, DeltaSeconds, 1.0f / .34f);
    PenContact = FMath::FInterpTo(PenContact, Signature->IsWriting() ? 1.0f : 0.0f, DeltaSeconds, 21.0f);
    const float Lift = PenLift * PenLift * PenLift * (10.0f + PenLift * (-15.0f + 6.0f * PenLift));
    const float Arc = 4.0f * Lift * (1.0f - Lift);
    const FVector2D Tip = FMath::Lerp(RestTip, LastPadTip, Lift);
    const float Angle = FMath::Lerp(-73.0f, FMath::Lerp(-52.0f, -32.0f, PenContact), Lift);
    const float Length = FMath::Lerp(191.0f, FMath::Lerp(174.0f, 199.0f, PenContact), Lift);
    const FVector2D Size(Length, Length * 38.0 / 288.0);
    const auto Pose = [Size](UImage& Image, const FVector2D Nib, const float Rotation)
    {
        PositionWidget(Image, {Nib - FVector2D(0, Size.Y * 21.0 / 38.0), Size}, 1.0);
        Image.SetRenderTransformAngle(Rotation);
    };
    const float Shadow = FMath::Lerp(2.2f, FMath::Lerp(6.6f, 1.65f, PenContact), Lift) + Arc * 13.0f;
    Pose(*EmploymentPenShadow, Tip + FVector2D(.65f * Shadow, Shadow), Angle);
    EmploymentPenShadow->SetRenderOpacity(1.0f - Arc * .39f);
    Pose(*EmploymentPen, Tip - FVector2D(0, 43.0f * Arc), Angle);
}

void UPereulkiWidget::SetEmploymentPreview(const TOptional<FVector2D>& Pointer, const bool bDrawSample)
{
    PreviewPointer = Pointer;
    if (bDrawSample && Signature)
    {
        Signature->DrawVerificationStroke();
    }
}
