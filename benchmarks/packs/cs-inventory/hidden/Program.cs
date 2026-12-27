using Game;

void Check(string name, Func<bool> check)
{
    var good = false;
    try { good = check(); } catch (Exception) { }
    Console.WriteLine($"CHECK {name} {(good ? "ok" : "fail")}");
}
bool Refuses(Action action)
{
    try { action(); } catch (ArgumentOutOfRangeException) { return true; }
    return false;
}

var wood = new Item("wood", "Wood", 10);
var iron = new Item("iron", "Iron", 5);
var axe = new Item("axe", "Axe", 1);
string Show(Inventory bag, int slots) =>
    string.Join(" ", Enumerable.Range(0, slots).Select(i => bag[i] is { } s ? $"{s.Item.Id}{s.Count}" : "-"));
Inventory Bag(int slots, params (Item, int)[] items)
{
    var bag = new Inventory(slots);
    foreach (var (item, count) in items) bag.Add(item, count);
    return bag;
}

Check("fills_stacks_first", () =>
{
    var bag = Bag(4, (wood, 7), (iron, 2));
    return bag.Add(wood, 6) == 0 && Show(bag, 4) == "wood10 iron2 wood3 -";
});
Check("returns_the_rest", () => { var bag = Bag(2, (iron, 4)); return bag.Add(iron, 9) == 3 && Show(bag, 2) == "iron5 iron5"; });
Check("same_id_is_the_same_item", () =>
{
    var bag = Bag(2, (wood, 3));
    bag.Add(new Item("wood", "Holz", 10), 2);
    return Show(bag, 2) == "wood5 -" && bag.Count("wood") == 5 && bag.Count("nothing") == 0;
});
Check("removes_from_the_end", () => { var bag = Bag(3, (wood, 25)); return bag.Remove("wood", 7) && Show(bag, 3) == "wood10 wood8 -"; });
Check("removes_all_or_nothing", () => { var bag = Bag(2, (wood, 12)); return !bag.Remove("wood", 13) && Show(bag, 2) == "wood10 wood2" && !bag.Remove("iron", 1); });
Check("gap_is_used_again", () =>
{
    var bag = Bag(3, (axe, 1), (iron, 5), (wood, 1));
    bag.Remove("iron", 5);
    return Show(bag, 3) == "axe1 - wood1" && bag.Add(wood, 10) == 0 && Show(bag, 3) == "axe1 wood1 wood10";
});
Check("zero_and_negative", () =>
{
    var bag = Bag(1, (wood, 1));
    return bag.Add(wood, 0) == 0 && bag.Remove("iron", 0) && Refuses(() => bag.Add(wood, -1)) && Refuses(() => bag.Remove("wood", -1)) && Show(bag, 1) == "wood1";
});
Check("wrong_slots", () => { var bag = Bag(2); return Refuses(() => new Inventory(0)) && Refuses(() => _ = bag[2]) && Refuses(() => _ = bag[-1]) && bag[1] == null; });
Check("moves_and_swaps", () =>
{
    var bag = Bag(3, (wood, 3), (iron, 2));
    bag.Move(0, 2);
    var moved = Show(bag, 3) == "- iron2 wood3";
    bag.Move(0, 1);
    bag.Move(1, 1);
    var same = Show(bag, 3) == "- iron2 wood3";
    bag.Move(1, 2);
    return moved && same && Show(bag, 3) == "- wood3 iron2";
});
Check("moves_onto_the_same_item", () =>
{
    var bag = Bag(3, (wood, 10), (wood, 8));
    bag.Remove("wood", 0);
    bag.Move(0, 1);
    var partly = Show(bag, 3) == "wood8 wood10 -";
    bag.Move(1, 0);
    bag.Move(1, 0);
    return partly && Show(bag, 3) == "wood10 wood8 -";
});
Check("sorts", () =>
{
    var bag = Bag(6, (wood, 10), (axe, 1), (iron, 3), (wood, 9), (axe, 1));
    bag.Move(2, 5);
    bag.Sort();
    return Show(bag, 6) == "axe1 axe1 iron3 wood10 wood9 -";
});
Check("sort_joins_stacks", () =>
{
    var bag = Bag(5, (iron, 15), (wood, 1));
    bag.Move(0, 4);
    bag.Move(3, 0);
    bag.Remove("iron", 3);
    bag.Move(1, 3);
    bag.Add(axe, 1);
    bag.Sort();
    return bag.Count("iron") == 12 && Show(bag, 5) == "axe1 iron5 iron5 iron2 wood1";
});
