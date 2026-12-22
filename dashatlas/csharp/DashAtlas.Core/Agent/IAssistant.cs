using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>One request to the assistant.</summary>
/// <param name="Prompt">The state of the dashboard, then what the user asked.</param>
/// <param name="System">Instructions for the model.</param>
/// <param name="Tools">The operations it may call.</param>
/// <param name="Execute">Runs one of them. Calls that come at the same time are run one after the other.</param>
public sealed record AssistantTurn(string Prompt, string System, IReadOnlyList<AgentTool> Tools, Func<string, JsonNode?, CancellationToken, Task<AgentReply>> Execute);

/// <summary>
/// What turns a request into canvas operations: a model behind some SDK. To change the vendor, write one class and set
/// <see cref="DashOptions.Assistant"/>; nothing else knows which model is used.
/// </summary>
public interface IAssistant : IDisposable
{
    /// <summary>Short id: copilot, scripted.</summary>
    string Name { get; }

    /// <summary>What the panel shows.</summary>
    string Label { get; }

    string? Model { get; }

    /// <summary>Answer one request; the changes are made by calling the tools. Throw a <see cref="DashException"/> for a problem the user should read.</summary>
    Task<string> TurnAsync(AssistantTurn turn, CancellationToken ct);

    /// <summary>Forget the conversation.</summary>
    Task ResetAsync(CancellationToken ct);
}
