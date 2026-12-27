namespace Combat;

public class Battle
{
    private readonly List<Unit> _units = new();
    private int _turn = -1;

    public void Add(Unit unit) => _units.Add(unit);

    /// <summary>The unit whose turn is next.</summary>
    public Unit? NextUnit()
    {
        for (var step = 0; step < _units.Count; step++)
        {
            _turn = (_turn + 1) % _units.Count;
            if (!_units[_turn].IsDead) return _units[_turn];
        }
        return null;
    }
}
