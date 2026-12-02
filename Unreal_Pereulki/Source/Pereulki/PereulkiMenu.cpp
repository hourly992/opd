#include "PereulkiWidget.h"

#include "PereulkiController.h"
#include "Blueprint/WidgetTree.h"
#include "Brushes/SlateNoResource.h"
#include "Brushes/SlateRoundedBoxBrush.h"
#include "Components/ButtonSlot.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/Image.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Engine/GameViewportClient.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/Paths.h"

namespace
{
    constexpr double TransitionSeconds = 0.432;
    constexpr float RowHeight = 77.91f;
    constexpr float RowWidth = 556.5f;
    constexpr float RowStep = 93.81f;
    constexpr float GlassBleed = 13.0f;
    const FVector2D ReferenceSize(2560, 1440);
    const FLinearColor Ivory = FColor(250, 225, 181);
    const FLinearColor MenuPaper = FColor(230, 210, 184);
    const FLinearColor Red = FColor(247, 47, 26);
    const FLinearColor Green = FColor(163, 237, 114);
    const FLinearColor MenuInk = FColor(12, 8, 6);
    const FLinearColor Amber = FColor(236, 189, 126);
    const FLinearColor FrostTint = FColor(33, 26, 21, 211);
    const FLinearColor RowTints[] = { FColor(51, 89, 41, 110), FColor(24, 28, 27, 87),
        FColor(24, 28, 27, 87), FColor(145, 52, 41, 110) };

    struct FMenuRect
    {
        FVector2D Position;
        FVector2D Size;
    };

    struct FMenuLayout
    {
        explicit FMenuLayout(const FVector2D InViewport)
            : Viewport(InViewport), Scale(FMath::Min(Viewport.X / ReferenceSize.X, Viewport.Y / ReferenceSize.Y)),
              Origin(Viewport.X * 0.079, Viewport.Y * 0.365)
        {
        }

        FMenuRect Row(const int32 Index) const
        {
            return { Origin + FVector2D(0, Index * RowStep * Scale), FVector2D(RowWidth, RowHeight) * Scale };
        }

        FMenuRect Tab(const EPereulkiPage Page) const
        {
            const FVector2D Size = FVector2D(779, 620) * Scale;
            return { Page == EPereulkiPage::Settings ? Origin : (Viewport - Size) * 0.5, Size };
        }

        FVector2D Viewport;
        double Scale;
        FVector2D Origin;
    };

    UCanvasPanelSlot* Put(UCanvasPanel& Canvas, UWidget* Widget, const FVector2D Position,
        const FVector2D Size, const int32 Layer = 0)
    {
        UCanvasPanelSlot* Slot = Canvas.AddChildToCanvas(Widget);
        Slot->SetPosition(Position);
        Slot->SetSize(Size);
        Slot->SetZOrder(Layer);
        return Slot;
    }

    void FillScreen(UCanvasPanel& Canvas, UWidget* Widget, const int32 Layer)
    {
        UCanvasPanelSlot* Slot = Canvas.AddChildToCanvas(Widget);
        Slot->SetAnchors(FAnchors(0, 0, 1, 1));
        Slot->SetOffsets(FMargin(0));
        Slot->SetZOrder(Layer);
    }

    void PositionWidget(UWidget& Widget, const FMenuRect Rect, const double Scale)
    {
        UCanvasPanelSlot* Slot = CastChecked<UCanvasPanelSlot>(Widget.Slot);
        Slot->SetPosition(Rect.Position);
        Slot->SetSize(Rect.Size / Scale);
        Widget.SetRenderScale(FVector2D(Scale));
    }

    bool IsFrontTab(const EPereulkiPage Page)
    {
        return Page == EPereulkiPage::ContinueSlots || Page == EPereulkiPage::Settings;
    }

    void PositionTabContents(UCanvasPanel& Layer, const FMenuLayout& Layout, const FMenuRect Panel,
        const FMenuRect VisiblePanel, const float Slide)
    {
        UCanvasPanel* Clip = CastChecked<UCanvasPanel>(Layer.GetChildAt(0));
        UWidget* Contents = Clip->GetChildAt(0);
        const FVector2D Inset = FVector2D(18) * Layout.Scale;
        const FVector2D ClipOrigin = VisiblePanel.Position + Inset;
        PositionWidget(*Clip, {ClipOrigin, VisiblePanel.Size - Inset * 2}, 1.0);
        PositionWidget(*Contents, {Panel.Position - ClipOrigin + FVector2D(35, 24 + Slide) * Layout.Scale,
            Panel.Size - FVector2D(70, 48) * Layout.Scale}, Layout.Scale);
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
    const FLinearColor Colour, const bool bHandwritten)
{
    UTextBlock* Text = MakeText(Value, FMath::RoundToInt(PixelSize * 0.75f), Colour, bHandwritten);
    const FString Font = FPaths::ProjectContentDir() / (bHandwritten
        ? TEXT("Pereulki/Data/Menu/Caveat-Bold.ttf") : TEXT("Pereulki/Data/Menu/PTSans.ttf"));
    if (FPaths::FileExists(Font))
    {
        // Slate accepts points at 96 DPI. The reference layout measures font size in pixels.
        Text->SetFont(FSlateFontInfo(Font, PixelSize * 0.75f));
    }
    Text->SetAutoWrapText(false);
    Text->SetVisibility(ESlateVisibility::HitTestInvisible);
    return Text;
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
    Put(*Menu, FrontTitle, FVector2D::ZeroVector, FVector2D(910, 156), 4);
    UTextBlock* Title = MakeMenuText(TEXT("Дунина-Горкавича"), 105, Ivory, true);
    Title->SetShadowOffset(FVector2D(1.6, 4));
    Title->SetShadowColorAndOpacity(FLinearColor(0.019f, 0.008f, 0.004f, 0.88f));
    Title->SetRenderTransformPivot(FVector2D::ZeroVector);
    Title->SetRenderScale(FVector2D(0.959, 1));
    Put(*FrontTitle, Title, FVector2D(-1, -2), FVector2D(910, 124));

    UImage* Rule = WidgetTree->ConstructWidget<UImage>();
    Rule->SetColorAndOpacity(Amber.CopyWithNewOpacity(0.82f));
    Put(*FrontTitle, Rule, FVector2D(6, 140), FVector2D(35, 1.6));
    Put(*FrontTitle, MakeMenuText(TEXT("Ханты-Мансийск"), 25.5f, MenuPaper.CopyWithNewOpacity(0.85f), false),
        FVector2D(54, 124), FVector2D(340, 32));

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
        Caption->SetRenderTranslation(FVector2D(-12, -1));
        const FLinearColor TextColor = Index == 0 ? Green : Index == 3 ? Red : MenuInk;
        UTextBlock* Label = MakeMenuText(Labels[Index], 52.5f, TextColor, true);
        if (Index == 0 || Index == 3)
        {
            Label->SetShadowOffset(FVector2D(1.2, 2));
            Label->SetShadowColorAndOpacity(FLinearColor(0.004f, 0.003f, 0.001f, 0.85f));
        }
        Put(*Caption, Label, FVector2D(25, 4), FVector2D(458, 69));
        UTextBlock* Arrow = MakeMenuText(TEXT("›"), 36.5f, TextColor.CopyWithNewOpacity(0.72f), false);
        Arrow->SetJustification(ETextJustify::Center);
        Put(*Caption, Arrow, FVector2D(484, 14), FVector2D(43, 50));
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
    UVerticalBox* Contents = WidgetTree->ConstructWidget<UVerticalBox>();
    Contents->SetRenderTransformPivot(FVector2D::ZeroVector);
    Put(*Clip, Contents, FVector2D::ZeroVector, FVector2D::ZeroVector);
    if (Page == EPereulkiPage::Settings)
    {
        BuildSettings(*Contents);
    }
    else
    {
        AddText(*Contents, TEXT("Сохранения"), 35, MenuPaper, true);
        for (int32 SaveSlot = 0; SaveSlot < APereulkiController::SlotCount; ++SaveSlot)
        {
            AddButton(*Contents, StreetController()->GetSlotLabel(SaveSlot),
                FName(*FString::Printf(TEXT("Slot%d"), SaveSlot + 1)));
        }
        AddButton(*Contents, TEXT("Назад"), TEXT("Back"));
    }
    Notice = MakeText(TEXT(""), 15, Amber, true);
    Contents->AddChildToVerticalBox(Notice)->SetPadding(FMargin(0, 6));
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
        bFrontMenu = Page == EPereulkiPage::Main || Page == EPereulkiPage::ContinueSlots || Page == EPereulkiPage::Employment;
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

    DiscardOutgoingPage();
    PreviousPage = DisplayedPage;
    DisplayedPage = static_cast<int32>(Page);
    OutgoingPage = CurrentPage;
    CurrentPage = nullptr;
    Notice = nullptr;
    if (Page != EPereulkiPage::Employment)
    {
        Signature = nullptr;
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
    PositionWidget(*FrontTitle, {Layout.Origin - FVector2D(0, 185 * Layout.Scale),
        FVector2D(910, 156) * Layout.Scale}, Layout.Scale);
    PositionWidget(*MainRows, {Layout.Origin, FVector2D(RowWidth, RowStep * 3 + RowHeight) * Layout.Scale}, Layout.Scale);
    for (int32 Index = 0; Index < MainButtons.Num(); ++Index)
    {
        const FMainRow& Row = MainButtons[Index];
        ConfigureGlass(*Row.Glass, Layout, Layout.Row(Index), RowTints[Index], 25.44f, 1.0f,
            (Index == 1 || Index == 2) ? 1.0f : 0.0f, Row.Hover);
    }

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
            const int32 RowIndex = Tab == EPereulkiPage::Settings ? 2 : 0;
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
                FMath::Lerp(25.44f, 33.39f, Style), 1.0f - Style,
                Tab == EPereulkiPage::Settings ? 1.0f : 0.0f, 0.0f);
            PositionTabContents(bTabOpening ? *CurrentPage : *OutgoingPage,
                Layout, Panel, Rect, 24.0f * (1.0f - Open));
        }

        float TitleOpacity = Page == EPereulkiPage::Employment ? 0.0f : 1.0f;
        if (bAnimating && Page == EPereulkiPage::Employment)
        {
            TitleOpacity = 1.0f - Eased;
        }
        else if (bAnimating && From == EPereulkiPage::Employment)
        {
            TitleOpacity = Eased;
        }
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
                ConfigureGlass(*Row.Glass, Layout, Layout.Row(Index), RowTints[Index], 25.44f, 1.0f,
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
    CurrentPage->SetRenderTranslation(FVector2D(0, bTabOpening ? 0 : 26 * Layout.Scale * (1.0f - Eased)));
    if (OutgoingPage)
    {
        const float LeaveEnd = bTabOpening ? 0.47f : 0.66f;
        OutgoingPage->SetRenderOpacity(1.0f - FMath::SmoothStep(0.0f, LeaveEnd, TransitionAlpha));
        OutgoingPage->SetRenderTranslation(FVector2D(0, bTabClosing ? 0 : -12 * Layout.Scale * Eased));
    }

    if (TransitionAlpha >= 1.0f)
    {
        DiscardOutgoingPage();
        TransitionStarted = 0;
        CurrentPage->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    }
}
