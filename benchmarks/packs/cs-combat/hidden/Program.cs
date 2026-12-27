using Combat;

void Check(string name, Func<bool> check)
{
    var good = false;
    try { good = check(); } catch (Exception) { }
    Console.WriteLine($"CHECK {name} {(good ? "ok" : "fail")}");
}

Unit After(Unit unit, Action<Unit> action) { action(unit); return unit; }
void Kill(Unit unit) => unit.Hit(9999);

Check("rest_of_the_damage", () => { var u = After(new Unit("a", 20, shield: 5), x => x.Hit(12)); return u.Shield == 0 && u.Health == 13; });
Check("shield_exactly", () => { var u = After(new Unit("a", 20, shield: 5), x => x.Hit(5)); return u.Shield == 0 && u.Health == 20; });
Check("strong_armor", () => { var u = After(new Unit("a", 20, armor: 10), x => x.Hit(3)); return u.Health == 19; });
Check("hit_of_zero", () => { var u = After(new Unit("a", 20, armor: 2), x => x.Hit(0)); return u.Health == 20; });
Check("armor_before_shield", () => { var u = After(new Unit("a", 20, armor: 2, shield: 5), x => x.Hit(9)); return u.Shield == 0 && u.Health == 18; });
Check("heal_up_to_the_maximum", () => { var u = After(new Unit("a", 20), x => { x.Hit(5); x.Heal(3); }); var b = u.Health == 18; u.Heal(50); return b && u.Health == 20; });
Check("no_heal_for_the_dead", () => { var u = After(new Unit("a", 20), x => { Kill(x); x.Heal(9999); x.Heal(9999); }); return u.IsDead; });
Check("poison_does_not_add_up", () =>
{
    var u = After(new Unit("a", 100), x => { x.Poison(5, 2); x.Poison(3, 4); });
    for (var i = 0; i < 10; i++) u.EndTurn();
    return u.Health == 80;
});
Check("poison_ignores_protection_and_ends", () =>
{
    var u = After(new Unit("a", 100, armor: 3, shield: 10), x => x.Poison(4, 3));
    u.EndTurn(); u.EndTurn();
    var two = u.Health == 92;
    u.EndTurn(); u.EndTurn(); u.EndTurn();
    return two && u.Health == 88 && u.Shield == 10;
});
Check("order_after_a_death", () =>
{
    var battle = new Battle();
    var units = "abcd".Select(c => new Unit(c.ToString(), 10)).ToList();
    units.ForEach(battle.Add);
    var seen = "";
    for (var i = 0; i < 2; i++) seen += battle.NextUnit()!.Name;
    Kill(units[0]);
    for (var i = 0; i < 4; i++) seen += battle.NextUnit()!.Name;
    Kill(units[2]);
    for (var i = 0; i < 3; i++) seen += battle.NextUnit()!.Name;
    return seen == "abcdbcdbd";
});
Check("all_dead", () =>
{
    var battle = new Battle();
    var u = new Unit("a", 10);
    if (battle.NextUnit() != null) return false;
    battle.Add(u);
    if (battle.NextUnit() != u || battle.NextUnit() != u) return false;
    Kill(u);
    return battle.NextUnit() == null;
});
