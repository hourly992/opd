#pragma once

#include "CoreMinimal.h"
#include "Blueprint/UserWidget.h"
#include "Components/Button.h"
#include "Components/ComboBoxString.h"
#include "Components/Widget.h"
#include "PereulkiWidget.generated.h"

class APereulkiController;
class UPereulkiWidget;
class SStreetSignature;
enum class EPereulkiPage : uint8;
class UBorder;
class UCanvasPanel;
class UGameViewportClient;
class UImage;
class UMaterialInterface;
class UProgressBar;
class UTextBlock;
class UVerticalBox;

UCLASS()
class PEREULKI_API UPereulkiSignaturePad : public UWidget
{
    GENERATED_BODY()

public:
    bool HasSignature() const;
    void Clear();
    virtual void ReleaseSlateResources(bool bReleaseChildren) override;

protected:
    virtual TSharedRef<SWidget> RebuildWidget() override;

private:
    TSharedPtr<SStreetSignature> Signature;
};

UCLASS()
class PEREULKI_API UPereulkiCommandButton : public UButton
{
    GENERATED_BODY()

public:
    void Bind(UPereulkiWidget* Owner, FName Command);

private:
    UPROPERTY()
    TObjectPtr<UPereulkiWidget> Interface;

    FName Action;

    UFUNCTION()
    void Click();

    UFUNCTION()
    void Hover();
};

UCLASS()
class PEREULKI_API UPereulkiWidget : public UUserWidget
{
    GENERATED_BODY()

public:
    void RefreshPage();
    bool HasSignature() const;
    void RunCommand(FName Action);
    void PlayHover();
    bool IsMenuAnimating() const { return TransitionStarted > 0; }

protected:
    virtual TSharedRef<SWidget> RebuildWidget() override;
    virtual void NativeDestruct() override;
    virtual void NativeTick(const FGeometry& Geometry, float DeltaSeconds) override;

private:
    UPROPERTY()
    TObjectPtr<UCanvasPanel> Root;

    UPROPERTY()
    TObjectPtr<UCanvasPanel> Menu;

    UPROPERTY()
    TObjectPtr<UCanvasPanel> Hud;

    UPROPERTY()
    TObjectPtr<UPereulkiSignaturePad> Signature;

    UPROPERTY()
    TObjectPtr<UTextBlock> Prompt;

    UPROPERTY()
    TObjectPtr<UTextBlock> Objective;

    UPROPERTY()
    TObjectPtr<UTextBlock> ObjectiveDetail;

    UPROPERTY()
    TObjectPtr<UTextBlock> Tools;

    UPROPERTY()
    TObjectPtr<UTextBlock> Notice;

    UPROPERTY()
    TObjectPtr<UProgressBar> Progress;

    UPROPERTY()
    TObjectPtr<UImage> MenuBackdrop;

    UPROPERTY()
    TObjectPtr<UImage> StreetDimmer;

    UPROPERTY()
    TObjectPtr<UImage> TabGlass;

    UPROPERTY()
    TObjectPtr<UCanvasPanel> FrontTitle;

    UPROPERTY()
    TObjectPtr<UCanvasPanel> MainPage;

    UPROPERTY()
    TObjectPtr<UCanvasPanel> MainRows;

    UPROPERTY()
    TObjectPtr<UCanvasPanel> CurrentPage;

    UPROPERTY()
    TObjectPtr<UCanvasPanel> OutgoingPage;

    UPROPERTY()
    TObjectPtr<UMaterialInterface> MenuGlassMaterial;

    UPROPERTY()
    TObjectPtr<UComboBoxString> ResolutionCombo;

    UPROPERTY()
    TObjectPtr<UComboBoxString> WindowModeCombo;

    UPROPERTY()
    TObjectPtr<UComboBoxString> QualityCombo;

    TArray<FIntPoint> Resolutions;
    int32 DisplayedPage = INDEX_NONE;
    struct FMainRow
    {
        UImage* Glass = nullptr;
        UPereulkiCommandButton* Button = nullptr;
        float Hover = 0;
    };

    TArray<FMainRow> MainButtons;
    TWeakObjectPtr<UGameViewportClient> MenuViewport;
    FVector2D MenuExtent = FVector2D(2560, 1440);
    int32 PreviousPage = INDEX_NONE;
    double TransitionStarted = 0;
    bool bFrontMenu = false;
    bool bUpdateMenuLayout = true;
    float ProgressValue = 0;
    bool bRefreshRequested = true;

    APereulkiController* StreetController() const;
    UTextBlock* MakeText(const FString& Value, int32 Size, FLinearColor Colour, bool bBold = false);
    UVerticalBox* MakeCard(UCanvasPanel& Parent, FVector2D Anchor, FVector2D Alignment, FVector2D Position,
        float Width, FLinearColor Colour, bool bBlur = false);
    void AddText(UVerticalBox& Box, const FString& Value, int32 Size, FLinearColor Colour, bool bBold = false);
    void AddButton(UVerticalBox& Box, const FString& Label, FName Action, bool bPrimary = false);
    void BuildHud();
    void UpdateHud(float DeltaSeconds);
    void BuildMenu();
    void BuildFrontMenu();
    void BuildFrontTab(EPereulkiPage Page);
    void UpdateMenu(const FGeometry& Geometry, float DeltaSeconds);
    void UpdateFrontLayout(FVector2D Extent);
    void DiscardOutgoingPage();
    void RestoreStreetRendering();
    UTextBlock* MakeMenuText(const TCHAR* Value, float PixelSize, FLinearColor Colour, bool bHandwritten);
    void BuildEmployment();
    void BuildSettings(UVerticalBox& Box);

    UFUNCTION()
    void MusicChanged(float Value);

    UFUNCTION()
    void EffectsChanged(float Value);

    UFUNCTION()
    void SensitivityChanged(float Value);

    UFUNCTION()
    void QualityChanged(FString Value, ESelectInfo::Type Source);

    UFUNCTION()
    void WindowModeChanged(FString Value, ESelectInfo::Type Source);

    UFUNCTION()
    void ResolutionChanged(FString Value, ESelectInfo::Type Source);
};
