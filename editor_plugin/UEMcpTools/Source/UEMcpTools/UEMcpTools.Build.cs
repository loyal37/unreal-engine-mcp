using UnrealBuildTool;

public class UEMcpTools : ModuleRules
{
	public UEMcpTools(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		if (Target.Platform == UnrealTargetPlatform.Win64 && Target.Version.MajorVersion == 5 && Target.Version.MinorVersion == 4)
		{
			PrivatePCHHeaderFile = "Private/UEMcpUE54PCH.h";
		}

		PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine" });
		PrivateDependencyModuleNames.AddRange(new[] { "UnrealEd", "BlueprintGraph", "AnimGraph", "Kismet", "Json" });
	}
}
