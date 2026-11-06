#include "UEMcpBlueprintLibrary.h"

#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "EdGraph/EdGraph.h"
#include "EdGraph/EdGraphNode.h"
#include "Engine/Blueprint.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "ScopedTransaction.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"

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

	static FString ToJsonString(const TSharedRef<FJsonObject>& Object)
	{
		FString Out;
		const TSharedRef<TJsonWriter<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>> Writer =
			TJsonWriterFactory<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>::Create(&Out);
		FJsonSerializer::Serialize(Object, Writer);
		return Out;
	}

	static UEdGraph* FindGraphByName(UBlueprint* Blueprint, const FString& GraphName)
	{
		TArray<UEdGraph*> Graphs;
		Blueprint->GetAllGraphs(Graphs);
		for (UEdGraph* Graph : Graphs)
		{
			if (Graph && Graph->GetName() == GraphName)
			{
				return Graph;
			}
		}
		return nullptr;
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
	UEdGraph* Graph = FindGraphByName(Blueprint, WantedGraph);
	if (!Graph)
	{
		Errors.Add(FString::Printf(TEXT("%s has no graph named %s."), *Blueprint->GetName(), *WantedGraph));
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
