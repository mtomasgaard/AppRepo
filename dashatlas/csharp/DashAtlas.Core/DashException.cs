namespace DashAtlas;

/// <summary>An expected failure whose message is shown to the user as it is (envelope kind "user").
/// Every other exception is reported as an internal error with its trace.</summary>
public sealed class DashException : Exception
{
    public DashException(string message) : base(message) { }
    public DashException(string message, Exception inner) : base(message, inner) { }
}
