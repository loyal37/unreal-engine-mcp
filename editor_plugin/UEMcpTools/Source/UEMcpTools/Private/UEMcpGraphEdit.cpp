#include "UEMcpBlueprintLibrary.h"
#include "UEMcpGraphCommon.h"

#include "AnimationGraphSchema.h"
#include "BlueprintActionMenuBuilder.h"
#include "BlueprintActionMenuItem.h"
#include "BlueprintActionMenuUtils.h"
#include "BlueprintNodeSignature.h"
#include "BlueprintNodeSpawner.h"
#include "Dom/JsonValue.h"
#include "EdGraph/EdGraphNode.h"
#include "EdGraph/EdGraphPin.h"
#include "EdGraphSchema_K2.h"
#include "Editor.h"
#include "Editor/Transactor.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/CompilerResultsLog.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "Misc/EngineVersionComparison.h"
#include "Misc/SecureHash.h"
#include "ScopedTransaction.h"
#include "UObject/Package.h"
#include "UObject/UnrealType.h"

#define LOCTEXT_NAMESPACE "UEMcpGraphEdit"

namespace UEMcpTools
{
	struct FNodeAction
	{
		FString Id;
		FString Label;
		FString Category;
		FString NodeClass;
		FString Reference;
		TSharedPtr<FEdGraphSchemaAction> Action;

		bool Matches(const FString& Query) const
		{
			return Query.IsEmpty() || Label.Contains(Query) || Category.Contains(Query)
				|| NodeClass.Contains(Query) || Reference.Contains(Query) || Action->GetKeywords().ToString().Contains(Query);
		}
	};

	static FString ErrorResult(const TSharedRef<FJsonObject>& Result, const FString& Error)
	{
		Result->SetBoolField(TEXT("success"), false);
		Result->SetArrayField(TEXT("errors"), {MakeShared<FJsonValueString>(Error)});
		return ToJsonString(Result);
	}

	static TArray<FNodeAction> GetNodeActions(UBlueprint& Blueprint, UEdGraph& Graph)
	{
		FBlueprintActionContext Context;
		Context.Blueprints.Add(&Blueprint);
		Context.Graphs.Add(&Graph);

		FBlueprintActionMenuBuilder Menu;
		constexpr uint32 TargetMask = EContextTargetFlags::TARGET_Blueprint | EContextTargetFlags::TARGET_BlueprintLibraries
			| EContextTargetFlags::TARGET_NonImportedTypes;
		FBlueprintActionMenuUtils::MakeContextMenu(Context, true, TargetMask, Menu);

		FGraphContextMenuBuilder SchemaMenu(&Graph);
		Graph.GetSchema()->GetGraphContextActions(SchemaMenu);
		Menu.Append(SchemaMenu);
		Graph.GetSchema()->InsertAdditionalActions(Context.Blueprints, Context.Graphs, Context.Pins, Menu);

		TArray<TSharedPtr<FEdGraphSchemaAction>> MenuActions;
		MenuActions.Reserve(Menu.GetNumActions());
		for (int32 Index = 0; Index < Menu.GetNumActions(); ++Index)
		{
#if UE_VERSION_OLDER_THAN(5, 5, 0)
			MenuActions.Append(Menu.GetAction(Index).Actions);
#else
			MenuActions.Add(Menu.GetSchemaAction(Index));
#endif
		}

		TArray<FNodeAction> Actions;
		TSet<FString> Seen;
		for (const auto& Action : MenuActions)
		{
			if (!Action || Action->GetTypeId() == FEdGraphSchemaAction_Dummy::StaticGetTypeId())
			{
				continue;
			}
			FNodeAction Entry;
			Entry.Action = Action;
			Entry.Label = Action->GetMenuDescription().ToString();
			Entry.Category = Action->GetCategory().ToString();
			if (Action->GetTypeId() == FBlueprintActionMenuItem::StaticGetTypeId())
			{
				const UBlueprintNodeSpawner* Spawner = static_cast<const FBlueprintActionMenuItem&>(*Action).GetRawAction();
				if (!Spawner || !Spawner->NodeClass)
				{
					continue;
				}
				Entry.NodeClass = Spawner->NodeClass->GetPathName();
				Entry.Reference = Spawner->GetSpawnerSignature().ToString();
			}
			else if (Action->GetTypeId() == FEdGraphSchemaAction_NewNode::StaticGetTypeId())
			{
				const UEdGraphNode* Template = static_cast<const FEdGraphSchemaAction_NewNode&>(*Action).NodeTemplate;
				if (Template)
				{
					Entry.NodeClass = Template->GetClass()->GetPathName();
				}
			}
			const TArray<FString> KeyParts = {Action->GetTypeId().ToString(), Entry.NodeClass, Entry.Reference,
				Entry.Category, Entry.Label};
			const FString Key = FString::Join(KeyParts, TEXT("\n"));
			const FTCHARToUTF8 Bytes(*Key);
			Entry.Id = FMD5::HashBytes(reinterpret_cast<const uint8*>(Bytes.Get()), Bytes.Length());
			if (!Seen.Contains(Entry.Id))
			{
				Seen.Add(Entry.Id);
				Actions.Add(MoveTemp(Entry));
			}
		}
		Actions.Sort([](const FNodeAction& Left, const FNodeAction& Right)
		{
			return Left.Label == Right.Label ? Left.Category < Right.Category : Left.Label < Right.Label;
		});
		return Actions;
	}

	static bool ReadPosition(const FJsonObject& Operation, FVector2f& Position)
	{
		const TArray<TSharedPtr<FJsonValue>>* Values = nullptr;
		if (!Operation.TryGetArrayField(TEXT("pos"), Values) || Values->Num() != 2)
		{
			return false;
		}
		double X = 0, Y = 0;
		if (!(*Values)[0]->TryGetNumber(X) || !(*Values)[1]->TryGetNumber(Y)
			|| !FMath::IsFinite(X) || !FMath::IsFinite(Y)
			|| X < MIN_int32 || X >= MAX_int32 || Y < MIN_int32 || Y >= MAX_int32)
		{
			return false;
		}
		Position = FVector2f(X, Y);
		return static_cast<double>(Position.X) < MAX_int32 && static_cast<double>(Position.Y) < MAX_int32;
	}

	static FString SetNodeProperty(UEdGraphNode& Node, const FString& Path, const FString& Text)
	{
		TArray<FString> Members;
		Path.ParseIntoArray(Members, TEXT("."), false);
		FEditPropertyChain Chain;
		UStruct* OwnerType = Node.GetClass();
		void* Address = &Node;
		FProperty* Root = nullptr;
		FProperty* Leaf = nullptr;
		for (int32 Index = 0; Index < Members.Num(); ++Index)
		{
			Leaf = FindFProperty<FProperty>(OwnerType, *Members[Index]);
			if (!Leaf || !Leaf->HasAnyPropertyFlags(CPF_Edit) || Leaf->HasAnyPropertyFlags(CPF_EditConst)
				|| Leaf->ArrayDim != 1)
			{
				return FString::Printf(TEXT("%s has no editable property %s."), *Node.GetName(), *Path);
			}
			Root = Root ? Root : Leaf;
			Chain.AddTail(Leaf);
			Address = Leaf->ContainerPtrToValuePtr<void>(Address);
			if (Index + 1 < Members.Num())
			{
				const FStructProperty* Struct = CastField<FStructProperty>(Leaf);
				if (!Struct)
				{
					return FString::Printf(TEXT("%s is not a struct in %s."), *Leaf->GetName(), *Path);
				}
				OwnerType = Struct->Struct;
			}
		}
		if (!Leaf || !Node.CanEditChange(Leaf))
		{
			return FString::Printf(TEXT("%s is not editable on %s."), *Path, *Node.GetName());
		}

		Node.Modify();
		Chain.SetActiveMemberPropertyNode(Root);
		Chain.SetActivePropertyNode(Leaf);
		Node.PreEditChange(Chain);
		const TCHAR* End = Leaf->ImportText_Direct(*Text, Address, &Node, PPF_None);
		while (End && FChar::IsWhitespace(*End))
		{
			++End;
		}
		FPropertyChangedEvent Event(Leaf, EPropertyChangeType::ValueSet);
		Event.SetActiveMemberProperty(Root);
		FPropertyChangedChainEvent ChainEvent(Chain, Event);
		Node.PostEditChangeChainProperty(ChainEvent);
		return End && *End == 0 ? FString() : FString::Printf(TEXT("Invalid Unreal property value for %s."), *Path);
	}

	class FGraphEdit
	{
	public:
		FGraphEdit(UBlueprint& InBlueprint, UEdGraph& InGraph)
			: Blueprint(InBlueprint), Graph(InGraph), Schema(*Graph.GetSchema())
		{
		}

		FString Apply(const FJsonObject& Operation)
		{
			FString Op;
			Operation.TryGetStringField(TEXT("op"), Op);
			if (Op == TEXT("add"))
			{
				return AddNode(Operation);
			}
			if (Op == TEXT("connect") || Op == TEXT("disconnect"))
			{
				return EditConnection(Operation, Op == TEXT("connect"));
			}
			if (Op == TEXT("set_pin_default"))
			{
				return SetPinDefault(Operation);
			}

			if (Op != TEXT("remove") && Op != TEXT("set") && Op != TEXT("move"))
			{
				return FString::Printf(TEXT("Unknown graph operation %s."), *Op);
			}
			FString Error;
			UEdGraphNode* Node = ResolveNode(Operation, Error);
			if (!Node)
			{
				return Error;
			}
			if (Op == TEXT("remove"))
			{
				if (!Node->CanUserDeleteNode())
				{
					return FString::Printf(TEXT("%s cannot be deleted."), *Node->GetName());
				}
				ModifyGraph();
				Removed.Add(MakeShared<FJsonValueString>(Node->GetName()));
				Node->Modify();
				FBlueprintEditorUtils::RemoveNode(&Blueprint, Node, /*bDontRecompile=*/true);
				bStructural = true;
				return {};
			}
			if (Op == TEXT("set"))
			{
				return SetProperties(*Node, Operation);
			}
			FVector2f Position;
			if (!ReadPosition(Operation, Position))
			{
				return TEXT("move needs pos [x, y].");
			}
			ModifyGraph();
			Node->Modify();
			Node->NodePosX = FMath::TruncToInt(Position.X);
			Node->NodePosY = FMath::TruncToInt(Position.Y);
			return {};
		}

		TArray<TSharedPtr<FJsonValue>> CreatedNodes() const
		{
			TArray<TSharedPtr<FJsonValue>> Result;
			for (const auto& Entry : Created)
			{
				UEdGraphNode* Node = Entry.Value.Get();
				if (!Node || !Graph.Nodes.Contains(Node))
				{
					continue;
				}
				const auto Data = MakeShared<FJsonObject>();
				Data->SetStringField(TEXT("node"), Node->GetName());
				Data->SetStringField(TEXT("class"), Node->GetClass()->GetPathName());
				if (!Entry.Key.IsEmpty())
				{
					Data->SetStringField(TEXT("alias"), Entry.Key);
				}
				Result.Add(MakeShared<FJsonValueObject>(Data));
			}
			return Result;
		}

		TArray<TSharedPtr<FJsonValue>> Removed;
		bool bChanged = false;
		bool bStructural = false;

	private:
		void ModifyGraph()
		{
			if (!bChanged)
			{
				Blueprint.Modify();
				Graph.Modify();
				bChanged = true;
			}
		}

		UEdGraphNode* ResolveNode(const FJsonObject& Spec, FString& Error) const
		{
			FString Name;
			if (!Spec.TryGetStringField(TEXT("node"), Name) || Name.IsEmpty())
			{
				Error = TEXT("Expected a node name or batch alias.");
				return nullptr;
			}
			if (const TWeakObjectPtr<UEdGraphNode>* Alias = Aliases.Find(Name))
			{
				if (UEdGraphNode* Node = Alias->Get(); Node && Graph.Nodes.Contains(Node))
				{
					return Node;
				}
			}
			else
			{
				const FName NodeName(*Name);
				for (UEdGraphNode* Node : Graph.Nodes)
				{
					if (Node && Node->GetFName() == NodeName)
					{
						return Node;
					}
				}
			}
			Error = FString::Printf(TEXT("Node %s is not in %s."), *Name, *Graph.GetName());
			return nullptr;
		}

		UEdGraphPin* ResolvePin(const FJsonObject& Spec, EEdGraphPinDirection Direction, FString& Error) const
		{
			const UEdGraphNode* Node = ResolveNode(Spec, Error);
			if (!Node)
			{
				return nullptr;
			}
			FString PinName;
			if (!Spec.TryGetStringField(TEXT("pin"), PinName) || PinName.IsEmpty())
			{
				Error = TEXT("Expected a pin name or pin ID.");
				return nullptr;
			}
			FGuid PinId;
			const bool bUseId = FGuid::Parse(PinName, PinId);
			const FName Name(*PinName);
			UEdGraphPin* Match = nullptr;
			for (UEdGraphPin* Pin : Node->Pins)
			{
				if (!Pin || Pin->Direction != Direction || (bUseId ? Pin->PinId != PinId : Pin->PinName != Name))
				{
					continue;
				}
				if (Match)
				{
					Error = FString::Printf(TEXT("More than one pin is named %s on %s. Use the pin ID."), *PinName, *Node->GetName());
					return nullptr;
				}
				Match = Pin;
			}
			if (!Match)
			{
				Error = FString::Printf(TEXT("%s has no %s pin named %s."), *Node->GetName(),
					Direction == EGPD_Input ? TEXT("input") : TEXT("output"), *PinName);
			}
			return Match;
		}

		FString AddNode(const FJsonObject& Operation)
		{
			FString Selector, Alias;
			if (!Operation.TryGetStringField(TEXT("action"), Selector) || Selector.IsEmpty())
			{
				return TEXT("add needs an action from blueprint_graph_actions.");
			}
			if (Operation.HasField(TEXT("alias")) && (!Operation.TryGetStringField(TEXT("alias"), Alias)
				|| Alias.IsEmpty() || Aliases.Contains(Alias) || Graph.Nodes.ContainsByPredicate([&Alias](const UEdGraphNode* Node)
				{
					return Node && Node->GetName().Equals(Alias, ESearchCase::IgnoreCase);
				})))
			{
				return TEXT("The new node alias must be non-empty and unique in this edit.");
			}
			FVector2f Position = FVector2f::ZeroVector;
			if (Operation.HasField(TEXT("pos")) && !ReadPosition(Operation, Position))
			{
				return TEXT("pos must be [x, y].");
			}
			if (Actions.IsEmpty())
			{
				Actions = GetNodeActions(Blueprint, Graph);
			}
			const FNodeAction* Match = Actions.FindByPredicate([&Selector](const FNodeAction& Item)
			{
				return Item.Id == Selector;
			});
			if (!Match)
			{
				for (const FNodeAction& Item : Actions)
				{
					if (Item.Label.Equals(Selector, ESearchCase::IgnoreCase)
						|| Item.NodeClass.Equals(Selector, ESearchCase::IgnoreCase)
						|| Item.NodeClass.EndsWith(TEXT(".") + Selector, ESearchCase::IgnoreCase))
					{
						if (Match)
						{
							return FString::Printf(TEXT("Several actions match %s. Use an action ID from blueprint_graph_actions."), *Selector);
						}
						Match = &Item;
					}
				}
			}
			if (!Match)
			{
				return FString::Printf(TEXT("No action %s is available in this graph."), *Selector);
			}
			const int32 PreviousCount = Graph.Nodes.Num();
			ModifyGraph();
#if UE_VERSION_OLDER_THAN(5, 6, 0)
			const FVector2D ActionPosition(Position);
#else
			const FVector2f ActionPosition(Position);
#endif
			UEdGraphNode* Node = Match->Action->PerformAction(&Graph, nullptr, ActionPosition, /*bSelectNewNode=*/false);
			if (!Node || !Graph.Nodes.Contains(Node) || Graph.Nodes.Num() <= PreviousCount)
			{
				return FString::Printf(TEXT("The %s action did not create a new node."), *Match->Label);
			}
			bStructural = true;
			Created.Emplace(Alias, Node);
			if (!Alias.IsEmpty())
			{
				Aliases.Add(Alias, Node);
			}
			return Operation.HasField(TEXT("props")) ? SetProperties(*Node, Operation) : FString();
		}

		FString SetProperties(UEdGraphNode& Node, const FJsonObject& Operation)
		{
			const TSharedPtr<FJsonObject>* Props = nullptr;
			if (!Operation.TryGetObjectField(TEXT("props"), Props) || (*Props)->Values.IsEmpty())
			{
				return TEXT("Expected a non-empty props object with Unreal property paths and text values.");
			}
			for (const auto& Member : (*Props)->Values)
			{
				FString Value;
				if (!Member.Value->TryGetString(Value))
				{
					return FString::Printf(TEXT("Property %s needs an Unreal text value."), *Member.Key);
				}
				ModifyGraph();
				if (FString Error = SetNodeProperty(Node, Member.Key, Value); !Error.IsEmpty())
				{
					return Error;
				}
			}
			return {};
		}

		FString EditConnection(const FJsonObject& Operation, bool bConnect)
		{
			const TSharedPtr<FJsonObject>* FromSpec = nullptr;
			const TSharedPtr<FJsonObject>* ToSpec = nullptr;
			if (!Operation.TryGetObjectField(TEXT("from"), FromSpec) || !Operation.TryGetObjectField(TEXT("to"), ToSpec))
			{
				return TEXT("Expected from and to endpoints with node and pin fields.");
			}
			FString Error;
			UEdGraphPin* From = ResolvePin(**FromSpec, EGPD_Output, Error);
			UEdGraphPin* To = From ? ResolvePin(**ToSpec, EGPD_Input, Error) : nullptr;
			if (!To)
			{
				return Error;
			}
			const bool bLinked = From->LinkedTo.Contains(To);
			if (!bConnect)
			{
				if (!bLinked)
				{
					return TEXT("These pins are not directly connected.");
				}
				ModifyGraph();
				From->GetOwningNode()->Modify();
				To->GetOwningNode()->Modify();
				Schema.BreakSinglePinLink(From, To);
				return {};
			}
			if (bLinked)
			{
				return {};
			}
			if (From->bOrphanedPin || To->bOrphanedPin)
			{
				return TEXT("Orphaned pins cannot be connected.");
			}
			const FPinConnectionResponse Response = Schema.CanCreateConnection(From, To);
			if (Response.Response == CONNECT_RESPONSE_DISALLOW)
			{
				return Response.Message.IsEmpty() ? TEXT("The graph schema rejected the connection.") : Response.Message.ToString();
			}
			bool bReplace = false;
			Operation.TryGetBoolField(TEXT("replace"), bReplace);
			const bool bConversion = Response.Response == CONNECT_RESPONSE_MAKE_WITH_CONVERSION_NODE;
			const bool bPose = UAnimationGraphSchema::IsPosePin(From->PinType) || UAnimationGraphSchema::IsPosePin(To->PinType);
			const bool bBreakFrom = Response.Response == CONNECT_RESPONSE_BREAK_OTHERS_A
				|| Response.Response == CONNECT_RESPONSE_BREAK_OTHERS_AB || bPose;
			const bool bBreakTo = Response.Response == CONNECT_RESPONSE_BREAK_OTHERS_B
				|| Response.Response == CONNECT_RESPONSE_BREAK_OTHERS_AB || bConversion;
			if (!bReplace && ((bBreakFrom && !From->LinkedTo.IsEmpty()) || (bBreakTo && !To->LinkedTo.IsEmpty())))
			{
				return TEXT("This connection would replace an existing wire. Disconnect it first or pass replace=true.");
			}
			ModifyGraph();
			for (UEdGraphPin* Pin : {From, To})
			{
				Pin->GetOwningNode()->Modify();
				for (UEdGraphPin* Linked : Pin->LinkedTo)
				{
					Linked->GetOwningNode()->Modify();
				}
			}
			const int32 PreviousCount = Graph.Nodes.Num();
			if (!Schema.TryCreateConnection(From, To))
			{
				return TEXT("Unreal could not create the connection.");
			}
			bStructural |= Graph.Nodes.Num() != PreviousCount;
			return {};
		}

		FString SetPinDefault(const FJsonObject& Operation)
		{
			FString Error, Value;
			UEdGraphPin* Pin = ResolvePin(Operation, EGPD_Input, Error);
			if (!Pin)
			{
				return Error;
			}
			if (!Operation.TryGetStringField(TEXT("value"), Value))
			{
				return TEXT("set_pin_default needs a value in Unreal pin text format.");
			}
			if (Pin->bDefaultValueIsIgnored || Pin->bDefaultValueIsReadOnly || Pin->bOrphanedPin || !Pin->LinkedTo.IsEmpty())
			{
				return TEXT("This pin does not accept an editable default value.");
			}
			UEdGraphNode* Owner = Pin->GetOwningNode();
			FString DefaultValue = Value;
			TObjectPtr<UObject> DefaultObject = nullptr;
			FText DefaultText;
			if (const UEdGraphSchema_K2* K2 = Cast<UEdGraphSchema_K2>(&Schema))
			{
				K2->GetPinDefaultValuesFromString(Pin->PinType, Owner, Value, DefaultValue, DefaultObject, DefaultText, false);
			}
			Error = Schema.IsPinDefaultValid(Pin, DefaultValue, DefaultObject, DefaultText);
			if (!Error.IsEmpty())
			{
				return Error;
			}
			ModifyGraph();
			Owner->Modify();
			Schema.TrySetDefaultValue(*Pin, Value);
			return {};
		}

		UBlueprint& Blueprint;
		UEdGraph& Graph;
		const UEdGraphSchema& Schema;
		TArray<FNodeAction> Actions;
		TMap<FString, TWeakObjectPtr<UEdGraphNode>> Aliases;
		TArray<TPair<FString, TWeakObjectPtr<UEdGraphNode>>> Created;
	};
}

FString UUEMcpBlueprintLibrary::ListGraphActions(UBlueprint* Blueprint, const FString& GraphName, const FString& Query, int32 Limit)
{
	using namespace UEMcpTools;
	const auto Result = MakeShared<FJsonObject>();
	FString Error;
	if (!Blueprint || !GEditor)
	{
		return ErrorResult(Result, TEXT("Expected a Blueprint in an editor session."));
	}
	UEdGraph* Graph = FindGraphByName(Blueprint, GraphName, Error);
	if (!Graph || !Graph->GetSchema())
	{
		return ErrorResult(Result, Graph ? TEXT("The graph has no editor schema.") : Error);
	}
	if (Limit < 1)
	{
		return ErrorResult(Result, TEXT("limit must be positive."));
	}
	TArray<TSharedPtr<FJsonValue>> Matches;
	int32 Matched = 0;
	for (const FNodeAction& Item : GetNodeActions(*Blueprint, *Graph))
	{
		if (!Item.Matches(Query))
		{
			continue;
		}
		if (++Matched > Limit)
		{
			continue;
		}
		const auto Data = MakeShared<FJsonObject>();
		Data->SetStringField(TEXT("id"), Item.Id);
		Data->SetStringField(TEXT("label"), Item.Label);
		Data->SetStringField(TEXT("category"), Item.Category);
		Data->SetStringField(TEXT("class"), Item.NodeClass);
		Data->SetStringField(TEXT("reference"), Item.Reference);
		Matches.Add(MakeShared<FJsonValueObject>(Data));
	}
	Result->SetBoolField(TEXT("success"), true);
	Result->SetStringField(TEXT("graph"), Graph->GetName());
	Result->SetStringField(TEXT("graph_path"), Graph->GetPathName());
	Result->SetNumberField(TEXT("matched"), Matched);
	Result->SetArrayField(TEXT("actions"), Matches);
	return ToJsonString(Result);
}

FString UUEMcpBlueprintLibrary::EditGraph(UBlueprint* Blueprint, const FString& GraphName, const FString& OperationsJson, bool bCompile)
{
	using namespace UEMcpTools;
	const auto Result = MakeShared<FJsonObject>();
	if (!Blueprint || !GEditor || !GEditor->Trans)
	{
		return ErrorResult(Result, TEXT("Expected a Blueprint in an editor session with undo available."));
	}
	if (GEditor->IsTransactionActive())
	{
		return ErrorResult(Result, TEXT("An editor transaction is already active. Run the graph edit as its own transaction."));
	}
	FString Error;
	UEdGraph* Graph = FindGraphByName(Blueprint, GraphName, Error);
	if (!Graph || !Graph->GetSchema() || !Graph->bEditable)
	{
		return ErrorResult(Result, Graph ? TEXT("The graph is not editable.") : Error);
	}
	Result->SetStringField(TEXT("graph"), Graph->GetName());
	Result->SetStringField(TEXT("graph_path"), Graph->GetPathName());
	TArray<TSharedPtr<FJsonValue>> Operations;
	const auto Reader = TJsonReaderFactory<>::Create(OperationsJson);
	if (!FJsonSerializer::Deserialize(Reader, Operations) || Operations.IsEmpty())
	{
		return ErrorResult(Result, TEXT("Expected a non-empty JSON array of graph operations."));
	}

	FGraphEdit Edit(*Blueprint, *Graph);
	FCompilerResultsLog CompilerLog;
	bool bCompiled = false;
	int32 Applied = 0;
	UPackage* Package = Blueprint->GetOutermost();
	const bool bWasDirty = Package->IsDirty();
	const FText Title = LOCTEXT("EditBlueprintGraph", "MCP: Edit Blueprint Graph");
	const FGuid PreviousTransaction = GEditor->Trans->GetUndoContext(false).TransactionId;
	{
		const FScopedTransaction Transaction(TEXT("UEMcpTools"), Title, Blueprint);
		if (!Transaction.IsOutstanding())
		{
			return ErrorResult(Result, TEXT("Unreal could not start an undo transaction."));
		}
		for (const auto& Value : Operations)
		{
			const TSharedPtr<FJsonObject>* Operation = nullptr;
			Error = Value->TryGetObject(Operation) ? Edit.Apply(**Operation) : TEXT("The operation must be an object.");
			if (!Error.IsEmpty())
			{
				Error = FString::Printf(TEXT("Operation %d: %s"), Applied + 1, *Error);
				break;
			}
			++Applied;
		}
		if (Error.IsEmpty() && Edit.bChanged)
		{
			if (Edit.bStructural)
			{
				FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
			}
			else
			{
				FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
			}
			Graph->NotifyGraphChanged();
			if (bCompile)
			{
				FKismetEditorUtilities::CompileBlueprint(Blueprint, EBlueprintCompileOptions::SkipSave, &CompilerLog);
				bCompiled = true;
				if (CompilerLog.NumErrors || Blueprint->Status == BS_Error)
				{
					TArray<FString> Messages;
					for (const auto& Message : CompilerLog.Messages)
					{
						if (Message->GetSeverity() == EMessageSeverity::Error && Messages.Num() < 12)
						{
							Messages.Add(Message->ToText().ToString());
						}
					}
					Error = TEXT("Blueprint compilation failed. ") + FString::Join(Messages, TEXT("\n"));
				}
			}
		}
	}
	if (!Error.IsEmpty())
	{
		const FTransactionContext Context = GEditor->Trans->GetUndoContext(false);
		const bool bOwnTransaction = Context.TransactionId.IsValid() && Context.TransactionId != PreviousTransaction
			&& Context.Title.EqualTo(Title);
		const bool bUndone = bOwnTransaction && GEditor->UndoTransaction(/*bCanRedo=*/false);
		if (bUndone || !Edit.bChanged)
		{
			if (bUndone && bCompiled)
			{
				FKismetEditorUtilities::CompileBlueprint(Blueprint, EBlueprintCompileOptions::SkipSave);
			}
			Package->SetDirtyFlag(bWasDirty);
			Result->SetBoolField(TEXT("rolled_back"), true);
		}
		else
		{
			Result->SetBoolField(TEXT("rolled_back"), false);
			Error += TEXT(" Unreal could not undo the failed transaction.");
		}
		return ErrorResult(Result, Error);
	}

	Result->SetBoolField(TEXT("success"), true);
	Result->SetBoolField(TEXT("compiled"), bCompiled);
	Result->SetNumberField(TEXT("compile_warnings"), CompilerLog.NumWarnings);
	Result->SetNumberField(TEXT("operations"), Applied);
	Result->SetArrayField(TEXT("created"), Edit.CreatedNodes());
	Result->SetArrayField(TEXT("removed"), Edit.Removed);
	return ToJsonString(Result);
}

#undef LOCTEXT_NAMESPACE
