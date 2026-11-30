using UnrealBuildTool;

public class Pereulki : ModuleRules
{
    public Pereulki(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine", "InputCore", "UMG" });
        PrivateDependencyModuleNames.AddRange(new[] { "Json", "PhysicsCore", "ProceduralMeshComponent", "RHI", "Slate", "SlateCore" });
        if (Target.bBuildEditor)
        {
            PrivateDependencyModuleNames.Add("MeshDescription");
        }
    }
}
