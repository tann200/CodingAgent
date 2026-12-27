namespace Combat;

public class Battle
{
    private readonly List<Unit> _units = new();
    private int _turn = -1;

    public void Add(Unit unit) => _units.Add(unit);

    /// <summary>The unit whose turn is next.</summary>
    public Unit? NextUnit()
    {
        _units.RemoveAll(unit => unit.IsDead);
        if (_units.Count == 0) return null;
        _turn = (_turn + 1) % _units.Count;
        return _units[_turn];
    }
}
