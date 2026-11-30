using UnrealBuildTool;

public class PereulkiTarget : TargetRules
{
    public PereulkiTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("Pereulki");
    }
}
