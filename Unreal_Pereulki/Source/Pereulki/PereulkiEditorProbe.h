#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "PereulkiEditorProbe.generated.h"

class UStaticMesh;
class UStaticMeshComponent;

UCLASS()
class PEREULKI_API UPereulkiEditorProbe : public UBlueprintFunctionLibrary
{
    GENERATED_BODY()

public:
    UFUNCTION(BlueprintCallable, Category = "Street Migration", meta = (DevelopmentOnly))
    static FString InspectStaticCollision(UStaticMesh* Mesh);

    UFUNCTION(BlueprintCallable, Category = "Street Migration", meta = (DevelopmentOnly))
    static FString RecookStaticCollision(UStaticMesh* Mesh,
        const TArray<UStaticMeshComponent*>& Components, bool bCollideAllSections, bool bDoubleSided);

    UFUNCTION(BlueprintCallable, Category = "Street Migration", meta = (DevelopmentOnly))
    static FString ReverseStaticMeshFacing(UStaticMesh* Mesh, const TArray<UStaticMeshComponent*>& Components);
};
