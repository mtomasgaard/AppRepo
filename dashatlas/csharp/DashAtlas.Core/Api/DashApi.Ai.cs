using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>The assistant (dashatlas/api/endpoints_ai.py). Not in this host yet: the page hides its panel's input.</summary>
public sealed partial class DashApi
{
    private void AddAiEndpoints()
    {
        const string hint = "The assistant is not part of the Windows host yet.";
        Register("ai_status", [], (_, _) => Json(new JsonObject { ["enabled"] = false, ["mode"] = "off", ["provider"] = null, ["label"] = null, ["error"] = null, ["model"] = null, ["hint"] = hint }));
        Register("ai_ask", ["prompt", "doc", "page"], (_, _) => throw new DashException(hint));
        Register("ai_reset", [], (_, _) => Json(new JsonObject { ["reset"] = true }));
    }
}
