namespace Combat;

public class Unit
{
    public Unit(string name, int maxHealth, int armor = 0, int shield = 0)
    {
        Name = name;
        MaxHealth = maxHealth;
        Health = maxHealth;
        Armor = armor;
        Shield = shield;
    }

    public string Name { get; }
    public int MaxHealth { get; }
    public int Health { get; private set; }
    public int Armor { get; }
    public int Shield { get; private set; }
    public int PoisonDamage { get; private set; }
    public int PoisonTurns { get; private set; }
    public bool IsDead => Health <= 0;

    public void Hit(int damage)
    {
        if (damage <= 0) return;
        damage = Math.Max(1, damage - Armor);
        var blocked = Math.Min(Shield, damage);
        Shield -= blocked;
        Health -= damage - blocked;
    }

    public void Heal(int amount)
    {
        if (!IsDead) Health = Math.Min(MaxHealth, Health + amount);
    }

    public void Poison(int damagePerTurn, int turns)
    {
        PoisonDamage = Math.Max(PoisonTurns > 0 ? PoisonDamage : 0, damagePerTurn);
        PoisonTurns = Math.Max(PoisonTurns, turns);
    }

    public void EndTurn()
    {
        if (PoisonTurns <= 0) return;
        Health -= PoisonDamage;
        PoisonTurns--;
    }
}
