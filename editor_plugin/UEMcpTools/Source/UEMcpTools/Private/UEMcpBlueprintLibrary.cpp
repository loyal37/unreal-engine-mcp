#include "UEMcpBlueprintLibrary.h"
#include "UEMcpGraphCommon.h"

#include "Dom/JsonValue.h"
#include "EdGraph/EdGraphNode.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "ScopedTransaction.h"

#define LOCTEXT_NAMESPACE "UEMcpTools"

namespace UEMcpTools
{
	static TArray<TSharedPtr<FJsonValue>> ToJsonArray(const TArray<FString>& Values)
	{
		TArray<TSharedPtr<FJsonValue>> Out;
		Out.Reserve(Values.Num());
		for (const FString& Value : Values)
		{
			Out.Add(MakeShared<FJsonValueString>(Value));
		}
		return Out;
	}

}

FString UUEMcpBlueprintLibrary::RemoveGraphNodes(UBlueprint* Blueprint, const FString& GraphName, const TArray<FString>& NodeNames)
{
	using namespace UEMcpTools;

	const FString WantedGraph = GraphName.IsEmpty() ? FString(TEXT("EventGraph")) : GraphName;
	TArray<FString> Removed;
	TArray<FString> Missing;
	TArray<FString> Refused;
	TArray<FString> Errors;

	auto Finish = [&](const bool bSuccess)
	{
		const TSharedRef<FJsonObject> Result = MakeShared<FJsonObject>();
		Result->SetBoolField(TEXT("success"), bSuccess);
		Result->SetStringField(TEXT("graph"), WantedGraph);
		Result->SetArrayField(TEXT("removed"), ToJsonArray(Removed));
		Result->SetArrayField(TEXT("missing"), ToJsonArray(Missing));
		Result->SetArrayField(TEXT("refused"), ToJsonArray(Refused));
		Result->SetArrayField(TEXT("errors"), ToJsonArray(Errors));
		return ToJsonString(Result);
	};

	if (!Blueprint)
	{
		Errors.Add(TEXT("No Blueprint was given."));
		return Finish(false);
	}
	FString GraphError;
	UEdGraph* Graph = FindGraphByName(Blueprint, WantedGraph, GraphError);
	if (!Graph)
	{
		Errors.Add(MoveTemp(GraphError));
		return Finish(false);
	}

	TMap<FString, UEdGraphNode*> NodesByName;
	for (UEdGraphNode* Node : Graph->Nodes)
	{
		if (Node)
		{
			NodesByName.Add(Node->GetName(), Node);
		}
	}

	TArray<UEdGraphNode*> ToRemove;
	for (const FString& Name : NodeNames)
	{
		UEdGraphNode* const* Found = NodesByName.Find(Name);
		if (!Found)
		{
			Missing.AddUnique(Name);
		}
		else if (!(*Found)->CanUserDeleteNode())
		{
			Refused.AddUnique(Name);
		}
		else
		{
			ToRemove.AddUnique(*Found);
		}
	}
	if (!Missing.IsEmpty() || !Refused.IsEmpty())
	{
		Errors.Add(TEXT("Nothing was removed: some names are not in the graph or name nodes that cannot be deleted."));
		return Finish(false);
	}
	if (ToRemove.IsEmpty())
	{
		return Finish(true);
	}

	const FScopedTransaction Transaction(LOCTEXT("RemoveGraphNodes", "MCP: Remove Graph Nodes"));
	Blueprint->Modify();
	Graph->Modify();
	for (UEdGraphNode* Node : ToRemove)
	{
		Removed.Add(Node->GetName());
		Node->Modify();
		FBlueprintEditorUtils::RemoveNode(Blueprint, Node, /*bDontRecompile=*/true);
	}
	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	return Finish(true);
}

#undef LOCTEXT_NAMESPACE
