#include "PereulkiWidget.h"

#include "PereulkiController.h"
#include "PereulkiMenuLayout.h"
#include "Blueprint/WidgetTree.h"
#include "Brushes/SlateNoResource.h"
#include "Brushes/SlateRoundedBoxBrush.h"
#include "Components/ButtonSlot.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/Image.h"
#include "Components/Slider.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Engine/GameViewportClient.h"
#include "Engine/Texture2D.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/Paths.h"

using namespace PereulkiMenu;

namespace
{
    constexpr double TransitionSeconds = 0.49;
    constexpr float RowHeight = 53.0f;
    constexpr float RowWidth = 368.0f;
    constexpr float RowStep = 62.5f;
    constexpr float GlassBleed = 13.0f;
    constexpr float SliderTrackWidth = 454.0f;
    const FVector2D ReferenceSize(2560, 1440);
    const FLinearColor Ivory = FColor(250, 225, 181);
    const FLinearColor MenuPaper = FColor(230, 210, 184);
    const FLinearColor Red = FColor(247, 47, 26);
    const FLinearColor Green = FColor(163, 237, 114);
    const FLinearColor MenuInk = FColor(12, 8, 6);
    const FLinearColor Amber = FColor(236, 189, 126);
    const FLinearColor FrostTint = FColor(11, 8, 6, 247);
    const FLinearColor BackButton = FColor(53, 38, 27, 207);
    const FLinearColor RowTints[] = { FColor(51, 89, 41, 110), FColor(24, 28, 27, 87),
        FColor(24, 28, 27, 87), FColor(145, 52, 41, 110) };

    struct FMenuLayout
    {
        explicit FMenuLayout(const FVector2D InViewport)
            : Viewport(InViewport), Scale(FMath::Min(Viewport.X / ReferenceSize.X, Viewport.Y / ReferenceSize.Y)),
              Origin(Viewport.X * 0.055, Viewport.Y * 0.365)
        {
        }

        FMenuRect Row(const int32 Index) const
        {
            return { Origin + FVector2D(0, Index * RowStep * Scale), FVector2D(RowWidth, RowHeight) * Scale };
        }

        FMenuRect Tab(const EPereulkiPage Page) const
        {
            const FVector2D Size = FVector2D(520, 412) * Scale;
            return { Page == EPereulkiPage::ContinueSlots ? (Viewport - Size) * 0.5 : Origin, Size };
        }

        FVector2D Viewport;
        double Scale;
        FVector2D Origin;
    };

    bool IsFrontTab(const EPereulkiPage Page)
    {
        return Page == EPereulkiPage::ContinueSlots || Page == EPereulkiPage::Settings ||
            Page == EPereulkiPage::OverwriteConfirm;
    }

    UPereulkiCommandButton* SetCaption(UPereulkiCommandButton* Button, UTextBlock* Caption)
    {
        Caption->SetJustification(ETextJustify::Center);
        UButtonSlot* Slot = CastChecked<UButtonSlot>(Button->SetContent(Caption));
        Slot->SetPadding(FMargin(0));
        Slot->SetHorizontalAlignment(HAlign_Center);
        Slot->SetVerticalAlignment(VAlign_Center);
        return Button;
    }

    void PositionTabContents(UCanvasPanel& Layer, const FMenuLayout& Layout, const FMenuRect Panel,
        const FMenuRect VisiblePanel, const float Slide)
    {
        UCanvasPanel* Clip = CastChecked<UCanvasPanel>(Layer.GetChildAt(0));
        UWidget* Contents = Clip->GetChildAt(0);
        PositionWidget(*Clip, VisiblePanel, 1.0);
        PositionWidget(*Contents, {Panel.Position - VisiblePanel.Position + FVector2D(0, Slide) * Layout.Scale,
            Panel.Size}, Layout.Scale);
    }

    void ConfigureGlass(UImage& Image, const FMenuLayout& Layout, const FMenuRect Rect,
        const FLinearColor Tint, const float Radius, const float ButtonGlass, const float Reflection, const float Hover)
    {
        if (UMaterialInstanceDynamic* Glass = Image.GetDynamicMaterial())
        {
            const FVector2D TexSize = Layout.Viewport / Layout.Scale;
            const FVector2D Origin = Rect.Position / Layout.Viewport;
            const FVector2D Extent = Rect.Size / Layout.Viewport;
            Glass->SetVectorParameterValue(TEXT("Viewport"), FLinearColor(TexSize.X, TexSize.Y, 0, 1));
            Glass->SetVectorParameterValue(TEXT("Panel"), FLinearColor(Origin.X, Origin.Y, Extent.X, Extent.Y));
            Glass->SetVectorParameterValue(TEXT("Tint"), Tint);
            Glass->SetVectorParameterValue(TEXT("Surface"), FLinearColor(Radius, ButtonGlass, Reflection, Hover));
        }
        else
        {
            Image.SetBrush(FSlateRoundedBoxBrush(Tint, Radius));
        }
    }
}

UTextBlock* UPereulkiWidget::MakeMenuText(const TCHAR* Value, const float PixelSize,
    const FLinearColor Colour, const bool bHandwritten, const bool bBold)
{
    UTextBlock* Text = MakeText(Value, FMath::RoundToInt(PixelSize * 0.75f), Colour, bHandwritten || bBold);
    const FString Font = FPaths::ProjectContentDir() / (bHandwritten
        ? TEXT("Pereulki/Data/Menu/Caveat-Bold.ttf") : TEXT("Pereulki/Data/Menu/PTSans.ttf"));
    if ((!bBold || bHandwritten) && FPaths::FileExists(Font))
    {
        // Slate accepts points at 96 DPI. The reference layout measures font size in pixels.
        Text->SetFont(FSlateFontInfo(Font, PixelSize * 0.75f));
    }
    Text->SetAutoWrapText(false);
    Text->SetVisibility(ESlateVisibility::HitTestInvisible);
    return Text;
}

UPereulkiCommandButton* UPereulkiWidget::MakeMenuButton(const FString& Label, const FName Action,
    const float PixelSize, const FLinearColor TextColor, const FLinearColor FillColor, const float Radius)
{
    UPereulkiCommandButton* Button = WidgetTree->ConstructWidget<UPereulkiCommandButton>();
    Button->Bind(this, Action);
    const FLinearColor Hover = FMath::Lerp(FillColor, Ivory.CopyWithNewOpacity(FillColor.A), .13f);
    const FLinearColor Pressed = FMath::Lerp(FillColor, MenuInk.CopyWithNewOpacity(FillColor.A), .18f);
    FButtonStyle Style;
    Style.SetNormal(FSlateRoundedBoxBrush(FillColor, Radius));
    Style.SetHovered(FSlateRoundedBoxBrush(Hover, Radius));
    Style.SetPressed(FSlateRoundedBoxBrush(Pressed, Radius));
    Style.SetDisabled(FSlateRoundedBoxBrush(FillColor.CopyWithNewOpacity(FillColor.A * .36f), Radius));
    Style.SetNormalPadding(FMargin(0)).SetPressedPadding(FMargin(0));
    Button->SetStyle(Style);
    return SetCaption(Button, MakeMenuText(*Label, PixelSize, TextColor, false, true));
}

void UPereulkiWidget::BuildFrontMenu()
{
    MenuGlassMaterial = LoadObject<UMaterialInterface>(nullptr,
        TEXT("/Game/Pereulki/Gameplay/M_WinterMenuGlass.M_WinterMenuGlass"), nullptr, LOAD_NoWarn);
    const auto NewGlassImage = [this]()
    {
        UImage* Image = WidgetTree->ConstructWidget<UImage>();
        Image->SetVisibility(ESlateVisibility::HitTestInvisible);
        if (MenuGlassMaterial)
        {
            Image->SetBrushFromMaterial(MenuGlassMaterial);
        }
        return Image;
    };

    MenuBackdrop = NewGlassImage();
    if (UMaterialInstanceDynamic* Photo = MenuBackdrop->GetDynamicMaterial())
    {
        Photo->SetScalarParameterValue(TEXT("PhotoMode"), 1.0f);
    }
    else
    {
        MenuBackdrop->SetColorAndOpacity(FColor(45, 51, 56));
    }
    FillScreen(*Menu, MenuBackdrop, 0);

    SaveDimmer = WidgetTree->ConstructWidget<UImage>();
    SaveDimmer->SetColorAndOpacity(FLinearColor(0.0, 0.0, 0.0, 0.82));
    SaveDimmer->SetVisibility(ESlateVisibility::Collapsed);
    FillScreen(*Menu, SaveDimmer, 0);

    StreetDimmer = WidgetTree->ConstructWidget<UImage>();
    StreetDimmer->SetColorAndOpacity(FLinearColor(0.02f, 0.026f, 0.03f, 0.72f));
    StreetDimmer->SetVisibility(ESlateVisibility::Collapsed);
    FillScreen(*Menu, StreetDimmer, 0);

    TabGlass = NewGlassImage();
    TabGlass->SetRenderTransformPivot(FVector2D::ZeroVector);
    Put(*Menu, TabGlass, FVector2D::ZeroVector, FVector2D::ZeroVector, 1);

    FrontTitle = WidgetTree->ConstructWidget<UCanvasPanel>();
    FrontTitle->SetVisibility(ESlateVisibility::HitTestInvisible);
    FrontTitle->SetRenderTransformPivot(FVector2D::ZeroVector);
    Put(*Menu, FrontTitle, FVector2D::ZeroVector, FVector2D(630, 114), 4);
    UTextBlock* Title = MakeMenuText(TEXT("Дунина-Горкавича"), 67, Ivory, true);
    Title->SetShadowOffset(FVector2D(1.6, 4));
    Title->SetShadowColorAndOpacity(FLinearColor(0.019f, 0.008f, 0.004f, 0.88f));
    Title->SetRenderTransformPivot(FVector2D::ZeroVector);
    Title->SetRenderScale(FVector2D(0.959, 1));
    Put(*FrontTitle, Title, FVector2D(-1, -2), FVector2D(630, 80));

    UImage* Rule = WidgetTree->ConstructWidget<UImage>();
    Rule->SetColorAndOpacity(Amber.CopyWithNewOpacity(0.82f));
    Put(*FrontTitle, Rule, FVector2D(5, 95), FVector2D(25, 1.5));
    Put(*FrontTitle, MakeMenuText(TEXT("Ханты-Мансийск"), 18, MenuPaper.CopyWithNewOpacity(0.85f), false),
        FVector2D(41, 83), FVector2D(286, 26));

    MainPage = WidgetTree->ConstructWidget<UCanvasPanel>();
    MainPage->SetVisibility(ESlateVisibility::Collapsed);
    FillScreen(*Menu, MainPage, 3);
    MainRows = WidgetTree->ConstructWidget<UCanvasPanel>();
    MainRows->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    MainRows->SetRenderTransformPivot(FVector2D::ZeroVector);
    Put(*MainPage, MainRows, FVector2D::ZeroVector, FVector2D(RowWidth, RowStep * 3 + RowHeight));

    const TCHAR* Labels[] = { TEXT("Продолжить"), TEXT("Новая игра"), TEXT("Настройки"), TEXT("Выход") };
    const FName Actions[] = { TEXT("Continue"), TEXT("New"), TEXT("Settings"), TEXT("Quit") };
    for (int32 Index = 0; Index < UE_ARRAY_COUNT(Labels); ++Index)
    {
        const float Y = RowStep * Index;
        UImage* Glass = NewGlassImage();
        Put(*MainRows, Glass, FVector2D(-GlassBleed, Y - GlassBleed),
            FVector2D(RowWidth + GlassBleed * 2, RowHeight + GlassBleed * 2));

        UPereulkiCommandButton* Button = WidgetTree->ConstructWidget<UPereulkiCommandButton>();
        Button->Bind(this, Actions[Index]);
        const FSlateNoResource Transparent;
        FButtonStyle Style;
        Style.SetNormal(Transparent).SetHovered(Transparent).SetPressed(Transparent).SetDisabled(Transparent);
        Style.SetNormalPadding(FMargin(0)).SetPressedPadding(FMargin(0));
        Style.SetNormalForeground(FSlateColor(FLinearColor::White));
        Style.SetHoveredForeground(FSlateColor(FLinearColor::White));
        Style.SetPressedForeground(FSlateColor(FLinearColor::White));
        Button->SetStyle(Style);
        Put(*MainRows, Button, FVector2D(0, Y), FVector2D(RowWidth, RowHeight), 1);

        UCanvasPanel* Caption = WidgetTree->ConstructWidget<UCanvasPanel>();
        Caption->SetVisibility(ESlateVisibility::HitTestInvisible);
        const FLinearColor TextColor = Index == 0 ? Green : Index == 3 ? Red : MenuInk;
        UTextBlock* Label = MakeMenuText(Labels[Index], 34, TextColor, true);
        if (Index == 0 || Index == 3)
        {
            Label->SetShadowOffset(FVector2D(1.2, 2));
            Label->SetShadowColorAndOpacity(FLinearColor(0.004f, 0.003f, 0.001f, 0.85f));
        }
        Put(*Caption, Label, FVector2D(20, 6), FVector2D(292, 46));
        UTextBlock* Arrow = MakeMenuText(TEXT("›"), 25, TextColor.CopyWithNewOpacity(0.72f), false);
        Arrow->SetJustification(ETextJustify::Center);
        Put(*Caption, Arrow, FVector2D(322, 11), FVector2D(35, 35));
        CastChecked<UButtonSlot>(Button->SetContent(Caption))->SetPadding(FMargin(0));
        MainButtons.Add({Glass, Button});
    }
}

void UPereulkiWidget::BuildFrontTab(const EPereulkiPage Page)
{
    UCanvasPanel* Clip = WidgetTree->ConstructWidget<UCanvasPanel>();
    Clip->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    Clip->SetClipping(EWidgetClipping::ClipToBounds);
    Put(*CurrentPage, Clip, FVector2D::ZeroVector, FVector2D::ZeroVector);
    UCanvasPanel* Contents = WidgetTree->ConstructWidget<UCanvasPanel>();
    Contents->SetRenderTransformPivot(FVector2D::ZeroVector);
    Contents->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    Put(*Clip, Contents, FVector2D::ZeroVector, FVector2D::ZeroVector);
    if (Page == EPereulkiPage::Settings)
    {
        BuildFrontSettings(*Contents);
    }
    else if (Page == EPereulkiPage::ContinueSlots)
    {
        Put(*Contents, MakeMenuText(TEXT("Сохранения"), 42, Ivory, true), {19, 3}, {480, 51});
        UTexture2D* Preview = LoadObject<UTexture2D>(nullptr,
            TEXT("/Game/Pereulki/Gameplay/T_WinterMenu.T_WinterMenu"), nullptr, LOAD_NoWarn);
        for (int32 SaveSlot = 0; SaveSlot < APereulkiController::SlotCount; ++SaveSlot)
        {
            const FPereulkiSaveCard Card = StreetController()->GetSaveCard(SaveSlot);
            const FName Action(*FString::Printf(TEXT("Slot%d"), SaveSlot + 1));
            const double Y = 68 + 78 * SaveSlot;
            UPereulkiCommandButton* Row = MakeMenuButton(TEXT(""), Action, 1, Ivory,
                FColor(101, 69, 45, Card.bOccupied ? 108 : 91), 17);
            FButtonStyle Style = Row->GetStyle();
            Style.SetDisabled(Style.Normal);
            Row->SetStyle(Style);
            Row->SetIsEnabled(Card.bReadable);
            Put(*Contents, Row, {18, Y}, {484, 70});

            UCanvasPanel* Label = WidgetTree->ConstructWidget<UCanvasPanel>();
            Label->SetVisibility(ESlateVisibility::HitTestInvisible);
            Put(*Contents, Label, {18, Y}, {484, 70}, 1);
            UImage* Thumb = WidgetTree->ConstructWidget<UImage>();
            if (Card.bReadable && Preview)
            {
                Thumb->SetBrushFromTexture(Preview);
            }
            else
            {
                Thumb->SetBrush(FSlateRoundedBoxBrush(FLinearColor(FColor(78, 82, 57, 134)), 10));
                const FString Number = FString::Printf(TEXT("%02d"), SaveSlot + 1);
                UTextBlock* Placeholder = MakeMenuText(*Number, 23, MenuPaper.CopyWithNewOpacity(.64f), false);
                Placeholder->SetJustification(ETextJustify::Center);
                Put(*Label, Placeholder, {8, 24}, {100, 34}, 1);
            }
            Put(*Label, Thumb, {8, 7}, {100, 56});
            const FString Title = FString::Printf(TEXT("Слот %d"), SaveSlot + 1);
            Put(*Label, MakeMenuText(*Title, 21, Ivory, false, true), {119, 8}, {320, 29});
            Put(*Label, MakeMenuText(*Card.Subtitle, 16, MenuPaper.CopyWithNewOpacity(.85f), false),
                {120, 35}, {320, 26});
            if (Card.bReadable)
            {
                Put(*Label, MakeMenuText(TEXT("›"), 26, Amber, false), {455, 17}, {24, 35});
            }
        }
        Put(*Contents, MakeMenuButton(TEXT("‹   Назад"), TEXT("Back"), 17, MenuPaper, BackButton, 13),
            {19, 343}, {148, 42});
    }
    else
    {
        const int32 OccupiedSlot = StreetController()->GetOverwriteSlot();
        const FString Message = FString::Printf(TEXT("Прогресс в слоте %d будет удалён."), OccupiedSlot + 1);
        Put(*Contents, MakeMenuText(TEXT("Новая игра"), 38, Ivory, true), {25, 16}, {470, 48});
        Put(*Contents, MakeMenuText(TEXT("Заменить сохранение?"), 29, Ivory, true), {26, 107}, {470, 42});
        Put(*Contents, MakeMenuText(*Message, 19, MenuPaper, false), {27, 154}, {467, 32});
        Put(*Contents, MakeMenuButton(TEXT("Заменить"), TEXT("Overwrite"), 20, Ivory, FColor(121, 37, 28), 14),
            {25, 207}, {232, 48});
        Put(*Contents, MakeMenuButton(TEXT("‹   Назад"), TEXT("Back"), 17, MenuPaper, BackButton, 13),
            {25, 350}, {148, 42});
    }
    Notice = MakeMenuText(TEXT(""), 15, Amber, false);
    Put(*Contents, Notice, {184, 353}, {314, 34});
}

void UPereulkiWidget::BuildFrontSettings(UCanvasPanel& Contents)
{
    const APereulkiController* Controller = StreetController();
    Put(Contents, MakeMenuText(TEXT("Настройки"), 40, Ivory, true), {24, 12}, {472, 52});
    FrontSliders.Reset();
    const auto Slider = [this, &Contents](const TCHAR* Caption, const float Min, const float Max, const float Value)
    {
        const int32 Index = FrontSliders.Num();
        const double Y = 82 + 82 * Index;
        Put(Contents, MakeMenuText(Caption, 22, Ivory, false), {28, Y}, {382, 30});
        UTextBlock* Readout = MakeMenuText(TEXT(""), 19, Amber, false);
        Readout->SetJustification(ETextJustify::Right);
        Put(Contents, Readout, {420, Y}, {71, 29});
        UImage* Track = WidgetTree->ConstructWidget<UImage>();
        Track->SetColorAndOpacity(FColor(217, 180, 130, 73));
        Track->SetVisibility(ESlateVisibility::HitTestInvisible);
        Put(Contents, Track, {33, Y + 37}, {SliderTrackWidth, 2.5});
        UImage* Fill = WidgetTree->ConstructWidget<UImage>();
        Fill->SetColorAndOpacity(Amber.CopyWithNewOpacity(.85f));
        Fill->SetVisibility(ESlateVisibility::HitTestInvisible);
        Put(Contents, Fill, {33, Y + 37}, {0, 2.5}, 1);
        FrontSliders.Add({Readout, Fill, Min, Max});
        UpdateFrontSlider(Index, Value);

        USlider* Control = WidgetTree->ConstructWidget<USlider>();
        Control->SetMinValue(Min);
        Control->SetMaxValue(Max);
        Control->SetValue(Value);
        FSliderStyle Style;
        const FSlateNoResource Empty;
        Style.SetNormalBarImage(Empty).SetHoveredBarImage(Empty).SetDisabledBarImage(Empty);
        Style.SetNormalThumbImage(FSlateRoundedBoxBrush(Ivory, 7, FVector2D(14, 14)));
        Style.SetHoveredThumbImage(FSlateRoundedBoxBrush(Amber, 8, FVector2D(16, 16)));
        Control->SetWidgetStyle(Style);
        Put(Contents, Control, {26, Y + 26}, {468, 25}, 2);
        return Control;
    };
    Slider(TEXT("Громкость музыки"), 0, 1, Controller->GetMusicVolume())->OnValueChanged.AddDynamic(
        this, &UPereulkiWidget::MusicChanged);
    Slider(TEXT("Громкость эффектов"), 0, 1, Controller->GetEffectsVolume())->OnValueChanged.AddDynamic(
        this, &UPereulkiWidget::EffectsChanged);
    Slider(TEXT("Чувствительность мыши"), .25f, 3, Controller->GetMouseSensitivity())->OnValueChanged.AddDynamic(
        this, &UPereulkiWidget::SensitivityChanged);
    Put(Contents, MakeMenuButton(TEXT("‹   Назад"), TEXT("Back"), 17, MenuPaper, BackButton, 13),
        {25, 350}, {148, 42});
}

void UPereulkiWidget::UpdateFrontSlider(const int32 Index, const float Value)
{
    if (FrontSliders.IsValidIndex(Index))
    {
        const FFrontSlider& Row = FrontSliders[Index];
        const FString Display = Index == 2 ? FString::Printf(TEXT("%.2f×"), Value) :
            FString::Printf(TEXT("%d%%"), FMath::RoundToInt(Value * 100.0f));
        Row.Value->SetText(FText::FromString(Display));
        const float Fraction = FMath::GetRangePct(Row.Minimum, Row.Maximum, Value);
        CastChecked<UCanvasPanelSlot>(Row.Fill->Slot)->SetSize({SliderTrackWidth * Fraction, 2.5});
    }
}

void UPereulkiWidget::DiscardOutgoingPage()
{
    if (!OutgoingPage)
    {
        return;
    }
    if (OutgoingPage == MainPage)
    {
        MainPage->SetVisibility(ESlateVisibility::Collapsed);
    }
    else
    {
        OutgoingPage->RemoveFromParent();
    }
    OutgoingPage = nullptr;
}

void UPereulkiWidget::RestoreStreetRendering()
{
    if (UGameViewportClient* Viewport = MenuViewport.Get())
    {
        Viewport->bDisableWorldRendering = false;
    }
    MenuViewport.Reset();
}

void UPereulkiWidget::NativeDestruct()
{
    RestoreStreetRendering();
    Super::NativeDestruct();
}

void UPereulkiWidget::BuildMenu()
{
    APereulkiController* Controller = StreetController();
    if (!Controller)
    {
        return;
    }
    if (!MainPage)
    {
        BuildFrontMenu();
    }

    const EPereulkiPage Page = Controller->GetPage();
    const bool bGameplay = Page == EPereulkiPage::Gameplay;
    const bool bPageChanged = DisplayedPage != static_cast<int32>(Page);
    bRefreshRequested = false;
    Hud->SetVisibility(bGameplay ? ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
    Menu->SetVisibility(bGameplay ? ESlateVisibility::Collapsed : ESlateVisibility::SelfHitTestInvisible);
    if (Page != EPereulkiPage::Settings)
    {
        bFrontMenu = Page == EPereulkiPage::Main || Page == EPereulkiPage::ContinueSlots ||
            Page == EPereulkiPage::Employment || Page == EPereulkiPage::OverwriteConfirm;
    }
    if (bFrontMenu && MenuGlassMaterial)
    {
        // The full-screen menu photograph covers the street while its controls animate.
        if (UGameViewportClient* Viewport = GetWorld()->GetGameViewport();
            Viewport && !Viewport->bDisableWorldRendering)
        {
            Viewport->bDisableWorldRendering = true;
            MenuViewport = Viewport;
        }
    }
    else
    {
        RestoreStreetRendering();
    }
    if (!bPageChanged && (bGameplay || Page == EPereulkiPage::Main))
    {
        return;
    }
    if (!bPageChanged && Page == EPereulkiPage::Employment)
    {
        UpdateEmploymentSlots();
        return;
    }

    DiscardOutgoingPage();
    PreviousPage = DisplayedPage;
    DisplayedPage = static_cast<int32>(Page);
    OutgoingPage = CurrentPage;
    CurrentPage = nullptr;
    Notice = nullptr;
    if (Page != EPereulkiPage::Employment && Page != EPereulkiPage::OverwriteConfirm)
    {
        EmploymentPage = nullptr;
        EmploymentCanvas = nullptr;
        EmploymentDesk = nullptr;
        EmploymentPen = nullptr;
        EmploymentPenShadow = nullptr;
        EmploymentClear = nullptr;
        EmploymentSign = nullptr;
        EmploymentNotice = nullptr;
        EmploymentSelectionPin = nullptr;
        EmploymentSlots.Reset();
        EmploymentOccupiedMarks.Reset();
        Signature = nullptr;
        PreviewPointer.Reset();
    }
    if (Page != EPereulkiPage::Settings)
    {
        FrontSliders.Reset();
    }
    if (bGameplay)
    {
        DiscardOutgoingPage();
        TransitionStarted = 0;
        ProgressValue = 0;
        return;
    }

    MenuBackdrop->SetVisibility(bFrontMenu ? ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
    StreetDimmer->SetVisibility(bFrontMenu ? ESlateVisibility::Collapsed : ESlateVisibility::HitTestInvisible);

    if (Page == EPereulkiPage::Main)
    {
        CurrentPage = MainPage;
    }
    else if (Page == EPereulkiPage::Employment && EmploymentPage)
    {
        CurrentPage = EmploymentPage;
        FillScreen(*Menu, CurrentPage, 3);
        UpdateEmploymentSlots();
    }
    else
    {
        CurrentPage = WidgetTree->ConstructWidget<UCanvasPanel>();
        FillScreen(*Menu, CurrentPage, 3);
        if (bFrontMenu && IsFrontTab(Page))
        {
            BuildFrontTab(Page);
        }
        else if (Page == EPereulkiPage::Employment)
        {
            BuildEmployment();
        }
        else
        {
            UVerticalBox* Box = MakeCard(*CurrentPage, FVector2D(0.5, 0.5), FVector2D(0.5, 0.5),
                FVector2D::ZeroVector, 450, FLinearColor(0.038f, 0.052f, 0.067f, 0.83f), true);
            switch (Page)
            {
            case EPereulkiPage::Pause:
                AddText(*Box, TEXT("Пауза"), 35, MenuPaper, true);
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
                AddText(*Box, TEXT("Остановка убрана"), 32, MenuPaper, true);
                AddText(*Box, FString::Printf(TEXT("Предметов собрано    %d из %d"),
                    Controller->GetCollectedCount(), Controller->GetLitterCount()), 19, MenuPaper);
                AddText(*Box, FString::Printf(TEXT("Полных пакетов    %d"), Controller->GetBagsPlaced()), 19, MenuPaper);
                AddText(*Box, FString::Printf(TEXT("Награда    +%d ₽"), Controller->GetReward()), 20, Amber, true);
                AddButton(*Box, TEXT("Продолжить прогулку"), TEXT("Resume"), true);
                break;
            default:
                break;
            }
            Notice = MakeText(TEXT(""), 14, Amber, true);
            Box->AddChildToVerticalBox(Notice)->SetPadding(FMargin(0, 5, 0, 0));
        }
    }
    if (!bPageChanged)
    {
        DiscardOutgoingPage();
    }
    else if (OutgoingPage)
    {
        OutgoingPage->SetVisibility(ESlateVisibility::HitTestInvisible);
    }

    // Keep the backdrop in place while the old and new pages overlap.
    TransitionStarted = bPageChanged && PreviousPage != INDEX_NONE ? FPlatformTime::Seconds() : 0.0;
    CurrentPage->SetVisibility(IsMenuAnimating() ? ESlateVisibility::HitTestInvisible : ESlateVisibility::SelfHitTestInvisible);
    CurrentPage->SetRenderOpacity(IsMenuAnimating() ? 0.0f : 1.0f);
    CurrentPage->SetRenderTranslation(FVector2D::ZeroVector);
    UpdateFrontLayout(MenuExtent);
}

void UPereulkiWidget::UpdateFrontLayout(const FVector2D Extent)
{
    MenuExtent = Extent;
    bUpdateMenuLayout = true;
    const FMenuLayout Layout(Extent);
    if (UMaterialInstanceDynamic* Photo = MenuBackdrop->GetDynamicMaterial())
    {
        Photo->SetVectorParameterValue(TEXT("Viewport"), FLinearColor(Extent.X, Extent.Y, 0, 1));
    }
    PositionWidget(*FrontTitle, {Layout.Origin - FVector2D(0, 122 * Layout.Scale),
        FVector2D(630, 114) * Layout.Scale}, Layout.Scale);
    PositionWidget(*MainRows, {Layout.Origin, FVector2D(RowWidth, RowStep * 3 + RowHeight) * Layout.Scale}, Layout.Scale);
    for (int32 Index = 0; Index < MainButtons.Num(); ++Index)
    {
        const FMainRow& Row = MainButtons[Index];
        ConfigureGlass(*Row.Glass, Layout, Layout.Row(Index), RowTints[Index], 17.0f, 1.0f,
            (Index == 1 || Index == 2) ? 1.0f : 0.0f, Row.Hover);
    }
    UpdateEmploymentLayout(Extent);
}

void UPereulkiWidget::UpdateMenu(const FGeometry& Geometry, const float DeltaSeconds)
{
    if (!CurrentPage)
    {
        return;
    }
    const FVector2D Extent = Geometry.GetLocalSize();
    if (Extent.X > 0 && Extent.Y > 0 && !Extent.Equals(MenuExtent, 0.01))
    {
        UpdateFrontLayout(Extent);
    }

    const FMenuLayout Layout(MenuExtent);
    const auto Page = static_cast<EPereulkiPage>(DisplayedPage);
    const auto From = static_cast<EPereulkiPage>(PreviousPage);
    const bool bAnimating = IsMenuAnimating();
    const float TransitionAlpha = bAnimating ? FMath::Clamp(
        static_cast<float>((FPlatformTime::Seconds() - TransitionStarted) / TransitionSeconds), 0.0f, 1.0f) : 1.0f;
    const float Eased = FMath::SmoothStep(0.0f, 1.0f, TransitionAlpha);

    const bool bTabOpening = bFrontMenu && IsFrontTab(Page);
    const bool bTabClosing = bFrontMenu && TransitionAlpha < 1.0f && OutgoingPage && IsFrontTab(From);
    if (bUpdateMenuLayout || bAnimating)
    {
        TabGlass->SetVisibility((bTabOpening || bTabClosing) ?
            ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
        if (bTabOpening || bTabClosing)
        {
            const EPereulkiPage Tab = bTabOpening ? Page : From;
            const int32 RowIndex = Tab == EPereulkiPage::Settings ? 2 :
                Tab == EPereulkiPage::OverwriteConfirm ? 1 : 0;
            const FMenuRect Button = Layout.Row(RowIndex);
            const FMenuRect Panel = Layout.Tab(Tab);
            const float Open = bTabOpening ? Eased : 1.0f - Eased;
            const float Style = FMath::SmoothStep(0.0f, 0.75f, Open);
            const FMenuRect Rect { FMath::Lerp(Button.Position, Panel.Position, Open),
                FMath::Lerp(Button.Size, Panel.Size, Open) };
            const FMenuRect Paint {Rect.Position - FVector2D(GlassBleed * Layout.Scale),
                Rect.Size + FVector2D(2 * GlassBleed * Layout.Scale)};
            PositionWidget(*TabGlass, Paint, Layout.Scale);
            ConfigureGlass(*TabGlass, Layout, Rect, FMath::Lerp(RowTints[RowIndex], FrostTint, Style),
                FMath::Lerp(17.0f, 24.0f, Style), 1.0f - Style, 0.0f, 0.0f);
            TabGlass->SetRenderOpacity(Tab == EPereulkiPage::ContinueSlots ? 1.0f - Style : 1.0f);
            PositionTabContents(bTabOpening ? *CurrentPage : *OutgoingPage,
                Layout, Panel, Rect, 24.0f * (1.0f - Open));
        }

        const auto ShowsTitle = [](const EPereulkiPage Value)
        {
            return Value == EPereulkiPage::Main || Value == EPereulkiPage::Settings ||
                Value == EPereulkiPage::OverwriteConfirm ? 1.0f : 0.0f;
        };
        const float TitleOpacity = FMath::Lerp(ShowsTitle(From), ShowsTitle(Page), Eased);
        const float SaveVeil = FMath::Lerp(From == EPereulkiPage::ContinueSlots ? 1.0f : 0.0f,
            Page == EPereulkiPage::ContinueSlots ? 1.0f : 0.0f, Eased);
        SaveDimmer->SetVisibility(bFrontMenu && SaveVeil > 0.0f ? ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
        SaveDimmer->SetRenderOpacity(SaveVeil);
        FrontTitle->SetVisibility(bFrontMenu ? ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed);
        FrontTitle->SetRenderOpacity(TitleOpacity);
        bUpdateMenuLayout = false;
    }

    if (MainPage->IsVisible())
    {
        for (int32 Index = 0; Index < MainButtons.Num(); ++Index)
        {
            FMainRow& Row = MainButtons[Index];
            const bool bHighlighted = Page == EPereulkiPage::Main && !bAnimating &&
                (Row.Button->IsHovered() || Row.Button->HasAnyUserFocus());
            const float Blend = FMath::FInterpConstantTo(Row.Hover, bHighlighted ? 1.0f : 0.0f, DeltaSeconds, 8.0f);
            if (Blend != Row.Hover)
            {
                Row.Hover = Blend;
                ConfigureGlass(*Row.Glass, Layout, Layout.Row(Index), RowTints[Index], 17.0f, 1.0f,
                    (Index == 1 || Index == 2) ? 1.0f : 0.0f, Row.Hover);
            }
        }
    }

    if (!bAnimating)
    {
        return;
    }
    const float Reveal = FMath::SmoothStep((bTabOpening || bTabClosing) ? 0.34f : 0.08f, 0.94f, TransitionAlpha);
    CurrentPage->SetRenderOpacity(Reveal);
    CurrentPage->SetRenderTranslation(FVector2D(0, bTabOpening || Page == EPereulkiPage::Employment ?
        0 : 26 * Layout.Scale * (1.0f - Eased)));
    if (OutgoingPage)
    {
        const float LeaveEnd = bTabOpening ? 0.47f : 0.66f;
        OutgoingPage->SetRenderOpacity(1.0f - FMath::SmoothStep(0.0f, LeaveEnd, TransitionAlpha));
        OutgoingPage->SetRenderTranslation(FVector2D(0, bTabClosing || From == EPereulkiPage::Employment ?
            0 : -12 * Layout.Scale * Eased));
    }

    if (TransitionAlpha >= 1.0f)
    {
        DiscardOutgoingPage();
        TransitionStarted = 0;
        CurrentPage->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    }
}
