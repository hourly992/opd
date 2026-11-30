#include "PereulkiEditorProbe.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"

#if WITH_EDITOR
#include "Interfaces/Interface_CollisionDataProvider.h"
#include "MeshDescription.h"
#include "PhysicsEngine/BodySetup.h"
#include "StaticMeshCompiler.h"
#include "UObject/MetaData.h"
#include "UObject/Package.h"
#endif

#if WITH_EDITOR
namespace
{
    void ReverseTriangleTopology(FMeshDescription& Mesh)
    {
        const int32 Channels = Mesh.GetNumUVElementChannels();
        for (const FTriangleID Triangle : Mesh.Triangles().GetElementIDs())
        {
            // ReverseTriangleFacing swaps corners 0 and 1 without updating their UV-element IDs.
            // Swapping the corresponding IDs keeps both UV attribute representations in agreement.
            for (int32 Channel = 0; Channel < Channels; ++Channel)
            {
                TArrayView<FUVID> UV = Mesh.GetTriangleUVIndices(Triangle, Channel);
                Swap(UV[0], UV[1]);
            }
            Mesh.ReverseTriangleFacing(Triangle);
        }
    }
}
#endif

FString UPereulkiEditorProbe::InspectStaticCollision(UStaticMesh* Mesh)
{
#if WITH_EDITOR
    if (!Mesh)
    {
        return TEXT("missing-mesh");
    }
    UStaticMesh* Meshes[] = { Mesh };
    FStaticMeshCompilingManager::Get().FinishCompilation(Meshes);
    UBodySetup* Setup = Mesh->GetBodySetup();
    if (!Setup)
    {
        return TEXT("missing-body-setup");
    }
    if (!Mesh->HasValidRenderData(false))
    {
        return TEXT("missing-render-data");
    }
    FTriMeshCollisionData Selected;
    FTriMeshCollisionData Full;
    const bool bSelected = Mesh->GetPhysicsTriMeshData(&Selected, false);
    const bool bFull = Mesh->GetPhysicsTriMeshData(&Full, true);
    return FString::Printf(TEXT("%s flag=%d collideAll=%d doubleSided=%d neverCook=%d created=%d failed=%d ")
        TEXT("cookedTriMeshes=%d simpleShapes=%d selected=%d:%d all=%d:%d extent=%s"),
        *Mesh->GetPathName(), static_cast<int32>(Setup->GetCollisionTraceFlag()), Setup->bMeshCollideAll,
        Setup->bDoubleSidedGeometry, Setup->bNeverNeedsCookedCollisionData, Setup->bCreatedPhysicsMeshes,
        Setup->bFailedToCreatePhysicsMeshes, Setup->TriMeshGeometries.Num(), Setup->AggGeom.GetElementCount(),
        bSelected, Selected.Indices.Num(), bFull, Full.Indices.Num(), *Mesh->GetBounds().BoxExtent.ToString());
#else
    return TEXT("editor-required");
#endif
}

FString UPereulkiEditorProbe::ReverseStaticMeshFacing(UStaticMesh* Mesh,
    const TArray<UStaticMeshComponent*>& Components)
{
#if WITH_EDITOR
    if (!Mesh)
    {
        return TEXT("missing-mesh");
    }
    const TCHAR* Key = TEXT("PereulkiUnityWinding");
    FMetaData& MetaData = Mesh->GetOutermost()->GetMetaData();
    if (MetaData.GetValue(Mesh, Key) == TEXT("UE58"))
    {
        return TEXT("already-reversed");
    }
    UStaticMesh* Meshes[] = { Mesh };
    FStaticMeshCompilingManager::Get().FinishCompilation(Meshes);
    UStaticMesh::FCommitMeshDescriptionParams CommitParams;
    CommitParams.bUseHashAsGuid = true;
    int32 Lods = 0;
    int64 Polygons = 0;
    Mesh->Modify();
    for (int32 Lod = 0; Lod < Mesh->GetNumSourceModels(); ++Lod)
    {
        FMeshDescription* Description = Mesh->GetMeshDescription(Lod);
        if (Description && Description->Polygons().Num() != 0)
        {
            Polygons += Description->Polygons().Num();
            ReverseTriangleTopology(*Description);
            Mesh->CommitMeshDescription(Lod, CommitParams);
            ++Lods;
        }
    }
    bool bHiRes = false;
    if (FMeshDescription* Description = Mesh->GetHiResMeshDescription())
    {
        if (Description->Polygons().Num() != 0)
        {
            Polygons += Description->Polygons().Num();
            ReverseTriangleTopology(*Description);
            Mesh->CommitHiResMeshDescription(CommitParams);
            bHiRes = true;
        }
    }
    if (Polygons == 0)
    {
        return TEXT("missing-authored-polygons");
    }

    Mesh->PostEditChange();
    FStaticMeshCompilingManager::Get().FinishCompilation(Meshes);
    UBodySetup* Setup = Mesh->GetBodySetup();
    int32 PhysicsShapes = 0;
    if (Setup && Setup->GetCollisionTraceFlag() == CTF_UseComplexAsSimple)
    {
        Setup->InvalidatePhysicsData();
        Setup->CreatePhysicsMeshes();
        PhysicsShapes = Setup->TriMeshGeometries.Num();
    }
    for (UStaticMeshComponent* Component : Components)
    {
        if (Component && Component->GetStaticMesh() == Mesh && Component->IsRegistered())
        {
            Component->RecreatePhysicsState();
        }
    }
    MetaData.SetValue(Mesh, Key, TEXT("UE58"));
    Mesh->MarkPackageDirty();
    return FString::Printf(TEXT("reversed lods=%d polygons=%lld hiRes=%d physicsShapes=%d"),
        Lods, Polygons, bHiRes, PhysicsShapes);
#else
    return TEXT("editor-required");
#endif
}

FString UPereulkiEditorProbe::RecookStaticCollision(UStaticMesh* Mesh,
    const TArray<UStaticMeshComponent*>& Components, const bool bCollideAllSections, const bool bDoubleSided)
{
#if WITH_EDITOR
    if (!Mesh)
    {
        return TEXT("missing-mesh");
    }
    UStaticMesh* Meshes[] = { Mesh };
    FStaticMeshCompilingManager::Get().FinishCompilation(Meshes);
    UBodySetup* Setup = Mesh->GetBodySetup();
    if (!Setup)
    {
        return TEXT("missing-body-setup");
    }
    Setup->Modify();
    Setup->bNeverNeedsCookedCollisionData = false;
    Setup->bMeshCollideAll = bCollideAllSections;
    Setup->bDoubleSidedGeometry = bDoubleSided;
    Setup->InvalidatePhysicsData();
    Setup->CreatePhysicsMeshes();
    Mesh->MarkPackageDirty();
    for (UStaticMeshComponent* Component : Components)
    {
        if (Component && Component->GetStaticMesh() == Mesh && Component->IsRegistered())
        {
            Component->RecreatePhysicsState();
        }
    }
    return InspectStaticCollision(Mesh);
#else
    return TEXT("editor-required");
#endif
}

