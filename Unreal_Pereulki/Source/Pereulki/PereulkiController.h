#pragma once

#include "CoreMinimal.h"
#include "GameFramework/PlayerController.h"
#include "PereulkiController.generated.h"

class APereulkiCharacter;
class APereulkiEnvironment;
class APereulkiSnowTrial;
class AStaticMeshActor;
class UAudioComponent;
class UPereulkiSessionSave;
class UPereulkiWidget;
class USoundBase;
class UStaticMesh;

enum class EPereulkiPage : uint8
{
    Gameplay, Main, ContinueSlots, Employment, Pause, Settings, Summary, OverwriteConfirm
};

struct FPereulkiSaveCard
{
    FString Subtitle;
    bool bOccupied = false;
    bool bReadable = false;
};

UCLASS()
class PEREULKI_API APereulkiController : public APlayerController
{
    GENERATED_BODY()

public:
    static constexpr int32 SlotCount = 3;
    static constexpr int32 BagCapacity = 4;

    APereulkiController();
    virtual void BeginPlay() override;
    virtual void OnPossess(APawn* InPawn) override;
    virtual void PlayerTick(float DeltaSeconds) override;

    EPereulkiPage GetPage() const { return Page; }
    void ExecuteCommand(FName Action);
    FPereulkiSaveCard GetSaveCard(int32 Slot) const;
    int32 GetEmploymentSlot() const { return EmploymentSlot; }
    int32 GetOverwriteSlot() const { return OverwriteSlot; }
    int32 GetCollectedCount() const { return CollectedIds.Num(); }
    int32 GetLitterCount() const { return Litter.Num(); }
    int32 GetBagItems() const { return BagItems; }
    int32 GetBagsPlaced() const { return PlacedBagTransforms.Num(); }
    int32 GetReward() const { return Reward; }
    bool IsComplete() const { return bComplete; }
    FText GetPickupPrompt() const;
    FText GetSnowTrialToolText() const;
    FText GetNotice() const { return Notice; }
    float GetHour() const;
    float GetMusicVolume() const { return MusicVolume; }
    float GetEffectsVolume() const { return EffectsVolume; }
    float GetMouseSensitivity() const { return MouseSensitivity; }
    void SetMusicVolume(float Value);
    void SetEffectsVolume(float Value);
    void SetMouseSensitivity(float Value);
    void PlayHover() const;

private:
    struct FLitter
    {
        TWeakObjectPtr<AActor> Actor;
        FTransform Original;
        FString Id;
        FString Title;
        bool bAvailable = true;
    };

    UPROPERTY()
    TObjectPtr<UPereulkiWidget> Interface;

    UPROPERTY()
    TObjectPtr<UAudioComponent> MenuMusic;

    UPROPERTY()
    TObjectPtr<USoundBase> PickupSound;

    UPROPERTY()
    TObjectPtr<USoundBase> BagSound;

    UPROPERTY()
    TObjectPtr<USoundBase> ClickSound;

    UPROPERTY()
    TObjectPtr<USoundBase> HoverSound;

    UPROPERTY()
    TObjectPtr<USoundBase> EnterSound;

    UPROPERTY()
    TObjectPtr<UStaticMesh> EmptyBagMesh;

    UPROPERTY()
    TObjectPtr<UStaticMesh> HalfBagMesh;

    UPROPERTY()
    TObjectPtr<UStaticMesh> FullBagMesh;

    UPROPERTY()
    TObjectPtr<AStaticMeshActor> HeldBag;

    UPROPERTY()
    TObjectPtr<APereulkiSnowTrial> SnowTrial;

    UPROPERTY()
    TArray<TObjectPtr<AStaticMeshActor>> PlacedBagActors;

    TArray<FLitter> Litter;
    TArray<int32> PickupQueue;
    TSet<FString> CollectedIds;
    TArray<FTransform> PlacedBagTransforms;
    FTransform Arrival;
    FTransform FlightStart;
    FTransform DropStart;
    FTransform DropEnd;
    FText Notice;
    EPereulkiPage Page = EPereulkiPage::Main;
    EPereulkiPage SettingsReturn = EPereulkiPage::Main;
    int32 ActiveSlot = INDEX_NONE;
    int32 EmploymentSlot = INDEX_NONE;
    int32 OverwriteSlot = INDEX_NONE;
    int32 AimedItem = INDEX_NONE;
    int32 FlyingItem = INDEX_NONE;
    int32 BagItems = 0;
    int32 Reward = 0;
    float FlightAge = 0;
    float DropAge = 0;
    float FullAge = 0;
    float MusicVolume = 0.75f;
    float EffectsVolume = 1.0f;
    float MouseSensitivity = 1.0f;
    double BootHour = 16.8;
    bool bComplete = false;
    bool bSummaryDismissed = false;
    bool bDroppingBag = false;
    bool bSessionActive = false;
    bool bSaveRequested = false;
    bool bSaveThenMain = false;
    bool bHaveArrival = false;
    bool bSnowTrialAttempted = false;

    struct FVisualShot
    {
        FString Name;
        FVector Position;
        FRotator Rotation;
        float Hour = 0;
        bool bMainMenu = false;
        bool bShowHud = false;
        FName MenuCommand;
        EPereulkiPage ExpectedMenuPage = EPereulkiPage::Main;
        float CaptureDuringTransition = 0.0f;
        FVector2D EmploymentPointer = FVector2D(-1);
        bool bDrawSignature = false;
        float CaptureDuringPenMotion = 0.0f;
    };

    TArray<FVisualShot> VisualShots;
    TArray<double> FrameSamples;
    TArray<double> GpuSamples;
    FString VisualDirectory;
    FString VisualCsv;
    FString PendingScreenshot;
    double VisualPhaseStarted = 0;
    double PreviousFrame = 0;
    float VisualWarmup = 5;
    float VisualSample = 3;
    int32 VisualIndex = INDEX_NONE;
    bool bVerifyMenu = false;
    bool bVerifySnowTrial = false;

    void GatherLitter();
    int32 TraceLitter(float Reach) const;
    void SetAimedItem(int32 Index);
    void SetLitterVisible(FLitter& Item, bool bVisible);
    void TickShift(float DeltaSeconds);
    UStaticMesh* GetBagMesh(int32 Contents) const;
    void UpdateMovement();
    void EnterSnowTrial();
    bool EnsureSnowTrial();
    void UpdateSnowTrial(float DeltaSeconds);
    void UpdateBagPose();
    bool TryGetDropTransform(FTransform& Site) const;
    AStaticMeshActor* SpawnBag(const FTransform& Transform, bool bFull);
    void PlayCue(USoundBase* Cue, float Volume = 1.0f) const;
    APereulkiEnvironment* FindEnvironment() const;
    void SetPage(EPereulkiPage NewPage);
    void OpenEmployment();
    void SelectSlot(int32 Slot);
    void StartSession(int32 Slot, const UPereulkiSessionSave* Save);
    static FString SlotName(int32 Slot);
    int32 FindEmptySlot() const;
    bool CanSave() const;
    UPereulkiSessionSave* MakeSaveRecord();
    bool SaveSession();
    UPereulkiSessionSave* ReadSlot(int32 Slot) const;
    void SavePreferences() const;
    bool QueueAimedLitter();
    void RunGameplayVerification();
    void BeginVisualVerification();
    void NextVisualShot();
    void TickVisualVerification();
    void FinishVisualVerification(bool bSuccess);
};
