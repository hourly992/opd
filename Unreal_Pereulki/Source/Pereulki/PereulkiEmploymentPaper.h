#pragma once

#include "Components/Widget.h"
#include "PereulkiEmploymentPaper.generated.h"

class UTexture2D;

UCLASS()
class UPereulkiEmploymentPaper final : public UWidget
{
    GENERATED_BODY()

protected:
    virtual TSharedRef<SWidget> RebuildWidget() override;

private:
    UPROPERTY(Transient)
    TObjectPtr<UTexture2D> PaperTexture;
};
