#include "PereulkiWidget.h"
#include "PereulkiController.h"
#include "Blueprint/WidgetTree.h"
#include "Components/BackgroundBlur.h"
#include "Components/Border.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/Image.h"
#include "Components/ProgressBar.h"
#include "Components/SizeBox.h"
#include "Components/Slider.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Engine/Texture2D.h"
#include "GameFramework/GameUserSettings.h"
#include "InputCoreTypes.h"
#include "Kismet/KismetSystemLibrary.h"
#include "Rendering/DrawElements.h"
#include "Styling/CoreStyle.h"
#include "Brushes/SlateRoundedBoxBrush.h"
#include "Widgets/SLeafWidget.h"

namespace
{
    const FLinearColor Paper(0.96f, 0.92f, 0.84f);
    const FLinearColor Secondary(0.68f, 0.65f, 0.57f);
    const FLinearColor Ink(0.055f, 0.087f, 0.14f);
    const FLinearColor Glass(0.038f, 0.052f, 0.067f, 0.83f);
    const FLinearColor Orange(0.99f, 0.46f, 0.145f);

    UCanvasPanelSlot* Place(UCanvasPanel& Canvas, UWidget* Widget, const FVector2D Anchor,
        const FVector2D Alignment, const FVector2D Offset)
    {
        UCanvasPanelSlot* Slot = Canvas.AddChildToCanvas(Widget);
        Slot->SetAutoSize(true);
        Slot->SetAnchors(FAnchors(Anchor.X, Anchor.Y));
        Slot->SetAlignment(Alignment);
        Slot->SetPosition(Offset);
        return Slot;
    }

    void Fill(UCanvasPanel& Canvas, UWidget* Widget)
    {
        UCanvasPanelSlot* Slot = Canvas.AddChildToCanvas(Widget);
        Slot->SetAnchors(FAnchors(0, 0, 1, 1));
        Slot->SetOffsets(FMargin(0));
    }

    void SetRow(UVerticalBox& Box, UWidget* Widget, const FMargin Margin = FMargin(0, 4))
    {
        Box.AddChildToVerticalBox(Widget)->SetPadding(Margin);
    }
}

class SStreetSignature : public SLeafWidget
{
public:
    SLATE_BEGIN_ARGS(SStreetSignature) {}
    SLATE_END_ARGS()

    void Construct(const FArguments&) {}

    bool HasSignature() const { return bValid; }

    void Clear()
    {
        Strokes.Reset();
        bValid = bWriting = false;
        Invalidate(EInvalidateWidgetReason::Paint);
    }

    virtual FVector2D ComputeDesiredSize(float) const override
    {
        return FVector2D(510, 76);
    }

    virtual FReply OnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event) override
    {
        if (Event.GetEffectingButton() != EKeys::LeftMouseButton)
        {
            return FReply::Unhandled();
        }
        Strokes.AddDefaulted();
        const FVector2f Point = GetPoint(Geometry, Event);
        Strokes.Last().Add(Point);
        StrokeLength = 0;
        bWriting = true;
        Invalidate(EInvalidateWidgetReason::Paint);
        return FReply::Handled().CaptureMouse(SharedThis(this));
    }

    virtual FReply OnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event) override
    {
        if (!bWriting || !HasMouseCapture() || Strokes.IsEmpty())
        {
            return FReply::Unhandled();
        }
        const FVector2f Point = GetPoint(Geometry, Event);
        TArray<FVector2f>& Stroke = Strokes.Last();
        const float Segment = FVector2f::Distance(Stroke.Last(), Point);
        if (Segment >= 0.8f)
        {
            StrokeLength += Segment;
            bValid |= StrokeLength >= 38.0f && FVector2f::Distance(Stroke[0], Point) >= 23.0f;
            Stroke.Add(Point);
            Invalidate(EInvalidateWidgetReason::Paint);
        }
        return FReply::Handled();
    }

    virtual FReply OnMouseButtonUp(const FGeometry&, const FPointerEvent& Event) override
    {
        if (Event.GetEffectingButton() != EKeys::LeftMouseButton || !bWriting)
        {
            return FReply::Unhandled();
        }
        bWriting = false;
        return FReply::Handled().ReleaseMouseCapture();
    }

    virtual void OnMouseCaptureLost(const FCaptureLostEvent&) override
    {
        bWriting = false;
    }

    virtual int32 OnPaint(const FPaintArgs&, const FGeometry& Geometry, const FSlateRect&,
        FSlateWindowElementList& Draw, int32 Layer, const FWidgetStyle&, bool) const override
    {
        const FVector2f Extent(Geometry.GetLocalSize());
        const FSlateBrush* Brush = FCoreStyle::Get().GetBrush(TEXT("WhiteBrush"));
        FSlateDrawElement::MakeBox(Draw, Layer, Geometry.ToPaintGeometry(), Brush,
            ESlateDrawEffect::None, FLinearColor(0.80f, 0.76f, 0.67f, 1.0f));
        FSlateDrawElement::MakeLines(Draw, Layer + 1, Geometry.ToPaintGeometry(),
            TArray<FVector2f>{ FVector2f(12, Extent.Y - 12), FVector2f(Extent.X - 12, Extent.Y - 12) },
            ESlateDrawEffect::None, FLinearColor(0.34f, 0.33f, 0.30f, 0.8f), true, 1.0f);
        for (const TArray<FVector2f>& Stroke : Strokes)
        {
            if (Stroke.Num() > 1)
            {
                FSlateDrawElement::MakeLines(Draw, Layer + 2, Geometry.ToPaintGeometry(), Stroke,
                    ESlateDrawEffect::None, FLinearColor(0.025f, 0.075f, 0.23f), true, 2.4f);
            }
        }
        return Layer + 2;
    }

private:
    static FVector2f GetPoint(const FGeometry& Geometry, const FPointerEvent& Event)
    {
        const FVector2f Extent(Geometry.GetLocalSize());
        const FVector2f Local(Geometry.AbsoluteToLocal(Event.GetScreenSpacePosition()));
        return FVector2f(FMath::Clamp(Local.X, 0.0f, Extent.X), FMath::Clamp(Local.Y, 0.0f, Extent.Y));
    }

    TArray<TArray<FVector2f>> Strokes;
    float StrokeLength = 0;
    bool bWriting = false;
    bool bValid = false;
};

TSharedRef<SWidget> UPereulkiSignaturePad::RebuildWidget()
{
    Signature = SNew(SStreetSignature);
    return Signature.ToSharedRef();
}

void UPereulkiSignaturePad::ReleaseSlateResources(const bool bReleaseChildren)
{
    Super::ReleaseSlateResources(bReleaseChildren);
    Signature.Reset();
}

bool UPereulkiSignaturePad::HasSignature() const
{
    return Signature.IsValid() && Signature->HasSignature();
}

void UPereulkiSignaturePad::Clear()
{
    if (Signature.IsValid())
    {
        Signature->Clear();
    }
}

void UPereulkiCommandButton::Bind(UPereulkiWidget* Owner, const FName Command)
{
    Interface = Owner;
    Action = Command;
    OnClicked.AddDynamic(this, &UPereulkiCommandButton::Click);
    OnHovered.AddDynamic(this, &UPereulkiCommandButton::Hover);
}

void UPereulkiCommandButton::Click()
{
    if (Interface)
    {
        Interface->RunCommand(Action);
    }
}

void UPereulkiCommandButton::Hover()
{
    if (Interface)
    {
        Interface->PlayHover();
    }
}

TSharedRef<SWidget> UPereulkiWidget::RebuildWidget()
{
    if (WidgetTree && !WidgetTree->RootWidget)
    {
        Root = WidgetTree->ConstructWidget<UCanvasPanel>();
        WidgetTree->RootWidget = Root;
        Hud = WidgetTree->ConstructWidget<UCanvasPanel>();
        Menu = WidgetTree->ConstructWidget<UCanvasPanel>();
        Fill(*Root, Hud);
        Fill(*Root, Menu);
        Root->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
        Menu->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
        Hud->SetVisibility(ESlateVisibility::HitTestInvisible);
        BuildHud();
        BuildMenu();
    }
    return Super::RebuildWidget();
}

APereulkiController* UPereulkiWidget::StreetController() const
{
    return Cast<APereulkiController>(GetOwningPlayer());
}

UTextBlock* UPereulkiWidget::MakeText(const FString& Value, const int32 Size,
    const FLinearColor Colour, const bool bBold)
{
    UTextBlock* Text = WidgetTree->ConstructWidget<UTextBlock>();
    Text->SetText(FText::FromString(Value));
    Text->SetFont(FCoreStyle::GetDefaultFontStyle(bBold ? TEXT("Bold") : TEXT("Regular"), Size));
    Text->SetColorAndOpacity(FSlateColor(Colour));
    Text->SetAutoWrapText(true);
    return Text;
}

void UPereulkiWidget::AddText(UVerticalBox& Box, const FString& Value, const int32 Size,
    const FLinearColor Colour, const bool bBold)
{
    SetRow(Box, MakeText(Value, Size, Colour, bBold));
}

UVerticalBox* UPereulkiWidget::MakeCard(UCanvasPanel& Parent, const FVector2D Anchor,
    const FVector2D Alignment, const FVector2D Position, const float Width,
    const FLinearColor Colour, const bool bBlur)
{
    USizeBox* Size = WidgetTree->ConstructWidget<USizeBox>();
    Size->SetWidthOverride(Width);
    Place(Parent, Size, Anchor, Alignment, Position);
    UBorder* Border = WidgetTree->ConstructWidget<UBorder>();
    Border->SetBrush(FSlateRoundedBoxBrush(Colour, 16, FLinearColor(1, 1, 1, 0.16f), 1.0f));
    Border->SetPadding(FMargin(19, 14));
    if (bBlur)
    {
        UBackgroundBlur* Blur = WidgetTree->ConstructWidget<UBackgroundBlur>();
        Blur->SetBlurStrength(7);
        Blur->SetLowQualityFallbackBrush(FSlateRoundedBoxBrush(FLinearColor(0.02f, 0.03f, 0.04f, 0.25f), 16));
        Size->SetContent(Blur);
        Blur->SetContent(Border);
    }
    else
    {
        Size->SetContent(Border);
    }
    UVerticalBox* Box = WidgetTree->ConstructWidget<UVerticalBox>();
    Border->SetContent(Box);
    return Box;
}

void UPereulkiWidget::AddButton(UVerticalBox& Box, const FString& Label, const FName Action, const bool bPrimary)
{
    UPereulkiCommandButton* Button = WidgetTree->ConstructWidget<UPereulkiCommandButton>();
    Button->Bind(this, Action);
    FButtonStyle Style;
    Style.SetNormal(FSlateRoundedBoxBrush(bPrimary ? Orange : FLinearColor(0.18f, 0.20f, 0.22f, 0.84f), 8));
    Style.SetHovered(FSlateRoundedBoxBrush(bPrimary ? FLinearColor(1, 0.57f, 0.23f) :
        FLinearColor(0.28f, 0.30f, 0.31f, 0.94f), 8));
    Style.SetPressed(FSlateRoundedBoxBrush(FLinearColor(0.75f, 0.29f, 0.09f), 8));
    Style.SetNormalPadding(FMargin(12, 7)).SetPressedPadding(FMargin(12, 7));
    Button->SetStyle(Style);
    UTextBlock* Caption = MakeText(Label, 17, bPrimary ? Ink : Paper, bPrimary);
    Caption->SetAutoWrapText(false);
    Caption->SetJustification(ETextJustify::Center);
    Button->SetContent(Caption);
    SetRow(Box, Button, FMargin(0, 3));
}

void UPereulkiWidget::BuildHud()
{
    UVerticalBox* ObjectiveCard = MakeCard(*Hud, FVector2D(1, 0), FVector2D(1, 0), FVector2D(-26, 23), 300,
        FLinearColor(0.54f, 0.154f, 0.045f, 0.86f), true);
    AddText(*ObjectiveCard, TEXT("ПЕРВАЯ СМЕНА"), 11, FLinearColor(1, 0.69f, 0.43f), true);
    Objective = MakeText(TEXT("Убрать у остановки"), 23, Paper, true);
    SetRow(*ObjectiveCard, Objective, FMargin(0, 2));
    ObjectiveDetail = MakeText(TEXT(""), 15, Paper);
    SetRow(*ObjectiveCard, ObjectiveDetail, FMargin(0, 2));
    Progress = WidgetTree->ConstructWidget<UProgressBar>();
    Progress->SetFillColorAndOpacity(FLinearColor(1, 0.63f, 0.33f));
    SetRow(*ObjectiveCard, Progress, FMargin(0, 7, 0, 0));

    UVerticalBox* ToolCard = MakeCard(*Hud, FVector2D(0.5, 1), FVector2D(0.5, 1), FVector2D(0, -27), 306,
        FLinearColor(0.027f, 0.050f, 0.065f, 0.77f), true);
    Tools = MakeText(TEXT("Пакет    •    0 / 4"), 19, Paper, true);
    Tools->SetJustification(ETextJustify::Center);
    SetRow(*ToolCard, Tools, FMargin(0));

    Prompt = MakeText(TEXT(""), 17, Paper, true);
    Prompt->SetShadowOffset(FVector2D(1, 2));
    Prompt->SetShadowColorAndOpacity(FLinearColor(0, 0, 0, 0.85f));
    Place(*Hud, Prompt, FVector2D(0.5, 1), FVector2D(0.5, 1), FVector2D(0, -100));
    UTextBlock* Crosshair = MakeText(TEXT("•"), 19, FLinearColor(0.95f, 0.94f, 0.88f, 0.89f), true);
    Place(*Hud, Crosshair, FVector2D(0.5, 0.5), FVector2D(0.5, 0.5), FVector2D::ZeroVector);
    UTextBlock* Credit = MakeText(TEXT("Карта · © OpenStreetMap contributors"), 10, Secondary);
    Place(*Hud, Credit, FVector2D(1, 1), FVector2D(1, 1), FVector2D(-22, -18));
}

void UPereulkiWidget::UpdateHud(const float DeltaSeconds)
{
    if (APereulkiController* Controller = StreetController())
    {
        const int32 Count = Controller->GetLitterCount();
        const int32 Collected = Controller->GetCollectedCount();
        const float Target = Count > 0 ? static_cast<float>(Collected) / Count : 0;
        ProgressValue = FMath::FInterpTo(ProgressValue, Target, DeltaSeconds, 8);
        Progress->SetPercent(ProgressValue);
        Objective->SetText(FText::FromString(Controller->IsComplete() ?
            TEXT("Остановка убрана") : TEXT("Убрать у остановки")));
        ObjectiveDetail->SetText(FText::FromString(FString::Printf(TEXT("Собрано %d из %d"), Collected, Count)));
        Tools->SetText(FText::FromString(FString::Printf(TEXT("Пакет    •    %d / %d   [%s]"),
            Controller->GetBagItems(), APereulkiController::BagCapacity, TEXT("E"))));
        Prompt->SetText(Controller->GetPickupPrompt());
    }
}

bool UPereulkiWidget::HasSignature() const
{
    return Signature && Signature->HasSignature();
}

void UPereulkiWidget::RunCommand(const FName Action)
{
    if (Action == TEXT("ClearSignature"))
    {
        if (Signature)
        {
            Signature->Clear();
        }
        return;
    }
    if (APereulkiController* Controller = StreetController())
    {
        Controller->ExecuteCommand(Action);
    }
}

void UPereulkiWidget::PlayHover()
{
    if (APereulkiController* Controller = StreetController())
    {
        Controller->PlayHover();
    }
}

void UPereulkiWidget::RefreshPage()
{
    bRefreshRequested = true;
}

void UPereulkiWidget::NativeTick(const FGeometry& Geometry, const float DeltaSeconds)
{
    Super::NativeTick(Geometry, DeltaSeconds);
    if (bRefreshRequested && Menu)
    {
        BuildMenu();
    }
    FadeIn = FMath::Min(FadeIn + DeltaSeconds * 4.5f, 1.0f);
    if (Menu)
    {
        Menu->SetRenderOpacity(FMath::SmoothStep(0.0f, 1.0f, FadeIn));
    }
    if (Hud && Hud->IsVisible())
    {
        UpdateHud(DeltaSeconds);
    }
    if (Notice)
    {
        if (const APereulkiController* Controller = StreetController())
        {
            Notice->SetText(Controller->GetNotice());
        }
    }
}

void UPereulkiWidget::BuildMenu()
{
    APereulkiController* Controller = StreetController();
    if (!Controller)
    {
        return;
    }
    const EPereulkiPage Page = Controller->GetPage();
    const bool bGameplay = Page == EPereulkiPage::Gameplay;
    Hud->SetVisibility(bGameplay ? ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
    Menu->SetVisibility(bGameplay ? ESlateVisibility::Collapsed : ESlateVisibility::SelfHitTestInvisible);
    if (DisplayedPage != static_cast<int32>(Page))
    {
        FadeIn = 0;
        if (Page != EPereulkiPage::Employment)
        {
            Signature = nullptr;
        }
        DisplayedPage = static_cast<int32>(Page);
    }
    bRefreshRequested = false;
    Menu->ClearChildren();
    Notice = nullptr;
    Backdrop = nullptr;
    if (bGameplay)
    {
        ProgressValue = 0;
        return;
    }

    Backdrop = WidgetTree->ConstructWidget<UImage>();
    if (Page == EPereulkiPage::Main || Page == EPereulkiPage::ContinueSlots || Page == EPereulkiPage::Employment)
    {
        UTexture2D* Photo = LoadObject<UTexture2D>(nullptr,
            TEXT("/Game/Pereulki/Textures/T_autumn_menu.T_autumn_menu"), nullptr, LOAD_NoWarn);
        if (!Photo)
        {
            Photo = LoadObject<UTexture2D>(nullptr,
                TEXT("/Game/Pereulki/Gameplay/StreetAutumnPhoto.StreetAutumnPhoto"), nullptr, LOAD_NoWarn);
        }
        if (Photo)
        {
            Backdrop->SetBrushFromTexture(Photo);
            Backdrop->SetColorAndOpacity(FLinearColor(0.70f, 0.68f, 0.64f));
        }
        else
        {
            Backdrop->SetColorAndOpacity(FLinearColor(0.035f, 0.047f, 0.052f));
        }
    }
    else
    {
        Backdrop->SetColorAndOpacity(FLinearColor(0.02f, 0.026f, 0.03f, 0.72f));
    }
    Fill(*Menu, Backdrop);
    if (Page == EPereulkiPage::Employment)
    {
        BuildEmployment();
        return;
    }

    const bool bMain = Page == EPereulkiPage::Main;
    UVerticalBox* Box = MakeCard(*Menu, bMain ? FVector2D(0.1, 0.5) : FVector2D(0.5, 0.5),
        bMain ? FVector2D(0, 0.5) : FVector2D(0.5, 0.5), FVector2D::ZeroVector,
        bMain ? 410 : 450, Glass, true);
    switch (Page)
    {
    case EPereulkiPage::Main:
        AddText(*Box, TEXT("ХАНТЫ-МАНСИЙСК"), 12, Secondary, true);
        AddText(*Box, TEXT("Переулки"), 57, Paper, true);
        AddText(*Box, TEXT("Улица Дунина-Горкавича"), 18, Secondary);
        AddButton(*Box, TEXT("Продолжить"), TEXT("Continue"));
        AddButton(*Box, TEXT("Новая игра"), TEXT("New"), true);
        AddButton(*Box, TEXT("Настройки"), TEXT("Settings"));
        AddButton(*Box, TEXT("Выход"), TEXT("Quit"));
        break;
    case EPereulkiPage::ContinueSlots:
        AddText(*Box, TEXT("Сохранения"), 33, Paper, true);
        for (int32 SaveSlot = 0; SaveSlot < APereulkiController::SlotCount; ++SaveSlot)
        {
            AddButton(*Box, Controller->GetSlotLabel(SaveSlot), FName(*FString::Printf(TEXT("Slot%d"), SaveSlot + 1)));
        }
        AddButton(*Box, TEXT("Назад"), TEXT("Back"));
        break;
    case EPereulkiPage::Pause:
        AddText(*Box, TEXT("Пауза"), 35, Paper, true);
        AddButton(*Box, TEXT("Продолжить"), TEXT("Resume"), true);
        AddButton(*Box, TEXT("Сохранить"), TEXT("Save"));
        AddButton(*Box, TEXT("Настройки"), TEXT("Settings"));
        AddButton(*Box, TEXT("Сохранить и в меню"), TEXT("SaveMain"));
        AddButton(*Box, TEXT("Выход"), TEXT("Quit"));
        break;
    case EPereulkiPage::Settings:
        BuildSettings(*Box);
        break;
    case EPereulkiPage::Summary:
        AddText(*Box, TEXT("Остановка убрана"), 32, Paper, true);
        AddText(*Box, FString::Printf(TEXT("Предметов собрано    %d из %d"),
            Controller->GetCollectedCount(), Controller->GetLitterCount()), 19, Paper);
        AddText(*Box, FString::Printf(TEXT("Полных пакетов    %d"), Controller->GetBagsPlaced()), 19, Paper);
        AddText(*Box, FString::Printf(TEXT("Награда    +%d ₽"), Controller->GetReward()), 20, Orange, true);
        AddButton(*Box, TEXT("Продолжить прогулку"), TEXT("Resume"), true);
        break;
    default:
        break;
    }
    Notice = MakeText(TEXT(""), 14, Orange, true);
    SetRow(*Box, Notice, FMargin(0, 5, 0, 0));
}

void UPereulkiWidget::BuildEmployment()
{
    APereulkiController* Controller = StreetController();
    if (!Controller)
    {
        return;
    }
    UVerticalBox* Document = MakeCard(*Menu, FVector2D(0.5, 0.5), FVector2D(1, 0.5),
        FVector2D(63, 0), 530, FLinearColor(0.88f, 0.81f, 0.69f, 0.98f));
    AddText(*Document, TEXT("УЧАСТОК БЛАГОУСТРОЙСТВА"), 13, Ink, true);
    AddText(*Document, TEXT("Ханты-Мансийск, ул. Дунина-Горкавича"), 14, Ink);
    AddText(*Document, TEXT("Заявление"), 37, Ink, true);
    AddText(*Document, TEXT("о приёме на подработку"), 21, Ink);
    AddText(*Document, TEXT("Прошу принять меня на подработку по уборке района на улице Дунина-Горкавича."), 17, Ink);
    AddText(*Document, TEXT("• Убирать дворы и прилегающую территорию.\n• Получать оплату за выполненные смены.\n• Бережно обращаться с выданным инвентарём."), 15, Ink);
    AddText(*Document, FString::Printf(TEXT("Дата    %s"), *FDateTime::Now().ToString(TEXT("%d.%m.%Y"))), 15, Ink);
    AddText(*Document, TEXT("Подпись · удерживайте левую кнопку мыши"), 14, Ink, true);
    if (!Signature)
    {
        Signature = WidgetTree->ConstructWidget<UPereulkiSignaturePad>();
    }
    Signature->RemoveFromParent();
    SetRow(*Document, Signature);
    AddButton(*Document, TEXT("Очистить подпись"), TEXT("ClearSignature"));

    UVerticalBox* Slots = MakeCard(*Menu, FVector2D(0.5, 0.5), FVector2D(0, 0.5),
        FVector2D(82, 0), 272, Glass, true);
    AddText(*Slots, TEXT("Слот сохранения"), 23, Paper, true);
    for (int32 SaveSlot = 0; SaveSlot < APereulkiController::SlotCount; ++SaveSlot)
    {
        AddButton(*Slots, Controller->GetSlotLabel(SaveSlot), FName(*FString::Printf(TEXT("Slot%d"), SaveSlot + 1)),
            Controller->GetEmploymentSlot() == SaveSlot);
    }
    if (Controller->GetOverwriteSlot() != INDEX_NONE)
    {
        AddText(*Slots, FString::Printf(TEXT("Заменить сохранение в слоте %d?"), Controller->GetOverwriteSlot() + 1), 15, Orange);
        AddButton(*Slots, TEXT("Заменить"), TEXT("Overwrite"), true);
        AddButton(*Slots, TEXT("Отмена"), TEXT("Back"));
    }
    else
    {
        AddButton(*Slots, TEXT("Подписать и начать смену"), TEXT("Sign"), true);
        AddButton(*Slots, TEXT("Назад"), TEXT("Back"));
    }
    Notice = MakeText(TEXT(""), 14, Orange, true);
    SetRow(*Slots, Notice, FMargin(0, 6, 0, 0));
}

void UPereulkiWidget::BuildSettings(UVerticalBox& Box)
{
    APereulkiController* Controller = StreetController();
    UGameUserSettings* Settings = UGameUserSettings::GetGameUserSettings();
    if (!Controller || !Settings)
    {
        return;
    }
    AddText(Box, TEXT("Настройки"), 31, Paper, true);
    const auto Slider = [this, &Box](const TCHAR* Label, const float Min, const float Max, const float Value)
    {
        AddText(Box, Label, 15, Paper);
        USlider* Control = WidgetTree->ConstructWidget<USlider>();
        Control->SetMinValue(Min);
        Control->SetMaxValue(Max);
        Control->SetValue(Value);
        Control->SetSliderBarColor(FLinearColor(0.50f, 0.43f, 0.35f));
        Control->SetSliderHandleColor(Orange);
        SetRow(Box, Control, FMargin(0, 0, 0, 6));
        return Control;
    };
    Slider(TEXT("Громкость музыки"), 0, 1, Controller->GetMusicVolume())->OnValueChanged.AddDynamic(
        this, &UPereulkiWidget::MusicChanged);
    Slider(TEXT("Громкость эффектов"), 0, 1, Controller->GetEffectsVolume())->OnValueChanged.AddDynamic(
        this, &UPereulkiWidget::EffectsChanged);
    Slider(TEXT("Чувствительность мыши"), 0.25f, 3, Controller->GetMouseSensitivity())->OnValueChanged.AddDynamic(
        this, &UPereulkiWidget::SensitivityChanged);

    AddText(Box, TEXT("Качество графики"), 15, Paper);
    QualityCombo = WidgetTree->ConstructWidget<UComboBoxString>();
    for (const TCHAR* Option : { TEXT("Низкое"), TEXT("Среднее"), TEXT("Высокое"), TEXT("Эпическое") })
    {
        QualityCombo->AddOption(Option);
    }
    QualityCombo->SetSelectedIndex(FMath::Clamp(Settings->GetOverallScalabilityLevel(), 0, 3));
    QualityCombo->OnSelectionChanged.AddDynamic(this, &UPereulkiWidget::QualityChanged);
    SetRow(Box, QualityCombo);

    AddText(Box, TEXT("Режим экрана"), 15, Paper);
    WindowModeCombo = WidgetTree->ConstructWidget<UComboBoxString>();
    for (const TCHAR* Option : { TEXT("Полноэкранный"), TEXT("Без рамки"), TEXT("Оконный") })
    {
        WindowModeCombo->AddOption(Option);
    }
    WindowModeCombo->SetSelectedIndex(static_cast<int32>(Settings->GetFullscreenMode()));
    WindowModeCombo->OnSelectionChanged.AddDynamic(this, &UPereulkiWidget::WindowModeChanged);
    SetRow(Box, WindowModeCombo);

    AddText(Box, TEXT("Разрешение"), 15, Paper);
    ResolutionCombo = WidgetTree->ConstructWidget<UComboBoxString>();
    Resolutions.Reset();
    UKismetSystemLibrary::GetSupportedFullscreenResolutions(Resolutions);
    const FIntPoint Current = Settings->GetScreenResolution();
    Resolutions.AddUnique(Current);
    for (const FIntPoint Size : Resolutions)
    {
        ResolutionCombo->AddOption(FString::Printf(TEXT("%d × %d"), Size.X, Size.Y));
    }
    ResolutionCombo->SetSelectedIndex(Resolutions.IndexOfByKey(Current));
    ResolutionCombo->OnSelectionChanged.AddDynamic(this, &UPereulkiWidget::ResolutionChanged);
    SetRow(Box, ResolutionCombo);
    AddButton(Box, TEXT("Назад"), TEXT("Back"));
}

void UPereulkiWidget::MusicChanged(const float Value)
{
    if (APereulkiController* Controller = StreetController())
    {
        Controller->SetMusicVolume(Value);
    }
}

void UPereulkiWidget::EffectsChanged(const float Value)
{
    if (APereulkiController* Controller = StreetController())
    {
        Controller->SetEffectsVolume(Value);
    }
}

void UPereulkiWidget::SensitivityChanged(const float Value)
{
    if (APereulkiController* Controller = StreetController())
    {
        Controller->SetMouseSensitivity(Value);
    }
}

void UPereulkiWidget::QualityChanged(FString Value, ESelectInfo::Type)
{
    if (UGameUserSettings* Settings = UGameUserSettings::GetGameUserSettings())
    {
        Settings->SetOverallScalabilityLevel(QualityCombo->FindOptionIndex(Value));
        Settings->ApplySettings(false);
    }
}

void UPereulkiWidget::WindowModeChanged(FString Value, ESelectInfo::Type)
{
    if (UGameUserSettings* Settings = UGameUserSettings::GetGameUserSettings())
    {
        const int32 Mode = WindowModeCombo->FindOptionIndex(Value);
        if (Mode != INDEX_NONE)
        {
            Settings->SetFullscreenMode(static_cast<EWindowMode::Type>(Mode));
            Settings->ApplySettings(false);
        }
    }
}

void UPereulkiWidget::ResolutionChanged(FString Value, ESelectInfo::Type)
{
    const int32 Index = ResolutionCombo->FindOptionIndex(Value);
    if (UGameUserSettings* Settings = UGameUserSettings::GetGameUserSettings())
    {
        if (Resolutions.IsValidIndex(Index))
        {
            Settings->SetScreenResolution(Resolutions[Index]);
            Settings->ApplySettings(false);
        }
    }
}
