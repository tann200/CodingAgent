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
        damage -= Armor;
        if (Shield > 0)
        {
            Shield = Math.Max(0, Shield - damage);
            return;
        }
        Health -= damage;
    }

    public void Heal(int amount)
    {
        Health += amount;
    }

    public void Poison(int damagePerTurn, int turns)
    {
        PoisonDamage += damagePerTurn;
        PoisonTurns += turns;
    }

    public void EndTurn()
    {
        if (PoisonTurns >= 0)
        {
            Hit(PoisonDamage);
            PoisonTurns--;
        }
    }
}
