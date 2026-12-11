#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "UEMcpBlueprintLibrary.generated.h"

class UBlueprint;

// Script functions of the Unreal Engine MCP server (Python: unreal.UEMcpBlueprintLibrary) for
// editing that the engine's Python API cannot do. Results are compact JSON strings with
// "success" and "errors". These operations never save packages.
UCLASS()
class UUEMcpBlueprintLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	// Removes the named nodes from one graph of Blueprint as one undo step. Names are the node
	// objects' names, as a T3D export of the graph shows them (for example "K2Node_CallFunction_12").
	// All or nothing: when a name is not in the graph, or names a node the editor does not let
	// users delete (function entry, Anim Graph result, ...), nothing is removed. GraphName empty =
	// "EventGraph". The Blueprint is marked structurally modified.
	// Returns {"success", "graph", "removed": [...], "missing": [...], "refused": [...], "errors": [...]}.
	UFUNCTION(BlueprintCallable, Category = "UE MCP|Blueprint")
	static FString RemoveGraphNodes(UBlueprint* Blueprint, const FString& GraphName, const TArray<FString>& NodeNames);

	// Lists node actions offered by Unreal for the specified graph.
	UFUNCTION(BlueprintCallable, Category = "UE MCP|Blueprint")
	static FString ListGraphActions(UBlueprint* Blueprint, const FString& GraphName, const FString& Query, int32 Limit);

	// Edits one graph as a transaction. The operations are supplied as a JSON array.
	UFUNCTION(BlueprintCallable, Category = "UE MCP|Blueprint")
	static FString EditGraph(UBlueprint* Blueprint, const FString& GraphName, const FString& OperationsJson, bool bCompile);
};
