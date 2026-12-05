#include "PereulkiController.h"
#include "PereulkiCharacter.h"
#include "PereulkiEnvironment.h"
#include "PereulkiSessionSave.h"
#include "PereulkiSnowTrial.h"
#include "PereulkiWidget.h"
#include "Camera/PlayerCameraManager.h"
#include "Components/CapsuleComponent.h"
#include "DynamicRHI.h"
#include "Engine/Texture2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "HAL/PlatformMisc.h"
#include "HAL/PlatformTime.h"
#include "Kismet/GameplayStatics.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "RHI.h"
#include "UnrealClient.h"

namespace
{
    double Average(const TArray<double>& Samples)
    {
        double Total = 0;
        for (const double Point : Samples)
        {
            Total += Point;
        }
        return Samples.IsEmpty() ? 0 : Total / Samples.Num();
    }

    TArray<UTexture2D*> SnowCaptureTextures()
    {
        TArray<UTexture2D*> Textures;
        for (const TCHAR* Snow : {TEXT("snow_02"), TEXT("snow_01")})
        {
            for (const TCHAR* Channel : {TEXT("Color"), TEXT("NormalDX"), TEXT("Roughness")})
            {
                const FString Name = FString::Printf(TEXT("T_%s_%s"), Snow, Channel);
                const FString Path = TEXT("/Game/Pereulki/Courtyard5/Winter/Ground/Supplied/Textures/") +
                    Name + TEXT(".") + Name;
                Textures.Add(LoadObject<UTexture2D>(nullptr, *Path));
            }
        }
        return Textures;
    }

    bool SnowTexturesReady()
    {
        for (const UTexture2D* Texture : SnowCaptureTextures())
        {
            if (!Texture || Texture->GetSizeX() < 2048 || Texture->GetNumResidentMips() < Texture->GetNumMips())
            {
                return false;
            }
        }
        return true;
    }
}

void APereulkiController::BeginVisualVerification()
{
#if !UE_BUILD_SHIPPING
    APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn());
    APereulkiEnvironment* Environment = FindEnvironment();
    if (!StreetPawn || !Environment || !bHaveArrival || GUsingNullRHI)
    {
        UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA requires a loaded street, native pawn, and real RHI"));
        FinishVisualVerification(false);
        return;
    }
    VisualDirectory = FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir() / TEXT("VisualQA"));
    FParse::Value(FCommandLine::Get(), TEXT("PereulkiVisualDir="), VisualDirectory);
    FParse::Value(FCommandLine::Get(), TEXT("PereulkiShotWarmup="), VisualWarmup);
    FParse::Value(FCommandLine::Get(), TEXT("PereulkiShotSample="), VisualSample);
    VisualWarmup = FMath::Clamp(VisualWarmup, 2.0f, 90.0f);
    VisualSample = FMath::Clamp(VisualSample, 2.0f, 30.0f);
    if (!IFileManager::Get().DirectoryExists(*VisualDirectory) &&
        !IFileManager::Get().MakeDirectory(*VisualDirectory, true))
    {
        FinishVisualVerification(false);
        return;
    }
    for (const TCHAR* Name : { TEXT("r.VSync"), TEXT("t.MaxFPS") })
    {
        if (IConsoleVariable* Variable = IConsoleManager::Get().FindConsoleVariable(Name))
        {
            Variable->Set(0, ECVF_SetByCode);
        }
    }
    VisualCsv = TEXT("view,hour,res_x,res_y,sample_frames,avg_fps,mean_frame_ms,p95_frame_ms,mean_gpu_ms\n");
    StartSession(INDEX_NONE, nullptr);
    Environment->bClockPaused = true;
    StreetPawn->GetCharacterMovement()->DisableMovement();
    const FVector Start = Arrival.GetLocation();
    const FRotator StartView = Arrival.Rotator();
    bVerifySnowTrial = FParse::Param(FCommandLine::Get(), TEXT("PereulkiSnowTrialQA"));
    if (bVerifySnowTrial)
    {
        if (!EnsureSnowTrial() || !SnowTrial->HasLooseSnow())
        {
            FinishVisualVerification(false);
            return;
        }
        const FVector Camera(1370, 1215, 116);
        const FRotator View(-29, -104, 0);
        VisualShots = {
            {TEXT("01_before"), Camera, View, 13.f},
            {TEXT("02_during"), Camera, View, 13.f},
            {TEXT("03_after"), Camera, View, 13.f},
        };
        NextVisualShot();
        return;
    }
    bVerifyMenu = FParse::Param(FCommandLine::Get(), TEXT("PereulkiMenuQA"));
    if (bVerifyMenu)
    {
        using Page = EPereulkiPage;
        const FString FontDirectory = FPaths::ProjectContentDir() / TEXT("Pereulki/Data/Menu");
        if (!Interface || !FPaths::FileExists(FontDirectory / TEXT("Caveat-Bold.ttf")) ||
            !FPaths::FileExists(FontDirectory / TEXT("PTSans.ttf")) ||
            !FPaths::FileExists(FontDirectory / TEXT("PTSerif-Regular.ttf")) ||
            !FPaths::FileExists(FontDirectory / TEXT("PTSerif-Bold.ttf")) ||
            !FPaths::FileExists(FontDirectory / TEXT("EmploymentDesk.png")) ||
            !LoadObject<UTexture2D>(nullptr, TEXT("/Game/Pereulki/Gameplay/T_WinterMenu.T_WinterMenu")))
        {
            UE_LOG(LogTemp, Error, TEXT("PEREULKI_MENU_QA missing a font or the winter background"));
            FinishVisualVerification(false);
            return;
        }
        const bool bSeedSlots = FParse::Param(FCommandLine::Get(), TEXT("PereulkiMenuQASeed"));
        if (bSeedSlots)
        {
            FString IsolatedUserDirectory;
            if (!FParse::Value(FCommandLine::Get(), TEXT("UserDir="), IsolatedUserDirectory) ||
                IsolatedUserDirectory.IsEmpty())
            {
                UE_LOG(LogTemp, Error, TEXT("PEREULKI_MENU_QA seeding requires an isolated -UserDir"));
                FinishVisualVerification(false);
                return;
            }
            for (const int32 Slot : {1, 2})
            {
                if (!UGameplayStatics::DoesSaveGameExist(SlotName(Slot), 0) &&
                    !UGameplayStatics::SaveGameToSlot(MakeSaveRecord(), SlotName(Slot), 0))
                {
                    UE_LOG(LogTemp, Error, TEXT("PEREULKI_MENU_QA could not seed the save card"));
                    FinishVisualVerification(false);
                    return;
                }
            }
        }
        VisualShots = {
            { TEXT("01_main_menu"), Start, StartView, 13.0f, true },
            { TEXT("02_continue_transition"), Start, StartView, 13.0f, true, false, TEXT("Continue"), Page::ContinueSlots, 0.23f },
            { TEXT("03_continue_slots"), Start, StartView, 13.0f, true, false, NAME_None, Page::ContinueSlots },
            { TEXT("04_return_from_slots"), Start, StartView, 13.0f, true, false, TEXT("Back"), Page::Main },
            { TEXT("05_settings_transition"), Start, StartView, 13.0f, true, false, TEXT("Settings"), Page::Settings, 0.23f },
            { TEXT("06_settings"), Start, StartView, 13.0f, true, false, NAME_None, Page::Settings },
            { TEXT("07_return_from_settings"), Start, StartView, 13.0f, true, false, TEXT("Back"), Page::Main },
            { TEXT("08_new_game"), Start, StartView, 13.0f, true, false, TEXT("New"), Page::Employment },
            { TEXT("09_pen_lift"), Start, StartView, 13.0f, true, false, NAME_None, Page::Employment,
                0.0f, {.87, .69}, false, .17f },
            { TEXT("10_signed_application"), Start, StartView, 13.0f, true, false, NAME_None, Page::Employment,
                0.0f, {.87, .69}, true },
        };
        if (bSeedSlots)
        {
            VisualShots.Append({
                { TEXT("11_overwrite_confirm"), Start, StartView, 13.0f, true, false, TEXT("Slot2"), Page::OverwriteConfirm },
                { TEXT("12_cancel_overwrite"), Start, StartView, 13.0f, true, false, TEXT("Back"), Page::Employment },
                { TEXT("13_confirm_again"), Start, StartView, 13.0f, true, false, TEXT("Slot2"), Page::OverwriteConfirm },
                { TEXT("14_selected_existing_slot"), Start, StartView, 13.0f, true, false, TEXT("Overwrite"), Page::Employment },
            });
        }
        VisualShots.Add({ TEXT("15_cleared_application"), Start, StartView, 13.0f, true, false,
            TEXT("ClearSignature"), Page::Employment });
        if (bSeedSlots)
        {
            VisualShots.Add({ TEXT("16_started_shift"), Start, StartView, 13.0f, false, true, TEXT("Sign"), Page::Gameplay });
        }
        else
        {
            VisualShots.Add({ TEXT("16_return_from_new_game"), Start, StartView, 13.0f, true, false, TEXT("Back"), Page::Main });
        }
        NextVisualShot();
        return;
    }

    // Unity StreetCourtVarietyAsphalt's southwest Court 7 drive, projected to
    // the authored ground by a real trace after Unity→Unreal axis conversion.
    const FCollisionQueryParams Query(SCENE_QUERY_STAT(PereulkiVisualCourt), true, StreetPawn);
    const FVector CourtPlanar(1004, 3979, 1200);
    FHitResult Ground;
    const bool bCourtAvailable = GetWorld()->LineTraceSingleByChannel(
        Ground, CourtPlanar, CourtPlanar - FVector(0, 0, 2600), ECC_WorldStatic, Query);
    const FVector Court = bCourtAvailable ? Ground.ImpactPoint +
        FVector(0, 0, StreetPawn->GetCapsuleComponent()->GetScaledCapsuleHalfHeight()) :
        FVector(1004, 3979, Start.Z);
    if (!bCourtAvailable)
    {
        UE_LOG(LogTemp, Warning, TEXT("PEREULKI_VISUAL_QA no collider under the Court 7 camera reference"));
    }
    const FRotator CourtView = FVector(0.17, 1.0, -0.05).Rotation();
    VisualShots = {
        { TEXT("01_main_menu"), Start, StartView, 16.8f, true },
        { TEXT("02_bus_stop_day"), Start, StartView, 13.0f },
        { TEXT("03_court7_day"), Court, CourtView, 13.0f },
        { TEXT("04_court7_dusk"), Court, CourtView, 18.7f },
        { TEXT("05_court7_night"), Court, CourtView, 23.0f },
        { TEXT("06_bus_stop_night"), Start, StartView, 23.0f },
        { TEXT("07_cleanup_hud"), Start, StartView, 16.8f, false, true }
    };
    const bool bCurbSnow = FParse::Param(FCommandLine::Get(), TEXT("PereulkiCourtyard5CurbSnowQA"));
    const bool bStreetSnow = FParse::Param(FCommandLine::Get(), TEXT("PereulkiStreetSnowQA"));
    if ((bCurbSnow || bStreetSnow) && FParse::Param(FCommandLine::Get(), TEXT("PereulkiCurbSnowSharpQA")))
    {
        for (const TCHAR* Name : {TEXT("r.ScreenPercentage"), TEXT("r.SecondaryScreenPercentage.GameViewport")})
        {
            if (IConsoleVariable* Variable = IConsoleManager::Get().FindConsoleVariable(Name))
            {
                Variable->Set(100.0f, ECVF_SetByCode);
            }
        }
        if (IConsoleVariable* DynamicRes = IConsoleManager::Get().FindConsoleVariable(TEXT("r.DynamicRes.OperationMode")))
        {
            DynamicRes->Set(0, ECVF_SetByCode);
        }
        const TArray<UTexture2D*> Textures = SnowCaptureTextures();
        for (UTexture2D* Texture : Textures)
        {
            if (!Texture)
            {
                UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA missing supplied curb snow texture"));
                FinishVisualVerification(false);
                return;
            }
            Texture->SetForceMipLevelsToBeResident(300.0f);
        }
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_VISUAL_QA native scale=100%%, dynamic resolution disabled, %d 2K surface maps requested"), Textures.Num());
        if (FParse::Param(FCommandLine::Get(), TEXT("PereulkiCurbSnowBefore")))
        {
            int32 Hidden = 0;
            for (TActorIterator<AActor> Actor(GetWorld()); Actor; ++Actor)
            {
                if (Actor->ActorHasTag(TEXT("Pereulki.Courtyard5.CurbSnow")))
                {
                    Actor->SetActorHiddenInGame(true);
                    ++Hidden;
                }
            }
            if (Hidden != 1)
            {
                UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA baseline requires one snow overlay, found %d"), Hidden);
                FinishVisualVerification(false);
                return;
            }
        }
    }
    if (bStreetSnow)
    {
        FString FileName;
        TArray<FString> Lines;
        if (!FParse::Value(FCommandLine::Get(), TEXT("PereulkiVisualViews="), FileName) ||
            !FFileHelper::LoadFileToStringArray(Lines, *FileName) || Lines.IsEmpty() || Lines.Num() > 12)
        {
            UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA cannot read street snow views"));
            FinishVisualVerification(false);
            return;
        }
        VisualShots.Reset();
        for (const FString& Line : Lines)
        {
            TArray<FString> Fields;
            Line.ParseIntoArrayWS(Fields);
            if (Fields.Num() != 7 || FPaths::MakeValidFileName(Fields[0]) != Fields[0] ||
                !Fields[1].IsNumeric() || !Fields[2].IsNumeric() || !Fields[3].IsNumeric() ||
                !Fields[4].IsNumeric() || !Fields[5].IsNumeric() || !Fields[6].IsNumeric())
            {
                UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA invalid shot row: %s"), *Line);
                FinishVisualVerification(false);
                return;
            }
            const FVector Position(FCString::Atod(*Fields[1]), FCString::Atod(*Fields[2]), FCString::Atod(*Fields[3]));
            const FRotator Rotation(FCString::Atod(*Fields[4]), FCString::Atod(*Fields[5]), 0.0);
            VisualShots.Add({Fields[0], Position, Rotation, FCString::Atof(*Fields[6])});
        }
    }
    else if (bCurbSnow || FParse::Param(FCommandLine::Get(), TEXT("PereulkiCourtyard5QA")))
    {
        VisualShots.Reset();
        const auto AddCourtyardView = [this, &Query](const TCHAR* Name, const FVector2D& Position,
            const FVector& Target, const float Hour, const double EyeHeight = 162.0)
        {
            const FVector Top(Position.X, Position.Y, 1600);
            FHitResult Floor;
            if (!GetWorld()->LineTraceSingleByChannel(Floor, Top, Top - FVector(0, 0, 2600),
                ECC_WorldStatic, Query) || Floor.ImpactPoint.Z > 300)
            {
                UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA invalid House 5 floor at %s"), Name);
                return;
            }
            const FVector PositionOnFloor = Floor.ImpactPoint + FVector(0, 0, EyeHeight - 72);
            const FVector Eye = PositionOnFloor + FVector(0, 0, 72);
            VisualShots.Add({ Name, PositionOnFloor, (Target - Eye).Rotation(), Hour });
        };
        if (bCurbSnow)
        {
            AddCourtyardView(TEXT("01_curb_joint"), FVector2D(2825, 3340), FVector(2680, 3320, 17), 13.0f, 118.0);
            AddCourtyardView(TEXT("02_curb_along"), FVector2D(2810, 3495), FVector(2694, 3225, 15), 13.0f, 116.0);
            AddCourtyardView(TEXT("03_courtyard"), FVector2D(3200, 3650), FVector(580, 1200, 420), 13.0f);
            AddCourtyardView(TEXT("04_island_curb"), FVector2D(2890, 3330), FVector(3012, 3210, 22), 13.0f, 116.0);
        }
        else
        {
            AddCourtyardView(TEXT("01_house5_entry"), FVector2D(1400, -2975), FVector(950, -1900, 410), 13.0f);
            AddCourtyardView(TEXT("02_house5_drive"), FVector2D(1900, -4140), FVector(1550, -965, 525), 13.0f);
            AddCourtyardView(TEXT("03_house5_yard"), FVector2D(3200, 3650), FVector(580, 1200, 420), 13.0f);
            AddCourtyardView(TEXT("04_house5_afternoon"), FVector2D(1400, -2975), FVector(950, -1900, 410), 16.8f);
            AddCourtyardView(TEXT("05_house5_night"), FVector2D(1400, -2975), FVector(950, -1900, 410), 23.0f);
        }
        if (VisualShots.Num() != (bCurbSnow ? 4 : 5))
        {
            FinishVisualVerification(false);
            return;
        }
    }
    NextVisualShot();
#endif
}

void APereulkiController::NextVisualShot()
{
    PendingScreenshot.Reset();
    ++VisualIndex;
    if (!VisualShots.IsValidIndex(VisualIndex))
    {
        FinishVisualVerification(true);
        return;
    }
    const FVisualShot& Shot = VisualShots[VisualIndex];
#if !UE_BUILD_SHIPPING
    if (bVerifySnowTrial && VisualIndex == 2 && !SnowTrial->VerifyCompletion())
    {
        FinishVisualVerification(false);
        return;
    }
#endif
    if (!bVerifyMenu || VisualIndex == 0)
    {
        SetPage(Shot.bMainMenu ? EPereulkiPage::Main : EPereulkiPage::Gameplay);
    }
    else if (!Shot.MenuCommand.IsNone())
    {
        if (Shot.MenuCommand == TEXT("Sign"))
        {
            Interface->SetEmploymentPreview(TOptional<FVector2D>(), true);
        }
        Interface->RunCommand(Shot.MenuCommand);
    }
    if (bVerifyMenu && Page != Shot.ExpectedMenuPage)
    {
        UE_LOG(LogTemp, Error, TEXT("PEREULKI_MENU_QA command did not open expected page for %s"), *Shot.Name);
        FinishVisualVerification(false);
        return;
    }
    if (bVerifyMenu && Page == EPereulkiPage::Employment)
    {
        Interface->SetEmploymentPreview(TOptional<FVector2D>(Shot.EmploymentPointer), Shot.bDrawSignature);
        const bool bCheckSignature = Shot.bDrawSignature || Shot.Name == TEXT("12_cancel_overwrite") ||
            Shot.Name == TEXT("14_selected_existing_slot") || Shot.MenuCommand == TEXT("ClearSignature");
        if ((bCheckSignature && Interface->HasSignature() == (Shot.MenuCommand == TEXT("ClearSignature"))) ||
            (Shot.Name == TEXT("14_selected_existing_slot") && (EmploymentSlot != 1 || !ReadSlot(1))))
        {
            UE_LOG(LogTemp, Error, TEXT("PEREULKI_MENU_QA invalid signature or save slot state for %s"), *Shot.Name);
            FinishVisualVerification(false);
            return;
        }
        if (bCheckSignature)
        {
            UE_LOG(LogTemp, Display, TEXT("PEREULKI_MENU_QA signature and slot state verified for %s"), *Shot.Name);
        }
    }
    if (bVerifyMenu && Shot.MenuCommand == TEXT("Sign"))
    {
        if (ActiveSlot != 1 || !ReadSlot(1))
        {
            UE_LOG(LogTemp, Error, TEXT("PEREULKI_MENU_QA signing did not start the selected slot"));
            FinishVisualVerification(false);
            return;
        }
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_MENU_QA signed shift started on the selected slot"));
    }
    if (Interface)
    {
        Interface->SetVisibility((Shot.bMainMenu || Shot.bShowHud) ? ESlateVisibility::SelfHitTestInvisible : ESlateVisibility::Collapsed);
    }
    if (APereulkiEnvironment* Environment = FindEnvironment())
    {
        Environment->SetHour(Shot.Hour);
    }
    if (APereulkiCharacter* StreetPawn = Cast<APereulkiCharacter>(GetPawn()))
    {
        StreetPawn->SetActorLocationAndRotation(Shot.Position, FRotator(0, Shot.Rotation.Yaw, 0), false,
            nullptr, ETeleportType::TeleportPhysics);
        StreetPawn->ResetViewMotion();
    }
    SetControlRotation(Shot.Rotation);
    if (PlayerCameraManager)
    {
        PlayerCameraManager->UpdateCamera(0);
    }
    FrameSamples.Reset();
    GpuSamples.Reset();
    VisualPhaseStarted = PreviousFrame = FPlatformTime::Seconds();
    UE_LOG(LogTemp, Display, TEXT("PEREULKI_VISUAL_QA START %s hour=%.2f position=%s"),
        *Shot.Name, Shot.Hour, *Shot.Position.ToString());
}

void APereulkiController::TickVisualVerification()
{
    if (!VisualShots.IsValidIndex(VisualIndex))
    {
        return;
    }
    const double Now = FPlatformTime::Seconds();
    const double FrameMs = (Now - PreviousFrame) * 1000;
    PreviousFrame = Now;
    const double Elapsed = Now - VisualPhaseStarted;
    if (!PendingScreenshot.IsEmpty())
    {
        if (!FScreenshotRequest::IsScreenshotRequested() && IFileManager::Get().FileSize(*PendingScreenshot) > 0)
        {
            UE_LOG(LogTemp, Display, TEXT("PEREULKI_VISUAL_QA SAVED %s"), *PendingScreenshot);
            NextVisualShot();
        }
        else if (Elapsed > VisualWarmup + VisualSample + 15.0)
        {
            UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA screenshot was not written: %s"), *PendingScreenshot);
            FinishVisualVerification(false);
        }
        return;
    }
    const FVisualShot& Shot = VisualShots[VisualIndex];
    const bool bPenMotion = Shot.CaptureDuringPenMotion > 0.0f;
    if (bPenMotion || Shot.CaptureDuringTransition > 0.0f)
    {
        if (Elapsed >= (bPenMotion ? Shot.CaptureDuringPenMotion : Shot.CaptureDuringTransition))
        {
            const float PenProgress = Interface->GetPenLift();
            if (bPenMotion ? (PenProgress <= .04f || PenProgress >= .96f) : !Interface->IsMenuAnimating())
            {
                UE_LOG(LogTemp, Error, TEXT("PEREULKI_MENU_QA motion was not active at %.3f s for %s"),
                    Elapsed, *Shot.Name);
                FinishVisualVerification(false);
                return;
            }
            UE_LOG(LogTemp, Display, TEXT("PEREULKI_MENU_QA motion active at %.3f s for %s"), Elapsed, *Shot.Name);
            PendingScreenshot = VisualDirectory / (Shot.Name + TEXT(".png"));
            IFileManager::Get().Delete(*PendingScreenshot, false, true);
            FScreenshotRequest::RequestScreenshot(PendingScreenshot, true, false);
        }
        return;
    }
    if (Elapsed < VisualWarmup)
    {
        return;
    }
    FrameSamples.Add(FrameMs);
    const uint32 Cycles = RHIGetGPUFrameCycles();
    if (Cycles > 0)
    {
        GpuSamples.Add(FPlatformTime::ToMilliseconds(Cycles));
    }
    if (Elapsed < VisualWarmup + VisualSample || FrameSamples.Num() < 3)
    {
        return;
    }
    if (FParse::Param(FCommandLine::Get(), TEXT("PereulkiCurbSnowSharpQA")))
    {
        if (!SnowTexturesReady())
        {
            if (Elapsed > VisualWarmup + VisualSample + 30.0)
            {
                UE_LOG(LogTemp, Error, TEXT("PEREULKI_VISUAL_QA full curb snow texture mips did not become resident"));
                FinishVisualVerification(false);
            }
            return;
        }
        UE_LOG(LogTemp, Display, TEXT("PEREULKI_VISUAL_QA supplied surface textures fully resident for %s"),
            *VisualShots[VisualIndex].Name);
    }
#if !UE_BUILD_SHIPPING
    if (bVerifySnowTrial && VisualIndex == 1)
    {
        FVector Eye;
        FRotator View;
        GetPlayerViewPoint(Eye, View);
        if (!SnowTrial->VerifyStroke(Eye))
        {
            FinishVisualVerification(false);
            return;
        }
    }
#endif

    FrameSamples.Sort();
    const double Mean = Average(FrameSamples);
    const int32 P95 = FMath::Clamp(FMath::CeilToInt(FrameSamples.Num() * 0.95) - 1, 0, FrameSamples.Num() - 1);
    int32 Width = 0;
    int32 Height = 0;
    GetViewportSize(Width, Height);
    VisualCsv += FString::Printf(TEXT("%s,%.2f,%d,%d,%d,%.2f,%.2f,%.2f,%.2f\n"), *Shot.Name, Shot.Hour,
        Width, Height, FrameSamples.Num(), Mean > 0 ? 1000.0 / Mean : 0, Mean, FrameSamples[P95], Average(GpuSamples));
    PendingScreenshot = VisualDirectory / (Shot.Name + TEXT(".png"));
    IFileManager::Get().Delete(*PendingScreenshot, false, true);
    FScreenshotRequest::RequestScreenshot(PendingScreenshot, Shot.bMainMenu || Shot.bShowHud, false);
}

void APereulkiController::FinishVisualVerification(const bool bSuccess)
{
    bool bWritten = false;
    if (!VisualDirectory.IsEmpty() && !VisualCsv.IsEmpty())
    {
        bWritten = FFileHelper::SaveStringToFile(VisualCsv, *(VisualDirectory / TEXT("frame_times.csv")));
    }
    UE_LOG(LogTemp, Display, TEXT("PEREULKI_VISUAL_QA %s samples=%d"),
        bSuccess && bWritten ? TEXT("PASS") : TEXT("FAIL"), VisualShots.Num());
    VisualIndex = INDEX_NONE;
    FPlatformMisc::RequestExitWithStatus(false, bSuccess && bWritten ? 0 : 2, TEXT("PereulkiVisualVerification"));
}
