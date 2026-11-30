#include "PereulkiController.h"
#include "PereulkiCharacter.h"
#include "PereulkiEnvironment.h"
#include "PereulkiWidget.h"
#include "Camera/PlayerCameraManager.h"
#include "Components/CapsuleComponent.h"
#include "DynamicRHI.h"
#include "Engine/World.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "HAL/PlatformMisc.h"
#include "HAL/PlatformTime.h"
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
    SetPage(Shot.bMainMenu ? EPereulkiPage::Main : EPereulkiPage::Gameplay);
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
    const FVisualShot& Shot = VisualShots[VisualIndex];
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
