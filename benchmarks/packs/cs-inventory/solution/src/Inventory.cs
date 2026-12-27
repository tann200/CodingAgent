namespace Game;

public class Inventory
{
    private readonly (Item Item, int Count)?[] _slots;

    public Inventory(int slots)
    {
        ArgumentOutOfRangeException.ThrowIfLessThan(slots, 1);
        _slots = new (Item, int)?[slots];
    }

    public (Item Item, int Count)? this[int slot] =>
        slot >= 0 && slot < _slots.Length ? _slots[slot] : throw new ArgumentOutOfRangeException(nameof(slot));

    public int Count(string id) => _slots.Sum(slot => slot?.Item.Id == id ? slot.Value.Count : 0);

    public int Add(Item item, int count)
    {
        ArgumentOutOfRangeException.ThrowIfNegative(count);
        foreach (var empty in new[] { false, true })
        {
            for (var i = 0; i < _slots.Length && count > 0; i++)
            {
                if (empty ? _slots[i] != null : _slots[i]?.Item.Id != item.Id) continue;
                var there = _slots[i]?.Count ?? 0;
                var moved = Math.Min(count, item.MaxStack - there);
                if (moved <= 0) continue;
                _slots[i] = (item, there + moved);
                count -= moved;
            }
        }
        return count;
    }

    public bool Remove(string id, int count)
    {
        ArgumentOutOfRangeException.ThrowIfNegative(count);
        if (Count(id) < count) return false;
        for (var i = _slots.Length - 1; i >= 0 && count > 0; i--)
        {
            if (_slots[i] is not { } slot || slot.Item.Id != id) continue;
            var taken = Math.Min(count, slot.Count);
            _slots[i] = taken == slot.Count ? null : (slot.Item, slot.Count - taken);
            count -= taken;
        }
        return true;
    }

    public void Move(int from, int to)
    {
        var (source, target) = (this[from], this[to]);
        if (from == to || source is not { } a) return;
        if (target is { } b && a.Item.Id == b.Item.Id)
        {
            var moved = Math.Min(a.Count, b.Item.MaxStack - b.Count);
            _slots[to] = (b.Item, b.Count + moved);
            _slots[from] = moved == a.Count ? null : (a.Item, a.Count - moved);
            return;
        }
        (_slots[from], _slots[to]) = (target, source);
    }

    public void Sort()
    {
        var items = _slots.Where(slot => slot != null).GroupBy(slot => slot!.Value.Item.Id)
            .Select(group => (group.First()!.Value.Item, Count: group.Sum(slot => slot!.Value.Count)))
            .OrderBy(entry => entry.Item.Name, StringComparer.Ordinal).ToList();
        Array.Clear(_slots);
        foreach (var (item, count) in items) Add(item, count);
    }
}
