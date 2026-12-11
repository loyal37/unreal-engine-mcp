#pragma once

#include "Dom/JsonObject.h"
#include "EdGraph/EdGraph.h"
#include "Engine/Blueprint.h"
#include "Policies/CondensedJsonPrintPolicy.h"
#include "Serialization/JsonSerializer.h"

namespace UEMcpTools
{
	inline FString ToJsonString(const TSharedRef<FJsonObject>& Object)
	{
		FString Out;
		const auto Writer = TJsonWriterFactory<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>::Create(&Out);
		FJsonSerializer::Serialize(Object, Writer);
		return Out;
	}

	inline UEdGraph* FindGraphByName(UBlueprint* Blueprint, const FString& Name, FString& Error)
	{
		TArray<UEdGraph*> Graphs;
		Blueprint->GetAllGraphs(Graphs);
		UEdGraph* Match = nullptr;
		for (UEdGraph* Graph : Graphs)
		{
			if (!Graph)
			{
				continue;
			}
			if (Graph->GetPathName() == Name)
			{
				return Graph;
			}
			if (Graph->GetName() == Name)
			{
				if (Match && Match != Graph)
				{
					Error = FString::Printf(TEXT("More than one graph is named %s. Use its full graph path."), *Name);
					return nullptr;
				}
				Match = Graph;
			}
		}
		if (!Match)
		{
			Error = FString::Printf(TEXT("%s has no graph named %s."), *Blueprint->GetName(), *Name);
		}
		return Match;
	}
}
